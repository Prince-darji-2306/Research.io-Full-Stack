"""
Chat router — streams LLM responses as Server-Sent Events (SSE).
Client uses fetch() + ReadableStream, not EventSource (since we POST).

Pipeline:
  1. Launch speculative chunk retrieval + tool-enabled LLM call in parallel.
  2. If the LLM emits a retrieval tool call, await the parallel retrieval task,
     return chunks via ToolMessage, and stream the final grounded answer.
  3. If the LLM answers directly without a retrieval tool call, ignore/cancel
     the speculative retrieval task and finish immediately.

SSE event shapes:
  data: {"type": "parallel_start"}
  data: {"type": "tool_call",      "name": "retrieve_paper_chunks"}
  data: {"type": "retrieval_done", "count": 7}
  data: {"type": "direct_reply"}
  data: {"type": "start"}
  data: {"type": "token",          "content": "..."}
  data: {"type": "done",           "image": null, "chunks": [...]}
  data: {"type": "error",          "message": "..."}
"""
import asyncio
from collections.abc import AsyncGenerator
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from core.database import get_pool
from core.sse import SSE_HEADERS, sse_event
from models.conversation import get_conversation, insert_conversation, update_conversation_papers
from models.paper import get_paper
from schemas.chat import ChatReq
from services.llm import get_chat_llm, get_chat_llm_with_tools, get_context, build_chat_messages
from services.memory import get_conversation_history, save_messages

router = APIRouter(prefix="/api/chat", tags=["chat"])


def _discard_task(task: asyncio.Task | None) -> None:
    """Safely ignore and cancel an unawaited background task without warnings."""
    if task is None:
        return

    def _consume_exception(t: asyncio.Task) -> None:
        if not t.cancelled():
            try:
                t.exception()
            except BaseException:
                pass

    task.add_done_callback(_consume_exception)
    if not task.done():
        task.cancel()


async def _chat_generator(session_id: str, query: str, paper_id: str | None = None) -> AsyncGenerator[str, None]:
    pool = get_pool()

    async with pool.acquire() as conn:
        conversation = await get_conversation(conn, session_id)

        if not conversation:
            if not paper_id:
                yield sse_event({"type": "error", "message": "No paper loaded for this session."})
                return
            await insert_conversation(conn, mode='chat', paper_a_id=paper_id, cid=session_id)
            conversation = await get_conversation(conn, session_id)
        else:
            # If the user switched papers in the same session, update the conversation
            if paper_id and conversation["paper_a_id"] != paper_id:
                await update_conversation_papers(conn, session_id, paper_a_id=paper_id)
                conversation["paper_a_id"] = paper_id
                # Clear old chat history for the new paper
                await conn.execute("DELETE FROM messages WHERE conversation_id = $1", session_id)
        if not conversation or not conversation["paper_a_id"]:
            yield sse_event({"type": "error", "message": "No paper loaded for this session."})
            return

        paper = await get_paper(conn, conversation["paper_a_id"])
        if not paper:
            yield sse_event({"type": "error", "message": "Paper record not found."})
            return

        history = await get_conversation_history(conn, session_id)

    messages = build_chat_messages(query, history, paper_title=paper.get("title"))
    llm_with_tools = get_chat_llm_with_tools()

    # Step 1: Launch speculative retrieval and tool-enabled LLM in parallel
    retrieval_task = asyncio.create_task(get_context(query, paper["id"]))
    yield sse_event({"type": "parallel_start"})

    full_response = ""
    chunks: list[dict] = []

    try:
        agg_msg = None
        has_tool_call = False
        direct_started = False

        async for chunk in llm_with_tools.astream(messages):
            agg_msg = chunk if agg_msg is None else agg_msg + chunk
            if getattr(chunk, "tool_call_chunks", None):
                has_tool_call = True
            elif chunk.content and not has_tool_call:
                if not direct_started:
                    direct_started = True
                    yield sse_event({"type": "direct_reply"})
                full_response += chunk.content
                yield sse_event({"type": "token", "content": chunk.content})

        tool_calls = getattr(agg_msg, "tool_calls", None) or []

        if tool_calls:
            # Step 2a: LLM requested retrieval — catch the parallel retrieval task
            tool_name = tool_calls[0].get("name", "retrieve_paper_chunks")
            yield sse_event({"type": "tool_call", "name": tool_name})

            context, chunks = await retrieval_task
            retrieval_task = None
            yield sse_event({"type": "retrieval_done", "count": len(chunks)})

            answer_messages = build_chat_messages(
                query,
                history,
                paper_title=paper.get("title"),
                context=context,
            )

            yield sse_event({"type": "start"})
            full_response = ""
            llm = get_chat_llm()
            async for chunk in llm.astream(answer_messages):
                token = chunk.content or ""
                if token:
                    full_response += token
                    yield sse_event({"type": "token", "content": token})
        else:
            # Step 2b: LLM answered directly — ignore and discard speculative retrieval
            _discard_task(retrieval_task)
            retrieval_task = None
            if not direct_started:
                yield sse_event({"type": "direct_reply"})
                fallback_text = (agg_msg.content if agg_msg else "") or ""
                if fallback_text:
                    full_response = fallback_text
                    yield sse_event({"type": "token", "content": fallback_text})
    finally:
        if retrieval_task is not None:
            _discard_task(retrieval_task)
            
    # Serialize chunks for the frontend (text + page + scores)
    chunks_payload = [
        {
            "text": c["text"],
            "page": c["page"],
            "score": round(c["score"], 4),
            "embed_score": round(c.get("embed_score", c["score"]), 4),
            "rerank_score": round(c.get("rerank_score", c["score"]), 4),
        }
        for c in chunks
    ]

    yield sse_event({
        "type": "done",
        "image": None,
        "chunks": chunks_payload,
    })

    # Persist messages
    async with pool.acquire() as conn:
        await save_messages(conn, session_id, query, full_response, chunks=chunks_payload)


@router.post("/stream")
async def chat_stream(req: ChatReq):
    if not req.content.strip():
        raise HTTPException(400, "Empty message.")

    return StreamingResponse(
        _chat_generator(req.session_id, req.content.strip(), req.paper_id),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )