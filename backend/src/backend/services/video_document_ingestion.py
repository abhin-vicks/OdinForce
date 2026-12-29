"""Video transcript ingestion using the shared document/vector indexing path."""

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
        source_discovery_uri=page_url,
        media_type="video",
        content_type=content_type,
        checksum=checksum,
        chunks=chunks,
        chunk_metadata=chunk_metadata,
        original_filename=asset_path.name,
    )
