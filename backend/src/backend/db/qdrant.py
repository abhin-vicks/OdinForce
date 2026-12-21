
from qdrant_client import AsyncQdrantClient


def create_qdrant_client(settings) -> AsyncQdrantClient:
    return AsyncQdrantClient(
        url=f"http://{settings.QDRANT_HOST}:{settings.QDRANT_PORT}",
        api_key=settings.QDRANT_API_KEY,
    )


async def check_qdrant_connection(client: AsyncQdrantClient) -> bool:
    await client.get_collections()
    return True
