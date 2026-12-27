import asyncio

import httpx
import pytest

from backend.ingestion.sources.web import (
    WebFetchError,
    RobotsDisallowedError,
    fetch_web_page,
)


BASE_URL = "https://www.marvel.com"
PAGE_URL = f"{BASE_URL}/characters/spider-man"


def run_fetch(handler, **kwargs):
    transport = httpx.MockTransport(handler)

    return asyncio.run(
        fetch_web_page(
            PAGE_URL,
            transport=transport,
            **kwargs,
        )
    )


def test_fetches_html_page():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                text="User-agent: *\nAllow: /\n",
            )

        return httpx.Response(
            200,
            headers={"content-type": "text/html; charset=utf-8"},
            text="<html><body><h1>Spider-Man</h1></body></html>",
        )

    result = run_fetch(handler)

    assert result.requested_url == PAGE_URL
    assert result.final_url == PAGE_URL
    assert result.status_code == 200
    assert result.content_type == "text/html"
    assert "Spider-Man" in result.html


def test_respects_robots_txt():
    page_requested = False

    def handler(request):
        nonlocal page_requested

        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                text="User-agent: *\nDisallow: /characters/\n",
            )

        page_requested = True
        return httpx.Response(200, text="<html></html>")

    with pytest.raises(RobotsDisallowedError):
        run_fetch(handler)

    assert page_requested is False


def test_follows_same_host_redirect():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                text="User-agent: *\nAllow: /\n",
            )

        if request.url.path == "/characters/spider-man":
            return httpx.Response(
                302,
                headers={"location": "/characters/spider-man-profile"},
            )

        if request.url.path == "/characters/spider-man-profile":
            return httpx.Response(
                200,
                headers={"content-type": "text/html"},
                text="<html><body>Spider-Man profile</body></html>",
            )

        return httpx.Response(404)

    result = run_fetch(handler)

    assert result.final_url.endswith("spider-man-profile")
    assert "Spider-Man profile" in result.html


def test_rejects_cross_host_redirect():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                text="User-agent: *\nAllow: /\n",
            )

        return httpx.Response(
            302,
            headers={"location": "https://example.com/page"},
        )

    with pytest.raises(WebFetchError, match="unapproved hostname"):
        run_fetch(handler)


def test_rejects_oversized_response():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                text="User-agent: *\nAllow: /\n",
            )

        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            content=b"x" * 100,
        )

    with pytest.raises(WebFetchError, match="maximum response size"):
        run_fetch(handler, max_response_bytes=50)


def test_rejects_non_html_content():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                text="User-agent: *\nAllow: /\n",
            )

        return httpx.Response(
            200,
            headers={"content-type": "application/pdf"},
            content=b"not html",
        )

    with pytest.raises(WebFetchError, match="Unsupported content type"):
        run_fetch(handler)


def test_rejects_localhost():
    with pytest.raises(WebFetchError, match="Local network hostname"):
        asyncio.run(
            fetch_web_page("http://localhost:8000/")
        )


def test_rejects_invalid_url_scheme():
    with pytest.raises(WebFetchError, match="Unsupported URL scheme"):
        asyncio.run(
            fetch_web_page("ftp://www.marvel.com/page")
        )


def test_allows_missing_robots_txt():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)

        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text="<html><body>Marvel content</body></html>",
        )

    result = run_fetch(handler)

    assert "Marvel content" in result.html


def test_rejects_http_downgrade():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                text="User-agent: *\nAllow: /\n",
            )

        return httpx.Response(
            302,
            headers={
                "location": "http://www.marvel.com/profile",
            },
        )

    with pytest.raises(WebFetchError, match="HTTPS-to-HTTP"):
        run_fetch(handler)


def test_rejects_redirect_loop_after_limit():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                text="User-agent: *\nAllow: /\n",
            )

        return httpx.Response(
            302,
            headers={"location": PAGE_URL},
        )

    with pytest.raises(WebFetchError, match="Maximum redirect"):
        run_fetch(handler, max_redirects=2)
