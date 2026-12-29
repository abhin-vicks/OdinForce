from types import SimpleNamespace
from uuid import uuid4

from backend.services.source_reconciliation import (
    apply_missing_observation,
    derive_page_outcome,
    is_page_not_found_error,
)


def test_missing_document_requires_two_observations_before_removal_confirmation():
    document = SimpleNamespace(
        is_active=True, missing_discovery_count=0, removal_confirmed_at=None
    )
    assert apply_missing_observation(document) is False
    assert document.is_active is True
    assert document.missing_discovery_count == 1
    assert apply_missing_observation(document) is True
    assert document.is_active is False  # C3 deactivates it after confirmation.
    assert document.removal_confirmed_at is not None
    assert document.missing_discovery_count == 2


def test_missing_observation_does_not_count_an_already_inactive_document_as_removed_again():
    document = SimpleNamespace(
        is_active=False, missing_discovery_count=2, removal_confirmed_at=None
    )
    assert apply_missing_observation(document) is False
    assert document.is_active is False


def test_page_outcome_uses_ingestion_classification_and_document_id():
    document_id = uuid4()
    outcome, resolved_id = derive_page_outcome([{
        "status": "indexed",
        "sync_outcome": "new",
        "document_id": str(document_id),
    }])
    assert outcome == "new"
    assert resolved_id == document_id


def test_page_outcome_falls_back_to_legacy_ingestion_status():
    assert derive_page_outcome([{"status": "skipped"}]) == ("unchanged", None)
    assert derive_page_outcome([{"status": "indexed"}]) == ("changed", None)


def test_only_http_404_and_410_are_removal_evidence():
    assert is_page_not_found_error(RuntimeError("missing")) is False
    assert is_page_not_found_error(SimpleNamespace(status_code=403)) is False
    assert is_page_not_found_error(SimpleNamespace(status_code=404)) is True
    assert is_page_not_found_error(SimpleNamespace(status_code=410)) is True
