import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import fakeredis
from redis.exceptions import ConnectionError as RedisConnectionError

from backend.worker import runner


class BrokenPubSub:
    async def subscribe(self, _channel):
        raise RedisConnectionError("Redis unavailable")

    async def aclose(self):
        self.closed = True


class BrokenRedis:
    def pubsub(self):
        return BrokenPubSub()


class TestWorkerRunner(unittest.IsolatedAsyncioTestCase):
    async def test_drain_claims_until_postgres_has_no_more_jobs(self):
        ids = [uuid4(), uuid4()]
        claimed = iter([*ids, None])
        processed = []
        settings = SimpleNamespace()

        async def fake_claim(_factory):
            return next(claimed)

        async def fake_process_job(**kwargs):
            processed.append(kwargs)

        with (
            patch("backend.worker.runner.claim_job", side_effect=fake_claim),
            patch("backend.worker.runner.process_job", side_effect=fake_process_job),
        ):
            count = await runner.drain_pending_jobs(
                session_factory=object(),
                qdrant=object(),
                embedding_service=object(),
                redis_client=object(),
                settings=settings,
            )

        self.assertEqual(count, 2)
        self.assertEqual([item["job_id"] for item in processed], ids)
        self.assertTrue(all(item["redis_client"] is not None for item in processed))

    async def test_duplicate_wakeups_do_not_process_a_completed_job_twice(self):
        job_id = uuid4()
        # After the first processing attempt, PostgreSQL no longer returns the
        # job as pending, even if another duplicate notification arrives.
        claimed = iter([job_id, None, None])
        processed = []

        async def fake_claim(_factory):
            return next(claimed)

        async def fake_process_job(**kwargs):
            processed.append(kwargs["job_id"])

        with (
            patch("backend.worker.runner.claim_job", side_effect=fake_claim),
            patch("backend.worker.runner.process_job", side_effect=fake_process_job),
        ):
            await runner.drain_pending_jobs(
                object(), object(), object(), settings=SimpleNamespace()
            )
            await runner.drain_pending_jobs(
                object(), object(), object(), settings=SimpleNamespace()
            )

        self.assertEqual(processed, [job_id])

    async def test_worker_fallback_polls_postgres_without_redis_notifications(self):
        settings = SimpleNamespace(
            WORKER_POLL_INTERVAL_SECONDS=1,
            WORKER_RECOVERY_INTERVAL_SECONDS=60,
            WORKER_HEARTBEAT_INTERVAL_SECONDS=30,
            WORKER_STALE_JOB_THRESHOLD_SECONDS=120,
            WORKER_REDIS_RECONNECT_INTERVAL_SECONDS=5,
            WORKER_SOURCE_SCHEDULER_INTERVAL_SECONDS=60,
            WORKER_SOURCE_SCHEDULER_BATCH_SIZE=25,
            INGESTION_JOBS_CHANNEL="ingestion:jobs:available",
        )
        drain = AsyncMock(return_value=0)
        with (
            patch("backend.worker.runner.recover_jobs", new_callable=AsyncMock),
            patch("backend.worker.runner.drain_pending_jobs", new=drain),
            patch(
                "backend.worker.runner.enqueue_due_source_sync_jobs",
                new_callable=AsyncMock,
                return_value=0,
            ) as schedule,
        ):
            task = asyncio.create_task(
                runner.run_worker(
                    session_factory=object(),
                    qdrant=object(),
                    embedding_service=object(),
                    redis_client=None,
                    settings=settings,
                )
            )
            await asyncio.sleep(1.25)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

        self.assertGreaterEqual(drain.await_count, 2)
        self.assertGreaterEqual(schedule.await_count, 1)

    async def test_redis_subscription_failure_returns_none_for_polling_fallback(self):
        pubsub = await runner._subscribe_to_jobs(
            BrokenRedis(),
            "ingestion:jobs:available",
        )
        self.assertIsNone(pubsub)

    async def test_pubsub_receives_a_wakeup_notification(self):
        redis = fakeredis.FakeAsyncRedis(decode_responses=True)
        pubsub = redis.pubsub()
        await pubsub.subscribe("ingestion:jobs:available")
        # Consume the subscription acknowledgement.
        await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.1)
        await redis.publish("ingestion:jobs:available", '{"event":"jobs_available"}')
        message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.5)
        self.assertIsNotNone(message)
        self.assertEqual(message["type"], "message")
        self.assertEqual(message["data"], '{"event":"jobs_available"}')
        await pubsub.aclose()
        await redis.aclose()


if __name__ == "__main__":
    unittest.main()
