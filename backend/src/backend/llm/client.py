from typing import Literal

from litellm import acompletion

from backend.config import get_settings
from backend.services.inference_limiter import inference_slot
from backend.observability.tracing import capture_answer, capture_content, observation


settings = get_settings()
GenerationProfile = Literal["answer", "query_rewrite"]
InferenceTier = Literal["guest", "account"]


async def generate_response(
    messages: list[dict],
    *,
    profile: GenerationProfile = "answer",
    redis=None,
    inference_tier: InferenceTier = "account",
) -> str:
    # Shared parameters for all generation tasks.
    completion_params = dict(settings.LLM_COMPLETION_PARAMS)

    # Query-rewriting parameters override shared parameters.
    profile_overrides = {
        "answer": {},
        "query_rewrite": settings.LLM_QUERY_REWRITE_PARAMS,
    }
    completion_params.update(profile_overrides[profile])

    token_limits = {
        "answer": settings.LLM_MAX_TOKENS,
        "query_rewrite": settings.LLM_QUERY_REWRITE_MAX_TOKENS,
    }

    request_params = {
        **completion_params,
        "model": settings.LLM_MODEL,
        "messages": messages,
        "api_key": settings.LLM_API_KEY,
        "max_tokens": token_limits[profile],
        "timeout": settings.LLM_TIMEOUT_SECONDS,
        "num_retries": settings.LLM_NUM_RETRIES,
    }

    if settings.LLM_API_BASE:
        request_params["api_base"] = settings.LLM_API_BASE

    # The API always supplies its shared Redis client. Omitting Redis is kept
    # for isolated unit tests and local scripts; production API calls cannot
    # silently bypass the distributed limiter.
    trace_input = (
        messages
        if capture_content()
        else {
            "message_count": len(messages),
            "input_characters": sum(len(str(message.get("content", ""))) for message in messages),
            "profile": profile,
        }
    )
    with observation(
        name=f"llm-{profile}",
        as_type="generation",
        model=settings.LLM_MODEL,
        input=trace_input,
        metadata={"profile": profile, "inference_tier": inference_tier},
    ) as generation:
        if redis is None:
            if getattr(settings, "ENVIRONMENT", "development").lower() == "production":
                from fastapi import HTTPException, status

                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="AI capacity protection is temporarily unavailable. Please try again.",
                )
            response = await acompletion(**request_params)
        else:
            async with inference_slot(redis, settings, inference_tier):
                response = await acompletion(**request_params)

        answer = response.choices[0].message.content or ""
        if generation is not None:
            usage = getattr(response, "usage", None)
            usage_details = {}
            if usage is not None:
                prompt_tokens = getattr(usage, "prompt_tokens", None)
                completion_tokens = getattr(usage, "completion_tokens", None)
                total_tokens = getattr(usage, "total_tokens", None)
                if prompt_tokens is not None:
                    usage_details["input"] = int(prompt_tokens)
                if completion_tokens is not None:
                    usage_details["output"] = int(completion_tokens)
                if total_tokens is not None:
                    usage_details["total"] = int(total_tokens)
            generation.update(
                output=(answer if (capture_content() or capture_answer()) else {"answer_characters": len(answer)}),
                metadata={"profile": profile, "usage": usage_details},
                **({"usage_details": usage_details} if usage_details else {}),
            )

    return answer
