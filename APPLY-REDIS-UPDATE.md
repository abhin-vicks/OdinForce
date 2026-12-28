# Applying the OdinForce Redis / Workstream A update

This is an overlay for the clean `main` checkout at commit `622438732d51b1b71ae87423bf85c0fa5f4d1e98`. It does not contain migrations and does not modify PostgreSQL or Qdrant data.

## 1. Extract the overlay

From the repository root:

```bash
tar -xzf odinforce-redis-workstream-a.tar.gz --strip-components=1 -C .
```

The archive only contains the files listed in the update. It does not include `.env`, `uv.lock`, the existing data directories, or the already-applied product/auth artifacts.

## 2. Add local Redis secrets

The application has local-development defaults matching the Compose Redis container, so it can run without changing an existing `.env`. Prefer setting unique secrets even for local use:

```bash
if ! grep -q '^REDIS_PASSWORD=' .env; then
  printf '\nREDIS_PASSWORD=%s\n' "$(openssl rand -hex 24)" >> .env
fi
if ! grep -q '^RATE_LIMIT_HMAC_SECRET=' .env; then
  printf 'RATE_LIMIT_HMAC_SECRET=%s\n' "$(openssl rand -hex 32)" >> .env
fi
```

`openssl rand -hex 24` creates a 48-character random Redis password. `openssl rand -hex 32` creates a 64-character HMAC secret. The values are appended only when the corresponding key is absent; they are not printed by this command. Both API processes and the Redis Compose service read the same `.env` values.

## 3. Refresh Python dependencies

```bash
uv lock --project backend
uv sync --project backend --group dev
```

`redis` is the runtime async Redis client. `fakeredis[lua]` is a development dependency used to test Lua-script behavior without requiring Redis for every unit-test run. The lock file is generated locally by `uv lock` rather than shipped as a stale snapshot.

## 4. Start Redis only

```bash
docker compose up -d redis
docker compose ps redis
docker compose logs --tail=50 redis
```

This starts only the new Redis service. It does not recreate PostgreSQL or Qdrant. Redis binds to `127.0.0.1:6379`; rate-limit counters and inference leases are intentionally ephemeral and have no persistent volume.

## 5. Run tests and checks

```bash
uv run --project backend pytest backend/tests/test_rate_limiter.py backend/tests/test_inference_limiter.py -q
uv run --project backend pytest backend/tests -q
git diff --check
```

The first command targets the new Redis policy and concurrency tests. The second runs the full backend suite. Do not consider the update verified until these commands pass in the actual WSL checkout.

## 6. Restart FastAPI

Restart the existing FastAPI process so its lifespan creates the Redis client and rate limiter. The ingestion worker is unchanged in Workstream A and does not need a restart for Redis Pub/Sub yet. Verify `/health/ready`; it now reports `postgres`, `qdrant`, and `redis` separately.

No Alembic migration is needed for Workstream A.
