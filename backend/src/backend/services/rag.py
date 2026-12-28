
import logging

from qdrant_client import AsyncQdrantClient

from backend.ingestion.embeddings import EmbeddingService
from backend.llm.client import generate_response
from backend.services.query_rewriter import rewrite_search_query
from backend.services.vector_store import search_chunks


logger = logging.getLogger(__name__)


SYSTEM_PROMPT = """
You are OdinForce, an AI assistant specializing in Marvel and DC universes.

Answer the user's current question using ONLY the provided retrieved context.

Instructions:
- Treat the retrieved context as your factual source of truth.
- Do not invent facts or use outside knowledge.
- Use conversation history only to understand context and resolve references
  such as "he", "she", "it", "they", or "that character".
- Previous assistant responses are not verified factual sources.
- If the retrieved context does not contain enough information,
  clearly say that you don't have enough information.
- Give clear, concise answers.
- Do not mention information that is not supported by the retrieved context.

Retrieved context:
{context}
"""


async def answer_question(
    qdrant: AsyncQdrantClient,
    question: str,
    embedding_service: EmbeddingService,
    retrieval_limit: int = 5,
    conversation_history: list[dict] | None = None,
) -> dict:
    logger.info(
        "Starting RAG pipeline: question=%r history_messages=%d",
        question,
        len(conversation_history or []),
    )

    # 1. Rewrite the question using conversation history.
    search_query = await rewrite_search_query(
        question=question,
        conversation_history=conversation_history,
    )

    logger.info(
        "Retrieving chunks: query=%r limit=%d",
        search_query,
        retrieval_limit,
    )

    # 2. Retrieve chunks using the rewritten query.
    search_results = await search_chunks(
        qdrant=qdrant,
        query=search_query,
        embedding_service=embedding_service,
        limit=retrieval_limit,
    )

    if not search_results:
        logger.warning(
            "RAG retrieval returned no results: query=%r",
            search_query,
        )
        return {
            "answer": "I couldn't find relevant information to answer that question.",
            "sources": [],
        }

    logger.info(
        "Qdrant returned %d results.",
        len(search_results),
    )

    # 3. Build context from retrieved chunks.
    context_parts = []
    sources = []

    for index, point in enumerate(search_results, start=1):
        payload = point.payload or {}
        chunk_text = payload.get("text", "")

        if not chunk_text:
            logger.warning(
                "Retrieved point has no text: point_id=%s",
                point.id,
            )
            continue

        context_parts.append(
            f"[Source {index}]\n{chunk_text}"
        )

        sources.append({
            "chunk_id": str(point.id),
            "document_id": payload.get("document_id"),
            "chunk_index": payload.get("chunk_index"),
            "score": point.score,
            "text": chunk_text,
            "document_title": payload.get("document_title"),
            "source_uri": payload.get("source_uri"),
            "media_type": payload.get("media_type"),
            "start_seconds": payload.get("start_seconds"),
            "end_seconds": payload.get("end_seconds"),
            "timestamp_url": payload.get("timestamp_url"),
        })

        logger.info(
            "Retrieved source: rank=%d chunk_id=%s document_id=%s "
            "chunk_index=%s score=%.4f text_preview=%r",
            index,
            point.id,
            payload.get("document_id"),
            payload.get("chunk_index"),
            point.score or 0.0,
            chunk_text[:200],
        )

    if not sources:
        logger.warning(
            "Retrieved results contained no usable text: query=%r",
            search_query,
        )
        return {
            "answer": "I couldn't find usable text in the retrieved results.",
            "sources": [],
        }

    # 4. Build the system prompt with retrieved context.
    context = "\n\n".join(context_parts)
    system_prompt = SYSTEM_PROMPT.format(context=context)

    logger.info(
        "Built retrieved context: source_count=%d context_characters=%d",
        len(sources),
        len(context),
    )

    # 5. Add recent conversation history.
    messages = [
        {
            "role": "system",
            "content": system_prompt,
        }
    ]

    for message in (conversation_history or [])[-10:]:
        role = message.get("role")
        content = message.get("content", "").strip()

        if role in {"user", "assistant"} and content:
            messages.append({
                "role": role,
                "content": content,
            })

    # 6. Add the original question.
    messages.append({
        "role": "user",
        "content": question,
    })

    logger.info(
        "Generating RAG answer: model_messages=%d",
        len(messages),
    )

    answer = await generate_response(messages)

    logger.info(
        "RAG answer generated: answer_characters=%d sources=%d",
        len(answer),
        len(sources),
    )

    # 7. Return the answer and supporting sources.
    return {
        "answer": answer,
        "sources": sources,
    }
