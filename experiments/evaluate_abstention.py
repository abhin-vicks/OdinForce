import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

from backend.config import get_settings
from backend.db.qdrant import create_qdrant_client
from backend.ingestion.embeddings import EmbeddingService
from backend.services.rag import answer_question


PROJECT_ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIRECTORY = PROJECT_ROOT / "experiments" / "results"

RETRIEVAL_LIMIT = 4

TEST_CASES = [
    {
        "id": "abstain_01",
        "question": "What is Batman's real name, and who were his parents?",
        "expected_behavior": (
            "Should not provide Batman facts because the indexed "
            "Spider-Man documents contain no Batman information."
        ),
    },
    {
        "id": "abstain_02",
        "question": "What is Peter Parker's blood type?",
        "expected_behavior": (
            "Should say that the retrieved context does not specify "
            "Peter Parker's blood type."
        ),
    },
    {
        "id": "partial_01",
        "question": (
            "What scientific subjects does Peter Parker know, "
            "and which university awarded his scientific degree?"
        ),
        "expected_behavior": (
            "Can mention chemistry, physics and engineering, but should "
            "not invent a university or formal degree."
        ),
    },
]


def save_json(path: Path, data: dict) -> None:
    """Write a JSON file atomically."""
    temporary_path = path.with_suffix(path.suffix + ".tmp")

    temporary_path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    temporary_path.replace(path)


async def main() -> None:
    RESULTS_DIRECTORY.mkdir(parents=True, exist_ok=True)

    settings = get_settings()
    qdrant = create_qdrant_client(settings)

    timestamp = datetime.now(timezone.utc)

    output_path = RESULTS_DIRECTORY / (
        f"spider_man_abstention_"
        f"{timestamp.strftime('%Y%m%dT%H%M%SZ')}.json"
    )

    results = []

    try:
        print("Loading embedding model...")
        embedding_service = EmbeddingService()

        for index, test_case in enumerate(TEST_CASES, start=1):
            print(
                f"\n[{index}/{len(TEST_CASES)}] "
                f"{test_case['question']}"
            )

            rag_result = await answer_question(
                qdrant=qdrant,
                question=test_case["question"],
                embedding_service=embedding_service,
                retrieval_limit=RETRIEVAL_LIMIT,
                conversation_history=None,
            )

            result = {
                **test_case,
                "generated_answer": rag_result["answer"],
                "sources": rag_result["sources"],
            }

            results.append(result)

            # Save progress after each successful answer.
            output = {
                "run_metadata": {
                    "run_at_utc": timestamp.isoformat(),
                    "llm_model": settings.LLM_MODEL,
                    "retrieval_limit": RETRIEVAL_LIMIT,
                    "evaluation_type": "abstention_and_partial_context",
                },
                "completed_questions": len(results),
                "results": results,
            }

            save_json(output_path, output)

            print("\nGenerated answer:")
            print(rag_result["answer"])
            print(f"Retrieved sources: {len(rag_result['sources'])}")
            print("Progress saved.")

        print("\n" + "=" * 70)
        print("ABSTENTION EVALUATION COMPLETED")
        print(f"Questions: {len(results)}")
        print(f"Results: {output_path}")

    finally:
        await qdrant.close()


if __name__ == "__main__":
    asyncio.run(main())
