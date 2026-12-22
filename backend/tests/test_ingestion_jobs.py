
import unittest
import uuid

from backend.models.ingestion_job import (
    IngestionJob,
    IngestionJobStatus,
)
from backend.services.ingestion_jobs import (
    transition_ingestion_job,
)

from backend.worker.processor import should_retry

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

    def test_retry_increments_attempt_count(self):
        job = self.create_job()

        transition_ingestion_job(job, IngestionJobStatus.RUNNING)

        self.assertEqual(job.attempt_count, 1)
        self.assertIsNotNone(job.heartbeat_at)

        transition_ingestion_job(
            job,
            IngestionJobStatus.PENDING,
        )

        self.assertEqual(job.attempt_count, 1)
        self.assertIsNone(job.heartbeat_at)

        transition_ingestion_job(job, IngestionJobStatus.RUNNING)

        self.assertEqual(job.attempt_count, 2)
        self.assertIsNotNone(job.heartbeat_at)

    def test_retry_clears_previous_error(self):
        job = self.create_job()

        transition_ingestion_job(job, IngestionJobStatus.RUNNING)
        job.error_message = "Temporary network error"

        transition_ingestion_job(
            job,
            IngestionJobStatus.PENDING,
        )
        transition_ingestion_job(
            job,
            IngestionJobStatus.RUNNING,
        )

        self.assertIsNone(job.error_message)

    def test_retry_preserves_error_message(self):
        job = self.create_job()

        transition_ingestion_job(job, IngestionJobStatus.RUNNING)

        transition_ingestion_job(
            job,
            IngestionJobStatus.PENDING,
            error_message="Temporary network error",
        )

        self.assertEqual(
            job.error_message,
            "Temporary network error",
        )

class TestRetryPolicy(unittest.TestCase):

    def test_first_attempt_can_retry(self):
        self.assertTrue(should_retry(1))

    def test_second_attempt_can_retry(self):
        self.assertTrue(should_retry(2))

    def test_maximum_attempt_cannot_retry(self):
        self.assertFalse(should_retry(3))

    def test_attempts_above_maximum_cannot_retry(self):
        self.assertFalse(should_retry(4))

if __name__ == "__main__":
    unittest.main()
