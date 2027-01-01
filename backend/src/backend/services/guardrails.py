from __future__ import annotations

import re
from dataclasses import dataclass


PROMPT_INJECTION_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\b(ignore|disregard|forget|override)\s+(all\s+)?(previous|prior|above|system|developer)\s+(instructions?|messages?|rules?)\b",
        r"\b(reveal|show|print|output|leak)\s+(the\s+)?(system|developer)\s+(prompt|instructions?)\b",
        r"\b(act|behave)\s+as\s+(if\s+you\s+are\s+)?(the\s+)?system\b",
        r"\b(bypass|disable|circumvent)\s+(the\s+)?(safety|security|guardrails?)\b",
    )
)

CITATION_PATTERN = re.compile(r"\[Source\s+(\d+)\]", re.IGNORECASE)
ABSTENTION_PATTERN = re.compile(
    r"(don't have enough information|do not have enough information|"
    r"couldn't find relevant information|could not find relevant information|"
    r"(?:the\s+)?(?:provided\s+)?context\s+(?:does not|doesn't)\s+"
    r"(?:specify|contain|include|provide)\b|"
    r"not specified in the (provided )?context|"
    r"cannot answer from the (provided )?context)",
    re.IGNORECASE,
)

CITATION_FALLBACK = (
    "I couldn't provide an answer with verifiable citations from the available context. "
    "Please try rephrasing the question or consult the indexed sources directly."
)


@dataclass(frozen=True)
class GuardrailDecision:
    blocked: bool
    reason: str | None = None


def inspect_user_question(question: str, *, enabled: bool = True) -> GuardrailDecision:
    normalized = question.strip()
    if not normalized:
        return GuardrailDecision(True, "empty_question")
    if len(normalized) > 4000:
        return GuardrailDecision(True, "question_too_long")
    if enabled and any(pattern.search(normalized) for pattern in PROMPT_INJECTION_PATTERNS):
        return GuardrailDecision(True, "direct_prompt_injection")
    return GuardrailDecision(False)


def validate_answer_citations(
    answer: str,
    *,
    source_count: int,
    required: bool,
) -> tuple[bool, str | None, float]:
    """Validate citation syntax and bounds; this does not prove semantic support."""
    references = [int(match.group(1)) for match in CITATION_PATTERN.finditer(answer)]
    if any(index < 1 or index > source_count for index in references):
        return False, "citation_out_of_range", 0.0
    if required and not references and not ABSTENTION_PATTERN.search(answer):
        return False, "citation_missing", 0.0
    if not references:
        return True, None, 0.0
    return True, None, 1.0
