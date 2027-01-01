from __future__ import annotations

import argparse
import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from backend.config import get_settings
from backend.db.qdrant import create_qdrant_client
from backend.evaluation.ragas_runner import build_ragas_metrics, score_ragas_case
from backend.ingestion.embeddings import EmbeddingService
from backend.services.rag import answer_question

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATASET_PATH = PROJECT_ROOT / "experiments" / "datasets" / "odinforce_generation_v1.json"
RESULTS_DIR = PROJECT_ROOT / "experiments" / "results"


async def main() -> None:
    parser = argparse.ArgumentParser(
        description="Evaluate OdinForce answers with Ragas 0.4 metrics."
    )
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--retrieval-limit", type=int, default=5)
    parser.add_argument(
        "--metric-concurrency",
        type=int,
        default=2,
        help="Maximum concurrent Ragas metric evaluations (default: 2).",
    )
    args = parser.parse_args()

    if args.limit <= 0 or args.retrieval_limit <= 0 or args.metric_concurrency <= 0:
        raise ValueError("All limits and concurrency must be positive.")

    logging.basicConfig(level=logging.WARNING)
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    questions = dataset["questions"][:args.limit]
    settings = get_settings()
    qdrant = create_qdrant_client(settings)

    try:
        print("Building Ragas metrics and loading local evaluator embeddings...")
        metrics = build_ragas_metrics()
        embedder = EmbeddingService()
        results = []

        for index, item in enumerate(questions, start=1):
            print(f"\n[{index}/{len(questions)}] {item['id']}: {item['question']}")

            rag_result = await answer_question(
                qdrant=qdrant,
                question=item["question"],
                embedding_service=embedder,
                retrieval_limit=args.retrieval_limit,
                conversation_history=None,
            )

            contexts = [
                source["text"]
                for source in rag_result["sources"]
                if source.get("text")
            ]
            answer_valid = bool(rag_result.get("citation_valid", False))
            answer_status = rag_result.get("answer_status", "unknown")

            if not answer_valid:
                print(
                    f"  Answer status: {answer_status}. "
                    "Answer-dependent metrics will be skipped."
                )

            scores = await score_ragas_case(
                question=item["question"],
                answer=rag_result["answer"],
                contexts=contexts,
                reference=item["reference"],
                metrics=metrics,
                answer_valid=answer_valid,
                max_concurrency=args.metric_concurrency,
            )

            results.append({
                "id": item["id"],
                "question": item["question"],
                "reference": item["reference"],
                "answer": rag_result["answer"],
                "answer_valid": answer_valid,
                "answer_status": answer_status,
                "source_count": len(rag_result["sources"]),
                "scores": scores,
            })

            print(rag_result["answer"])
            for metric_name, value in scores.items():
                status = value.get("status")
                if status == "scored":
                    print(f"  {metric_name}: {value['score']}")
                elif status == "skipped":
                    print(f"  {metric_name}: skipped ({value['reason']})")
                else:
                    print(f"  {metric_name}: {value.get('error')}")

        metric_names = [
            "faithfulness",
            "answer_relevancy",
            "context_precision",
            "context_recall",
            "factual_correctness",
        ]
        aggregate = {}

        for name in metric_names:
            values = [
                result["scores"][name]["score"]
                for result in results
                if result["scores"].get(name, {}).get("status") == "scored"
                and result["scores"][name].get("score") is not None
            ]
            aggregate[name] = {
                "mean": sum(values) / len(values) if values else None,
                "scored_questions": len(values),
            }

        timestamp = datetime.now(timezone.utc)
        output = {
            "run_metadata": {
                "run_at_utc": timestamp.isoformat(),
                "dataset": dataset["name"],
                "dataset_version": dataset["version"],
                "llm_model": settings.RAGAS_LLM_MODEL or settings.LLM_MODEL,
                "embedding_model": settings.RAGAS_EMBEDDING_MODEL,
                "retrieval_limit": args.retrieval_limit,
                "metric_concurrency": args.metric_concurrency,
                "evaluation_framework": "ragas-0.4-collections",
            },
            "question_count": len(results),
            "aggregate_metrics": aggregate,
            "results": results,
        }

        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        output_path = RESULTS_DIR / (
            f"odinforce_ragas_{timestamp.strftime('%Y%m%dT%H%M%SZ')}.json"
        )
        output_path.write_text(
            json.dumps(output, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        print(f"\nRagas evaluation results: {output_path}")

    finally:
        await qdrant.close()


if __name__ == "__main__":
    asyncio.run(main())
