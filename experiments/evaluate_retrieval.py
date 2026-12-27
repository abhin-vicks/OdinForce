import asyncio
import json
import logging

from datetime import datetime, timezone
from pathlib import Path

from backend.config import get_settings
from backend.db.qdrant import create_qdrant_client
from backend.evaluation.runner import run_retrieval_evaluation
from backend.ingestion.embeddings import EmbeddingService


PROJECT_ROOT = Path(__file__).resolve().parents[1]

DATASET_PATH = (
    PROJECT_ROOT
    / "experiments"
    / "datasets"
    / "spider_man_retrieval_v2.json"
)

RESULTS_DIRECTORY = PROJECT_ROOT / "experiments" / "results"

OUTPUT_PATH = (
    RESULTS_DIRECTORY
    / "spider_man_retrieval_baseline.json"
)


async def main() -> None:
    logging.basicConfig(level=logging.WARNING)

    if not DATASET_PATH.exists():
        raise FileNotFoundError(
            f"Benchmark dataset not found: {DATASET_PATH}"
        )

    dataset = json.loads(
        DATASET_PATH.read_text(encoding="utf-8")
    )

    settings = get_settings()

    qdrant = create_qdrant_client(settings)

    try:
        print("Loading embedding model...")
        embedding_service = EmbeddingService()

        print("Running retrieval benchmark...")

        evaluation = await run_retrieval_evaluation(
            qdrant=qdrant,
            embedding_service=embedding_service,
            dataset=dataset,
        )

        result = {
            "run_metadata": {
                "run_at_utc": datetime.now(
                    timezone.utc
                ).isoformat(),
                "embedding_model": (
                    "sentence-transformers/all-MiniLM-L6-v2"
                ),
                "collection_name": settings.QDRANT_COLLECTION_NAME,
                "evaluation_type": "direct_retrieval",
            },
            **evaluation,
        }

        RESULTS_DIRECTORY.mkdir(
            parents=True,
            exist_ok=True,
        )

        OUTPUT_PATH.write_text(
            json.dumps(result, indent=2),
            encoding="utf-8",
        )

        print("\n===== RETRIEVAL EVALUATION =====")
        print(f"Dataset: {dataset['name']}")
        print(f"Questions: {len(dataset['questions'])}")

        print("\nAggregate metrics (macro average):")
        print(
            f"{'K':<5}"
            f"{'Precision':<14}"
            f"{'Recall':<14}"
            f"{'MRR':<14}"
            f"{'nDCG':<14}"
        )

        for k, metrics in evaluation["aggregate_metrics"].items():
            print(
                f"{k:<5}"
                f"{metrics[f'precision@{k}']:<14.4f}"
                f"{metrics[f'recall@{k}']:<14.4f}"
                f"{metrics[f'mrr@{k}']:<14.4f}"
                f"{metrics[f'ndcg@{k}']:<14.4f}"
            )

        missing_labels = [
            item
            for item in evaluation["per_question_results"]
            if item["missing_relevant_chunk_ids"]
        ]

        if missing_labels:
            print(
                f"\nWARNING: {len(missing_labels)} questions "
                "did not retrieve all their labeled relevant chunks."
            )

            for item in missing_labels:
                print(
                    f"  {item['id']}: "
                    f"{item['missing_relevant_chunk_ids']}"
                )

        print(f"\nFull results saved to: {OUTPUT_PATH}")

    finally:
        await qdrant.close()


if __name__ == "__main__":
    asyncio.run(main())
