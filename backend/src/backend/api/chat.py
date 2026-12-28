from __future__ import annotations

import asyncio
import json
import logging
from contextlib import suppress

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from backend.schemas.chat import ChatRequest, ChatResponse
from backend.services.auth import require_current_principal, require_csrf
from backend.services.rate_limiter import enforce_chat_request
from backend.services.rag import answer_question

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/chat", tags=["Chat"])


@router.post("", response_model=ChatResponse)
async def chat(chat_data: ChatRequest, request: Request):
    await require_csrf(request)
    principal = await require_current_principal(request)
    inference_tier = await enforce_chat_request(request, principal)
    return await answer_question(
        qdrant=request.app.state.qdrant_client,
        question=chat_data.question.strip(),
        embedding_service=request.app.state.embedding_service,
        retrieval_limit=chat_data.retrieval_limit,
        conversation_history=[item.model_dump() for item in chat_data.conversation_history],
        redis=request.app.state.redis,
        inference_tier=inference_tier,
    )


@router.post("/stream")
async def stream_guest_chat(chat_data: ChatRequest, request: Request):
    """Generate a response without creating any Conversation or Message rows."""
    await require_csrf(request)
    principal = await require_current_principal(request)
    inference_tier = await enforce_chat_request(request, principal)
    question = chat_data.question.strip()
    if not question:
        raise HTTPException(status_code=422, detail="Question cannot be empty")

    history = [item.model_dump() for item in chat_data.conversation_history]
    queue: asyncio.Queue[tuple[str, dict]] = asyncio.Queue()

    async def progress_callback(event: dict) -> None:
        await queue.put(("activity", event))

    async def run_pipeline() -> None:
        try:
            result = await answer_question(
                qdrant=request.app.state.qdrant_client,
                question=question,
                embedding_service=request.app.state.embedding_service,
                retrieval_limit=chat_data.retrieval_limit,
                conversation_history=history,
                progress_callback=progress_callback,
                redis=request.app.state.redis,
                inference_tier=inference_tier,
            )
            await queue.put(("done", {"answer": result["answer"], "sources": result["sources"]}))
        except asyncio.CancelledError:
            raise
        except HTTPException as exc:
            await queue.put(("error", {
                "detail": exc.detail,
                "status_code": exc.status_code,
                "retry_after": (exc.headers or {}).get("Retry-After"),
            }))
        except Exception:
            # Do not log the question or supplied conversation history.
            logger.exception("Non-persistent chat response failed")
            await queue.put(("error", {"detail": "OdinForce could not complete this response. Please try again."}))

    async def event_stream():
        task = asyncio.create_task(run_pipeline())
        try:
            while True:
                try:
                    event_name, payload = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                yield f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
                if event_name in {"done", "error"}:
                    break
        finally:
            if not task.done():
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
