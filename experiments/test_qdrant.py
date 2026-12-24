
from qdrant_client import QdrantClient, models
from sentence_transformers import SentenceTransformer

from backend.config import get_settings
from backend.ingestion.pipeline import ingest_text_file


# 1. Connect to Qdrant.
settings = get_settings()

client = QdrantClient(
    url=f"http://{settings.QDRANT_HOST}:{settings.QDRANT_PORT}",
    api_key=settings.QDRANT_API_KEY,
)

COLLECTION_NAME = "odinforce_experiments"


# 2. Load and chunk our Spider-Man document.
chunks = ingest_text_file(
    "../data/raw/spider-man-overview.txt",
    chunk_size=30,
    chunk_overlap=5,
)

print(f"Total chunks: {len(chunks)}")


# 3. Generate embeddings.
model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")

embeddings = model.encode(chunks)

print(f"Generated {len(embeddings)} embeddings")


# 4. Prepare Qdrant points.
points = [
    models.PointStruct(
        id=index + 1,
        vector=embedding.tolist(),
        payload={
            "text": chunk,
            "chunk_index": index,
            "source": "spider-man-overview.txt",
        },
    )
    for index, (chunk, embedding) in enumerate(zip(chunks, embeddings))
]


# 5. Store the points in Qdrant.
client.upsert(
    collection_name=COLLECTION_NAME,
    points=points,
)

print(f"Stored {len(points)} points in Qdrant")


# 6. Verify the collection count.
info = client.get_collection(COLLECTION_NAME)

print(f"Total points in Qdrant: {info.points_count}")


# 7. Search Qdrant using a question.
question = "How did Peter Parker get his superpowers?"

question_embedding = model.encode(question).tolist()

search_results = client.query_points(
    collection_name=COLLECTION_NAME,
    query=question_embedding,
    limit=6,
    with_payload=True,
)

print("\nSearch results:")

for point in search_results.points:
    print(f"\nPoint ID: {point.id}")
    print(f"Similarity: {point.score:.4f}")
    print(f"Chunk: {point.payload['text']}")


client.close()
