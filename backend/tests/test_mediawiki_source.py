import asyncio

import httpx
import pytest

from backend.ingestion.sources.mediawiki import (
    MediaWikiError,
    discover_mediawiki_page_urls,
    fetch_mediawiki_page,
)


CATEGORY_URL = (
    "https://en.wikipedia.org/wiki/"
    "Category:Marvel_Comics_characters"
)


def test_discovers_articles_across_category_pages():
    def handler(request):
        assert request.headers["user-agent"].startswith("OdinForce/")

        continuation = request.url.params.get("cmcontinue")

        if continuation is None:
            return httpx.Response(
                200,
                json={
                    "query": {
                        "categorymembers": [
                            {"ns": 0, "title": "Spider-Man"},
                            {"ns": 0, "title": "Iron Man"},
                            {"ns": 14, "title": "Category:Marvel heroes"},
                        ]
                    },
                    "continue": {
                        "continue": "-||",
                        "cmcontinue": "next-page",
                    },
                },
            )

        return httpx.Response(
            200,
            json={
                "query": {
                    "categorymembers": [
                        {"ns": 0, "title": "Captain America"},
                        {"ns": 0, "title": "Spider-Man"},
                    ]
                }
            },
        )

    urls = asyncio.run(
        discover_mediawiki_page_urls(
            CATEGORY_URL,
            max_pages=10,
            transport=httpx.MockTransport(handler),
            request_interval=0,
        )
    )

    assert urls == [
        "https://en.wikipedia.org/wiki/Spider-Man",
        "https://en.wikipedia.org/wiki/Iron_Man",
        "https://en.wikipedia.org/wiki/Captain_America",
    ]


def test_respects_maximum_page_limit():
    def handler(request):
        return httpx.Response(
            200,
            json={
                "query": {
                    "categorymembers": [
                        {"ns": 0, "title": f"Character {i}"}
                        for i in range(10)
                    ]
                },
                "continue": {"cmcontinue": "next"},
            },
        )

    urls = asyncio.run(
        discover_mediawiki_page_urls(
            CATEGORY_URL,
            max_pages=3,
            transport=httpx.MockTransport(handler),
            request_interval=0,
        )
    )

    assert len(urls) == 3


def test_rejects_non_category_source_url():
    with pytest.raises(MediaWikiError, match="Category"):
        asyncio.run(
            discover_mediawiki_page_urls(
                "https://en.wikipedia.org/wiki/Spider-Man",
                request_interval=0,
            )
        )


def test_fetches_article_and_license_metadata():
    def handler(request):
        assert request.url.path == (
            "/w/rest.php/v1/page/Spider-Man/with_html"
        )

        return httpx.Response(
            200,
            json={
                "title": "Spider-Man",
                "key": "Spider-Man",
                "description": "Marvel superhero",
                "html": """
                    <html lang="en">
                      <body>
                        <main>
                          <h1>Spider-Man</h1>
                          <h2>Origin</h2>
                          <p>Peter Parker became Spider-Man.</p>
                        </main>
                      </body>
                    </html>
                """,
                "license": {
                    "title": "Creative Commons Attribution-Share Alike 4.0",
                    "url": "//creativecommons.org/licenses/by-sa/4.0/",
                },
                "latest": {
                    "id": 123456,
                    "timestamp": "2026-12-27T10:00:00Z",
                },
            },
        )

    page = asyncio.run(
        fetch_mediawiki_page(
            "https://en.wikipedia.org/wiki/Spider-Man",
            transport=httpx.MockTransport(handler),
            request_interval=0,
        )
    )

    assert page.title == "Spider-Man"
    assert page.canonical_url == (
        "https://en.wikipedia.org/wiki/Spider-Man"
    )
    assert page.revision_id == 123456
    assert page.license_name.startswith("Creative Commons")
    assert page.license_url == (
        "https://creativecommons.org/licenses/by-sa/4.0/"
    )
    assert "Peter Parker" in page.html


def test_rejects_page_without_license_metadata():
    def handler(request):
        return httpx.Response(
            200,
            json={
                "title": "Spider-Man",
                "key": "Spider-Man",
                "html": "<html><body><p>Content</p></body></html>",
                "latest": {
                    "id": 123456,
                    "timestamp": "2026-12-27T10:00:00Z",
                },
            },
        )

    with pytest.raises(MediaWikiError, match="license metadata"):
        asyncio.run(
            fetch_mediawiki_page(
                "https://en.wikipedia.org/wiki/Spider-Man",
                transport=httpx.MockTransport(handler),
                request_interval=0,
            )
        )

def test_follows_title_normalization_and_wiki_redirects():
    requests = []

    def handler(request):
        requests.append(str(request.url))

        if len(requests) == 1:
            return httpx.Response(
                301,
                headers={
                    "Location": (
                        "/w/rest.php/v1/page/Normalized/with_html"
                    )
                },
            )

        if len(requests) == 2:
            return httpx.Response(
                307,
                headers={
                    "Location": (
                        "/w/rest.php/v1/page/Spider-Man/with_html"
                    )
                },
            )

        return httpx.Response(
            200,
            json={
                "title": "Spider-Man",
                "key": "Spider-Man",
                "description": "Marvel superhero",
                "html": "<html><body><p>Spider-Man</p></body></html>",
                "license": {
                    "title": "CC BY-SA 4.0",
                    "url": "https://creativecommons.org/licenses/by-sa/4.0/",
                },
                "latest": {
                    "id": 123456,
                    "timestamp": "2026-12-27T10:00:00Z",
                },
            },
        )

    page = asyncio.run(
        fetch_mediawiki_page(
            "https://en.wikipedia.org/wiki/Some_Title",
            transport=httpx.MockTransport(handler),
            request_interval=0,
        )
    )

    assert len(requests) == 3
    assert page.title == "Spider-Man"
    assert page.revision_id == 123456


def test_rejects_cross_origin_redirect():
    def handler(request):
        return httpx.Response(
            301,
            headers={
                "Location": (
                    "https://evil.example/w/rest.php/v1/page/Spider-Man/with_html"
                )
            },
        )

    with pytest.raises(MediaWikiError, match="Cross-origin"):
        asyncio.run(
            fetch_mediawiki_page(
                "https://en.wikipedia.org/wiki/Spider-Man",
                transport=httpx.MockTransport(handler),
                request_interval=0,
            )
        )