
import asyncio
import time

from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote, unquote, urljoin, urlsplit

import httpx


USER_AGENT = (
    "OdinForce/0.1 "
    "(+https://github.com/abhin-vicks/OdinForce)"
)

MAX_DISCOVERED_PAGES = 100
REQUEST_TIMEOUT_SECONDS = 30.0
REQUEST_INTERVAL_SECONDS = 1.0

_REQUEST_LOCK = asyncio.Lock()
_LAST_REQUEST_AT = 0.0


class MediaWikiError(RuntimeError):
    """MediaWiki API or page retrieval failure."""


class MediaWikiPageNotFoundError(MediaWikiError):
    def __init__(self, status_code: int, url: str):
        self.status_code = status_code
        super().__init__(f"MediaWiki returned HTTP {status_code}: {url}")


@dataclass(frozen=True)
class MediaWikiDiscoveryResult:
    urls: list[str]
    complete: bool
    reason: str | None = None


@dataclass(frozen=True)
class MediaWikiPage:
    title: str
    canonical_url: str
    html: str
    description: str | None
    language: str
    license_name: str
    license_url: str
    revision_id: int
    revision_timestamp: datetime


def _origin(parts) -> str:
    if (
        parts.scheme.lower() != "https"
        or not parts.hostname
        or parts.username
        or parts.password
    ):
        raise MediaWikiError("A valid HTTPS MediaWiki URL is required.")

    try:
        port = parts.port
    except ValueError as exc:
        raise MediaWikiError("Invalid MediaWiki URL port.") from exc

    if port is not None and port != 443:
        raise MediaWikiError("Unexpected MediaWiki URL port.")

    return f"https://{parts.hostname.lower().rstrip('.')}"


def _parse_retry_after(value: str | None) -> float:
    if not value:
        return 5.0

    try:
        return max(1.0, float(value))
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value)

            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)

            return max(
                1.0,
                (retry_at - datetime.now(timezone.utc)).total_seconds(),
            )
        except (TypeError, ValueError):
            return 5.0


MAX_REDIRECTS = 5


async def _limited_get(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict | None = None,
    request_interval: float = REQUEST_INTERVAL_SECONDS,
) -> httpx.Response:
    """Follow bounded same-origin redirects and respect rate limits."""

    global _LAST_REQUEST_AT

    original_origin = _origin(urlsplit(url))
    current_url = url
    current_params = params
    redirect_count = 0

    redirect_statuses = {301, 302, 303, 307, 308}

    while True:
        for attempt in range(3):
            async with _REQUEST_LOCK:
                elapsed = time.monotonic() - _LAST_REQUEST_AT
                delay = request_interval - elapsed

                if delay > 0:
                    await asyncio.sleep(delay)

                try:
                    response = await client.get(
                        current_url,
                        params=current_params,
                    )
                except httpx.RequestError as exc:
                    raise MediaWikiError(
                        f"MediaWiki request failed: {exc}"
                    ) from exc

                _LAST_REQUEST_AT = time.monotonic()

            if response.status_code == 429:
                if attempt == 2:
                    raise MediaWikiError(
                        "MediaWiki rate limit persisted after retries."
                    )

                await asyncio.sleep(
                    _parse_retry_after(
                        response.headers.get("Retry-After")
                    )
                )
                continue

            break

        # Query parameters have already been applied to the
        # first request. Subsequent redirect URLs are authoritative.
        current_params = None

        if response.status_code in redirect_statuses:
            if redirect_count >= MAX_REDIRECTS:
                raise MediaWikiError(
                    "MediaWiki exceeded the maximum redirect count."
                )

            location = response.headers.get("Location")

            if not location:
                raise MediaWikiError(
                    "MediaWiki redirect did not include a Location header."
                )

            redirected_url = urljoin(
                str(response.url),
                location,
            )

            redirected_origin = _origin(
                urlsplit(redirected_url)
            )

            if redirected_origin != original_origin:
                raise MediaWikiError(
                    "MediaWiki redirect changed origin. "
                    "Cross-origin redirects are not allowed."
                )

            redirect_count += 1
            current_url = redirected_url

            continue

        if response.status_code in {404, 410}:
            raise MediaWikiPageNotFoundError(response.status_code, current_url)

        if response.status_code == 403:
            raise MediaWikiError(
                "MediaWiki returned HTTP 403. "
                "The API refused this client request."
            )

        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise MediaWikiError(
                f"MediaWiki returned HTTP "
                f"{response.status_code}: {current_url}"
            ) from exc

        return response

def _category_details(category_url: str) -> tuple[str, str]:
    parts = urlsplit(category_url)
    origin = _origin(parts)

    if not parts.path.startswith("/wiki/"):
        raise MediaWikiError(
            "MediaWiki source must point to a category page."
        )

    category_title = unquote(parts.path[len("/wiki/"):]).replace("_", " ")

    if not category_title.startswith("Category:"):
        raise MediaWikiError(
            "MediaWiki source URL must contain a Category: title."
        )

    return origin, category_title


def _article_url(origin: str, title: str) -> str:
    encoded_title = quote(title.replace(" ", "_"), safe="")
    return f"{origin}/wiki/{encoded_title}"


async def discover_mediawiki_page_urls(
    category_url: str,
    *,
    max_pages: int = MAX_DISCOVERED_PAGES,
    transport: httpx.AsyncBaseTransport | None = None,
    request_interval: float = REQUEST_INTERVAL_SECONDS,
    include_metadata: bool = False,
) -> list[str] | MediaWikiDiscoveryResult:
    """
    Discover article URLs from a MediaWiki category.

    Handles API continuation and returns only main-namespace pages.
    """

    if max_pages <= 0:
        raise ValueError("max_pages must be greater than zero.")

    origin, category_title = _category_details(category_url)

    api_url = f"{origin}/w/api.php"

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    }

    params = {
        "action": "query",
        "list": "categorymembers",
        "cmtitle": category_title,
        "cmtype": "page",
        "cmnamespace": 0,
        "cmlimit": min(500, max_pages),
        "format": "json",
        "formatversion": 2,
    }

    urls = []
    seen = set()
    discovery_complete = True

    async with httpx.AsyncClient(
        headers=headers,
        timeout=REQUEST_TIMEOUT_SECONDS,
        follow_redirects=False,
        transport=transport,
    ) as client:
        while len(urls) < max_pages:
            response = await _limited_get(
                client,
                api_url,
                params=params,
                request_interval=request_interval,
            )

            try:
                payload = response.json()
            except ValueError as exc:
                raise MediaWikiError(
                    "MediaWiki category API returned invalid JSON."
                ) from exc

            if payload.get("error"):
                raise MediaWikiError(
                    f"MediaWiki category error: {payload['error']}"
                )

            members = (
                payload.get("query", {})
                .get("categorymembers", [])
            )

            continuation = payload.get("continue")
            reached_limit = False
            for member in members:
                if member.get("ns") != 0:
                    continue

                title = member.get("title")

                if not title:
                    continue

                # Avoid indexing massive alphabetical character directories
                # as individual character documents.
                if title.casefold().startswith(("list of ", "lists of ")):
                    continue

                page_url = _article_url(origin, title)

                if page_url in seen:
                    continue

                seen.add(page_url)
                urls.append(page_url)

                if len(urls) >= max_pages:
                    reached_limit = True
                    break

            if reached_limit:
                discovery_complete = not bool(continuation)
                break

            if not continuation:
                break

            params.update(continuation)

    if include_metadata:
        return MediaWikiDiscoveryResult(
            urls=urls,
            complete=discovery_complete,
            reason=None if discovery_complete else f"MediaWiki discovery reached max_pages={max_pages}.",
        )
    return urls


async def fetch_mediawiki_page(
    page_url: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    request_interval: float = REQUEST_INTERVAL_SECONDS,
) -> MediaWikiPage:
    """Fetch article HTML and metadata from the MediaWiki REST API."""

    parts = urlsplit(page_url)
    origin = _origin(parts)

    if not parts.path.startswith("/wiki/"):
        raise MediaWikiError("Invalid MediaWiki article URL.")

    title = unquote(parts.path[len("/wiki/"):]).replace("_", " ")

    if not title or title.startswith("Category:"):
        raise MediaWikiError("Expected a MediaWiki article URL.")

    encoded_title = quote(title, safe="")
    api_url = (
        f"{origin}/w/rest.php/v1/page/"
        f"{encoded_title}/with_html"
    )

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    }

    async with httpx.AsyncClient(
        headers=headers,
        timeout=REQUEST_TIMEOUT_SECONDS,
        follow_redirects=False,
        transport=transport,
    ) as client:
        response = await _limited_get(
            client,
            api_url,
            request_interval=request_interval,
        )

    try:
        payload = response.json()
    except ValueError as exc:
        raise MediaWikiError(
            "MediaWiki article endpoint returned invalid JSON."
        ) from exc

    html = payload.get("html")
    license_data = payload.get("license") or {}
    latest = payload.get("latest") or {}

    if not isinstance(html, str) or not html.strip():
        raise MediaWikiError("MediaWiki article has no HTML content.")

    license_name = license_data.get("title")
    raw_license_url = license_data.get("url")

    if not license_name or not raw_license_url:
        raise MediaWikiError(
            "MediaWiki article did not provide license metadata."
        )

    revision_id = latest.get("id")
    revision_timestamp = latest.get("timestamp")

    if revision_id is None or not revision_timestamp:
        raise MediaWikiError(
            "MediaWiki article did not provide revision metadata."
        )

    try:
        revision_timestamp = datetime.fromisoformat(
            revision_timestamp.replace("Z", "+00:00")
        )
        revision_id = int(revision_id)
    except (ValueError, TypeError) as exc:
        raise MediaWikiError(
            "Invalid MediaWiki revision metadata."
        ) from exc

    license_url = urljoin(origin + "/", raw_license_url)

    canonical_key = payload.get("key") or title.replace(" ", "_")
    canonical_url = _article_url(origin, canonical_key)

    return MediaWikiPage(
        title=payload.get("title") or title,
        canonical_url=canonical_url,
        html=html,
        description=payload.get("description"),
        language=payload.get("language") or "en",
        license_name=license_name,
        license_url=license_url,
        revision_id=revision_id,
        revision_timestamp=revision_timestamp,
    )
