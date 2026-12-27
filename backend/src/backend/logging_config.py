import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path


def configure_logging() -> None:
    project_root = Path(__file__).resolve().parents[2]
    log_directory = project_root / "logs"

    log_directory.mkdir(parents=True, exist_ok=True)

    log_file = log_directory / "odinforce.log"

    file_handler = RotatingFileHandler(
        filename=log_file,
        maxBytes=10 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )

    formatter = logging.Formatter(
        fmt=(
            "%(asctime)s | %(levelname)s | "
            "%(name)s | %(message)s"
        ),
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)

    # Suppress noisy third-party logs.
    # Warnings and errors will still be recorded.
    noisy_loggers = [
        "sqlalchemy.engine",
        "sqlalchemy.pool",
        "httpx",
        "httpcore",
        "huggingface_hub",
        "sentence_transformers",
        "transformers",
        "urllib3",
        "litellm",
        "LiteLLM",
    ]

    for logger_name in noisy_loggers:
        logging.getLogger(logger_name).setLevel(logging.WARNING)

    # Avoid duplicate handlers during reloads.
    if not any(
        isinstance(handler, RotatingFileHandler)
        and getattr(handler, "baseFilename", None)
        == str(log_file.resolve())
        for handler in root_logger.handlers
    ):
        root_logger.addHandler(file_handler)