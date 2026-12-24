
from litellm import acompletion

from backend.config import get_settings


settings = get_settings()


async def generate_response(messages: list[dict]) -> str:
    response = await acompletion(
        model=f"ollama_chat/{settings.OLLAMA_CHAT_MODEL}",
        api_base=settings.OLLAMA_BASE_URL,
        messages=messages,
        temperature=0.2,
        max_tokens=512,
        extra_body={
            "think": False,
        },
    )

    return response.choices[0].message.content or ""
