import pytest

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
