from statistics import mean
from typing import Any

from qdrant_client import AsyncQdrantClient

from backend.evaluation.metrics import evaluate_query
from backend.ingestion.embeddings import EmbeddingService
from backend.services.vector_store import search_chunks


# The current collection has four indexed chunks.
# Expand this when we add more documents.
K_VALUES = (1, 2, 3, 4)


async def run_retrieval_evaluation(
    qdrant: AsyncQdrantClient,
    embedding_service: EmbeddingService,
    dataset: dict[str, Any],
) -> dict[str, Any]:
    questions = dataset.get("questions", [])

    if not questions:
        raise ValueError("Evaluation dataset contains no questions")

    question_results = []

    for item in questions:
        question_id = item["id"]
        question = item["question"]

        relevance = {
            str(chunk_id): int(grade)
            for chunk_id, grade in item["relevant_chunks"].items()
        }

        # Intentionally bypass query rewriting.
        # We are measuring direct retrieval performance.
        search_results = await search_chunks(
            qdrant=qdrant,
            query=question,
            embedding_service=embedding_service,
            limit=max(K_VALUES),
        )

        retrieved_ids = [
            str(point.id)
            for point in search_results
        ]

        retrieved_chunks = []

        for rank, point in enumerate(search_results, start=1):
            payload = point.payload or {}

            retrieved_chunks.append({
                "rank": rank,
                "chunk_id": str(point.id),
                "document_id": payload.get("document_id"),
                "chunk_index": payload.get("chunk_index"),
                "score": (
                    float(point.score)
                    if point.score is not None
                    else None
                ),
            })

        metrics_by_k = {
            str(k): evaluate_query(
                retrieved_ids=retrieved_ids,
                relevance=relevance,
                k=k,
            )
            for k in K_VALUES
        }

        missing_relevant_ids = sorted(
            set(relevance) - set(retrieved_ids)
        )

        question_results.append({
            "id": question_id,
            "question": question,
            "expected_answer": item["expected_answer"],
            "relevance_judgments": relevance,
            "retrieved_chunks": retrieved_chunks,
            "missing_relevant_chunk_ids": missing_relevant_ids,
            "metrics": metrics_by_k,
        })

    # Macro-average: every benchmark question gets equal weight.
    aggregate_metrics = {}

    metric_names = {
        "precision": "precision",
        "recall": "recall",
        "mrr": "rr",
        "ndcg": "ndcg",
    }

    for k in K_VALUES:
        aggregate_metrics[str(k)] = {}

        for aggregate_name, query_metric_name in metric_names.items():
            metric_key = f"{query_metric_name}@{k}"

            values = [
                result["metrics"][str(k)][metric_key]
                for result in question_results
            ]

            aggregate_metrics[str(k)][f"{aggregate_name}@{k}"] = mean(values)

    return {
        "dataset": {
            "name": dataset["name"],
            "version": dataset["version"],
            "question_count": len(questions),
        },
        "retrieval_configuration": {
            "query_rewriting": False,
            "k_values": list(K_VALUES),
        },
        "aggregate_metrics": aggregate_metrics,
        "per_question_results": question_results,
    }
