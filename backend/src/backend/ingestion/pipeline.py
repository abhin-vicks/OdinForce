from backend.ingestion.extractors.text import extract_text
from backend.ingestion.chunking import chunk_text


def ingest_text_file(
    file_path: str,
    chunk_size: int = 500,
    chunk_overlap: int = 50,
) -> list[str]:
    """
    Extract text from a file and split it into chunks.
    """
    text = extract_text(file_path)

    chunks = chunk_text(
        text,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )

    return chunks