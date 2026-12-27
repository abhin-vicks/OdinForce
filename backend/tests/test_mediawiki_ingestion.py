import asyncio

from datetime import datetime, timezone
from types import SimpleNamespace

from backend.ingestion.extractors.web import ExtractedWebPage
from backend.ingestion.sources.mediawiki import MediaWikiPage
from backend.services.documents import ingest_mediawiki_document


def test_mediawiki_ingestion_preserves_metadata(monkeypatch):
    wiki_page = MediaWikiPage(
        title="Spider-Man",
        canonical_url="https://en.wikipedia.org/wiki/Spider-Man",
        html="<html><body><p>Spider-Man</p></body></html>",
        description="Marvel superhero",
        language="en",
        license_name="CC BY-SA 4.0",
        license_url="https://creativecommons.org/licenses/by-sa/4.0/",
        revision_id=123456,
        revision_timestamp=datetime(
            2026, 12, 27, 10, 0, tzinfo=timezone.utc
        ),
    )

    extracted_page = ExtractedWebPage(
        title="Spider-Man",
        canonical_url=wiki_page.canonical_url,
        description="Marvel superhero",
        language="en",
        text=(
            "# Spider-Man\n\n"
            "Peter Parker is Spider-Man.\n\n"
            "## Origin\n\n"
            "He was bitten by a radioactive spider."
        ),
    )

    async def fake_fetch_mediawiki_page(page_url):
        assert page_url == wiki_page.canonical_url
        return wiki_page

    async def fake_persist(**kwargs):
        return {
            "status": "indexed",
            "chunks_indexed": len(kwargs["chunks"]),
        } | {
            "license_name": kwargs["license_name"],
            "revision_id": kwargs["external_revision_id"],
            "attribution": kwargs["attribution"],
        }

    monkeypatch.setattr(
        "backend.services.documents.fetch_mediawiki_page",
        fake_fetch_mediawiki_page,
    )

    monkeypatch.setattr(
        "backend.services.documents.extract_web_content",
        lambda **kwargs: extracted_page,
    )

    monkeypatch.setattr(
        "backend.services.documents._ingest_prepared_document",
        fake_persist,
    )

    result = asyncio.run(
        ingest_mediawiki_document(
            db=object(),
            qdrant=object(),
            source=SimpleNamespace(source_type="mediawiki"),
            page_url=wiki_page.canonical_url,
            embedding_service=object(),
        )
    )

    assert result["status"] == "indexed"
    assert result["license_name"] == "CC BY-SA 4.0"
    assert result["revision_id"] == 123456
    assert "Wikipedia contributors" in result["attribution"]