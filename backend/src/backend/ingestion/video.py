from __future__ import annotations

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
