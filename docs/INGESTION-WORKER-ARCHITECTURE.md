# OdinForce ingestion worker: PostgreSQL queue + Redis Pub/Sub

## Responsibilities

- PostgreSQL is the durable source of truth for ingestion jobs and their state.
- Redis Pub/Sub (`ingestion:jobs:available`) is an ephemeral wake-up signal only.
- Workers claim work from PostgreSQL with `FOR UPDATE SKIP LOCKED`.
- Worker heartbeats and retry state remain in PostgreSQL.
- Qdrant remains the vector store; this workstream does not migrate, rebuild, or delete vectors.

## Job creation sequence

1. Insert a pending job in PostgreSQL.
2. Commit the PostgreSQL transaction.
3. Publish `jobs_available` to Redis.
4. Workers that receive the message drain pending jobs from PostgreSQL.

The publisher deliberately treats Redis as best effort. If publishing fails after the commit, the API/job producer does not undo or misreport the committed job. Workers recover it during startup draining or the periodic PostgreSQL fallback poll.

Both source-job creation through the ingestion-jobs API and page-job creation during source discovery publish notifications after commit.

## Worker lifecycle

1. Recover stale jobs from PostgreSQL at startup.
2. Subscribe to the Redis channel.
3. Drain pending jobs from PostgreSQL immediately.
4. On a Pub/Sub message, drain pending jobs again.
5. Poll PostgreSQL periodically even when Pub/Sub is healthy.
6. Recover stale jobs in a separate maintenance task.
7. Close the Pub/Sub connection on shutdown; the worker entry point closes Redis, Qdrant, and PostgreSQL resources.

Notifications can be duplicated or missed. This is safe because a notification contains no job ownership or job payload; it only tells a worker to check PostgreSQL. `SKIP LOCKED` and the durable job status decide ownership.

## Async responsiveness

SentenceTransformer embedding methods are synchronous CPU work. Document and query embedding calls now run through `asyncio.to_thread`, allowing the event loop to schedule heartbeats and other async work while the model runs. Faster-Whisper transcription already uses `asyncio.to_thread`.

Heartbeat updates use a separate task and retry transient database errors instead of exiting permanently after one failed update.

## Default worker settings

| Setting | Default | Purpose |
|---|---:|---|
| `INGESTION_JOBS_CHANNEL` | `ingestion:jobs:available` | Pub/Sub channel |
| `WORKER_POLL_INTERVAL_SECONDS` | 30 | PostgreSQL fallback poll |
| `WORKER_RECOVERY_INTERVAL_SECONDS` | 60 | Stale-job maintenance cadence |
| `WORKER_HEARTBEAT_INTERVAL_SECONDS` | 30 | Running-job heartbeat cadence |
| `WORKER_STALE_JOB_THRESHOLD_SECONDS` | 120 | When a running job is eligible for recovery |
| `WORKER_REDIS_RECONNECT_INTERVAL_SECONDS` | 5 | Retry Pub/Sub subscription after connection failure |

The configuration validates that the stale threshold is greater than twice the heartbeat interval.

## Delivery semantics

This design is at-least-once job execution, not exactly-once execution. A worker can crash after performing an external side effect but before marking a job complete. Retries must therefore remain idempotent where possible. Existing document/checksum handling and stable chunk IDs help with repeat ingestion; future operations should preserve this property.

## Operational notes

- No Alembic migration is required.
- No PostgreSQL or Qdrant volumes are recreated.
- Redis outage degrades notification latency, not job durability. Workers continue polling PostgreSQL.
- A worker process should run separately from FastAPI, for example with `uv run --project backend python -m backend.worker.main`.

Stale-job recovery also publishes a wake-up signal after committing requeued jobs. If that signal is missed, the same periodic fallback poll applies.
