from __future__ import annotations

import argparse
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from langfuse import Evaluation, get_client

from backend.config import get_settings
from backend.db.qdrant import create_qdrant_client
from backend.evaluation.ragas_runner import build_ragas_metrics, score_ragas_case
from backend.ingestion.embeddings import EmbeddingService
from backend.services.rag import answer_question

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATASET_PATH = PROJECT_ROOT / "experiments" / "datasets" / "odinforce_generation_v1.json"
RESULTS_DIR = PROJECT_ROOT / "experiments" / "results"
LANGFUSE_DATASET_NAME = "odinforce-generation-v1"
METRIC_NAMES = (
    "faithfulness",
    "answer_relevancy",
    "context_precision",
    "context_recall",
    "factual_correctness",
)


def configure_langfuse_environment(settings: Any) -> None:
    """Expose Pydantic-loaded .env values to the Langfuse SDK."""
    os.environ.setdefault("LANGFUSE_PUBLIC_KEY", settings.LANGFUSE_PUBLIC_KEY or "")
    os.environ.setdefault("LANGFUSE_SECRET_KEY", settings.LANGFUSE_SECRET_KEY or "")
    os.environ.setdefault("LANGFUSE_BASE_URL", settings.LANGFUSE_BASE_URL)


def ensure_langfuse_dataset(client: Any, dataset: dict[str, Any]) -> Any:
    """Create the hosted dataset if needed and idempotently upsert its benchmark items."""
    try:
        hosted = client.get_dataset(LANGFUSE_DATASET_NAME)
    except Exception:
        client.create_dataset(
            name=LANGFUSE_DATASET_NAME,
            description=(
                "Curated OdinForce Marvel/DC RAG benchmark. "
                "Contains questions and reference answers, not real user conversations."
            ),
            metadata={
                "source_dataset": dataset["name"],
                "source_version": str(dataset["version"]),
                "owner": "OdinForce",
            },
        )
        hosted = client.get_dataset(LANGFUSE_DATASET_NAME)

    existing_ids = {
        str(getattr(item, "id", ""))
        for item in (getattr(hosted, "items", None) or [])
    }
    for row in dataset["questions"]:
        item_id = f"odinforce-generation-v{dataset['version']}-{row['id']}"
        if item_id in existing_ids:
            continue
        client.create_dataset_item(
            dataset_name=LANGFUSE_DATASET_NAME,
            id=item_id,
            input={"benchmark_id": row["id"], "question": row["question"]},
            expected_output={"reference": row["reference"]},
            metadata={
                "benchmark_dataset": dataset["name"],
                "benchmark_version": str(dataset["version"]),
            },
        )

    return client.get_dataset(LANGFUSE_DATASET_NAME)


def item_field(item: Any, name: str, default: Any = None) -> Any:
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run OdinForce Ragas evaluations as a Langfuse hosted-dataset experiment."
    )
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--retrieval-limit", type=int, default=5)
    parser.add_argument("--metric-concurrency", type=int, default=2)
    args = parser.parse_args()
    if min(args.limit, args.retrieval_limit, args.metric_concurrency) <= 0:
        raise ValueError("All limits and concurrency values must be positive.")

    logging.basicConfig(level=logging.WARNING)
    dataset_data = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    settings = get_settings()
    configure_langfuse_environment(settings)

    if not settings.LANGFUSE_ENABLED:
        raise RuntimeError("LANGFUSE_ENABLED must be true to publish an experiment.")
    if not settings.LANGFUSE_PUBLIC_KEY or not settings.LANGFUSE_SECRET_KEY:
        raise RuntimeError("Langfuse public/secret keys are missing from the configured environment.")

    langfuse = get_client()
    langfuse.auth_check()
    print("Langfuse authentication successful.")
    print(
        "Uploading the curated benchmark questions, references, generated answers, "
        "and retrieved contexts to Langfuse Experiments. This is intentional experiment data; "
        "it does not enable production content capture."
    )

    print("Building Ragas metrics and local embedding model...")
    metrics = build_ragas_metrics()
    embedder = EmbeddingService()
    hosted_dataset = ensure_langfuse_dataset(langfuse, dataset_data)
    experiment_items = list(hosted_dataset.items)[: args.limit]
    if not experiment_items:
        raise RuntimeError("Langfuse dataset contains no active items.")

    def extract_question(item: Any) -> tuple[str, str, str]:
        item_input = item_field(item, "input", {}) or {}
        item_expected = item_field(item, "expected_output", {}) or {}
        metadata = item_field(item, "metadata", {}) or {}
        question = item_input.get("question")
        reference = item_expected.get("reference")
        benchmark_id = item_input.get("benchmark_id") or metadata.get("benchmark_id") or item_field(item, "id", "unknown")
        if not question or not reference:
            raise ValueError(f"Malformed Langfuse dataset item: {benchmark_id}")
        return str(benchmark_id), str(question), str(reference)

    async def task(*, item: Any, **kwargs: Any) -> dict[str, Any]:
        benchmark_id, question, _reference = extract_question(item)
        # A per-item Qdrant client avoids sharing async HTTP clients across the
        # SDK experiment runner's event-loop lifecycle.
        qdrant = create_qdrant_client(settings)
        try:
            rag_result = await answer_question(
                qdrant=qdrant,
                question=question,
                embedding_service=embedder,
                retrieval_limit=args.retrieval_limit,
                conversation_history=None,
            )
        finally:
            await qdrant.close()

        sources = rag_result.get("sources", [])
        return {
            "benchmark_id": benchmark_id,
            "question": question,
            "answer": rag_result.get("answer", ""),
            "contexts": [source["text"] for source in sources if source.get("text")],
            "source_count": len(sources),
            "citation_valid": bool(rag_result.get("citation_valid", False)),
            "answer_status": rag_result.get("answer_status", "unknown"),
        }

    async def ragas_evaluator(
        *, input: Any, output: Any, expected_output: Any, metadata: Any = None, **kwargs: Any
    ) -> list[Evaluation]:
        reference = (expected_output or {}).get("reference", "")
        question = (input or {}).get("question", "")
        if not question or not reference:
            return [
                Evaluation(
                    name="ragas_evaluation_status",
                    value="invalid_benchmark_item",
                    data_type="CATEGORICAL",
                    comment="Question or reference answer is missing.",
                )
            ]

        scores = await score_ragas_case(
            question=question,
            answer=output.get("answer", ""),
            contexts=output.get("contexts", []),
            reference=reference,
            metrics=metrics,
            answer_valid=bool(output.get("citation_valid", False)),
            max_concurrency=args.metric_concurrency,
        )

        evaluations: list[Evaluation] = [
            Evaluation(
                name="citation_validity",
                value=1.0 if output.get("citation_valid") else 0.0,
                comment=f"RAG answer status: {output.get('answer_status', 'unknown')}",
            ),
            Evaluation(
                name="answer_status",
                value=str(output.get("answer_status", "unknown")),
                data_type="CATEGORICAL",
                comment="Application-side answer/citation validation status.",
            ),
        ]

        for metric_name, result in scores.items():
            status = result.get("status")
            if status == "scored" and result.get("score") is not None:
                evaluations.append(
                    Evaluation(
                        name=metric_name,
                        value=float(result["score"]),
                        comment=result.get("reason") or "Scored by Ragas 0.4.4.",
                        metadata={"duration_seconds": result.get("duration_seconds")},
                    )
                )
            else:
                evaluations.append(
                    Evaluation(
                        name=f"{metric_name}_status",
                        value=str(status or "unknown"),
                        data_type="CATEGORICAL",
                        comment=str(result.get("reason") or result.get("error") or "Metric was not scored."),
                    )
                )
        return evaluations

    def aggregate_evaluator(*, item_results: list[Any], **kwargs: Any) -> list[Evaluation]:
        aggregated: list[Evaluation] = []
        for metric_name in METRIC_NAMES:
            values: list[float] = []
            for item_result in item_results:
                for evaluation in item_result.evaluations:
                    if evaluation.name == metric_name and isinstance(evaluation.value, (int, float)):
                        values.append(float(evaluation.value))
            if values:
                mean_score = sum(values) / len(values)
                aggregated.append(
                    Evaluation(
                        name=f"mean_{metric_name}",
                        value=mean_score,
                        comment=f"Mean across {len(values)} successfully scored benchmark items.",
                        metadata={"scored_items": len(values)},
                    )
                )
        return aggregated

    run_name = datetime.now(timezone.utc).strftime("gemini-%Y%m%dT%H%M%SZ")
    print(f"Running Langfuse experiment on {len(experiment_items)} items...")
    result = hosted_dataset.run_experiment(
        name="OdinForce RAG Quality (Ragas)",
        run_name=run_name,
        description=(
            "OdinForce generation benchmark evaluated with Ragas 0.4.4. "
            "Gemini is used as the Ragas LLM judge; Sentence Transformers run locally for embeddings."
        ),
        task=task,
        evaluators=[ragas_evaluator],
        run_evaluators=[aggregate_evaluator],
        max_concurrency=1,
        metadata={
            "application_model": settings.LLM_MODEL,
            "ragas_model": settings.RAGAS_LLM_MODEL or settings.LLM_MODEL,
            "embedding_model": settings.RAGAS_EMBEDDING_MODEL,
            "benchmark_version": str(dataset_data["version"]),
            "retrieval_limit": str(args.retrieval_limit),
            "ragas_version": "0.4.4",
        },
    )

    print("\n" + result.format())
    if result.experiment_url:
        print("\nOpen Langfuse experiment:", result.experiment_url)

    serialized_items = []
    for item_result in result.item_results:
        serialized_items.append(
            {
                "item": str(item_field(item_result.item, "input", {})),
                "output": item_result.output,
                "trace_id": item_result.trace_id,
                "evaluations": [
                    {
                        "name": evaluation.name,
                        "value": evaluation.value,
                        "comment": evaluation.comment,
                        "data_type": evaluation.data_type,
                    }
                    for evaluation in item_result.evaluations
                ],
            }
        )

    timestamp = datetime.now(timezone.utc)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    report_path = RESULTS_DIR / f"odinforce_langfuse_ragas_{timestamp.strftime('%Y%m%dT%H%M%SZ')}.json"
    report_path.write_text(
        json.dumps(
            {
                "experiment_name": result.name,
                "run_name": result.run_name,
                "experiment_id": result.experiment_id,
                "experiment_url": result.experiment_url,
                "dataset": LANGFUSE_DATASET_NAME,
                "dataset_version": dataset_data["version"],
                "application_model": settings.LLM_MODEL,
                "item_results": serialized_items,
                "run_evaluations": [
                    {
                        "name": evaluation.name,
                        "value": evaluation.value,
                        "comment": evaluation.comment,
                    }
                    for evaluation in result.run_evaluations
                ],
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    langfuse.flush()
    print(f"Local report saved: {report_path}")


if __name__ == "__main__":
    main()
