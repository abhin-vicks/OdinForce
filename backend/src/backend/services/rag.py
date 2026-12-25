from uuid import UUID

from qdrant_client import AsyncQdrantClient

from backend.ingestion.embeddings import EmbeddingService
from backend.llm.client import generate_response
from backend.services.vector_store import search_chunks


SYSTEM_PROMPT = """
You are OdinForce, an AI assistant specializing in Marvel and DC universes.

Answer the user's question using ONLY the provided context.

Instructions:
- Treat the context as your source of truth.
- Do not invent facts or use outside knowledge.
- If the context does not contain enough information,
  clearly say that you don't have enough information.
- Give clear, concise answers.
- Do not mention information that is not supported by the context.

Context:
{context}
"""


async def answer_question(
    qdrant: AsyncQdrantClient,
    question: str,
    embedding_service: EmbeddingService,
    retrieval_limit: int = 5,
) -> dict:
    # 1. Retrieve relevant chunks.
    search_results = await search_chunks(
        qdrant=qdrant,
        query=question,
        embedding_service=embedding_service,
        limit=retrieval_limit,
    )

    if not search_results:
        return {
            "answer": "I couldn't find relevant information to answer that question.",
            "sources": [],
        }

    # 2. Build context from retrieved chunks.
    context_parts = []
    sources = []

    for index, point in enumerate(search_results, start=1):
        payload = point.payload or {}

        chunk_text = payload.get("text", "")

        if not chunk_text:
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
        })

    if not sources:
        return {
            "answer": "I couldn't find usable text in the retrieved results.",
            "sources": [],
        }

    context = "\n\n".join(context_parts)

    # 3. Construct the system prompt.
    system_prompt = SYSTEM_PROMPT.format(context=context)

    # 4. Send context and question to the LLM.
    messages = [
        {
            "role": "system",
            "content": system_prompt,
        },
        {
            "role": "user",
            "content": f"{question}\n/no_think",
        },
    ]

    answer = await generate_response(messages)

    # 5. Return the answer and its supporting sources.
    return {
        "answer": answer,
        "sources": sources,
    }