"""
Paper search pipeline.

Search tools run directly (no LLM tool-calling), then the LLM selects the five
most relevant papers through JSON-mode structured output. Events stay dicts so
the caller can wrap them as SSE without changes.
"""
import asyncio
import logging
from collections.abc import AsyncGenerator

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field

from services.llm import get_search_llm
from tools.google_scraper import google_scraper
from tools.open_access import open_access_scraper
from tools.web_scraper import web_scraper

logger = logging.getLogger(__name__)

MAX_RESULTS = 5
MIN_GOOD_OPEN_ACCESS = 3

TOOL_LABELS = {
    "open_access_scraper": "Open Access Search (arXiv \u00b7 Semantic Scholar \u00b7 Springer)",
    "google_scraper": "Google Scholar Search",
    "web_scraper": "Fallback Web Scraper",
}


class PaperSelection(BaseModel):
    """The most relevant papers chosen from the candidate list."""

    model_config = ConfigDict(extra="forbid")

    selected_indices: list[int] = Field(
        description=(
            f"One-based indices of up to {MAX_RESULTS} genuinely relevant papers from the "
            "candidate list, ordered from most to least relevant. Return [] if none are relevant."
        )
    )


SELECTION_SYSTEM_PROMPT = (
    "You are an expert research paper recommender. You receive a user's research "
    "query and a numbered list of candidate papers returned by search tools.\n\n"
    f"Select only the genuinely relevant papers for the query (at most {MAX_RESULTS}).\n"
    "Rules:\n"
    f"- Return at most {MAX_RESULTS} candidate numbers.\n"
    "- Order the numbers from most relevant to least relevant.\n"
    "- Use only numbers from the candidate list.\n"
    "- Exclude off-topic or weakly matched papers; do NOT pad with irrelevant results.\n"
    "- Never invent a paper, title, URL, or candidate number.\n"
    "- If fewer candidates (or none) are genuinely relevant, return only the relevant ones (or []).\n"
    "- Return only JSON that matches the provided schema.\n"
)


def _collect_candidates(data) -> list[dict]:
    if not isinstance(data, list):
        return []

    collected = []
    for item in data:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        pdf_link = str(item.get("pdf_link") or item.get("pdf") or "").strip()
        if title and pdf_link:
            collected.append({"title": title, "pdf_link": pdf_link})
    return collected


def _dedupe_candidates(candidates: list[dict]) -> list[dict]:
    seen = set()
    unique = []
    for candidate in candidates:
        key = (candidate["title"].lower(), candidate["pdf_link"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(candidate)
    return unique


async def _invoke_tool(fn, query: str):
    return await asyncio.to_thread(fn.invoke, {"query": query})


def _tool_outcome(result) -> tuple[bool, list, str]:
    if isinstance(result, dict):
        data = result.get("data")
        if not isinstance(data, list):
            data = []
        success = result.get("status") == "success"
        summary = (
            f"Found {len(data)} papers"
            if success
            else str(result.get("message") or "No results")
        )
        return success, data, summary
    return False, [], str(result)[:120]


def _response_format(strict: bool) -> dict:
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "PaperSelection",
            "strict": strict,
            "schema": PaperSelection.model_json_schema(),
        },
    }


async def _run_selection(messages: list, strict: bool) -> PaperSelection:
    structured_llm = get_search_llm().bind(
        response_format=_response_format(strict)
    )
    response = await structured_llm.ainvoke(messages)
    return PaperSelection.model_validate_json(response.content)


async def _select_papers(
    query: str,
    candidates: list[dict],
    *,
    fallback_to_candidates: bool = True,
) -> list[dict]:
    if not candidates:
        return []

    candidate_lines = "\n".join(
        f"{index}. {candidate['title']}"
        for index, candidate in enumerate(candidates, start=1)
    )
    messages = [
        SystemMessage(content=SELECTION_SYSTEM_PROMPT),
        HumanMessage(
            content=(
                f"Research query: {query}\n\n"
                f"Candidate papers:\n{candidate_lines}"
            )
        ),
    ]

    selection = None
    for strict in (True, False):
        try:
            selection = await _run_selection(messages, strict)
            break
        except Exception as e:
            logger.warning(
                "Structured paper selection failed (strict=%s): %s", strict, e
            )

    if selection is None:
        return candidates[:MAX_RESULTS] if fallback_to_candidates else []

    chosen = []
    seen = set()
    for index in selection.selected_indices:
        zero_based = index - 1
        if 0 <= zero_based < len(candidates) and zero_based not in seen:
            seen.add(zero_based)
            chosen.append(candidates[zero_based])
        if len(chosen) >= MAX_RESULTS:
            break

    if chosen:
        return chosen
    return candidates[:MAX_RESULTS] if fallback_to_candidates else []


async def _run_scraper_step(name: str, fn, query: str, step: int) -> tuple[list[dict], dict]:
    """Invoke a single search scraper tool and return (collected_candidates, tool_result_event)."""
    try:
        result = await _invoke_tool(fn, query)
        success, data, summary = _tool_outcome(result)
    except Exception as e:
        success, data, summary = False, [], str(e)[:120]

    return _collect_candidates(data), {
        "type": "tool_result",
        "tool": name,
        "label": TOOL_LABELS[name],
        "success": success,
        "summary": summary,
        "step": step,
    }


async def run_search_agent(query: str) -> AsyncGenerator[dict, None]:
    step = 1
    yield {
        "type": "thought",
        "content": f"Searching open-access repositories first for: {query}",
        "step": step,
    }

    # Step 1: Open Access first (arXiv, Semantic Scholar, Springer) — zero Google CSE cost
    step += 1
    yield {
        "type": "tool_call",
        "tool": "open_access_scraper",
        "label": TOOL_LABELS["open_access_scraper"],
        "step": step,
    }
    oa_candidates, oa_event = await _run_scraper_step(
        "open_access_scraper", open_access_scraper, query, step
    )
    yield oa_event

    all_candidates = _dedupe_candidates(oa_candidates)

    # Step 2: Quality gate — evaluate open-access candidates before calling Google Scholar
    if len(all_candidates) >= MIN_GOOD_OPEN_ACCESS:
        step += 1
        yield {
            "type": "thought",
            "content": (
                f"Evaluating {len(all_candidates)} open-access candidates for relevance."
            ),
            "step": step,
        }
        oa_selected = await _select_papers(
            query, all_candidates, fallback_to_candidates=False
        )
        if len(oa_selected) >= MIN_GOOD_OPEN_ACCESS:
            step += 1
            yield {
                "type": "thought",
                "content": (
                    f"Found {len(oa_selected)} relevant open-access papers — "
                    "skipping Google Scholar Search."
                ),
                "step": step,
            }
            yield {
                "type": "result",
                "recommended": oa_selected[0],
                "others": oa_selected[1:MAX_RESULTS],
            }
            return

    # Step 3: Fallback to Google Scholar only when Open Access lacked enough good papers
    step += 1
    yield {
        "type": "thought",
        "content": (
            "Open-access results were insufficient; querying Google Scholar."
        ),
        "step": step,
    }
    step += 1
    yield {
        "type": "tool_call",
        "tool": "google_scraper",
        "label": TOOL_LABELS["google_scraper"],
        "step": step,
    }
    google_candidates, google_event = await _run_scraper_step(
        "google_scraper", google_scraper, query, step
    )
    yield google_event

    all_candidates = _dedupe_candidates([*all_candidates, *google_candidates])

    # Step 4: Fallback web scraper only if total candidates are still below MAX_RESULTS
    if len(all_candidates) < MAX_RESULTS:
        step += 1
        yield {
            "type": "tool_call",
            "tool": "web_scraper",
            "label": TOOL_LABELS["web_scraper"],
            "step": step,
        }
        web_candidates, web_event = await _run_scraper_step(
            "web_scraper", web_scraper, query, step
        )
        yield web_event
        all_candidates = _dedupe_candidates([*all_candidates, *web_candidates])

    if not all_candidates:
        yield {"type": "error", "message": "No papers found from any source."}
        return

    step += 1
    yield {
        "type": "thought",
        "content": (
            f"Selecting the {min(MAX_RESULTS, len(all_candidates))} most relevant "
            f"papers from {len(all_candidates)} candidates."
        ),
        "step": step,
    }

    selected = await _select_papers(query, all_candidates, fallback_to_candidates=True)

    yield {
        "type": "result",
        "recommended": selected[0],
        "others": selected[1:MAX_RESULTS],
    }
