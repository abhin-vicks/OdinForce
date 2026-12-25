
import asyncio

from backend.config import get_settings
from backend.db.qdrant import create_qdrant_client
from backend.services.vector_store import ensure_collection


async def main():
    settings = get_settings()
    client = create_qdrant_client(settings)

    try:
        await ensure_collection(client)

        info = await client.get_collection(
            collection_name=settings.QDRANT_COLLECTION_NAME
        )

        print("Collection:", settings.QDRANT_COLLECTION_NAME)
        print("Vector dimension:", info.config.params.vectors.size)
        print("Distance:", info.config.params.vectors.distance)
        print("Points:", info.points_count)

    finally:
        await client.close()


if __name__ == "__main__":
    asyncio.run(main())
