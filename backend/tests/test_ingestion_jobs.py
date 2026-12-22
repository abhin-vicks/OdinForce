
import unittest
import uuid

from backend.models.ingestion_job import (
    IngestionJob,
    IngestionJobStatus,
)
from backend.services.ingestion_jobs import (
    transition_ingestion_job,
)


class TestIngestionJobTransitions(unittest.TestCase):

    def create_job(self):
        return IngestionJob(
            id=uuid.uuid4(),
            source_id=uuid.uuid4(),
            status=IngestionJobStatus.PENDING.value,
        )

    def test_pending_to_running(self):
        job = self.create_job()

        transition_ingestion_job(
            job,
            IngestionJobStatus.RUNNING,
        )

        self.assertEqual(job.status, "running")
        self.assertIsNotNone(job.started_at)
        self.assertIsNone(job.completed_at)

    def test_running_to_completed(self):
        job = self.create_job()

        transition_ingestion_job(job, IngestionJobStatus.RUNNING)
        transition_ingestion_job(job, IngestionJobStatus.COMPLETED)

        self.assertEqual(job.status, "completed")
        self.assertIsNotNone(job.started_at)
        self.assertIsNotNone(job.completed_at)
        self.assertIsNone(job.error_message)

    def test_running_to_failed(self):
        job = self.create_job()

        transition_ingestion_job(job, IngestionJobStatus.RUNNING)
        transition_ingestion_job(
            job,
            IngestionJobStatus.FAILED,
            error_message="Content extraction failed.",
        )

        self.assertEqual(job.status, "failed")
        self.assertIsNotNone(job.started_at)
        self.assertIsNotNone(job.completed_at)
        self.assertEqual(
            job.error_message,
            "Content extraction failed.",
        )

    def test_pending_to_failed(self):
        job = self.create_job()

        transition_ingestion_job(
            job,
            IngestionJobStatus.FAILED,
        )

        self.assertEqual(job.status, "failed")
        self.assertIsNone(job.started_at)
        self.assertIsNotNone(job.completed_at)

    def test_completed_job_cannot_be_restarted(self):
        job = self.create_job()

        transition_ingestion_job(job, IngestionJobStatus.RUNNING)
        transition_ingestion_job(job, IngestionJobStatus.COMPLETED)

        with self.assertRaises(ValueError):
            transition_ingestion_job(job, IngestionJobStatus.RUNNING)

    def test_failed_job_cannot_be_restarted(self):
        job = self.create_job()

        transition_ingestion_job(job, IngestionJobStatus.FAILED)

        with self.assertRaises(ValueError):
            transition_ingestion_job(job, IngestionJobStatus.RUNNING)


if __name__ == "__main__":
    unittest.main()
