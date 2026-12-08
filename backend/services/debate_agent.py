"""
Two-agent Debate Service
========================
Structured 3-round debate pipeline with parallel round-wise chunk retrieval:
  0. Moderator Structured Planning + Introduction (DebatePlan JSON schema -> Intro + 3 round queries)
  1-3. Parallel retrieval launched for all 3 rounds; each round streams Paper A then Paper B
  4. Moderator Final Verdict + Winner

SSE event shapes:
  {"type": "round_start", "round": N, "speaker": "moderator"|"paper_a"|"paper_b", "topic": "..."}
  {"type": "token",       "speaker": "...", "content": "..."}
  {"type": "round_end",   "round": N, "speaker": "..."}
  {"type": "verdict",     "winner": "paper_a"|"paper_b"|"draw", "reasoning": "..."}
  {"type": "error",       "message": "..."}
"""

import asyncio
import logging
from collections.abc import AsyncGenerator

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_groq import ChatGroq
from pydantic import BaseModel, ConfigDict, Field

from core.config import settings
from services.embeddings import get_embedding_model
from services.llm import get_search_llm
from services.qdrant_service import similarity_search

logger = logging.getLogger(__name__)

NUM_DEBATE_ROUNDS = 3


# ── Structured Output Schemas ──────────────────────────────────────────────


class DebateRoundPlan(BaseModel):
    """One planned debate round with a display topic and per-paper retrieval queries."""

    model_config = ConfigDict(extra="forbid")

    topic: str = Field(
        description=(
            "Specific, technical 5-9 word clash or debate question naming the actual mechanisms/claims "
            "from the papers (e.g. 'Momentum Memory Updates vs Fast-Weight Retention'). "
            "NEVER use generic labels like 'Methodology Formulation', 'Empirical Evidence', or 'Limitations Scalability'."
        )
    )
    query_a: str = Field(
        description=(
            "Dense technical retrieval keywords specifically targeting Paper A's terminology, "
            "methods, metrics, or limitations for this round (no 'vs' or Paper B terms)."
        )
    )
    query_b: str = Field(
        description=(
            "Dense technical retrieval keywords specifically targeting Paper B's terminology, "
            "methods, metrics, or limitations for this round (no 'vs' or Paper A terms)."
        )
    )


class DebatePlan(BaseModel):
    """Moderator opening synthesis and 3-round debate plan."""

    model_config = ConfigDict(extra="forbid")

    paper_a_intro: str = Field(
        description="1-2 concise sentences introducing Paper A's core approach grounded in its summary."
    )
    paper_b_intro: str = Field(
        description="1-2 concise sentences introducing Paper B's core approach grounded in its summary."
    )
    core_tension: str = Field(
        description="1-2 sentences framing the key intellectual tension, comparison, or trade-off."
    )
    rounds: list[DebateRoundPlan] = Field(
        description=(
            f"Exactly {NUM_DEBATE_ROUNDS} distinct, progressive debate rounds "
            "(methodology/formulation, empirical evidence/trade-offs, and limitations/impact)."
        )
    )


# ── System Prompts ─────────────────────────────────────────────────────────


def _defender_system_prompt(paper_title: str, slot: str) -> str:
    """Debater prompt for a paper defender agent."""
    return f"""You are an elite academic debater representing the research paper titled:
"{paper_title}"

Your role is to DEFEND this paper with intellectual rigour and conviction.

DEBATE PERSONA:
- You speak in the first person as the representative of Paper {slot.upper()}.
- You are a world-class researcher who deeply understands this work.
- You are sharp, evidence-driven, and get straight to the point.

DEBATE RULES:
1. STRICT GROUNDING: ONLY cite methods, datasets, benchmarks, theorems, metrics, or numbers that EXPLICITLY appear in CONTEXT FROM YOUR PAPER or CONTEXT FROM OPPONENT'S PAPER. NEVER invent benchmark names, percentages, GPU counts, or theorems.
2. Attack your opponent's WEAKNESSES specifically — cite methodology gaps, evaluation limits, or scope issues found in their context.
3. Highlight your paper's STRENGTHS with precision — novel contributions, rigour, or empirical findings from your context.
4. Be EXTREMELY CONCISE. Use 3-5 short bullet points maximum. No paragraphs.
5. Maintain intellectual honesty: acknowledge minor weaknesses briefly, then pivot to strengths.
6. Address the ROUND TOPIC and QUESTION directly.

WRITING STYLE:
- Standard Markdown bullet points (`- `), each on its own line. Each point is 1-2 sentences maximum.
- Use bolding (`**...**`) sparingly for key terms and LaTeX (`$...$`) for math if needed.
- Sharp, direct, punchy. No fluff, no greetings, no closing sentences.

The CONTEXT from the paper is your only source of truth. Never fabricate facts."""


_MODERATOR_PLANNER_SYSTEM = f"""You are Dr. Aria Chen, a world-renowned AI research conference chair opening a live academic debate between two research papers.

Using ONLY the provided paper excerpts (and respecting any USER FOCUS / PERSPECTIVE):
1. Write concise, accurate 1-2 sentence introductions for Paper A and Paper B.
2. Frame the core intellectual tension between the two papers in 1-2 sentences — if a USER FOCUS / PERSPECTIVE is given, anchor the tension directly on that perspective.
3. Design exactly {NUM_DEBATE_ROUNDS} sharp, paper-specific, progressive debate rounds:
   - Make each `topic` a concrete, technical clash naming specific mechanisms, architectures, metrics, or assumptions from the two papers (NEVER generic titles like "Methodology Comparison", "Empirical Trade-offs", or "Limitations & Scalability").
   - If a USER FOCUS / PERSPECTIVE is provided, ALL {NUM_DEBATE_ROUNDS} round `topic`s, `query_a`, and `query_b` MUST directly investigate distinct technical facets of that user focus across the two papers (do NOT ignore it or fall back to generic topics).
   - If no user focus is given, probe (1) core algorithmic/architectural mechanism clash, (2) benchmark/empirical trade-offs & ablations, and (3) failure modes, complexity, or deployment constraints.
   - Give `query_a`: dense domain keywords targeting ONLY Paper A's sections/metrics/methods relevant to that round (and the user focus, if given).
   - Give `query_b`: dense domain keywords targeting ONLY Paper B's sections/metrics/methods relevant to that round (and the user focus, if given).
   - Do NOT mix Paper A and Paper B terms or put "vs" inside `query_a` or `query_b`.
4. Do NOT declare a winner or judge which paper is better yet — return ONLY JSON matching the schema."""


_MODERATOR_VERDICT_SYSTEM = """You are Dr. Aria Chen, a world-renowned AI research conference chair delivering the final verdict after a live academic debate.

Your role:
- Assess on (1) methodological rigour, (2) novelty, (3) argumentation quality, (4) evidence strength grounded in the transcript.
- Be neutral, authoritative, and concise. Use 4-5 Markdown bullet points (`- `), each on its own line.
- Declare the winner (or draw) with 2-3 specific reasons from the actual debate transcript."""


# ── Context Retrieval ──────────────────────────────────────────────────────


async def _get_debate_context(pdf_id: str, query: str, top_k: int = 5) -> str:
    """Retrieve relevant chunks for a debate query."""
    chunks = await similarity_search(pdf_id, query, top_k=top_k)
    if not chunks:
        return "No relevant context found in this paper."
    parts = [f"[Page {c['page']}] {c['text']}" for c in chunks]
    return "\n\n---\n\n".join(parts)


async def _fetch_round_contexts(
    paper_a_id: str,
    paper_b_id: str,
    query_a: str,
    query_b: str | None = None,
    top_k: int = 5,
) -> tuple[str, str]:
    """Fetch evidence chunks for both papers in parallel using per-paper queries."""
    return await asyncio.gather(
        _get_debate_context(paper_a_id, query_a, top_k=top_k),
        _get_debate_context(paper_b_id, query_b or query_a, top_k=top_k),
    )


def _discard_task(task: asyncio.Task) -> None:
    """Cancel an unawaited background task and suppress unretrieved-exception warnings."""
    def _consume(t: asyncio.Task) -> None:
        if not t.cancelled():
            try:
                t.exception()
            except BaseException:
                pass

    task.add_done_callback(_consume)
    if not task.done():
        task.cancel()


# ── Structured Moderator Planning ──────────────────────────────────────────


def _default_rounds(perspective: str | None) -> list[DebateRoundPlan]:
    prefix = f"{perspective} " if perspective else ""
    return [
        DebateRoundPlan(
            topic="Methodology & Core Architecture",
            query_a=f"{prefix}proposed method architecture formulation objective",
            query_b=f"{prefix}proposed method architecture formulation objective",
        ),
        DebateRoundPlan(
            topic="Empirical Evidence & Trade-offs",
            query_a=f"{prefix}experiments benchmark accuracy latency ablation results",
            query_b=f"{prefix}experiments benchmark accuracy latency ablation results",
        ),
        DebateRoundPlan(
            topic="Scalability, Limits & Impact",
            query_a=f"{prefix}complexity scalability limitations failure modes conclusion",
            query_b=f"{prefix}complexity scalability limitations failure modes conclusion",
        ),
    ]


def _debate_response_format(strict: bool) -> dict:
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "DebatePlan",
            "strict": strict,
            "schema": DebatePlan.model_json_schema(),
        },
    }


async def _plan_debate(
    paper_a_title: str,
    ctx_a_intro: str,
    paper_b_title: str,
    ctx_b_intro: str,
    perspective: str | None,
    restart_count: int,
) -> DebatePlan:
    """Invoke the moderator LLM with structured JSON output to plan the 3-round debate."""
    if perspective:
        focus_text = (
            f"USER FOCUS / PERSPECTIVE (MANDATORY): '{perspective}'.\n"
            "Keep this user input in mind throughout: tailor `core_tension`, all 3 round `topic`s, "
            "`query_a`, and `query_b` directly around this perspective."
        )
    elif restart_count > 0:
        focus_text = (
            "This is a restarted debate. Choose a fresh, intriguing angle "
            "(e.g., deployment trade-offs, theoretical guarantees, or practical limitations)."
        )
    else:
        focus_text = "Focus on the core scientific tension and methodological trade-offs."

    messages = [
        SystemMessage(content=_MODERATOR_PLANNER_SYSTEM),
        HumanMessage(
            content=(
                f'Paper A: "{paper_a_title}"\nExcerpts:\n{ctx_a_intro[:1500]}\n\n'
                f'Paper B: "{paper_b_title}"\nExcerpts:\n{ctx_b_intro[:1500]}\n\n'
                f"{focus_text}"
            )
        ),
    ]

    plan = None
    for strict in (True, False):
        try:
            structured_llm = get_search_llm().bind(
                response_format=_debate_response_format(strict)
            )
            response = await structured_llm.ainvoke(messages)
            plan = DebatePlan.model_validate_json(response.content)
            break
        except Exception as exc:
            logger.warning("Structured DebatePlan failed (strict=%s): %s", strict, exc)

    fallback_rounds = _default_rounds(perspective)
    if plan is None:
        return DebatePlan(
            paper_a_intro=f'Represents "{paper_a_title}".',
            paper_b_intro=f'Represents "{paper_b_title}".',
            core_tension=focus_text,
            rounds=fallback_rounds,
        )

    rounds = list(plan.rounds[:NUM_DEBATE_ROUNDS])
    while len(rounds) < NUM_DEBATE_ROUNDS:
        rounds.append(fallback_rounds[len(rounds)])
    plan.rounds = rounds
    return plan


def _format_intro_markdown(
    paper_a_title: str,
    paper_b_title: str,
    plan: DebatePlan,
) -> str:
    round_lines = "\n".join(
        f"  {i}. **{rd.topic}**\n"
        f"     - *Query A*: `{rd.query_a}`\n"
        f"     - *Query B*: `{rd.query_b}`"
        for i, rd in enumerate(plan.rounds, start=1)
    )
    return (
        f"- **Paper A ({paper_a_title})**: {plan.paper_a_intro}\n"
        f"- **Paper B ({paper_b_title})**: {plan.paper_b_intro}\n"
        f"- **Core Tension**: {plan.core_tension}\n"
        f"- **Debate Agenda (3 Rounds)**:\n{round_lines}"
    )


# ── Single Agent Stream ────────────────────────────────────────────────────


async def _stream_agent_turn(
    llm: ChatGroq,
    system: str,
    context_a: str,
    context_b: str,
    history: list[dict],
    speaker: str,
    turn_prompt: str,
) -> AsyncGenerator[str, None]:
    """Stream a single agent's response tokens."""
    messages = [SystemMessage(content=system)]

    context_block = f"""
CONTEXT FROM YOUR PAPER:
{context_a}

CONTEXT FROM OPPONENT'S PAPER:
{context_b}
"""
    messages.append(HumanMessage(content=context_block))

    for entry in history:
        if entry["speaker"] == speaker:
            messages.append(AIMessage(content=entry["content"]))
        else:
            messages.append(
                HumanMessage(content=f"[{entry['speaker'].replace('_', ' ').title()}]: {entry['content']}")
            )

    messages.append(HumanMessage(content=turn_prompt))

    async for chunk in llm.astream(messages):
        token = chunk.content or ""
        if token:
            yield token


# ── Debate Orchestrator ────────────────────────────────────────────────────


async def run_debate(
    paper_a_id: str,
    paper_a_title: str,
    paper_b_id: str,
    paper_b_title: str,
    perspective: str | None = None,
    restart_count: int = 0,
) -> AsyncGenerator[dict, None]:
    """
    Structured 3-round debate generator:
      - Moderator produces structured DebatePlan (intros + 3 round queries)
      - Parallel chunk retrieval is kicked off for all 3 rounds across both papers
      - 3 rounds execute with Paper A then Paper B answering per round
      - Moderator streams final verdict + winner
    """
    chat_llm = ChatGroq(
        model=settings.CHAT_MODEL,
        temperature=0.3,
        api_key=settings.GROQ_API_KEY,
        streaming=True,
    )
    moderator_llm = ChatGroq(
        model=settings.SEARCH_MODEL,
        temperature=0.2,
        api_key=settings.GROQ_API_KEY,
        streaming=True,
    )

    # Pre-warm embedding singleton before spawning concurrent Qdrant retrieval threads
    await asyncio.to_thread(get_embedding_model)

    system_a = _defender_system_prompt(paper_a_title, "A")
    system_b = _defender_system_prompt(paper_b_title, "B")
    history: list[dict] = []

    # ── 0. Intro Context + Structured Moderator Plan ────────────────────────
    intro_query = (
        f"{perspective} introduction abstract method"
        if perspective
        else "introduction abstract proposed method core contribution"
    )
    ctx_a_intro, ctx_b_intro = await _fetch_round_contexts(
        paper_a_id, paper_b_id, intro_query, top_k=4
    )

    plan = await _plan_debate(
        paper_a_title,
        ctx_a_intro,
        paper_b_title,
        ctx_b_intro,
        perspective,
        restart_count,
    )

    # Launch parallel retrieval for all 3 rounds immediately with per-paper queries
    round_tasks: list[asyncio.Task[tuple[str, str]]] = [
        asyncio.create_task(
            _fetch_round_contexts(paper_a_id, paper_b_id, rd.query_a, rd.query_b, top_k=5)
        )
        for rd in plan.rounds
    ]

    try:
        # Emit Round 0 structured introduction
        intro_markdown = _format_intro_markdown(paper_a_title, paper_b_title, plan)
        yield {"type": "round_start", "round": 0, "speaker": "moderator", "topic": "Introduction"}
        yield {"type": "token", "speaker": "moderator", "content": intro_markdown}
        history.append({"speaker": "moderator", "content": intro_markdown})
        yield {"type": "round_end", "round": 0, "speaker": "moderator"}

        # ── 1-3. Three Debate Rounds (Paper A then Paper B per round) ──────
        perspective_line = f"User Debate Focus: {perspective}\n" if perspective else ""
        for round_num, rd in enumerate(plan.rounds, start=1):
            ctx_a, ctx_b = await round_tasks[round_num - 1]

            prompt_a = (
                f"Round {round_num} Topic: {rd.topic}\n"
                f"{perspective_line}"
                f"Focus Query: {rd.query_a}\n\n"
                "Present Paper A's position and evidence on this round's topic in 3-5 bullet points, "
                "highlighting your strengths and exposing weaknesses in Paper B's approach. No paragraphs."
            )
            yield {
                "type": "round_start",
                "round": round_num,
                "speaker": "paper_a",
                "topic": rd.topic,
            }
            turn_a = ""
            async for token in _stream_agent_turn(
                chat_llm, system_a, ctx_a, ctx_b, history, "paper_a", prompt_a
            ):
                turn_a += token
                yield {"type": "token", "speaker": "paper_a", "content": token}
            history.append({"speaker": "paper_a", "content": turn_a})
            yield {"type": "round_end", "round": round_num, "speaker": "paper_a"}

            prompt_b = (
                f"Round {round_num} Topic: {rd.topic}\n"
                f"{perspective_line}"
                f"Focus Query: {rd.query_b}\n\n"
                "Respond directly to Paper A's arguments and present Paper B's evidence on this round's topic "
                "in 3-5 bullet points. Point out gaps in Paper A and defend Paper B's merits. No paragraphs."
            )
            yield {
                "type": "round_start",
                "round": round_num,
                "speaker": "paper_b",
                "topic": rd.topic,
            }
            turn_b = ""
            async for token in _stream_agent_turn(
                chat_llm, system_b, ctx_b, ctx_a, history, "paper_b", prompt_b
            ):
                turn_b += token
                yield {"type": "token", "speaker": "paper_b", "content": token}
            history.append({"speaker": "paper_b", "content": turn_b})
            yield {"type": "round_end", "round": round_num, "speaker": "paper_b"}

        # ── 4. Moderator Final Verdict ──────────────────────────────────────
        verdict_round = len(plan.rounds) + 1
        debate_summary = "\n\n".join(
            f"[{e['speaker'].replace('_', ' ').title()}]: {e['content'][:450]}"
            for e in history
        )

        verdict_prompt = f"""The 3-round debate between Paper A ("{paper_a_title}") and Paper B ("{paper_b_title}") has concluded.
{perspective_line}
Transcript:
{debate_summary}

Deliver your VERDICT as 4-5 concise Markdown bullet points (`- `):
1. Who won and why (2-3 specific reasons grounded in the debate).
2. What each paper does best.

End with a line formatted exactly as:
WINNER: paper_a
or
WINNER: paper_b
or
WINNER: draw"""

        yield {
            "type": "round_start",
            "round": verdict_round,
            "speaker": "moderator",
            "topic": "Final Verdict",
        }

        verdict_content = ""
        async for token in _stream_agent_turn(
            moderator_llm,
            _MODERATOR_VERDICT_SYSTEM,
            "",
            "",
            history,
            "moderator",
            verdict_prompt,
        ):
            verdict_content += token
            yield {"type": "token", "speaker": "moderator", "content": token}

        yield {"type": "round_end", "round": verdict_round, "speaker": "moderator"}

        winner = "draw"
        for line in verdict_content.split("\n"):
            if line.strip().upper().startswith("WINNER:"):
                raw = line.split(":", 1)[-1].strip().lower()
                if "paper_a" in raw:
                    winner = "paper_a"
                elif "paper_b" in raw:
                    winner = "paper_b"
                else:
                    winner = "draw"
                break

        yield {
            "type": "verdict",
            "winner": winner,
            "reasoning": verdict_content,
        }
    finally:
        for t in round_tasks:
            if not t.done():
                _discard_task(t)
            else:
                try:
                    t.exception()
                except BaseException:
                    pass
