
import asyncio
import logging
from uuid import UUID

from sqlalchemy.ext.asyncio import async_sessionmaker, AsyncSession

from backend.worker.jobs import claim_next_job, recover_stale_jobs
from backend.worker.processor import process_job


logger = logging.getLogger(__name__)

POLL_INTERVAL_SECONDS = 5


async def claim_job(
    session_factory: async_sessionmaker[AsyncSession],
) -> UUID | None:
    async with session_factory() as session:
        job = await claim_next_job(session)

        if job is None:
            return None

        await session.commit()

        return job.id

async def recover_jobs(session_factory):
    async with session_factory() as session:
        recovered_count = await recover_stale_jobs(session)
        await session.commit()

    if recovered_count:
        logger.warning("Recovered %s stale ingestion jobs.", recovered_count)

async def run_worker(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    logger.info("OdinForce worker started.")

    while True:
        try:
            await recover_jobs(session_factory)
            job_id = await claim_job(session_factory)

            if job_id is None:
                await asyncio.sleep(POLL_INTERVAL_SECONDS)
                continue

            logger.info("Claimed ingestion job: %s", job_id)

            await process_job(job_id, session_factory)

        except asyncio.CancelledError:
            logger.info("Worker shutdown requested.")
            raise

        except Exception:
            logger.exception("Unexpected error in worker loop.")
            await asyncio.sleep(POLL_INTERVAL_SECONDS)
