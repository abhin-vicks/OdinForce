
from datetime import datetime, timezone

from backend.models.ingestion_job import (
    IngestionJob,
    IngestionJobStatus,
)


ALLOWED_TRANSITIONS = {
    IngestionJobStatus.PENDING: {
        IngestionJobStatus.RUNNING,
        IngestionJobStatus.FAILED,
    },
    IngestionJobStatus.RUNNING: {
        IngestionJobStatus.PENDING,
        IngestionJobStatus.COMPLETED,
        IngestionJobStatus.FAILED,
    },
    IngestionJobStatus.COMPLETED: set(),
    IngestionJobStatus.FAILED: set(),
}


def validate_status_transition(
    current_status: str,
    new_status: IngestionJobStatus,
) -> None:
    current = IngestionJobStatus(current_status)

    if new_status not in ALLOWED_TRANSITIONS[current]:
        raise ValueError(
            f"Invalid ingestion job transition: "
            f"{current.value} -> {new_status.value}"
        )


def transition_ingestion_job(
    job: IngestionJob,
    new_status: IngestionJobStatus,
    error_message: str | None = None,
) -> None:
    validate_status_transition(
        current_status=job.status,
        new_status=new_status,
    )

    now = datetime.now(timezone.utc)

    if new_status == IngestionJobStatus.RUNNING:
        job.attempt_count = (job.attempt_count or 0) + 1
        job.started_at = now
        job.completed_at = None
        job.heartbeat_at = now
        job.error_message = None

    elif new_status == IngestionJobStatus.PENDING:
        job.heartbeat_at = None
        job.error_message = error_message

    elif new_status in {
        IngestionJobStatus.COMPLETED,
        IngestionJobStatus.FAILED,
    }:
        job.completed_at = now
        job.heartbeat_at = None

        if new_status == IngestionJobStatus.FAILED:
            job.error_message = error_message or "Ingestion job failed."
        else:
            job.error_message = None

    job.status = new_status.value
