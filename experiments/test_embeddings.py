
from sentence_transformers import SentenceTransformer, util
from backend.ingestion.pipeline import ingest_text_file

# 1. Extract and chunk our document.
chunks = ingest_text_file(
    "../data/raw/spider-man-overview.txt",
    chunk_size=30,
    chunk_overlap=5,
)

print("Total chunks:", len(chunks))

# 2. Load the embedding model.
model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")

# 3. Generate embeddings for every chunk.
chunk_embeddings = model.encode(
    chunks,
    convert_to_tensor=True,
)

print("Embedding shape:", chunk_embeddings.shape)

# 4. Create a user question.
question = "How did Peter Parker get his superpowers?"

# 5. Convert the question into an embedding.
question_embedding = model.encode(
    question,
    convert_to_tensor=True,
)

# 6. Compare the question against every chunk.
similarities = util.cos_sim(
    question_embedding,
    chunk_embeddings,
)[0]

# 7. Display chunks ranked by similarity.
ranked_chunks = sorted(
    enumerate(similarities),
    key=lambda item: item[1],
    reverse=True,
)

print("\nSearch results:")

for chunk_index, score in ranked_chunks:
    print(f"\nChunk {chunk_index + 1} | Similarity: {score.item():.4f}")
    print(chunks[chunk_index])
