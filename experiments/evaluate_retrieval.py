
import asyncio
import json
from pathlib import Path

from backend.config import get_settings
from backend.db.qdrant import create_qdrant_client
from backend.ingestion.embeddings import EmbeddingService
from backend.services.vector_store import search_chunks


BASE_DIR = Path(__file__).resolve().parents[1]

DATASET_PATH = (
    BASE_DIR
    / "experiments/datasets/spider_man_retrieval.json"
)

OUTPUT_PATH = (
    BASE_DIR
    / "experiments/results/spider_man_retrieval_results.json"
)

RETRIEVAL_LIMIT = 5


async def main():
    settings = get_settings()

    # Load evaluation questions.
    with DATASET_PATH.open("r", encoding="utf-8") as file:
        dataset = json.load(file)

    # Initialize the same dependencies used by FastAPI.
    qdrant = create_qdrant_client(settings)
    embedding_service = EmbeddingService()

    evaluation_results = []

    try:
        for item in dataset:
            question = item["question"]

            print(f"\nEvaluating: {question}")

            # Retrieve chunks without invoking the LLM.
            search_results = await search_chunks(
                qdrant=qdrant,
                query=question,
                embedding_service=embedding_service,
                limit=RETRIEVAL_LIMIT,
            )

            retrieved_chunks = []

            for rank, point in enumerate(search_results, start=1):
                payload = point.payload or {}

                retrieved_chunks.append({
                    "rank": rank,
                    "chunk_id": str(point.id),
                    "document_id": payload.get("document_id"),
                    "chunk_index": payload.get("chunk_index"),
                    "score": point.score,
                    "text": payload.get("text", ""),
                })

            evaluation_results.append({
                "id": item["id"],
                "question": question,
                "expected_answer": item["expected_answer"],
                "relevant_chunk_ids": item["relevant_chunk_ids"],
                "retrieved_chunks": retrieved_chunks,
            })

            print(f"Retrieved {len(retrieved_chunks)} chunks")

    finally:
        await qdrant.close()

    # Save results.
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)

    with OUTPUT_PATH.open("w", encoding="utf-8") as file:
        json.dump(
            evaluation_results,
            file,
            indent=2,
            ensure_ascii=False,
        )

    print(f"\nEvaluation results saved to: {OUTPUT_PATH}")


if __name__ == "__main__":
    asyncio.run(main())
