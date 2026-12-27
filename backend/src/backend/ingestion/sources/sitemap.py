import gzip
import io
import xml.etree.ElementTree as ET

from dataclasses import dataclass
from typing import Literal
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import httpx

from backend.ingestion.sources.web import USER_AGENT, WebFetchError, _validate_url


MAX_SITEMAP_BYTES = 5 * 1024 * 1024
MAX_ROBOTS_BYTES = 512 * 1024
MAX_SITEMAP_ENTRIES = 50_000
MAX_SITEMAP_FILES = 50
DEFAULT_MAX_URLS = 5_000
REQUEST_TIMEOUT_SECONDS = 15.0
MAX_REDIRECTS = 5


class SitemapError(ValueError):
    """Raised when sitemap discovery or parsing fails."""


@dataclass(frozen=True)
class ParsedSitemap:
    sitemap_type: Literal["urlset", "sitemapindex"]
    locations: tuple[str, ...]


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _get_origin(parts) -> tuple[str, str, int]:
    scheme = parts.scheme.lower()
    hostname = parts.hostname

    if not hostname:
        raise SitemapError("URL must contain a hostname.")

    if scheme not in {"http", "https"}:
        raise SitemapError(f"Unsupported URL scheme: {scheme!r}")

    try:
        port = parts.port
    except ValueError as exc:
        raise SitemapError("Invalid URL port.") from exc

    if port is None:
        port = 443 if scheme == "https" else 80

    return scheme, hostname.lower().rstrip("."), port


def _origin_url(origin: tuple[str, str, int]) -> str:
    scheme, hostname, port = origin
    default_port = 443 if scheme == "https" else 80

    netloc = (
        hostname
        if port == default_port
        else f"{hostname}:{port}"
    )

    return f"{scheme}://{netloc}"


def parse_sitemap(content: str | bytes) -> ParsedSitemap:
    raw_content = (
        content.encode("utf-8")
        if isinstance(content, str)
        else content
    )

    if len(raw_content) > MAX_SITEMAP_BYTES:
        raise SitemapError("Sitemap exceeds maximum response size.")

    upper_content = raw_content.upper()

    if b"<!DOCTYPE" in upper_content or b"<!ENTITY" in upper_content:
        raise SitemapError(
            "DOCTYPE and entity declarations are not allowed."
        )

    try:
        root = ET.fromstring(raw_content)
    except ET.ParseError as exc:
        raise SitemapError("Invalid sitemap XML.") from exc

    root_name = _local_name(root.tag)

    if root_name == "urlset":
        entry_name = "url"
    elif root_name == "sitemapindex":
        entry_name = "sitemap"
    else:
        raise SitemapError(
            f"Unsupported sitemap root element: {root_name}"
        )

    locations = []

    for entry in root:
        if _local_name(entry.tag) != entry_name:
            continue

        location = next(
            (
                child.text
                for child in entry
                if _local_name(child.tag) == "loc"
                and child.text
            ),
            None,
        )

        if not location or not location.strip():
            continue

        locations.append(location.strip())

        if len(locations) > MAX_SITEMAP_ENTRIES:
            raise SitemapError("Sitemap contains too many entries.")

    return ParsedSitemap(
        sitemap_type=root_name,
        locations=tuple(locations),
    )


def filter_sitemap_urls(
    locations: tuple[str, ...] | list[str],
    *,
    base_url: str,
    allowed_path_prefixes: tuple[str, ...] = (),
    max_urls: int = DEFAULT_MAX_URLS,
) -> list[str]:
    """Keep unique URLs belonging to the configured website origin."""

    if max_urls <= 0:
        raise ValueError("max_urls must be greater than 0.")

    if any(
        not prefix.startswith("/")
        for prefix in allowed_path_prefixes
    ):
        raise ValueError("Path prefixes must start with '/'.")

    try:
        base_parts = urlsplit(base_url)
        base_origin = _get_origin(base_parts)

        _validate_url(
            base_url,
            base_origin[1],
            base_origin[0],
        )
    except (ValueError, WebFetchError, SitemapError) as exc:
        raise SitemapError("Invalid base URL.") from exc

    seen = set()
    filtered_urls = []

    for location in locations:
        try:
            candidate = urljoin(base_url, location.strip())
            parts = urlsplit(candidate)

            _validate_url(
                candidate,
                base_origin[1],
                base_origin[0],
            )

            if _get_origin(parts) != base_origin:
                continue

        except (ValueError, WebFetchError, SitemapError):
            continue

        path = parts.path or "/"

        if allowed_path_prefixes and not any(
            path.startswith(prefix)
            for prefix in allowed_path_prefixes
        ):
            continue

        default_port = 443 if parts.scheme.lower() == "https" else 80

        netloc = (
            parts.hostname.lower().rstrip(".")
            if parts.port is None or parts.port == default_port
            else f"{parts.hostname.lower().rstrip('.')}:{parts.port}"
        )

        normalized_url = urlunsplit((
            parts.scheme.lower(),
            netloc,
            path,
            parts.query,
            "",
        ))

        if normalized_url in seen:
            continue

        seen.add(normalized_url)
        filtered_urls.append(normalized_url)

        if len(filtered_urls) > max_urls:
            raise SitemapError(
                f"Eligible URL count exceeds configured limit: {max_urls}"
            )

    return filtered_urls


async def _read_limited_response(
    response: httpx.Response,
    max_bytes: int,
) -> bytes:
    content_length = response.headers.get("content-length")

    if content_length:
        try:
            if int(content_length) > max_bytes:
                raise SitemapError("Response exceeds maximum size.")
        except ValueError as exc:
            raise SitemapError("Invalid response content length.") from exc

    content = bytearray()

    async for chunk in response.aiter_bytes():
        content.extend(chunk)

        if len(content) > max_bytes:
            raise SitemapError("Response exceeds maximum size.")

    return bytes(content)


async def _fetch_robots(
    client: httpx.AsyncClient,
    robots_url: str,
) -> tuple[RobotFileParser, list[str]]:
    try:
        async with client.stream("GET", robots_url) as response:
            if response.status_code == 404:
                parser = RobotFileParser()
                parser.set_url(robots_url)
                parser.parse([])
                return parser, []

            if response.status_code != 200:
                raise SitemapError(
                    f"Could not verify robots.txt: "
                    f"HTTP {response.status_code}"
                )

            content = await _read_limited_response(
                response,
                MAX_ROBOTS_BYTES,
            )

    except httpx.RequestError as exc:
        raise SitemapError(
            f"Could not retrieve robots.txt: {exc}"
        ) from exc

    lines = content.decode(
        "utf-8",
        errors="replace",
    ).splitlines()

    parser = RobotFileParser()
    parser.set_url(robots_url)
    parser.parse(lines)

    sitemap_urls = []

    for line in lines:
        stripped = line.strip()

        if stripped.casefold().startswith("sitemap:"):
            value = stripped.split(":", 1)[1].strip()

            if value:
                sitemap_urls.append(value)

    return parser, sitemap_urls


async def _fetch_sitemap_content(
    client: httpx.AsyncClient,
    sitemap_url: str,
    robots_parser: RobotFileParser,
    base_origin: tuple[str, str, int],
) -> bytes:
    current_url = sitemap_url

    for redirect_count in range(MAX_REDIRECTS + 1):
        try:
            parts = urlsplit(current_url)

            _validate_url(
                current_url,
                base_origin[1],
                base_origin[0],
            )

            if _get_origin(parts) != base_origin:
                raise SitemapError(
                    "Sitemap URL belongs to an unapproved origin."
                )

            if not robots_parser.can_fetch(USER_AGENT, current_url):
                raise SitemapError(
                    f"robots.txt disallows sitemap URL: {current_url}"
                )

            async with client.stream("GET", current_url) as response:
                if response.status_code in {
                    301, 302, 303, 307, 308
                }:
                    location = response.headers.get("location")

                    if not location:
                        raise SitemapError(
                            "Sitemap redirect has no Location header."
                        )

                    if redirect_count >= MAX_REDIRECTS:
                        raise SitemapError(
                            "Maximum sitemap redirect count exceeded."
                        )

                    current_url = urljoin(current_url, location)
                    continue

                if response.status_code != 200:
                    raise SitemapError(
                        f"Sitemap returned HTTP {response.status_code}: "
                        f"{current_url}"
                    )

                content_type = (
                    response.headers
                    .get("content-type", "")
                    .split(";")[0]
                    .strip()
                    .lower()
                )

                allowed_types = {
                    "",
                    "application/xml",
                    "text/xml",
                    "application/gzip",
                    "application/x-gzip",
                    "application/octet-stream",
                }

                if (
                    content_type not in allowed_types
                    and not content_type.endswith("+xml")
                ):
                    raise SitemapError(
                        f"Unsupported sitemap content type: {content_type}"
                    )

                content = await _read_limited_response(
                    response,
                    MAX_SITEMAP_BYTES,
                )

                if (
                    current_url.lower().endswith(".gz")
                    or content_type in {
                        "application/gzip",
                        "application/x-gzip",
                    }
                ):
                    try:
                        with gzip.GzipFile(
                            fileobj=io.BytesIO(content)
                        ) as compressed:
                            content = compressed.read(
                                MAX_SITEMAP_BYTES + 1
                            )
                    except OSError as exc:
                        raise SitemapError(
                            "Invalid gzip-compressed sitemap."
                        ) from exc

                    if len(content) > MAX_SITEMAP_BYTES:
                        raise SitemapError(
                            "Decompressed sitemap exceeds maximum size."
                        )

                return content

        except httpx.RequestError as exc:
            raise SitemapError(
                f"Sitemap request failed: {exc}"
            ) from exc

    raise SitemapError("Unable to fetch sitemap.")


async def discover_sitemap_urls(
    base_url: str,
    *,
    allowed_path_prefixes: tuple[str, ...] = (),
    max_urls: int = DEFAULT_MAX_URLS,
    max_sitemaps: int = MAX_SITEMAP_FILES,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[str]:
    """
    Discover same-origin webpage URLs from robots.txt sitemaps.

    Handles sitemap indexes recursively, applies robots.txt rules,
    and enforces limits on sitemap files and discovered URLs.
    """

    if max_urls <= 0:
        raise ValueError("max_urls must be greater than 0.")

    if max_sitemaps <= 0:
        raise ValueError("max_sitemaps must be greater than 0.")

    try:
        base_parts = urlsplit(base_url)
        base_origin = _get_origin(base_parts)

        _validate_url(
            base_url,
            base_origin[1],
            base_origin[0],
        )
    except (ValueError, WebFetchError, SitemapError) as exc:
        raise SitemapError("Invalid website base URL.") from exc

    origin_url = _origin_url(base_origin)
    robots_url = f"{origin_url}/robots.txt"

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/xml,text/xml,*/*",
    }

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(REQUEST_TIMEOUT_SECONDS),
        headers=headers,
        follow_redirects=False,
        transport=transport,
    ) as client:
        robots_parser, sitemap_locations = await _fetch_robots(
            client,
            robots_url,
        )

        if not sitemap_locations:
            sitemap_locations = [f"{origin_url}/sitemap.xml"]

        pending_sitemaps = filter_sitemap_urls(
            sitemap_locations,
            base_url=origin_url,
            max_urls=max_sitemaps,
        )

        visited_sitemaps = set()
        discovered_urls = []
        seen_urls = set()

        while pending_sitemaps:
            sitemap_url = pending_sitemaps.pop(0)

            if sitemap_url in visited_sitemaps:
                continue

            if len(visited_sitemaps) >= max_sitemaps:
                raise SitemapError(
                    f"Sitemap file count exceeds configured limit: "
                    f"{max_sitemaps}"
                )

            visited_sitemaps.add(sitemap_url)

            content = await _fetch_sitemap_content(
                client,
                sitemap_url,
                robots_parser,
                base_origin,
            )

            parsed = parse_sitemap(content)

            if parsed.sitemap_type == "sitemapindex":
                child_sitemaps = filter_sitemap_urls(
                    parsed.locations,
                    base_url=sitemap_url,
                    max_urls=max_sitemaps,
                )

                pending_sitemaps.extend(
                    url
                    for url in child_sitemaps
                    if url not in visited_sitemaps
                )

                continue

            page_urls = filter_sitemap_urls(
                parsed.locations,
                base_url=origin_url,
                allowed_path_prefixes=allowed_path_prefixes,
                max_urls=max_urls,
            )

            for page_url in page_urls:
                if page_url in seen_urls:
                    continue

                if not robots_parser.can_fetch(USER_AGENT, page_url):
                    continue

                seen_urls.add(page_url)
                discovered_urls.append(page_url)

                if len(discovered_urls) > max_urls:
                    raise SitemapError(
                        f"Discovered URL count exceeds configured limit: "
                        f"{max_urls}"
                    )

        return discovered_urls