import asyncio
import json
import logging

from datetime import datetime, timezone
from pathlib import Path

from backend.config import get_settings
from backend.db.qdrant import create_qdrant_client
from backend.ingestion.embeddings import EmbeddingService
from backend.services.rag import answer_question


PROJECT_ROOT = Path(__file__).resolve().parents[1]

DATASET_PATH = (
    PROJECT_ROOT
    / "experiments"
    / "datasets"
    / "spider_man_retrieval_v2.json"
)

RESULTS_DIRECTORY = PROJECT_ROOT / "experiments" / "results"

# Five representative questions from our retrieval benchmark.
QUESTION_IDS = {
    "q02",
    "q06",
    "q08",
    "q11",
    "q13",
}

RETRIEVAL_LIMIT = 4


async def main() -> None:
    logging.basicConfig(level=logging.WARNING)

    dataset = json.loads(
        DATASET_PATH.read_text(encoding="utf-8")
    )

    selected_questions = [
        question
        for question in dataset["questions"]
        if question["id"] in QUESTION_IDS
    ]

    if len(selected_questions) != len(QUESTION_IDS):
        raise ValueError(
            "Some selected question IDs were not found in the dataset."
        )

    settings = get_settings()

    qdrant = create_qdrant_client(settings)

    try:
        print("Loading embedding model...")
        embedding_service = EmbeddingService()

        results = []

        for index, item in enumerate(selected_questions, start=1):
            print(
                f"\n[{index}/{len(selected_questions)}] "
                f"Evaluating {item['id']}: {item['question']}"
            )

            # Use the actual OdinForce RAG pipeline.
            # No conversation history: standalone question evaluation.
            rag_result = await answer_question(
                qdrant=qdrant,
                question=item["question"],
                embedding_service=embedding_service,
                retrieval_limit=RETRIEVAL_LIMIT,
                conversation_history=None,
            )

            result = {
                "id": item["id"],
                "question": item["question"],
                "expected_answer": item["expected_answer"],
                "generated_answer": rag_result["answer"],
                "sources": rag_result["sources"],
                "manual_evaluation": {
                    "correctness": None,
                    "faithfulness": None,
                    "answer_relevance": None,
                    "source_support": None,
                    "notes": None,
                },
            }

            results.append(result)

            print("\nGenerated answer:")
            print(rag_result["answer"])
            print(f"Retrieved sources: {len(rag_result['sources'])}")

        timestamp = datetime.now(timezone.utc)

        output = {
            "run_metadata": {
                "run_at_utc": timestamp.isoformat(),
                "dataset": dataset["name"],
                "embedding_model": (
                    "sentence-transformers/all-MiniLM-L6-v2"
                ),
                "llm_model": settings.LLM_MODEL,
                "retrieval_limit": RETRIEVAL_LIMIT,
                "conversation_history_used": False,
                "evaluation_type": "manual_generation_evaluation",
            },
            "question_count": len(results),
            "results": results,
        }

        RESULTS_DIRECTORY.mkdir(
            parents=True,
            exist_ok=True,
        )

        filename = (
            f"spider_man_generation_"
            f"{timestamp.strftime('%Y%m%dT%H%M%SZ')}.json"
        )

        output_path = RESULTS_DIRECTORY / filename

        output_path.write_text(
            json.dumps(output, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        print("\n" + "=" * 70)
        print("GENERATION EVALUATION COMPLETED")
        print(f"Questions evaluated: {len(results)}")
        print(f"Results saved to: {output_path}")

    finally:
        await qdrant.close()


if __name__ == "__main__":
    asyncio.run(main())
