# Redis responsibilities in OdinForce

Redis is an ephemeral, shared coordination service. PostgreSQL remains the durable system of record, and Qdrant remains the vector index.

## Current Redis responsibilities

- Fixed-window rate-limit counters shared by all FastAPI workers.
- Distributed global and guest/account inference slots shared by all FastAPI workers.
- In the next worker workstream, Pub/Sub notifications will wake the ingestion worker after a PostgreSQL job commit. Pub/Sub will not become the durable job queue.

## Rate-limit policy

| Operation | Identity | Limit |
| --- | --- | ---: |
| New guest session | IP | 20 per 10 minutes |
| Login | IP | 30 per 15 minutes |
| Login | IP + normalized email | 5 per 15 minutes |
| Registration | IP | 5 per hour |
| Guest chat | Session | 5 per minute and 30 per hour |
| Guest chat | IP | 15 per minute |
| Account chat | User | 10 per minute and 120 per hour |
| Account chat | IP | 30 per minute |

The counters use fixed windows beginning with the first request. A Redis Lua script performs all relevant increments and initial expirations atomically. The first quota exceeded returns HTTP 429 with `Retry-After`.

Identity values are HMAC-SHA256 fingerprints in Redis keys. Raw email addresses, session IDs, user IDs and IP addresses are not used as Redis key material. `RATE_LIMIT_HMAC_SECRET` must be stable across API processes; rotating it intentionally starts fresh rate-limit buckets.

Client IP comes from the ASGI peer address. Do not trust arbitrary `X-Forwarded-For` values. When running behind a reverse proxy, configure Uvicorn's trusted proxy addresses so `request.client.host` is set from a trusted proxy chain.

## Distributed inference concurrency

Each LiteLLM completion acquires two Redis sorted-set leases: one global slot and one tier-specific slot (`guest` or `account`). The defaults are a global maximum of 2, guest maximum of 1, and account maximum of 2. The global limit is authoritative across both tiers.

Leases use Redis server time and expire automatically if an API process dies. The lease duration is at least the configured LiteLLM timeout multiplied by its retry budget, plus a safety margin. Successful requests release the lease in a `finally` block. A full semaphore returns HTTP 429 with `Retry-After`.

This protects each completion individually. A RAG request that needs query rewriting and answer generation obtains a slot for each completion, rather than holding two slots at once.

## Redis outage behavior

- Authentication-abuse controls (new guest session creation, registration and login) fail closed with HTTP 503 when Redis is unavailable.
- Chat rate limits fail closed with HTTP 503. No RAG request starts without the rate-limit decision.
- LLM generation fails closed with HTTP 503 if its distributed concurrency slot cannot be acquired.
- Non-chat operations that do not use these protections (for example, reading a saved conversation) can continue while their normal dependencies are available.
- Readiness reports Redis separately and returns HTTP 503 if Redis is unavailable. Liveness does not depend on Redis.
- There is deliberately no process-local fallback: it would allow each API worker to apply an independent quota and would defeat cross-worker concurrency control.

Redis data is intentionally non-durable in this workstream. Losing it resets rate-limit counters; any in-flight inference lease is automatically cleared by key expiry. PostgreSQL application data and Qdrant vectors are not stored in Redis and are unaffected by Redis restarts.

## Local development defaults and production

The Redis container binds only to `127.0.0.1:6379`. A local development password and HMAC secret are available as defaults so an existing `.env` does not have to be rewritten just to start the local stack. Set unique values for `REDIS_PASSWORD` and `RATE_LIMIT_HMAC_SECRET` in `.env` before any production deployment. The settings validator rejects the built-in development defaults when `ENVIRONMENT=production`.
