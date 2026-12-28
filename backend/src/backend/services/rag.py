import logging
from collections.abc import Awaitable, Callable

from qdrant_client import AsyncQdrantClient

from backend.ingestion.embeddings import EmbeddingService
from backend.llm.client import generate_response
from backend.services.query_rewriter import rewrite_search_query
from backend.services.vector_store import search_chunks


logger = logging.getLogger(__name__)
ProgressCallback = Callable[[dict], Awaitable[None]]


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


async def _emit(callback: ProgressCallback | None, event_id: str, label: str, detail: str, state: str) -> None:
    if callback is not None:
        await callback({"id": event_id, "label": label, "detail": detail, "state": state})


async def answer_question(
    qdrant: AsyncQdrantClient,
    question: str,
    embedding_service: EmbeddingService,
    retrieval_limit: int = 5,
    conversation_history: list[dict] | None = None,
    progress_callback: ProgressCallback | None = None,
    redis=None,
    inference_tier: str = "account",
) -> dict:
    logger.info("Starting RAG pipeline: question_characters=%d history_messages=%d", len(question), len(conversation_history or []))

    await _emit(progress_callback, "understanding", "Understanding question", "Checking recent conversation turns for references and context.", "running")
    rewrite_kwargs = {
        "question": question,
        "conversation_history": conversation_history,
    }
    if redis is not None:
        rewrite_kwargs.update(redis=redis, inference_tier=inference_tier)
    search_query = await rewrite_search_query(**rewrite_kwargs)
    await _emit(progress_callback, "understanding", "Understanding question", "Question context is ready for retrieval.", "completed")
    await _emit(progress_callback, "retrieval", "Searching universe knowledge", "Searching indexed Marvel and DC content for relevant passages.", "running")

    logger.info("Retrieving chunks: query_characters=%d limit=%d", len(search_query), retrieval_limit)
    search_results = await search_chunks(
        qdrant=qdrant,
        query=search_query,
        embedding_service=embedding_service,
        limit=retrieval_limit,
    )
    await _emit(progress_callback, "retrieval", "Searching universe knowledge", f"Vector search returned {len(search_results)} candidate passages.", "completed")

    if not search_results:
        logger.warning("RAG retrieval returned no results")
        await _emit(progress_callback, "evidence", "Checking available evidence", "No matching passages were returned from the knowledge index.", "completed")
        return {
            "answer": "I couldn't find relevant information to answer that question.",
            "sources": [],
        }

    context_parts = []
    sources = []
    source_titles = []
    for index, point in enumerate(search_results, start=1):
        payload = point.payload or {}
        chunk_text = payload.get("text", "")
        if not chunk_text:
            logger.warning("Retrieved point has no text: point_id=%s", point.id)
            continue

        context_parts.append(f"[Source {index}]\n{chunk_text}")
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
        title = payload.get("document_title")
        if title and title not in source_titles:
            source_titles.append(title)
        logger.info(
            "Retrieved source: rank=%d chunk_id=%s document_id=%s chunk_index=%s score=%.4f",
            index, point.id, payload.get("document_id"), payload.get("chunk_index"), point.score or 0.0,
        )

    if not sources:
        await _emit(progress_callback, "evidence", "Checking available evidence", "The retrieved passages did not contain usable text.", "completed")
        return {"answer": "I couldn't find usable text in the retrieved results.", "sources": []}

    await _emit(progress_callback, "evidence", "Reviewing retrieved evidence", f"Using {len(sources)} passages from {len(source_titles)} distinct document(s).", "completed")
    context = "\n\n".join(context_parts)
    system_prompt = SYSTEM_PROMPT.format(context=context)
    messages = [{"role": "system", "content": system_prompt}]

    for message in (conversation_history or [])[-10:]:
        role = message.get("role")
        content = message.get("content", "").strip()
        if role in {"user", "assistant"} and content:
            messages.append({"role": role, "content": content})

    messages.append({"role": "user", "content": question})
    await _emit(progress_callback, "generation", "Preparing grounded answer", f"Sending the question and {len(sources)} retrieved passages to the language model.", "running")
    logger.info("Generating RAG answer: model_messages=%d", len(messages))
    if redis is None:
        answer = await generate_response(messages)
    else:
        answer = await generate_response(
            messages,
            redis=redis,
            inference_tier=inference_tier,
        )
    await _emit(progress_callback, "generation", "Preparing grounded answer", "The answer has been generated from the retrieved context.", "completed")

    logger.info("RAG answer generated: answer_characters=%d sources=%d", len(answer), len(sources))
    return {"answer": answer, "sources": sources}
