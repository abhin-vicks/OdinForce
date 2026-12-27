
from typing import Literal

from litellm import acompletion

from backend.config import get_settings


settings = get_settings()

GenerationProfile = Literal["answer", "query_rewrite"]


async def generate_response(
    messages: list[dict],
    *,
    profile: GenerationProfile = "answer",
) -> str:
    # Shared parameters for all generation tasks.
    completion_params = dict(settings.LLM_COMPLETION_PARAMS)

    # Query-rewriting parameters override shared parameters.
    profile_overrides = {
        "answer": {},
        "query_rewrite": settings.LLM_QUERY_REWRITE_PARAMS,
    }

    completion_params.update(profile_overrides[profile])

    # Token limits are configurable independently for each task.
    token_limits = {
        "answer": settings.LLM_MAX_TOKENS,
        "query_rewrite": settings.LLM_QUERY_REWRITE_MAX_TOKENS,
    }

    # Common LiteLLM request configuration.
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

    # The same completion interface handles every configured provider.
    response = await acompletion(**request_params)

    return response.choices[0].message.content or ""
