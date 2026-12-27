import asyncio

from uuid import uuid4

from backend.models.ingestion_job import (
    IngestionJob,
    IngestionJobType,
)
from backend.models.source import Source
from backend.worker.processor import execute_job


class FakeSession:
    def __init__(self, job, source):
        self.job = job
        self.source = source

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    async def get(self, model, record_id):
        if model is IngestionJob:
            return self.job

        if model is Source:
            return self.source

        return None


def test_page_job_calls_web_document_ingestion(monkeypatch):
    source_id = uuid4()
    job_id = uuid4()

    source = Source(
        id=source_id,
        name="DC Characters",
        source_type="website",
        base_uri="https://www.dc.com/characters/batman",
        is_active=True,
    )

    job = IngestionJob(
        id=job_id,
        source_id=source_id,
        job_type=IngestionJobType.PAGE.value,
        target_url="https://www.dc.com/characters/superman",
        status="running",
    )

    calls = {}

    def fake_validate(source, page_url):
        calls["validated_url"] = page_url
        return page_url

    async def fake_ingest_web_document(**kwargs):
        calls.update(kwargs)
        return {
            "status": "indexed",
            "chunks_indexed": 4,
        }

    monkeypatch.setattr(
        "backend.worker.processor.validate_source_page_url",
        fake_validate,
    )

    monkeypatch.setattr(
        "backend.worker.processor.ingest_web_document",
        fake_ingest_web_document,
    )

    session = FakeSession(job, source)

    def session_factory():
        return session

    results = asyncio.run(
        execute_job(
            job_id=job_id,
            session_factory=session_factory,
            qdrant=object(),
            embedding_service=object(),
        )
    )

    assert results == [
        {
            "status": "indexed",
            "chunks_indexed": 4,
        }
    ]

    assert calls["validated_url"] == job.target_url
    assert calls["page_url"] == job.target_url
    assert calls["source"] is source

def test_mediawiki_page_job_calls_mediawiki_ingestion(monkeypatch):
    source_id = uuid4()
    job_id = uuid4()

    source = Source(
        id=source_id,
        name="Wikipedia - Marvel Characters",
        source_type="mediawiki",
        base_uri=(
            "https://en.wikipedia.org/wiki/"
            "Category:Marvel_Comics_characters"
        ),
        is_active=True,
    )

    job = IngestionJob(
        id=job_id,
        source_id=source_id,
        job_type=IngestionJobType.PAGE.value,
        target_url="https://en.wikipedia.org/wiki/Spider-Man",
        status="running",
    )

    calls = {}

    def fake_validate(source, page_url):
        return page_url

    async def fake_ingest_mediawiki_document(**kwargs):
        calls.update(kwargs)
        return {
            "status": "indexed",
            "chunks_indexed": 3,
        }

    monkeypatch.setattr(
        "backend.worker.processor.validate_source_page_url",
        fake_validate,
    )

    monkeypatch.setattr(
        "backend.worker.processor.ingest_mediawiki_document",
        fake_ingest_mediawiki_document,
    )

    session = FakeSession(job, source)

    results = asyncio.run(
        execute_job(
            job_id=job_id,
            session_factory=lambda: session,
            qdrant=object(),
            embedding_service=object(),
        )
    )

    assert results == [
        {
            "status": "indexed",
            "chunks_indexed": 3,
        }
    ]

    assert calls["source"] is source
    assert calls["page_url"] == job.target_url