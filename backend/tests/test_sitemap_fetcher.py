import asyncio

import httpx
import pytest

from backend.ingestion.sources.sitemap import (
    SitemapError,
    discover_sitemap_urls,
)


BASE_URL = "https://www.dc.com/characters/batman"


def run_discovery(handler):
    return asyncio.run(
        discover_sitemap_urls(
            BASE_URL,
            allowed_path_prefixes=("/characters/",),
            transport=httpx.MockTransport(handler),
        )
    )


def test_discovers_urls_from_robots_sitemap():
    sitemap = """<?xml version="1.0"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
        <url><loc>https://www.dc.com/characters/batman</loc></url>
        <url><loc>https://www.dc.com/characters/superman</loc></url>
        <url><loc>https://www.dc.com/search?q=batman</loc></url>
        <url><loc>https://example.com/characters/flash</loc></url>
    </urlset>
    """

    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                text=(
                    "User-agent: *\n"
                    "Disallow: /search\n"
                    "Sitemap: https://www.dc.com/merged.sitemap.dc.xml\n"
                ),
            )

        if request.url.path == "/merged.sitemap.dc.xml":
            return httpx.Response(
                200,
                headers={"content-type": "application/xml"},
                text=sitemap,
            )

        return httpx.Response(404)

    result = run_discovery(handler)

    assert result == [
        "https://www.dc.com/characters/batman",
        "https://www.dc.com/characters/superman",
    ]


def test_discovers_nested_sitemap_index():
    index = """<sitemapindex>
        <sitemap>
            <loc>https://www.dc.com/characters.xml</loc>
        </sitemap>
    </sitemapindex>"""

    child = """<urlset>
        <url>
            <loc>https://www.dc.com/characters/batman</loc>
        </url>
    </urlset>"""

    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                text=(
                    "User-agent: *\n"
                    "Allow: /\n"
                    "Sitemap: https://www.dc.com/sitemap-index.xml\n"
                ),
            )

        if request.url.path == "/sitemap-index.xml":
            return httpx.Response(
                200,
                headers={"content-type": "application/xml"},
                text=index,
            )

        if request.url.path == "/characters.xml":
            return httpx.Response(
                200,
                headers={"content-type": "application/xml"},
                text=child,
            )

        return httpx.Response(404)

    result = run_discovery(handler)

    assert result == ["https://www.dc.com/characters/batman"]


def test_uses_default_sitemap_when_robots_has_no_sitemap_directive():
    sitemap = """<urlset>
        <url>
            <loc>https://www.dc.com/characters/batman</loc>
        </url>
    </urlset>"""

    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                text="User-agent: *\nAllow: /\n",
            )

        if request.url.path == "/sitemap.xml":
            return httpx.Response(
                200,
                headers={"content-type": "application/xml"},
                text=sitemap,
            )

        return httpx.Response(404)

    result = run_discovery(handler)

    assert result == ["https://www.dc.com/characters/batman"]


def test_fails_closed_when_robots_cannot_be_verified():
    def handler(request):
        return httpx.Response(403)

    with pytest.raises(SitemapError, match="Could not verify robots.txt"):
        run_discovery(handler)


def test_rejects_cross_origin_sitemap():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                text=(
                    "User-agent: *\n"
                    "Allow: /\n"
                    "Sitemap: https://evil.example/sitemap.xml\n"
                ),
            )

        return httpx.Response(404)

    result = run_discovery(handler)

    assert result == []