import pytest

from backend.ingestion.sources.sitemap import (
    SitemapError,
    filter_sitemap_urls,
    parse_sitemap,
)


def test_parses_sitemap_urlset():
    content = """<?xml version="1.0"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
        <url>
            <loc>https://www.dc.com/characters/batman</loc>
        </url>
        <url>
            <loc>https://www.dc.com/characters/superman</loc>
        </url>
    </urlset>
    """

    result = parse_sitemap(content)

    assert result.sitemap_type == "urlset"
    assert len(result.locations) == 2
    assert result.locations[0] == "https://www.dc.com/characters/batman"


def test_parses_sitemap_index():
    content = """<?xml version="1.0"?>
    <sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
        <sitemap>
            <loc>https://www.dc.com/characters.sitemap.xml</loc>
        </sitemap>
        <sitemap>
            <loc>https://www.dc.com/comics.sitemap.xml</loc>
        </sitemap>
    </sitemapindex>
    """

    result = parse_sitemap(content)

    assert result.sitemap_type == "sitemapindex"
    assert len(result.locations) == 2


def test_rejects_invalid_xml():
    with pytest.raises(SitemapError, match="Invalid sitemap XML"):
        parse_sitemap("<urlset><invalid></urlset>")


def test_rejects_unsupported_root():
    with pytest.raises(SitemapError, match="Unsupported sitemap root"):
        parse_sitemap("<html></html>")


def test_rejects_entity_declarations():
    content = """<!DOCTYPE foo [<!ENTITY xxe "test">]>
    <urlset></urlset>
    """

    with pytest.raises(SitemapError, match="entity declarations"):
        parse_sitemap(content)


def test_filters_urls_by_domain_and_path():
    locations = [
        "https://www.dc.com/characters/batman",
        "https://www.dc.com/characters/superman",
        "https://www.dc.com/comics/batman",
        "https://example.com/characters/batman",
    ]

    result = filter_sitemap_urls(
        locations,
        base_url="https://www.dc.com",
        allowed_path_prefixes=("/characters/",),
    )

    assert result == [
        "https://www.dc.com/characters/batman",
        "https://www.dc.com/characters/superman",
    ]


def test_rejects_http_downgrade():
    locations = [
        "http://www.dc.com/characters/batman",
    ]

    result = filter_sitemap_urls(
        locations,
        base_url="https://www.dc.com",
    )

    assert result == []


def test_removes_fragments_and_duplicates():
    locations = [
        "https://www.dc.com/characters/batman#origin",
        "https://www.dc.com/characters/batman#powers",
        "https://www.dc.com/characters/superman",
    ]

    result = filter_sitemap_urls(
        locations,
        base_url="https://www.dc.com",
    )

    assert result == [
        "https://www.dc.com/characters/batman",
        "https://www.dc.com/characters/superman",
    ]


def test_resolves_relative_urls():
    locations = [
        "/characters/batman",
        "/characters/superman",
    ]

    result = filter_sitemap_urls(
        locations,
        base_url="https://www.dc.com",
    )

    assert len(result) == 2
    assert result[0] == "https://www.dc.com/characters/batman"


def test_rejects_invalid_max_urls():
    with pytest.raises(ValueError, match="max_urls"):
        filter_sitemap_urls(
            [],
            base_url="https://www.dc.com",
            max_urls=0,
        )


def test_enforces_max_url_limit():
    locations = [
        "https://www.dc.com/characters/batman",
        "https://www.dc.com/characters/superman",
    ]

    with pytest.raises(SitemapError, match="exceeds configured limit"):
        filter_sitemap_urls(
            locations,
            base_url="https://www.dc.com",
            max_urls=1,
        )
