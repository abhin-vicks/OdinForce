
import asyncio
import logging

from backend.config import get_settings
from backend.db.postgres import (
    create_postgres_engine,
    create_session_factory,
)
from backend.worker.runner import run_worker


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)


async def main() -> None:
    settings = get_settings()

    engine = create_postgres_engine(settings)
    session_factory = create_session_factory(engine)

    try:
        await run_worker(session_factory)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
