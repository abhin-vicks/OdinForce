from __future__ import annotations

from pathlib import Path

ROOT = Path.cwd()

# Every existing-file edit is validated before any file is changed. This avoids
# half-applying the patch if the checkout differs from the inspected version.
EDITS: list[tuple[str, str, str]] = []


def add_edit(path: str, old: str, new: str) -> None:
    EDITS.append((path, old, new))


add_edit(
    "backend/src/backend/models/chunk.py",
    "    DateTime,\n    ForeignKey,\n    Integer,\n    UniqueConstraint,\n",
    "    DateTime,\n    Float,\n    ForeignKey,\n    Integer,\n    UniqueConstraint,\n",
)
add_edit(
    "backend/src/backend/models/chunk.py",
    "    chunk_index: Mapped[int] = mapped_column(\n        Integer,\n        nullable=False,\n    )\n\n    created_at:",
    "    chunk_index: Mapped[int] = mapped_column(\n        Integer,\n        nullable=False,\n    )\n\n    start_seconds: Mapped[float | None] = mapped_column(\n        Float,\n        nullable=True,\n    )\n\n    end_seconds: Mapped[float | None] = mapped_column(\n        Float,\n        nullable=True,\n    )\n\n    created_at:",
)

add_edit(
    "backend/src/backend/services/vector_store.py",
    "    chunks: list[str],\n    embedding_service: EmbeddingService,\n) -> int:\n    if not chunks:\n        return 0\n",
    "    chunks: list[str],\n    embedding_service: EmbeddingService,\n    chunk_metadata: list[dict] | None = None,\n) -> int:\n    if not chunks:\n        return 0\n\n    if chunk_metadata is not None and len(chunk_metadata) != len(chunks):\n        raise ValueError(\"Chunk metadata count must match chunk count.\")\n",
)
add_edit(
    "backend/src/backend/services/vector_store.py",
    "        if record is None:\n            record = DocumentChunk(\n                document_id=document_id,\n                chunk_index=index,\n            )\n            db.add(record)\n\n        chunk_records.append(record)\n",
    "        if record is None:\n            record = DocumentChunk(\n                document_id=document_id,\n                chunk_index=index,\n            )\n            db.add(record)\n\n        if chunk_metadata is not None:\n            metadata = chunk_metadata[index]\n            record.start_seconds = metadata.get(\"start_seconds\")\n            record.end_seconds = metadata.get(\"end_seconds\")\n        chunk_records.append(record)\n",
)
add_edit(
    "backend/src/backend/services/vector_store.py",
    "        payload = {\n            **document_metadata,\n            \"chunk_index\": record.chunk_index,\n            \"text\": chunk,\n        }\n\n        heading = _extract_section_heading(chunk)\n",
    "        payload = {\n            **document_metadata,\n            \"chunk_index\": record.chunk_index,\n            \"text\": chunk,\n        }\n\n        if record.start_seconds is not None:\n            payload[\"start_seconds\"] = record.start_seconds\n        if record.end_seconds is not None:\n            payload[\"end_seconds\"] = record.end_seconds\n        if document.media_type == \"video\" and record.start_seconds is not None:\n            payload[\"timestamp_url\"] = (\n                f\"{document.source_uri}&t={int(record.start_seconds)}s\"\n            )\n\n        heading = _extract_section_heading(chunk)\n",
)

add_edit(
    "backend/src/backend/services/documents.py",
    "    checksum: str,\n    chunks: list[str],\n    description: str | None = None,\n",
    "    checksum: str,\n    chunks: list[str],\n    chunk_metadata: list[dict] | None = None,\n    description: str | None = None,\n",
)
add_edit(
    "backend/src/backend/services/documents.py",
    "            chunks=chunks,\n            embedding_service=embedding_service,\n        )\n",
    "            chunks=chunks,\n            embedding_service=embedding_service,\n            chunk_metadata=chunk_metadata,\n        )\n",
)

add_edit(
    "backend/src/backend/services/source_ingestion.py",
    "from backend.services.documents import ingest_text_document\n",
    "from backend.services.documents import ingest_text_document\nfrom backend.ingestion.video import canonicalize_curated_video_url\n",
)
add_edit(
    "backend/src/backend/services/source_ingestion.py",
    "    if source.source_type == \"text\":\n",
    "    if source.source_type == \"video\":\n        video_url = canonicalize_curated_video_url(source.base_uri)\n        jobs_created = await enqueue_page_jobs(\n            session=db,\n            source_id=source.id,\n            page_urls=[video_url],\n        )\n        logger.info(\n            \"Curated video discovery completed: source=%s jobs_created=%s\",\n            source.name,\n            jobs_created,\n        )\n        return [{\n            \"status\": \"discovered\",\n            \"urls_discovered\": 1,\n            \"jobs_created\": jobs_created,\n            \"already_queued\": 1 - jobs_created,\n        }]\n\n    if source.source_type == \"text\":\n",
)

add_edit(
    "backend/src/backend/worker/processor.py",
    "from backend.services.documents import (\n    ingest_mediawiki_document,\n    ingest_web_document,\n)\n",
    "from backend.services.documents import (\n    ingest_mediawiki_document,\n    ingest_video_document,\n    ingest_web_document,\n)\nfrom backend.ingestion.video import validate_curated_video_page_url\n",
)
add_edit(
    "backend/src/backend/worker/processor.py",
    "            page_url = validate_source_page_url(\n                source,\n                job.target_url,\n            )\n\n            if source.source_type == \"mediawiki\":\n",
    "            if source.source_type == \"video\":\n                page_url = validate_curated_video_page_url(\n                    source.base_uri,\n                    job.target_url,\n                )\n                result = await ingest_video_document(\n                    db=session,\n                    qdrant=qdrant,\n                    source=source,\n                    page_url=page_url,\n                    embedding_service=embedding_service,\n                )\n\n            elif source.source_type == \"mediawiki\":\n                page_url = validate_source_page_url(source, job.target_url)\n",
)
add_edit(
    "backend/src/backend/worker/processor.py",
    "            elif source.source_type == \"website\":\n                result = await ingest_web_document(\n",
    "            elif source.source_type == \"website\":\n                page_url = validate_source_page_url(source, job.target_url)\n                result = await ingest_web_document(\n",
)

add_edit(
    "backend/src/backend/config.py",
    "    LLM_NUM_RETRIES: int = 2\n\n    # LiteLLM completion parameters.",
    "    LLM_NUM_RETRIES: int = 2\n\n    # Local video transcription (faster-whisper CPU int8).\n    VIDEO_WHISPER_MODEL_SIZE: str = \"small\"\n\n    # LiteLLM completion parameters.",
)
add_edit(
    "backend/pyproject.toml",
    "]\n\n[project.scripts]\n",
    "]\n\n[project.optional-dependencies]\nvideo = [\n    \"faster-whisper>=1.1.0,<2\",\n]\n\n[project.scripts]\n",
)

add_edit(
    "backend/src/backend/services/rag.py",
    "            \"score\": point.score,\n            \"text\": chunk_text,\n        })\n",
    "            \"score\": point.score,\n            \"text\": chunk_text,\n            \"document_title\": payload.get(\"document_title\"),\n            \"source_uri\": payload.get(\"source_uri\"),\n            \"media_type\": payload.get(\"media_type\"),\n            \"start_seconds\": payload.get(\"start_seconds\"),\n            \"end_seconds\": payload.get(\"end_seconds\"),\n            \"timestamp_url\": payload.get(\"timestamp_url\"),\n        })\n",
)
add_edit(
    "backend/src/backend/schemas/chat.py",
    "    score: float\n    text: str\n",
    "    score: float\n    text: str\n    document_title: str | None = None\n    source_uri: str | None = None\n    media_type: str | None = None\n    start_seconds: float | None = None\n    end_seconds: float | None = None\n    timestamp_url: str | None = None\n",
)

add_edit(
    "frontend/src/components/chat/ChatMessage.tsx",
    "  score: number\n  text: string\n}",
    "  score: number\n  text: string\n  document_title?: string | null\n  source_uri?: string | null\n  media_type?: string | null\n  start_seconds?: number | null\n  end_seconds?: number | null\n  timestamp_url?: string | null\n}",
)
add_edit(
    "frontend/src/components/chat/ChatMessage.tsx",
    "function ChatMessage({ message }: ChatMessageProps) {\n",
    "function formatVideoTimestamp(seconds?: number | null): string {\n  const total = Math.max(0, Math.floor(seconds ?? 0))\n  const hours = Math.floor(total / 3600)\n  const minutes = Math.floor((total % 3600) / 60)\n  const remainder = total % 60\n\n  if (hours > 0) {\n    return `${hours}:${String(minutes).padStart(2, '0')}:${String(remainder).padStart(2, '0')}`\n  }\n\n  return `${minutes}:${String(remainder).padStart(2, '0')}`\n}\n\nfunction ChatMessage({ message }: ChatMessageProps) {\n",
)
add_edit(
    "frontend/src/components/chat/ChatMessage.tsx",
    "                      <div className=\"source-card\" key={source.chunk_id}>\n                        <div className=\"source-card-header\">",
    "                      <div className=\"source-card\" key={source.chunk_id}>\n                        <div className=\"source-card-header\">",
)
add_edit(
    "frontend/src/components/chat/ChatMessage.tsx",
    "                        <p>{source.text}</p>\n                        <span className=\"source-metadata\">\n                          Document chunk {source.chunk_index + 1}\n                        </span>\n",
    "                        {source.document_title && (\n                          <strong className=\"source-document-title\">\n                            {source.document_title}\n                          </strong>\n                        )}\n                        <p>{source.text}</p>\n                        {source.timestamp_url && (\n                          <a\n                            className=\"source-video-link\"\n                            href={source.timestamp_url}\n                            target=\"_blank\"\n                            rel=\"noopener noreferrer\"\n                          >\n                            Watch video at {formatVideoTimestamp(source.start_seconds)}\n                          </a>\n                        )}\n                        <span className=\"source-metadata\">\n                          Document chunk {source.chunk_index + 1}\n                        </span>\n",
)
add_edit(
    "frontend/src/services/chat.ts",
    "  score: number\n  text: string\n}",
    "  score: number\n  text: string\n  document_title?: string | null\n  source_uri?: string | null\n  media_type?: string | null\n  start_seconds?: number | null\n  end_seconds?: number | null\n  timestamp_url?: string | null\n}",
)

NEW_FILES: dict[str, str] = {}

NEW_FILES["backend/src/backend/ingestion/video.py"] = r'''from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from backend.config import BASE_DIR


@dataclass(frozen=True)
class CuratedVideo:
    video_id: str
    filename: str
    asset_kind: str  # "transcript" or "audio"


@dataclass(frozen=True)
class TranscriptSegment:
    start_seconds: float
    end_seconds: float | None
    text: str


@dataclass(frozen=True)
class VideoChunk:
    text: str
    start_seconds: float
    end_seconds: float | None


# This is intentionally a two-video pilot catalog, not a channel crawler.
CURATED_VIDEOS: dict[str, CuratedVideo] = {
    "8bxGzVuW-BM": CuratedVideo(
        video_id="8bxGzVuW-BM",
        filename="8bxGzVuW-BM.txt",
        asset_kind="transcript",
    ),
    "TO-HKBCBXUk": CuratedVideo(
        video_id="TO-HKBCBXUk",
        filename="TO-HKBCBXUk.wav",
        asset_kind="audio",
    ),
}

VIDEO_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")
HUMAN_TIMESTAMP_PATTERN = re.compile(
    r"^\d+\s+(?:seconds?|minutes?)(?:\s*,\s*\d+\s+seconds?)?$",
    re.IGNORECASE,
)
CHAPTER_PATTERN = re.compile(r"^chapter\s+\d+\s*:", re.IGNORECASE)


def extract_youtube_video_id(url: str) -> str:
    """Extract a video ID from a YouTube watch or youtu.be URL."""
    try:
        parts = urlsplit(url.strip())
    except ValueError as exc:
        raise ValueError("Invalid YouTube video URL.") from exc

    if parts.scheme.lower() not in {"http", "https"}:
        raise ValueError("YouTube video URLs must use HTTP or HTTPS.")
    if parts.username or parts.password or parts.port not in (None, 80, 443):
        raise ValueError("YouTube video URL contains unsupported authority data.")

    host = (parts.hostname or "").lower().rstrip(".")
    video_id: str | None = None

    if host == "youtu.be":
        path_parts = [part for part in parts.path.split("/") if part]
        if path_parts:
            video_id = path_parts[0]
    elif host in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        if parts.path == "/watch":
            video_id = parse_qs(parts.query).get("v", [None])[0]
        elif parts.path.startswith(("/embed/", "/shorts/")):
            path_parts = [part for part in parts.path.split("/") if part]
            if len(path_parts) == 2:
                video_id = path_parts[1]

    if not video_id or not VIDEO_ID_PATTERN.fullmatch(video_id):
        raise ValueError("URL is not a supported YouTube video URL.")
    return video_id


def canonical_youtube_url(video_id: str) -> str:
    if not VIDEO_ID_PATTERN.fullmatch(video_id):
        raise ValueError("Invalid YouTube video ID.")
    return f"https://www.youtube.com/watch?v={video_id}"


def canonicalize_curated_video_url(url: str) -> str:
    video_id = extract_youtube_video_id(url)
    if video_id not in CURATED_VIDEOS:
        raise ValueError(
            f"Video {video_id} is not in the configured OdinForce pilot catalog."
        )
    return canonical_youtube_url(video_id)


def validate_curated_video_page_url(base_uri: str | None, page_url: str) -> str:
    if not base_uri:
        raise ValueError("Video source has no configured YouTube URL.")
    base_url = canonicalize_curated_video_url(base_uri)
    candidate_url = canonicalize_curated_video_url(page_url)
    if candidate_url != base_url:
        raise ValueError("Video ingestion job URL does not match its configured source.")
    return candidate_url


def get_curated_video(url: str) -> CuratedVideo:
    video_id = extract_youtube_video_id(url)
    try:
        return CURATED_VIDEOS[video_id]
    except KeyError as exc:
        raise ValueError(
            f"Video {video_id} is not in the configured OdinForce pilot catalog."
        ) from exc


def video_asset_path(video: CuratedVideo) -> Path:
    asset_dir = (BASE_DIR / "data" / "video_assets").resolve()
    path = (asset_dir / video.filename).resolve()
    if asset_dir not in path.parents:
        raise ValueError("Configured video asset path escapes the asset directory.")
    return path


def transcript_cache_path(video_id: str) -> Path:
    if video_id not in CURATED_VIDEOS:
        raise ValueError("Video is not in the curated pilot catalog.")
    return BASE_DIR / "data" / "processed" / "video_transcripts" / f"{video_id}.json"


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _parse_timestamp(value: str) -> float | None:
    value = value.strip()
    if not re.fullmatch(r"\d{1,3}:\d{2}(?::\d{2})?(?:[,.]\d{1,3})?", value):
        return None

    normalized = value.replace(",", ".")
    pieces = normalized.split(":")
    tail = float(pieces[-1])
    if len(pieces) == 2:  # M:SS
        return int(pieces[0]) * 60 + tail
    if len(pieces) == 3:  # H:MM:SS
        return int(pieces[0]) * 3600 + int(pieces[1]) * 60 + tail
    return None


def parse_youtube_transcript(text: str) -> list[TranscriptSegment]:
    """Parse timestamped YouTube transcript text, dropping duplicate labels."""
    raw_segments: list[tuple[float, str]] = []
    current_start: float | None = None
    current_lines: list[str] = []

    def flush() -> None:
        nonlocal current_lines, current_start
        if current_start is None:
            return
        body = " ".join(line.strip() for line in current_lines if line.strip())
        body = re.sub(r"\s+", " ", body).strip()
        if body:
            raw_segments.append((current_start, body))
        current_lines = []

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        timestamp = _parse_timestamp(line)
        if timestamp is not None:
            flush()
            current_start = timestamp
            continue

        if current_start is None:
            continue
        if HUMAN_TIMESTAMP_PATTERN.fullmatch(line) or CHAPTER_PATTERN.match(line):
            continue
        current_lines.append(line)

    flush()

    result: list[TranscriptSegment] = []
    for index, (start, body) in enumerate(raw_segments):
        next_start = (
            raw_segments[index + 1][0]
            if index + 1 < len(raw_segments)
            else None
        )
        result.append(TranscriptSegment(start, next_start, body))
    return result


def chunk_transcript_segments(
    segments: list[TranscriptSegment],
    max_words: int = 160,
) -> list[VideoChunk]:
    """Group contiguous timestamped transcript segments without losing times."""
    if max_words <= 0:
        raise ValueError("max_words must be greater than zero")

    usable = [segment for segment in segments if segment.text.strip()]
    chunks: list[VideoChunk] = []
    current: list[TranscriptSegment] = []
    current_words = 0

    def flush(next_start: float | None = None) -> None:
        nonlocal current, current_words
        if not current:
            return
        final_end = current[-1].end_seconds
        if final_end is None:
            final_end = next_start
        chunks.append(
            VideoChunk(
                text=" ".join(item.text.strip() for item in current).strip(),
                start_seconds=current[0].start_seconds,
                end_seconds=final_end,
            )
        )
        current = []
        current_words = 0

    for segment in usable:
        word_count = len(segment.text.split())
        if current and current_words + word_count > max_words:
            flush(next_start=segment.start_seconds)
        current.append(segment)
        current_words += word_count

    flush()
    return chunks


def transcribe_audio_cached(
    audio_path: Path,
    cache_path: Path,
    model_size: str,
) -> tuple[list[TranscriptSegment], str, str]:
    """Transcribe once, caching timestamped segments and the input checksum."""
    checksum = file_sha256(audio_path)
    if cache_path.is_file():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if (
                cached.get("audio_checksum") == checksum
                and cached.get("model_size") == model_size
                and cached.get("segments")
            ):
                segments = [TranscriptSegment(**item) for item in cached["segments"]]
                return segments, cached.get("language", "en"), checksum
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            # A partial or obsolete cache is safe to regenerate.
            pass

    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError(
            "Video transcription requires the optional dependency. "
            "Install it with: uv sync --project backend --extra video"
        ) from exc

    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    whisper_segments, info = model.transcribe(
        str(audio_path),
        beam_size=5,
        vad_filter=True,
        condition_on_previous_text=False,
    )

    # faster-whisper returns a lazy generator; iterating it completes inference.
    segments = [
        TranscriptSegment(
            start_seconds=float(segment.start),
            end_seconds=float(segment.end),
            text=segment.text.strip(),
        )
        for segment in whisper_segments
        if segment.text.strip()
    ]
    if not segments:
        raise ValueError(f"No speech segments were detected in {audio_path.name}.")

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_data = {
        "audio_checksum": checksum,
        "model_size": model_size,
        "language": info.language or "en",
        "segments": [asdict(segment) for segment in segments],
    }
    temporary_path = cache_path.with_suffix(cache_path.suffix + ".tmp")
    temporary_path.write_text(
        json.dumps(cache_data, ensure_ascii=False),
        encoding="utf-8",
    )
    temporary_path.replace(cache_path)
    return segments, info.language or "en", checksum
'''

NEW_FILES["backend/alembic/versions/d6c8a4b0f921_add_video_chunk_timestamps.py"] = r'''"""add video chunk timestamps

Revision ID: d6c8a4b0f921
Revises: 4cda322a4591
Create Date: 2026-12-28
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d6c8a4b0f921"
down_revision: Union[str, Sequence[str], None] = "4cda322a4591"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("document_chunks", sa.Column("start_seconds", sa.Float(), nullable=True))
    op.add_column("document_chunks", sa.Column("end_seconds", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("document_chunks", "end_seconds")
    op.drop_column("document_chunks", "start_seconds")
'''

# Append a video document ingestion function after the existing document services.
NEW_FILES["backend/src/backend/services/video_document_ingestion.py"] = r'''"""Video transcript ingestion using the shared document/vector indexing path."""

import asyncio
import hashlib

from sqlalchemy.ext.asyncio import AsyncSession
from qdrant_client import AsyncQdrantClient

from backend.config import get_settings
from backend.models.source import Source
from backend.ingestion.embeddings import EmbeddingService
from backend.ingestion.video import (
    chunk_transcript_segments,
    get_curated_video,
    parse_youtube_transcript,
    transcript_cache_path,
    transcribe_audio_cached,
    video_asset_path,
    canonical_youtube_url,
)
from backend.services.documents import _ingest_prepared_document


VIDEO_CHUNK_MAX_WORDS = 160
VIDEO_CHUNKING_VERSION = "timestamped-transcript-v1"


async def ingest_video_document(
    db: AsyncSession,
    qdrant: AsyncQdrantClient,
    source: Source,
    page_url: str,
    embedding_service: EmbeddingService,
) -> dict:
    video = get_curated_video(page_url)
    asset_path = video_asset_path(video)
    if not asset_path.is_file():
        raise FileNotFoundError(
            f"Expected local video asset was not found: {asset_path}. "
            "Place the curated transcript/audio file in data/video_assets/."
        )

    language = "en"
    if video.asset_kind == "transcript":
        transcript_text = asset_path.read_text(encoding="utf-8-sig")
        segments = parse_youtube_transcript(transcript_text)
        asset_checksum = hashlib.sha256(transcript_text.encode("utf-8")).hexdigest()
        content_type = "text/plain"
    else:
        settings = get_settings()
        segments, language, asset_checksum = await asyncio.to_thread(
            transcribe_audio_cached,
            asset_path,
            transcript_cache_path(video.video_id),
            settings.VIDEO_WHISPER_MODEL_SIZE,
        )
        content_type = "audio/wav"

    video_chunks = chunk_transcript_segments(
        segments,
        max_words=VIDEO_CHUNK_MAX_WORDS,
    )
    if not video_chunks:
        raise ValueError(f"No timestamped transcript text found for {video.video_id}.")

    source_uri = canonical_youtube_url(video.video_id)
    checksum_material = "\n".join([
        asset_checksum,
        VIDEO_CHUNKING_VERSION,
        str(VIDEO_CHUNK_MAX_WORDS),
        get_settings().VIDEO_WHISPER_MODEL_SIZE if video.asset_kind == "audio" else "youtube-transcript",
    ])
    checksum = hashlib.sha256(checksum_material.encode("utf-8")).hexdigest()

    chunks = [chunk.text for chunk in video_chunks]
    chunk_metadata = []
    for chunk in video_chunks:
        metadata = {
            "start_seconds": chunk.start_seconds,
            "end_seconds": chunk.end_seconds,
        }
        chunk_metadata.append(metadata)

    return await _ingest_prepared_document(
        db=db,
        qdrant=qdrant,
        source=source,
        embedding_service=embedding_service,
        title=source.name,
        description=source.description,
        language=language,
        source_uri=source_uri,
        media_type="video",
        content_type=content_type,
        checksum=checksum,
        chunks=chunks,
        chunk_metadata=chunk_metadata,
        original_filename=asset_path.name,
    )
'''

# Add the video service import to the existing documents service after all edits.
# Kept as a separate module to avoid making the ordinary web-document module
# responsible for Whisper/model loading.
add_edit(
    "backend/src/backend/worker/processor.py",
    "from backend.services.documents import (\n    ingest_mediawiki_document,\n    ingest_video_document,\n    ingest_web_document,\n)\n",
    "from backend.services.documents import (\n    ingest_mediawiki_document,\n    ingest_web_document,\n)\nfrom backend.services.video_document_ingestion import ingest_video_document\n",
)

# Test changes and additions.
add_edit(
    "backend/tests/test_source_ingestion.py",
    '        source_type="video",\n        base_uri="https://example.com",',
    '        source_type="podcast",\n        base_uri="https://example.com",',
)

NEW_FILES["backend/tests/test_video_ingestion.py"] = r'''import pytest

from backend.ingestion.video import (
    canonicalize_curated_video_url,
    chunk_transcript_segments,
    extract_youtube_video_id,
    parse_youtube_transcript,
    validate_curated_video_page_url,
)


def test_extracts_video_ids_from_both_youtube_url_forms():
    assert extract_youtube_video_id("https://youtu.be/8bxGzVuW-BM?si=abc") == "8bxGzVuW-BM"
    assert extract_youtube_video_id("https://www.youtube.com/watch?v=TO-HKBCBXUk") == "TO-HKBCBXUk"


def test_only_the_two_curated_video_ids_are_accepted():
    assert canonicalize_curated_video_url("https://youtu.be/8bxGzVuW-BM") == (
        "https://www.youtube.com/watch?v=8bxGzVuW-BM"
    )
    with pytest.raises(ValueError, match="not in the configured"):
        canonicalize_curated_video_url("https://youtu.be/abcdefghijk")
    with pytest.raises(ValueError, match="supported YouTube"):
        extract_youtube_video_id("https://example.com/watch?v=8bxGzVuW-BM")


def test_video_page_job_must_match_configured_source():
    configured = "https://youtu.be/8bxGzVuW-BM?si=tracking"
    matching = "https://www.youtube.com/watch?v=8bxGzVuW-BM"
    assert validate_curated_video_page_url(configured, matching) == matching
    with pytest.raises(ValueError, match="does not match"):
        validate_curated_video_page_url(
            configured,
            "https://www.youtube.com/watch?v=TO-HKBCBXUk",
        )


def test_youtube_transcript_parser_removes_duplicate_time_labels_and_chapters():
    transcript = """0:00
0 seconds
The Avengers are a team of superheroes.
0:09
9 seconds
They first appeared in a comic book.
0:14
14 seconds
Chapter 2: X-Men
The X-Men are mutant superheroes.
"""
    segments = parse_youtube_transcript(transcript)

    assert len(segments) == 3
    assert segments[0].start_seconds == 0
    assert segments[0].end_seconds == 9
    assert segments[0].text == "The Avengers are a team of superheroes."
    assert "9 seconds" not in segments[1].text
    assert "Chapter 2" not in segments[2].text
    assert segments[2].text == "The X-Men are mutant superheroes."


def test_transcript_chunking_preserves_start_and_end_times():
    transcript = """0:00
0 seconds
one two three four
0:09
9 seconds
five six seven eight
0:18
18 seconds
nine ten eleven twelve
"""
    segments = parse_youtube_transcript(transcript)
    chunks = chunk_transcript_segments(segments, max_words=5)

    assert len(chunks) == 3
    assert chunks[0].start_seconds == 0
    assert chunks[0].end_seconds == 9
    assert chunks[1].start_seconds == 9
    assert chunks[1].end_seconds == 18
    assert chunks[2].start_seconds == 18
    assert chunks[2].end_seconds is None



def test_video_source_enqueues_only_its_single_curated_url(monkeypatch):
    import asyncio
    from uuid import uuid4

    from backend.models.source import Source
    from backend.services.source_ingestion import ingest_source

    calls = {}

    async def fake_enqueue_page_jobs(session, source_id, page_urls):
        calls["session"] = session
        calls["source_id"] = source_id
        calls["page_urls"] = page_urls
        return 1

    monkeypatch.setattr(
        "backend.services.source_ingestion.enqueue_page_jobs",
        fake_enqueue_page_jobs,
    )
    source = Source(
        id=uuid4(),
        name="Marvel pilot video",
        source_type="video",
        base_uri="https://youtu.be/8bxGzVuW-BM?si=tracking",
        is_active=True,
    )
    db = object()

    result = asyncio.run(
        ingest_source(db, object(), source, object())
    )

    assert result[0]["urls_discovered"] == 1
    assert calls["session"] is db
    assert calls["source_id"] == source.id
    assert calls["page_urls"] == [
        "https://www.youtube.com/watch?v=8bxGzVuW-BM"
    ]


def test_video_page_worker_dispatches_to_video_ingestion(monkeypatch):
    import asyncio
    from uuid import uuid4

    from backend.models.ingestion_job import IngestionJob, IngestionJobType
    from backend.models.source import Source
    from backend.worker.processor import execute_job

    source_id = uuid4()
    job_id = uuid4()
    source = Source(
        id=source_id,
        name="DC pilot video",
        source_type="video",
        base_uri="https://youtu.be/TO-HKBCBXUk",
        is_active=True,
    )
    job = IngestionJob(
        id=job_id,
        source_id=source_id,
        job_type=IngestionJobType.PAGE.value,
        target_url="https://www.youtube.com/watch?v=TO-HKBCBXUk",
        status="running",
    )
    calls = {}

    def fake_validate(base_uri, page_url):
        calls["base_uri"] = base_uri
        calls["page_url"] = page_url
        return page_url

    async def fake_ingest(**kwargs):
        calls.update(kwargs)
        return {"status": "indexed", "chunks_indexed": 7}

    monkeypatch.setattr(
        "backend.worker.processor.validate_curated_video_page_url",
        fake_validate,
    )
    monkeypatch.setattr(
        "backend.worker.processor.ingest_video_document",
        fake_ingest,
    )

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, model, record_id):
            if model is IngestionJob:
                return job
            if model is Source:
                return source
            return None

    results = asyncio.run(
        execute_job(
            job_id=job_id,
            session_factory=Session,
            qdrant=object(),
            embedding_service=object(),
        )
    )

    assert results == [{"status": "indexed", "chunks_indexed": 7}]
    assert calls["source"] is source
    assert calls["page_url"] == job.target_url
'''

# Add the new ingestion implementation to services/documents.py via a small
# import-safe wrapper at the end. This resolves the circular dependency because
# the wrapper is imported by the worker only after module initialization.
add_edit(
    "backend/src/backend/worker/processor.py",
    "from backend.services.video_document_ingestion import ingest_video_document\n",
    "from backend.services.video_document_ingestion import ingest_video_document\n",
)

# Verify all replacement targets against the checked-out files before writing.
planned: dict[Path, str] = {}
for relative, old, new in EDITS:
    path = ROOT / relative
    if not path.is_file():
        raise SystemExit(f"Required file not found: {relative}")
    content = planned.get(path, path.read_text(encoding="utf-8-sig"))
    count = content.count(old)
    if count != 1:
        raise SystemExit(
            f"Expected exactly one match in {relative}, found {count}. "
            "No files have been changed."
        )
    planned[path] = content.replace(old, new, 1)

# Route the video worker to its dedicated ingestion module.
processor_path = ROOT / "backend/src/backend/worker/processor.py"
processor_content = planned[processor_path]
old_call = "                result = await ingest_video_document(\n"
if processor_content.count(old_call) != 1:
    raise SystemExit("Could not verify the video worker dispatch. No files changed.")
# The import is already included in EDITS; no further transform is needed.

# The existing documents module needs only the new optional metadata forwarding;
# the dedicated implementation imports _ingest_prepared_document directly.

# Verify all new-file destinations are either absent or identical, then write.
for relative, content in NEW_FILES.items():
    path = ROOT / relative
    if path.exists() and path.read_text(encoding="utf-8") != content:
        raise SystemExit(
            f"New-file destination already exists with different content: {relative}. "
            "No files have been changed."
        )

import argparse

parser = argparse.ArgumentParser(description="Apply the OdinForce curated-video ingestion patch.")
parser.add_argument("--dry-run", action="store_true", help="Validate all expected source snippets without writing files.")
args = parser.parse_args()

if args.dry_run:
    print(f"Dry run successful: {len(EDITS)} verified edits and {len(NEW_FILES)} new files are ready.")
    raise SystemExit(0)

for path, content in planned.items():
    path.write_text(content, encoding="utf-8")

for relative, content in NEW_FILES.items():
    path = ROOT / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(content, encoding="utf-8")

print(f"Applied {len(EDITS)} verified edits and created {len(NEW_FILES)} files.")
print("No existing database rows, volumes, or indexed documents were modified.")
