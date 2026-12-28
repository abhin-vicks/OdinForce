import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from redis.exceptions import ConnectionError as RedisConnectionError

from backend.services.ingestion_events import publish_jobs_available
from backend.services.ingestion_jobs import enqueue_page_jobs


class FakeRedis:
    def __init__(self, *, fail=False):
        self.fail = fail
        self.messages = []

    async def publish(self, channel, payload):
        if self.fail:
            raise RedisConnectionError("Redis unavailable")
        self.messages.append((channel, payload))
        return 1


class FakeScalars:
    def all(self):
        return ["job-1", "job-2"]


class FakeResult:
    def scalars(self):
        return FakeScalars()


class FakeSession:
    def __init__(self):
        self.committed = False
        self.commit_count = 0

    async def execute(self, statement):
        self.statement = statement
        return FakeResult()

    async def commit(self):
        self.committed = True
        self.commit_count += 1


class CommitCheckingRedis(FakeRedis):
    def __init__(self, session):
        super().__init__()
        self.session = session

    async def publish(self, channel, payload):
        assert self.session.committed, "Redis signal must follow PostgreSQL commit"
        return await super().publish(channel, payload)


class TestIngestionEvents(unittest.IsolatedAsyncioTestCase):
    async def test_publishes_wakeup_payload_to_configured_channel(self):
        redis = FakeRedis()
        with patch(
            "backend.services.ingestion_events.get_settings",
            return_value=SimpleNamespace(INGESTION_JOBS_CHANNEL="ingestion:jobs:available"),
        ):
            result = await publish_jobs_available(
                redis,
                job_count=3,
                producer="unit-test",
            )

        self.assertTrue(result)
        self.assertEqual(len(redis.messages), 1)
        channel, payload = redis.messages[0]
        self.assertEqual(channel, "ingestion:jobs:available")
        self.assertEqual(
            json.loads(payload),
            {"event": "jobs_available", "count": 3, "producer": "unit-test"},
        )

    async def test_redis_failure_does_not_raise_after_jobs_are_committed(self):
        with patch(
            "backend.services.ingestion_events.get_settings",
            return_value=SimpleNamespace(INGESTION_JOBS_CHANNEL="ingestion:jobs:available"),
        ):
            result = await publish_jobs_available(
                FakeRedis(fail=True),
                job_count=1,
                producer="unit-test",
            )
        self.assertFalse(result)

    async def test_enqueue_publishes_only_after_database_commit(self):
        session = FakeSession()
        redis = CommitCheckingRedis(session)
        with patch(
            "backend.services.ingestion_events.get_settings",
            return_value=SimpleNamespace(INGESTION_JOBS_CHANNEL="ingestion:jobs:available"),
        ):
            count = await enqueue_page_jobs(
                session=session,
                source_id="00000000-0000-0000-0000-000000000001",
                page_urls=["https://example.com/a", "https://example.com/b"],
                redis_client=redis,
            )

        self.assertEqual(count, 2)
        self.assertEqual(session.commit_count, 1)
        self.assertEqual(len(redis.messages), 1)


if __name__ == "__main__":
    unittest.main()
