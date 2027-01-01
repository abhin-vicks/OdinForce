from __future__ import annotations

import json
from typing import Any

import httpx

from backend.config import get_settings

EVALUATOR_NAME = "OdinForce Production Deterministic Quality"
RULE_NAME = "OdinForce RAG root observations"
EVALUATOR_SOURCE = "\n".join([
    "def evaluate(ctx):",
    "    metadata = ctx.observation.metadata or {}",
    "    source_count = int(metadata.get('source_count', 0) or 0)",
    "    answer_status = str(metadata.get('answer_status', 'unknown'))",
    "    guardrail_reason = str(metadata.get('guardrail_reason') or '')",
    "    blocked = answer_status == 'blocked'",
    "    retrieval_status = 'not_attempted' if blocked else ('non_empty' if source_count > 0 else 'empty')",
    "    scores = [",
    "        Score(name='retrieval_status', value=retrieval_status, data_type='CATEGORICAL', comment='Whether retrieval ran and returned usable sources.'),",
    "        Score(name='input_guardrail_blocked', value=blocked, data_type='BOOLEAN', comment='Whether any input guardrail blocked this request.'),",
    "        Score(name='direct_prompt_injection_detected', value=guardrail_reason == 'direct_prompt_injection', data_type='BOOLEAN', comment='Whether a known direct prompt-injection pattern was detected.'),",
    "        Score(name='answer_status', value=answer_status, data_type='CATEGORICAL', comment='OdinForce application-level outcome.'),",
    "    ]",
    "    if answer_status in ('generated', 'citation_rejected'):",
    "        scores.append(Score(name='citation_validity', value=metadata.get('citation_valid') is True, data_type='BOOLEAN', comment='Application citation syntax and source-bound validation result.'))",
    "    else:",
    "        scores.append(Score(name='citation_status', value='not_applicable', data_type='CATEGORICAL', comment='No generated factual answer was available for citation validation.'))",
    "    return EvaluationResult(scores=scores)",
])


def extract_rows(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        return []
    for key in ("data", "items", "evaluators", "rules"):
        value = payload.get(key)
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            for nested in ("data", "items", "evaluators", "rules"):
                if isinstance(value.get(nested), list):
                    return value[nested]
    return []


def list_all(client: httpx.Client, endpoint: str) -> list[dict[str, Any]]:
    """Read all pages from the stable v2 cursor-paginated API."""
    rows: list[dict[str, Any]] = []
    cursor = None
    for _ in range(100):
        params = {"limit": 100}
        if cursor:
            params["cursor"] = cursor
        response = client.get(endpoint, params=params)
        response.raise_for_status()
        payload = response.json()
        current = extract_rows(payload)
        rows.extend(current)
        meta = payload.get("meta", {}) if isinstance(payload, dict) else {}
        next_cursor = meta.get("cursor") if isinstance(meta, dict) else None
        if not next_cursor or not current:
            break
        cursor = next_cursor
    else:
        raise RuntimeError(f"Pagination safety limit reached for {endpoint}")
    return rows


def main() -> None:
    settings = get_settings()
    if not settings.LANGFUSE_ENABLED:
        raise RuntimeError("LANGFUSE_ENABLED must be true.")
    if not settings.LANGFUSE_PUBLIC_KEY or not settings.LANGFUSE_SECRET_KEY:
        raise RuntimeError("Langfuse public/secret keys are missing.")

    api = f"{settings.LANGFUSE_BASE_URL.rstrip('/')}/api/public/v2"
    headers = {
        "Authorization": f"Bearer {settings.LANGFUSE_SECRET_KEY}",
        "langfuse-project-id": settings.LANGFUSE_PUBLIC_KEY,
    }

    with httpx.Client(headers=headers, timeout=30.0) as client:
        evaluators = list_all(client, f"{api}/evaluators")
        evaluator = next(
            (row for row in evaluators if row.get("name") == EVALUATOR_NAME and row.get("type", "").lower() == "code"),
            None,
        )
        if evaluator:
            evaluator_id = evaluator["id"]
            print("Reusing existing production evaluator.")
        else:
            response = client.post(
                f"{api}/evaluators",
                json={
                    "name": EVALUATOR_NAME,
                    "description": "Deterministic production checks over safe OdinForce RAG root-observation metadata. No prompts or retrieved passages are captured.",
                    "type": "code",
                    "sourceCode": EVALUATOR_SOURCE,
                    "sourceCodeLanguage": "PYTHON",
                },
            )
            if response.is_error:
                try:
                    error_details = response.json()
                except ValueError:
                    error_details = response.text[:3000]

                raise RuntimeError(
                    "Langfuse evaluator creation failed: "
                    f"HTTP {response.status_code}\\n"
                    + str(error_details)
                )
            body = response.json()
            row = body.get("data", body)
            evaluator_id = row.get("id")
            if not evaluator_id:
                raise RuntimeError("Langfuse created evaluator but response had no id: " + json.dumps(body)[:800])
            print("Created production code evaluator.")

        rules = list_all(client, f"{api}/evaluation-rules")
        rule = next(
            (row for row in rules if row.get("name") == RULE_NAME and row.get("target", "observation") == "observation"),
            None,
        )
        if rule:
            assigned_ids = {item.get("evaluatorId") for item in (rule.get("evaluatorAssignments") or [])}
            if evaluator_id not in assigned_ids:
                raise RuntimeError("An OdinForce rule already exists but references another evaluator. Review it in Langfuse; refusing to replace it silently.")
            rule_id = rule.get("id")
            print("Reusing existing production evaluation rule.")
        else:
            response = client.post(
                f"{api}/evaluation-rules",
                json={
                    "name": RULE_NAME,
                    "enabled": True,
                    "sampling": 1.0,
                    "target": "observation",
                    "filter": [
                        {
                            "type": "stringOptions",
                            "column": "traceName",
                            "operator": "any of",
                            "value": ["odinforce-rag-answer"],
                        },
                        {
                            "type": "boolean",
                            "column": "isRootObservation",
                            "operator": "=",
                            "value": True,
                        },
                    ],
                    "evaluatorAssignments": [{"evaluatorId": evaluator_id}],
                },
            )
            if response.is_error:
                try:
                    error_details = response.json()
                except ValueError:
                    error_details = response.text[:3000]

                raise RuntimeError(
                    f"Langfuse evaluation-rule creation failed: "
                    f"HTTP {response.status_code}\n{error_details}"
                )

            body = response.json()
            rule_id = body.get("data", body).get("id")
            print("Created and enabled production evaluation rule.")

    print("\nLangfuse production evaluator setup complete.")
    print("Evaluator ID:", evaluator_id)
    print("Rule ID:", rule_id or "(inspect Langfuse Evaluation Rules)")
    print("Target: observation name = odinforce-rag-answer")
    print("Sampling: 100% (deterministic code; no extra LLM calls)")


if __name__ == "__main__":
    main()
