import asyncio

import pytest

from backend.models.source import Source
from backend.services.source_ingestion import (
    ingest_source,
    validate_source_page_url,
    website_path_prefixes,
)


def test_website_source_discovers_and_enqueues_pages(monkeypatch):
    calls = {}

    page_urls = [
        "https://www.dc.com/characters/batman",
        "https://www.dc.com/characters/superman",
    ]

    async def fake_discover_sitemap_urls(
        *,
        base_url,
        allowed_path_prefixes,
    ):
        calls["base_url"] = base_url
        calls["allowed_path_prefixes"] = allowed_path_prefixes
        return page_urls

    async def fake_enqueue_page_jobs(
        session,
        source_id,
        page_urls,
    ):
        calls["session"] = session
        calls["source_id"] = source_id
        calls["page_urls"] = page_urls
        return 2

    monkeypatch.setattr(
        "backend.services.source_ingestion.discover_sitemap_urls",
        fake_discover_sitemap_urls,
    )

    monkeypatch.setattr(
        "backend.services.source_ingestion.enqueue_page_jobs",
        fake_enqueue_page_jobs,
    )

    source = Source(
        id=__import__("uuid").uuid4(),
        name="DC Characters Test",
        source_type="website",
        base_uri="https://www.dc.com/characters/batman",
        is_active=True,
    )

    db = object()

    results = asyncio.run(
        ingest_source(
            db=db,
            qdrant=object(),
            source=source,
            embedding_service=object(),
        )
    )

    assert results == [
        {
            "status": "discovered",
            "urls_discovered": 2,
            "jobs_created": 2,
            "already_queued": 0,
            "discovery_complete": True,
        }
    ]

    assert calls["base_url"] == source.base_uri
    assert calls["allowed_path_prefixes"] == ("/characters/",)
    assert calls["session"] is db
    assert calls["source_id"] == source.id
    assert calls["page_urls"] == page_urls


def test_website_path_prefixes_for_root_url():
    assert website_path_prefixes("https://www.dc.com") == ()


def test_website_path_prefixes_for_character_page():
    assert website_path_prefixes(
        "https://www.dc.com/characters/batman"
    ) == ("/characters/",)


def test_validates_page_url_for_source():
    source = Source(
        name="DC Characters",
        source_type="website",
        base_uri="https://www.dc.com/characters/batman",
        is_active=True,
    )

    result = validate_source_page_url(
        source,
        "https://www.dc.com/characters/superman",
    )

    assert result == "https://www.dc.com/characters/superman"


def test_rejects_page_url_from_another_domain():
    source = Source(
        name="DC Characters",
        source_type="website",
        base_uri="https://www.dc.com/characters/batman",
        is_active=True,
    )

    with pytest.raises(ValueError, match="outside the configured source scope"):
        validate_source_page_url(
            source,
            "https://example.com/characters/batman",
        )


def test_rejects_page_url_outside_configured_path():
    source = Source(
        name="DC Characters",
        source_type="website",
        base_uri="https://www.dc.com/characters/batman",
        is_active=True,
    )

    with pytest.raises(ValueError, match="outside the configured source scope"):
        validate_source_page_url(
            source,
            "https://www.dc.com/comics/batman",
        )


def test_inactive_source_is_rejected():
    source = Source(
        name="Inactive Website",
        source_type="website",
        base_uri="https://www.dc.com",
        is_active=False,
    )

    with pytest.raises(ValueError, match="Source is inactive"):
        asyncio.run(
            ingest_source(
                db=object(),
                qdrant=object(),
                source=source,
                embedding_service=object(),
            )
        )


def test_source_without_base_uri_is_rejected():
    source = Source(
        name="Website Without URI",
        source_type="website",
        base_uri=None,
        is_active=True,
    )

    with pytest.raises(
        ValueError,
        match="Source has no configured location",
    ):
        asyncio.run(
            ingest_source(
                db=object(),
                qdrant=object(),
                source=source,
                embedding_service=object(),
            )
        )


def test_unsupported_source_type_is_rejected():
    source = Source(
        name="Unsupported Source",
        source_type="podcast",
        base_uri="https://example.com",
        is_active=True,
    )

    with pytest.raises(
        ValueError,
        match="Unsupported source type",
    ):
        asyncio.run(
            ingest_source(
                db=object(),
                qdrant=object(),
                source=source,
                embedding_service=object(),
            )
        )

def test_mediawiki_source_discovers_and_enqueues_pages(monkeypatch):
    calls = {}

    urls = [
        "https://en.wikipedia.org/wiki/Spider-Man",
        "https://en.wikipedia.org/wiki/Iron_Man",
    ]

    async def fake_discover(category_url, max_pages, include_metadata=False):
        calls["category_url"] = category_url
        calls["max_pages"] = max_pages
        if include_metadata:
            from backend.ingestion.sources.mediawiki import MediaWikiDiscoveryResult
            return MediaWikiDiscoveryResult(urls=urls, complete=True)
        return urls

    async def fake_enqueue(session, source_id, page_urls):
        calls["source_id"] = source_id
        calls["page_urls"] = page_urls
        return 2

    monkeypatch.setattr(
        "backend.services.source_ingestion.discover_mediawiki_page_urls",
        fake_discover,
    )

    monkeypatch.setattr(
        "backend.services.source_ingestion.enqueue_page_jobs",
        fake_enqueue,
    )

    source = Source(
        id=__import__("uuid").uuid4(),
        name="Wikipedia - Marvel Characters",
        source_type="mediawiki",
        base_uri=(
            "https://en.wikipedia.org/wiki/"
            "Category:Marvel_Comics_characters"
        ),
        is_active=True,
    )

    results = asyncio.run(
        ingest_source(
            db=object(),
            qdrant=object(),
            source=source,
            embedding_service=object(),
        )
    )

    assert results == [{
        "status": "discovered",
        "urls_discovered": 2,
        "jobs_created": 2,
        "already_queued": 0,
        "discovery_complete": True,
    }]

    assert calls["category_url"] == source.base_uri
    assert calls["page_urls"] == urls
    assert calls["source_id"] == source.id