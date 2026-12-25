from pathlib import Path

from backend.ingestion.chunking import (
    chunk_text,
    chunk_text_by_paragraphs,
    chunk_text_recursive,
    chunk_markdown_recursive,
)

file_path = (
    Path(__file__).resolve().parent
    / "../storage/raw/marvel/text/spider-man-chunking-experiment.txt"
).resolve()

text = file_path.read_text(encoding="utf-8")

chunk_size = 100
chunk_overlap = 20

strategies = {
    "Fixed-size": chunk_text,
    "Paragraph-aware": chunk_text_by_paragraphs,
    "Recursive": chunk_text_recursive,
    "Markdown-recursive": chunk_markdown_recursive,
}

print(f"Document: {file_path.name}")
print(f"Original word count: {len(text.split())}")
print(f"Chunk size: {chunk_size} words")
print(f"Overlap: {chunk_overlap} words")

for strategy_name, chunker in strategies.items():
    chunks = chunker(
        text,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )

    chunk_sizes = [len(chunk.split()) for chunk in chunks]

    print("\n" + "=" * 70)
    print(f"{strategy_name}")
    print("=" * 70)
    print(f"Number of chunks: {len(chunks)}")
    print(f"Smallest chunk: {min(chunk_sizes)} words")
    print(f"Largest chunk: {max(chunk_sizes)} words")

    for index, chunk in enumerate(chunks, start=1):
        print(f"\n--- Chunk {index} ({len(chunk.split())} words) ---")
        print(chunk)