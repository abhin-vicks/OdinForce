from fastapi import APIRouter, Request

from backend.schemas.chat import ChatRequest, ChatResponse
from backend.services.rag import answer_question


router = APIRouter(
    prefix="/chat",
    tags=["Chat"],
)


@router.post("", response_model=ChatResponse)
async def chat(
    chat_data: ChatRequest,
    request: Request,
):
    result = await answer_question(
        qdrant=request.app.state.qdrant_client,
        question=chat_data.question,
        embedding_service=request.app.state.embedding_service,
        retrieval_limit=chat_data.retrieval_limit,
    )

    return result
