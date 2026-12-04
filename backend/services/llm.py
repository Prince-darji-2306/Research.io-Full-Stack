import numpy as np
from functools import lru_cache
from langchain_groq import ChatGroq
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage
from langchain_core.tools import tool
from core.config import settings
from services.qdrant_service import similarity_search


def expit(x):
    """Sigmoid function — converts logits to probability-like scores."""
    return 1 / (1 + np.exp(-x))


def calibrate_rerank_scores(logits: np.ndarray, center: float = -5.0, temperature: float = 2.2) -> np.ndarray:
    """
    Calibrate raw MS MARCO CrossEncoder logits (typically in [-11.5, +11]) to [0, 1].
    Unscaled sigmoid collapses logits < -5.3 (common for broad/non-factoid academic queries)
    to ~0%, even for relevant chunks. Shifting and scaling preserves rank order while
    keeping truly irrelevant chunks (~ -11) low and relevant chunks meaningful.
    """
    return expit((logits - center) / temperature)


@lru_cache(maxsize=1)
def get_chat_llm() -> ChatGroq:
    return ChatGroq(
        model=settings.CHAT_MODEL,
        temperature=0.3,
        api_key=settings.GROQ_API_KEY,
        streaming=True,
    )


@tool
def retrieve_paper_chunks() -> str:
    """Retrieve relevant passages and context chunks from the currently loaded research paper."""
    return ""


@lru_cache(maxsize=1)
def get_chat_llm_with_tools():
    return get_chat_llm().bind_tools([retrieve_paper_chunks])


@lru_cache(maxsize=1)
def get_search_llm() -> ChatGroq:
    return ChatGroq(
        model=settings.SEARCH_MODEL,
        temperature=0.1,
        api_key=settings.GROQ_API_KEY,
        reasoning_format="hidden",
    )


ANSWER_SYSTEM_PROMPT = (
    "You are a research paper assistant. Answer the user's question strictly "
    "using the provided context chunks retrieved from the paper.\n\n"
    "RULES:\n"
    "- If the answer is present in the context, answer clearly and directly.\n"
    "- If the context only partially answers the question, answer what you can "
    "and explicitly state what is missing or unclear.\n"
    "- If the answer is not in the context at all, say: \"I don't have enough "
    "context from the paper to answer this.\"\n"
    "- Never use outside knowledge to fill gaps. Only use what is in the context.\n"
    "- Do not mention chunk numbers, retrieval, or any internal system details "
    "in your answer."
)


async def get_context(query: str, pdf_id: str) -> tuple[str, list[dict]]:
    """
    Returns (context_string, raw_chunks_list).
    raw_chunks_list: [{"text": ..., "page": ..., "score": ..., "embed_score": ..., "rerank_score": ...}, ...]
    """
    from services.embeddings import get_reranker_model
    import asyncio

    # 1. Initial retrieval (top_k=16 for fast + precise filtering)
    chunks = await similarity_search(pdf_id, query, top_k=16)
    if not chunks:
        return "No relevant context found.", []

    # 2. Rerank using CrossEncoder
    reranker = get_reranker_model()
    pairs = [[query, c["text"]] for c in chunks]

    # Run reranking in thread to avoid blocking event loop
    scores = await asyncio.to_thread(
        reranker.predict,
        pairs,
        batch_size=32,
        show_progress_bar=False,
    )

    # 3. Calibrate raw CrossEncoder logits to probability-like [0, 1] scores
    prob_scores = calibrate_rerank_scores(np.array([float(s) for s in scores]))

    # 4. Attach both scores to each chunk
    for i, chunk in enumerate(chunks):
        chunk["embed_score"] = float(chunk["score"])  # Original Qdrant cosine similarity
        chunk["rerank_score"] = float(prob_scores[i])  # Calibrated reranker confidence
        chunk["score"] = float(prob_scores[i])  # Backward compatibility: score = rerank_score

    # 5. Sort descending by reranker score
    reranked_chunks = sorted(chunks, key=lambda x: x["rerank_score"], reverse=True)

    # 6. Select top K for context (top 7 after reranking)
    top_chunks = reranked_chunks[:7]

    parts = [f"[Page {c['page']}]\n{c['text']}" for c in top_chunks]
    return "\n\n---\n\n".join(parts), top_chunks


def build_chat_messages(
    query: str,
    history: list[dict],
    paper_title: str | None = None,
    context: str | None = None,
) -> list:
    system_prompt = settings.SYSTEM_PROMPT
    if context is None:
        system_prompt += settings.TOOL_USAGE_PROMPT
    if paper_title:
        system_prompt += f"\n\nCURRENTLY LOADED PAPER: {paper_title}"

    msgs = [SystemMessage(content=system_prompt)]

    for m in history:
        if m["role"] == "user":
            msgs.append(HumanMessage(content=m["content"]))
        else:
            msgs.append(AIMessage(content=m["content"]))

    if context is not None:
        msgs.append(HumanMessage(content=f"Context from paper:\n{context}\n\nQuestion: {query}"))
    else:
        msgs.append(HumanMessage(content=query))
    return msgs


def build_answer_messages(
    query: str,
    context: str,
    history: list[dict],
) -> list:
    msgs = [SystemMessage(content=ANSWER_SYSTEM_PROMPT)]

    for m in history:
        if m["role"] == "user":
            msgs.append(HumanMessage(content=m["content"]))
        else:
            msgs.append(AIMessage(content=m["content"]))

    user_content = f"Context:\n{context}\n\n"
    user_content += f"Question: {query}"
    msgs.append(HumanMessage(content=user_content))
    return msgs
