# Apply OdinForce Workstream B: ingestion worker improvements

This is an overlay update for the existing repository. Extract it into the OdinForce repository root with `--strip-components=1`. It does not replace the repository, change Docker volumes, or include database migrations.

## Files changed

- `backend/src/backend/config.py`: configurable worker polling, stale recovery, heartbeat, stale threshold, Pub/Sub channel, and Redis reconnect intervals.
- `backend/src/backend/services/ingestion_events.py`: best-effort post-commit notification publisher.
- `backend/src/backend/services/ingestion_jobs.py`: page-job enqueue publishes only after commit.
- `backend/src/backend/api/ingestion_jobs.py`: source-job endpoint publishes only after commit.
- `backend/src/backend/services/source_ingestion.py`: passes the worker Redis client when it creates page jobs.
- `backend/src/backend/worker/main.py`: creates and closes a worker-owned Redis client.
- `backend/src/backend/worker/runner.py`: Pub/Sub subscription, startup drain, periodic PostgreSQL fallback polling, Redis reconnect and separate stale-recovery task.
- `backend/src/backend/worker/jobs.py`: configurable stale threshold; existing `FOR UPDATE SKIP LOCKED` claim remains.
- `backend/src/backend/worker/processor.py`: Redis propagation to source discovery and resilient independent heartbeat task.
- `backend/src/backend/services/vector_store.py`: offloads synchronous SentenceTransformer encoding to a thread so it does not block the asyncio event loop.
- New tests for post-commit notification, Pub/Sub, fallback polling, duplicate wakeups, concurrent claiming, stale recovery and retry exhaustion.
- `docs/INGESTION-WORKER-ARCHITECTURE.md`: design and operational notes.

## Runtime defaults

| Setting | Default |
|---|---:|
| `INGESTION_JOBS_CHANNEL` | `ingestion:jobs:available` |
| `WORKER_POLL_INTERVAL_SECONDS` | `30` |
| `WORKER_RECOVERY_INTERVAL_SECONDS` | `60` |
| `WORKER_HEARTBEAT_INTERVAL_SECONDS` | `30` |
| `WORKER_STALE_JOB_THRESHOLD_SECONDS` | `120` |
| `WORKER_REDIS_RECONNECT_INTERVAL_SECONDS` | `5` |

The stale threshold must be greater than twice the heartbeat interval.

## Apply and verify

1. Back up or commit local changes before overlaying if desired. Do not run `git reset`, `git clean`, or any database reset command.
2. Extract the archive into the repository root.
3. Run backend tests and `git diff --check` using the commands in the accompanying chat instructions.
4. Restart the FastAPI API and the ingestion worker. Redis, PostgreSQL and Qdrant containers do not need to be recreated. No Alembic migration is required.

## Important behaviour

PostgreSQL remains the durable queue. Redis Pub/Sub is a best-effort wake-up hint. If Redis is down, job creation remains successful after PostgreSQL commit, and the worker continues to discover jobs through its startup drain and periodic database polling.
