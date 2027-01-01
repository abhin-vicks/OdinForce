from __future__ import annotations

import asyncio
import os
import time
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from backend.config import get_settings
from backend.observability.tracing import observation


GEMINI_OPENAI_BASE_URL = (
    "https://generativelanguage.googleapis.com/v1beta/openai/"
)

ANSWER_METRICS = {
    "faithfulness",
    "answer_relevancy",
    "factual_correctness",
}

CONTEXT_METRICS = {
    "context_precision",
    "context_recall",
}


def _openai_compatible_base_url(value: str | None) -> str | None:
    if not value:
        return None

    parts = urlsplit(value.rstrip("/"))
    path = parts.path.rstrip("/")

    if parts.hostname == "generativelanguage.googleapis.com":
        if path.endswith("/v1beta/openai") or path.endswith("/openai"):
            pass
        elif path.endswith("/v1beta"):
            path += "/openai"
        elif not path:
            path = "/v1beta/openai"
        else:
            raise ValueError("Unsupported Gemini OpenAI-compatible endpoint.")

        return urlunsplit(
            (parts.scheme, parts.netloc, path + "/", "", "")
        )

    if not path.endswith("/v1"):
        path = f"{path}/v1" if path else "/v1"

    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def build_ragas_metrics() -> list[tuple[str, Any]]:
    """Build Ragas metrics using OdinForce's configured LLM."""
    try:
        from openai import AsyncOpenAI
        from ragas.embeddings import HuggingFaceEmbeddings
        from ragas.llms import llm_factory
        from ragas.metrics.collections import (
            AnswerRelevancy,
            ContextPrecision,
            ContextRecall,
            Faithfulness,
            FactualCorrectness,
        )
    except ImportError as exc:
        raise RuntimeError(
            "Ragas dependencies are missing. Run `uv sync --extra evaluation`."
        ) from exc

    settings = get_settings()

    configured_model = settings.RAGAS_LLM_MODEL or settings.LLM_MODEL
    provider, separator, model_name = configured_model.partition("/")
    if not separator:
        provider, model_name = "openai", configured_model

    provider = provider.lower()
    configured_base_url = (
        settings.RAGAS_LLM_API_BASE or settings.LLM_API_BASE
    )

    if provider == "gemini":
        base_url = _openai_compatible_base_url(
            configured_base_url or GEMINI_OPENAI_BASE_URL
        )
        api_key = (
            settings.RAGAS_LLM_API_KEY
            or settings.LLM_API_KEY
            or os.getenv("GEMINI_API_KEY")
            or os.getenv("GOOGLE_API_KEY")
        )
        if not api_key:
            raise RuntimeError("Gemini evaluation API key is missing.")
    else:
        base_url = _openai_compatible_base_url(configured_base_url)
        api_key = settings.RAGAS_LLM_API_KEY or settings.LLM_API_KEY or "ollama"

    client_kwargs: dict[str, Any] = {"api_key": api_key}
    if base_url:
        client_kwargs["base_url"] = base_url

    client = AsyncOpenAI(**client_kwargs)
    llm = llm_factory(model_name, provider="openai", client=client)

    embeddings = HuggingFaceEmbeddings(
        model=settings.RAGAS_EMBEDDING_MODEL,
        device="cpu",
    )

    return [
        ("faithfulness", Faithfulness(llm=llm)),
        ("answer_relevancy", AnswerRelevancy(llm=llm, embeddings=embeddings)),
        ("context_precision", ContextPrecision(llm=llm)),
        ("context_recall", ContextRecall(llm=llm)),
        ("factual_correctness", FactualCorrectness(llm=llm)),
    ]


def _metric_arguments(
    metric_name: str,
    *,
    question: str,
    answer: str,
    contexts: list[str],
    reference: str,
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {}

    if metric_name in {
        "faithfulness",
        "answer_relevancy",
        "context_precision",
        "context_recall",
    }:
        kwargs["user_input"] = question

    if metric_name in {
        "faithfulness",
        "context_precision",
        "context_recall",
    }:
        kwargs["retrieved_contexts"] = contexts

    if metric_name in ANSWER_METRICS:
        kwargs["response"] = answer

    if metric_name in {"context_precision", "context_recall", "factual_correctness"}:
        kwargs["reference"] = reference

    return kwargs


async def _score_one_metric(
    metric_name: str,
    metric: Any,
    kwargs: dict[str, Any],
    semaphore: asyncio.Semaphore,
    question: str,
) -> tuple[str, dict[str, Any]]:
    started = time.perf_counter()

    try:
        async with semaphore:
            with observation(
                name=f"ragas-{metric_name}",
                as_type="evaluator",
                input={
                    "question": question,
                    "metric": metric_name,
                    "context_count": len(kwargs.get("retrieved_contexts", [])),
                },
                metadata={"metric": metric_name},
            ) as evaluation_observation:
                score = await metric.ascore(**kwargs)
                value = (
                    float(score.value)
                    if score.value is not None
                    else None
                )
                result = {
                    "score": value,
                    "reason": getattr(score, "reason", None),
                    "status": "scored",
                    "duration_seconds": round(time.perf_counter() - started, 2),
                }
                if evaluation_observation is not None:
                    evaluation_observation.update(output=result)

        return metric_name, result

    except Exception as exc:
        return metric_name, {
            "score": None,
            "status": "error",
            "error": f"{type(exc).__name__}: {exc}",
            "duration_seconds": round(time.perf_counter() - started, 2),
        }


async def score_ragas_case(
    *,
    question: str,
    answer: str,
    contexts: list[str],
    reference: str,
    metrics: list[tuple[str, Any]],
    answer_valid: bool = True,
    max_concurrency: int = 2,
) -> dict[str, Any]:
    """Score a case concurrently, skipping metrics invalidated by its answer."""
    if max_concurrency < 1:
        raise ValueError("max_concurrency must be at least 1.")

    semaphore = asyncio.Semaphore(max_concurrency)
    results: dict[str, Any] = {}
    tasks = []

    for metric_name, metric in metrics:
        if not answer_valid and metric_name in ANSWER_METRICS:
            results[metric_name] = {
                "score": None,
                "status": "skipped",
                "reason": "answer_failed_citation_validation",
            }
            continue

        if not contexts and metric_name in CONTEXT_METRICS | {"faithfulness"}:
            results[metric_name] = {
                "score": None,
                "status": "skipped",
                "reason": "no_retrieved_contexts",
            }
            continue

        kwargs = _metric_arguments(
            metric_name,
            question=question,
            answer=answer,
            contexts=contexts,
            reference=reference,
        )
        tasks.append(
            _score_one_metric(
                metric_name,
                metric,
                kwargs,
                semaphore,
                question,
            )
        )

    if tasks:
        scored = await asyncio.gather(*tasks)
        results.update(scored)

    return results
