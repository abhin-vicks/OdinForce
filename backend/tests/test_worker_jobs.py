import asyncio
import unittest
from uuid import uuid4
from unittest.mock import AsyncMock, patch

from sqlalchemy.dialects import postgresql

from backend.models.ingestion_job import IngestionJob, IngestionJobStatus
from backend.services.ingestion_jobs import transition_ingestion_job
from backend.worker.jobs import claim_next_job, recover_stale_jobs


class EmptyScalars:
    def all(self):
        return []


class ClaimResult:
    def scalar_one_or_none(self):
        return None


class StaleResult:
    def scalars(self):
        return self

    def all(self):
        return []


class CaptureSession:
    def __init__(self, result):
        self.result = result
        self.statement = None

    async def execute(self, statement):
        self.statement = statement
        return self.result


class TestWorkerJobCoordination(unittest.IsolatedAsyncioTestCase):
    async def test_claim_uses_skip_locked_for_multiple_workers(self):
        session = CaptureSession(ClaimResult())
        job = await claim_next_job(session)
        self.assertIsNone(job)
        sql = str(session.statement.compile(dialect=postgresql.dialect()))
        self.assertIn("FOR UPDATE SKIP LOCKED", sql)

    async def test_stale_jobs_are_retried_until_attempt_limit(self):
        retry_job = IngestionJob(
            id=uuid4(), source_id=uuid4(), status=IngestionJobStatus.RUNNING.value,
            attempt_count=2,
        )
        exhausted_job = IngestionJob(
            id=uuid4(), source_id=uuid4(), status=IngestionJobStatus.RUNNING.value,
            attempt_count=3,
        )
        with patch(
            "backend.worker.jobs.find_stale_jobs",
            new_callable=AsyncMock,
            return_value=[retry_job, exhausted_job],
        ):
            count = await recover_stale_jobs(CaptureSession(StaleResult()))

        self.assertEqual(count, 2)
        self.assertEqual(retry_job.status, IngestionJobStatus.PENDING.value)
        self.assertEqual(exhausted_job.status, IngestionJobStatus.FAILED.value)
        self.assertIn("Maximum attempts exhausted", exhausted_job.error_message)


if __name__ == "__main__":
    unittest.main()
