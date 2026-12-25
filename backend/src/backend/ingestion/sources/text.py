from pathlib import Path
from urllib.parse import unquote, urlparse


def discover_text_files(base_uri: str) -> list[Path]:
    """
    Discover all .txt files in a registered local text source.

    The source location must be a file:// URI pointing to a directory.
    """
    parsed_uri = urlparse(base_uri)

    if parsed_uri.scheme != "file":
        raise ValueError(
            f"Unsupported source URI scheme: {parsed_uri.scheme!r}. "
            "Expected a file:// URI."
        )

    if parsed_uri.netloc not in ("", "localhost"):
        raise ValueError(
            "Remote file URIs are not supported for local text sources."
        )

    source_directory = Path(unquote(parsed_uri.path))

    if not source_directory.exists():
        raise FileNotFoundError(
            f"Text source directory does not exist: {source_directory}"
        )

    if not source_directory.is_dir():
        raise NotADirectoryError(
            f"Text source location is not a directory: {source_directory}"
        )

    text_files = sorted(
        path
        for path in source_directory.rglob("*")
        if path.is_file() and path.suffix.lower() == ".txt"
    )

    return text_files
