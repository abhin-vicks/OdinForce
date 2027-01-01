from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from typing import Any, Iterator

from backend.config import get_settings

logger = logging.getLogger(__name__)


def capture_content() -> bool:
    """Whether prompts, retrieved text and generated answers may be sent to Langfuse."""
    settings = get_settings()
    return bool(settings.LANGFUSE_ENABLED and settings.LANGFUSE_CAPTURE_CONTENT)


def capture_answer() -> bool:
    """Whether only generated answer text may be sent to Langfuse."""
    settings = get_settings()
    return bool(settings.LANGFUSE_ENABLED and settings.LANGFUSE_CAPTURE_ANSWER)


def langfuse_configured() -> bool:
    settings = get_settings()
    return bool(
        settings.LANGFUSE_ENABLED
        and settings.LANGFUSE_PUBLIC_KEY
        and settings.LANGFUSE_SECRET_KEY
    )


@contextmanager
def observation(
    *,
    name: str,
    as_type: str = "span",
    input: Any | None = None,
    metadata: dict[str, Any] | None = None,
    model: str | None = None,
) -> Iterator[Any | None]:
    """Create a Langfuse v5 observation when configured; otherwise act as a no-op.

    Observability initialization failures are fail-open: they never prevent a RAG
    request. Exceptions raised by the wrapped application code still propagate.
    """
    if not langfuse_configured():
        yield None
        return

    settings = get_settings()
    os.environ.setdefault("LANGFUSE_PUBLIC_KEY", settings.LANGFUSE_PUBLIC_KEY or "")
    os.environ.setdefault("LANGFUSE_SECRET_KEY", settings.LANGFUSE_SECRET_KEY or "")
    os.environ.setdefault("LANGFUSE_BASE_URL", settings.LANGFUSE_BASE_URL)

    try:
        from langfuse import get_client

        client = get_client()
        kwargs: dict[str, Any] = {"name": name, "as_type": as_type}
        if input is not None:
            kwargs["input"] = input
        if metadata:
            kwargs["metadata"] = metadata
        if model:
            kwargs["model"] = model
        context = client.start_as_current_observation(**kwargs)
    except Exception:
        logger.exception("Langfuse observation could not be initialized; continuing without tracing.")
        yield None
        return

    with context as current_observation:
        yield current_observation


def flush_langfuse() -> None:
    if not langfuse_configured():
        return
    try:
        from langfuse import get_client

        get_client().flush()
    except Exception:
        logger.exception("Langfuse flush failed during shutdown.")
