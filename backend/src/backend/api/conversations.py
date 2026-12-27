
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, status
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
from backend.services.rag import answer_question


router = APIRouter(
    prefix="/conversations",
    tags=["Conversations"],
)


@router.post(
    "",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_conversation(
    conversation_data: ConversationCreateRequest,
    request: Request,
):
    async with request.app.state.postgres_session_factory() as session:
        conversation = Conversation(
            title=(
                conversation_data.title.strip()
                if conversation_data.title
                else "New conversation"
            )
        )

        session.add(conversation)
        await session.commit()
        await session.refresh(conversation)

        return conversation


@router.get(
    "",
    response_model=list[ConversationResponse],
)
async def list_conversations(request: Request):
    async with request.app.state.postgres_session_factory() as session:
        result = await session.execute(
            select(Conversation)
            .order_by(Conversation.updated_at.desc())
            .limit(100)
        )

        return result.scalars().all()


@router.get(
    "/{conversation_id}",
    response_model=ConversationDetailResponse,
)
async def get_conversation(
    conversation_id: UUID,
    request: Request,
):
    async with request.app.state.postgres_session_factory() as session:
        conversation = await session.get(
            Conversation,
            conversation_id,
        )

        if conversation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation not found",
            )

        result = await session.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc(), Message.id.asc())
        )

        messages = result.scalars().all()

        return ConversationDetailResponse(
            id=conversation.id,
            title=conversation.title,
            created_at=conversation.created_at,
            updated_at=conversation.updated_at,
            messages=messages,
        )


@router.post(
    "/{conversation_id}/messages",
    response_model=ConversationMessageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def send_conversation_message(
    conversation_id: UUID,
    message_data: ConversationMessageRequest,
    request: Request,
):
    question = message_data.question.strip()

    if not question:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Question cannot be empty",
        )

    # 1. Load the conversation and its previous messages.
    async with request.app.state.postgres_session_factory() as session:
        conversation = await session.get(
            Conversation,
            conversation_id,
        )

        if conversation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation not found",
            )

        history_result = await session.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(10)
        )

        previous_messages = list(
            reversed(history_result.scalars().all())
        )

        conversation_history = [
            {
                "role": message.role,
                "content": message.content,
            }
            for message in previous_messages
        ]

        # 2. Save the user's question before calling the LLM.
        user_message = Message(
            conversation_id=conversation_id,
            role="user",
            content=question,
        )

        session.add(user_message)

        # Use the first question as the initial conversation title.
        if conversation.title == "New conversation":
            title = " ".join(question.split())

            if len(title) > 60:
                title = title[:57].rstrip() + "..."

            conversation.title = title

        conversation.updated_at = datetime.now(timezone.utc)

        await session.commit()

    # 3. Generate the answer outside the database session.
    # This avoids holding a database connection during LLM inference.
    result = await answer_question(
        qdrant=request.app.state.qdrant_client,
        question=question,
        embedding_service=request.app.state.embedding_service,
        retrieval_limit=message_data.retrieval_limit,
        conversation_history=conversation_history,
    )

    # 4. Persist the assistant's answer and retrieved sources.
    async with request.app.state.postgres_session_factory() as session:
        conversation = await session.get(
            Conversation,
            conversation_id,
        )

        if conversation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation not found",
            )

        assistant_message = Message(
            conversation_id=conversation_id,
            role="assistant",
            content=result["answer"],
            sources=result["sources"],
        )

        conversation.updated_at = datetime.now(timezone.utc)

        session.add(assistant_message)

        await session.commit()
        await session.refresh(assistant_message)

        return ConversationMessageResponse.model_validate(
            assistant_message
        )
