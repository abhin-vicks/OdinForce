from pathlib import Path


def extract_text(file_path: str) -> str:
    """
    Extract text content from a plain-text file.
    """
    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    if not path.is_file():
        raise ValueError(f"Not a file: {file_path}")

    return path.read_text(encoding="utf-8").strip()