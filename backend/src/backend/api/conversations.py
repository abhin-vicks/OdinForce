from __future__ import annotations

import asyncio
import json
import logging
from contextlib import suppress
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from backend.models.conversation import Conversation
from backend.models.message import Message
from backend.schemas.conversation import (
    ConversationCreateRequest,
    ConversationResponse,
    ConversationDetailResponse,
    ConversationMessageRequest,
    ConversationMessageResponse,
)
from backend.services.auth import Principal, require_account_principal, require_csrf
from backend.services.rate_limiter import enforce_chat_request
from backend.services.rag import answer_question


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/conversations", tags=["Conversations"])


async def _get_owned_conversation(db, conversation_id: UUID, owner_id) -> Conversation | None:
    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.owner_id == owner_id,
        )
    )
    return result.scalar_one_or_none()


async def _save_user_message(request: Request, conversation_id: UUID, owner: Principal, question: str) -> list[dict]:
    async with request.app.state.postgres_session_factory() as db:
        conversation = await _get_owned_conversation(db, conversation_id, owner.user_id)
        if conversation is None:
            raise HTTPException(status_code=404, detail="Conversation not found")

        history_result = await db.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(10)
        )
        previous = list(reversed(history_result.scalars().all()))
        history = [{"role": item.role, "content": item.content} for item in previous]

        db.add(Message(conversation_id=conversation_id, role="user", content=question))
        if conversation.title == "New conversation":
            title = " ".join(question.split())
            conversation.title = title if len(title) <= 60 else title[:57].rstrip() + "..."
        conversation.updated_at = datetime.now(timezone.utc)
        await db.commit()
        return history


async def _persist_assistant_message(request: Request, conversation_id: UUID, owner: Principal, result: dict) -> ConversationMessageResponse:
    async with request.app.state.postgres_session_factory() as db:
        conversation = await _get_owned_conversation(db, conversation_id, owner.user_id)
        if conversation is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
        message = Message(
            conversation_id=conversation_id,
            role="assistant",
            content=result["answer"],
            sources=result["sources"],
        )
        conversation.updated_at = datetime.now(timezone.utc)
        db.add(message)
        await db.commit()
        await db.refresh(message)
        return ConversationMessageResponse.model_validate(message)


@router.post("", response_model=ConversationResponse, status_code=status.HTTP_201_CREATED)
async def create_conversation(conversation_data: ConversationCreateRequest, request: Request):
    await require_csrf(request)
    owner = await require_account_principal(request)
    async with request.app.state.postgres_session_factory() as db:
        conversation = Conversation(
            owner_id=owner.user_id,
            title=conversation_data.title.strip() if conversation_data.title else "New conversation",
        )
        db.add(conversation)
        await db.commit()
        await db.refresh(conversation)
        return conversation


@router.get("", response_model=list[ConversationResponse])
async def list_conversations(request: Request):
    owner = await require_account_principal(request)
    async with request.app.state.postgres_session_factory() as db:
        result = await db.execute(
            select(Conversation)
            .where(Conversation.owner_id == owner.user_id)
            .order_by(Conversation.updated_at.desc())
            .limit(100)
        )
        return result.scalars().all()


@router.get("/{conversation_id}", response_model=ConversationDetailResponse)
async def get_conversation(conversation_id: UUID, request: Request):
    owner = await require_account_principal(request)
    async with request.app.state.postgres_session_factory() as db:
        conversation = await _get_owned_conversation(db, conversation_id, owner.user_id)
        if conversation is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
        result = await db.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc(), Message.id.asc())
        )
        return ConversationDetailResponse(
            id=conversation.id,
            title=conversation.title,
            created_at=conversation.created_at,
            updated_at=conversation.updated_at,
            messages=result.scalars().all(),
        )


async def _generate_answer(request: Request, conversation_id: UUID, owner: Principal, question: str, history: list[dict], retrieval_limit: int, progress_callback=None):
    result = await answer_question(
        qdrant=request.app.state.qdrant_client,
        question=question,
        embedding_service=request.app.state.embedding_service,
        retrieval_limit=retrieval_limit,
        conversation_history=history,
        progress_callback=progress_callback,
        redis=request.app.state.redis,
        inference_tier="account",
    )
    return await _persist_assistant_message(request, conversation_id, owner, result)


@router.post("/{conversation_id}/messages/stream")
async def stream_conversation_message(
    conversation_id: UUID,
    message_data: ConversationMessageRequest,
    request: Request,
):
    await require_csrf(request)
    owner = await require_account_principal(request)
    await enforce_chat_request(request, owner)
    question = message_data.question.strip()
    if not question:
        raise HTTPException(status_code=422, detail="Question cannot be empty")

    history = await _save_user_message(request, conversation_id, owner, question)
    queue: asyncio.Queue[tuple[str, dict]] = asyncio.Queue()

    async def progress_callback(event: dict) -> None:
        await queue.put(("activity", event))

    async def run_pipeline() -> None:
        try:
            message = await _generate_answer(
                request, conversation_id, owner, question, history, message_data.retrieval_limit, progress_callback
            )
            await queue.put(("done", {"message": message.model_dump(mode="json")}))
        except asyncio.CancelledError:
            raise
        except HTTPException as exc:
            await queue.put(("error", {
                "detail": exc.detail,
                "status_code": exc.status_code,
                "retry_after": (exc.headers or {}).get("Retry-After"),
            }))
        except Exception:
            logger.exception("Streaming conversation response failed: conversation_id=%s", conversation_id)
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


@router.post("/{conversation_id}/messages", response_model=ConversationMessageResponse, status_code=status.HTTP_201_CREATED)
async def send_conversation_message(
    conversation_id: UUID,
    message_data: ConversationMessageRequest,
    request: Request,
):
    await require_csrf(request)
    owner = await require_account_principal(request)
    await enforce_chat_request(request, owner)
    question = message_data.question.strip()
    if not question:
        raise HTTPException(status_code=422, detail="Question cannot be empty")
    history = await _save_user_message(request, conversation_id, owner, question)
    result = await answer_question(
        qdrant=request.app.state.qdrant_client,
        question=question,
        embedding_service=request.app.state.embedding_service,
        retrieval_limit=message_data.retrieval_limit,
        conversation_history=history,
        redis=request.app.state.redis,
        inference_tier="account",
    )
    return await _persist_assistant_message(request, conversation_id, owner, result)
