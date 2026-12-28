import logging

from fastapi import HTTPException

from backend.llm.client import generate_response


logger = logging.getLogger(__name__)


REWRITE_SYSTEM_PROMPT = """
You are a search query rewriting component for OdinForce.

Your ONLY task is to rewrite the latest user question into a
standalone, context-aware search query.

STRICT OUTPUT RULES:
- Output exactly ONE search query.
- Output plain text on a single line.
- Do not explain your reasoning.
- Do not provide steps or analysis.
- Do not include labels or introductions.
- Do not answer the user's question.
- Do not add unsupported facts.
- Preserve the user's original intent.
- Resolve pronouns and references using conversation history.
- Keep the query concise.

Example:
Conversation:
User: Who is Spider-Man?
Assistant: Spider-Man is Peter Parker.

Latest question:
Who created him?

Required output:
Who created Spider-Man?
"""


async def rewrite_search_query(
    question: str,
    conversation_history: list[dict] | None = None,
    redis=None,
    inference_tier: str = "account",
) -> str:
    if not conversation_history:
        logger.info("Query rewriting skipped: no conversation history.")
        return question

    recent_history = conversation_history[-6:]
    history_parts = []
    for message in recent_history:
        role = message.get("role")
        content = message.get("content", "").strip()
        if role not in {"user", "assistant"} or not content:
            continue
        history_parts.append(f"{role.capitalize()}: {content}")

    if not history_parts:
        logger.info("Query rewriting skipped: no usable conversation history.")
        return question

    history_text = "\n\n".join(history_parts)
    messages = [
        {"role": "system", "content": REWRITE_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"Conversation history:\n{history_text}\n\n"
                f"Latest question:\n{question}\n\n"
                "Return only the standalone search query."
            ),
        },
    ]

    try:
        generation_kwargs = {"profile": "query_rewrite"}
        if redis is not None:
            generation_kwargs.update(redis=redis, inference_tier=inference_tier)
        rewritten_query = await generate_response(messages, **generation_kwargs)
        rewritten_query = rewritten_query.strip()

        if not rewritten_query or "\n" in rewritten_query or len(rewritten_query) > 200:
            logger.warning("Invalid query rewrite; using original question (characters=%d)", len(question))
            return question

        rewritten_query = rewritten_query.strip('"').strip("'")
        rewritten_query = rewritten_query or question
        logger.info("Query rewrite completed: original_characters=%d rewritten_characters=%d", len(question), len(rewritten_query))
        return rewritten_query

    except HTTPException:
        # Propagate rate-limit and Redis-availability responses. Falling back
        # here would conceal a failed capacity-protection decision.
        raise
    except Exception:
        logger.exception("Query rewriting failed; using original question (characters=%d)", len(question))
        return question
