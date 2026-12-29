import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from qdrant_client import models

from backend.models.document import Document
from backend.services.source_reconciliation import apply_missing_observation
from backend.services.vector_store import (
    active_document_filter,
    backfill_document_lifecycle_payloads,
    set_document_active_payload,
    set_source_active_payload,
)


def test_active_document_filter_requires_document_and_source_active() -> None:
    query_filter = active_document_filter()

    conditions = {condition.key: condition.match.value for condition in query_filter.must}

    assert conditions == {
        "is_active": True,
        "source_is_active": True,
    }


def test_missing_observation_deactivates_only_after_second_observation() -> None:
    document = Document(
        title="Example",
        source_type="website",
        media_type="html",
        is_active=True,
        missing_discovery_count=0,
        removal_confirmed_at=None,
    )

    assert apply_missing_observation(document) is False
    assert document.is_active is True
    assert document.missing_discovery_count == 1
    assert document.removal_confirmed_at is None

    assert apply_missing_observation(document) is True
    assert document.is_active is False
    assert document.missing_discovery_count == 2
    assert document.removal_confirmed_at is not None


def test_document_payload_update_targets_document_id() -> None:
    qdrant = SimpleNamespace(set_payload=AsyncMock())
    document_id = uuid4()

    asyncio.run(set_document_active_payload(qdrant, document_id, is_active=False))

    kwargs = qdrant.set_payload.await_args.kwargs
    assert kwargs["payload"] == {"is_active": False}
    assert isinstance(kwargs["points"], models.Filter)
    assert kwargs["points"].must[0].key == "document_id"
    assert kwargs["points"].must[0].match.value == str(document_id)


def test_source_payload_update_targets_source_id() -> None:
    qdrant = SimpleNamespace(set_payload=AsyncMock())
    source_id = uuid4()

    asyncio.run(set_source_active_payload(qdrant, source_id, is_active=False))

    kwargs = qdrant.set_payload.await_args.kwargs
    assert kwargs["payload"] == {"source_is_active": False}
    assert isinstance(kwargs["points"], models.Filter)
    assert kwargs["points"].must[0].key == "source_id"
    assert kwargs["points"].must[0].match.value == str(source_id)


def test_backfill_sets_both_flags_without_changing_vectors() -> None:
    document_id = uuid4()
    db = SimpleNamespace(
        execute=AsyncMock(
            return_value=SimpleNamespace(
                all=lambda: [(document_id, False, True)]
            )
        )
    )
    qdrant = SimpleNamespace(set_payload=AsyncMock())

    processed = asyncio.run(backfill_document_lifecycle_payloads(db, qdrant))

    assert processed == 1
    kwargs = qdrant.set_payload.await_args.kwargs
    assert kwargs["payload"] == {
        "is_active": False,
        "source_is_active": True,
    }
    assert kwargs["points"].must[0].match.value == str(document_id)
