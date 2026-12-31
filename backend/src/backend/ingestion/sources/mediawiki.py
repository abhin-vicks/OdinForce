
import asyncio
import time

from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup
import httpx


USER_AGENT = (
    "OdinForce/0.1 "
    "(+https://github.com/abhin-vicks/OdinForce)"
)

MAX_DISCOVERED_PAGES = 100

AVENGERS_MEMBERSHIP_SECTION_ORDER = (
    "Founding members",
    "1960s",
    "1970s",
    "1980s",
    "1990s",
    "2000s",
    "2010s",
    "2020s",
)
AVENGERS_MEMBERSHIP_SECTIONS = frozenset(
    AVENGERS_MEMBERSHIP_SECTION_ORDER
)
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
class MediaWikiRosterEntry:
    """One character membership record from the Avengers roster."""

    character_name: str
    article_title: str | None
    article_url: str | None
    membership_section: str
    row_columns: tuple[str, ...]
    row_headers: tuple[str, ...] = ()


@dataclass(frozen=True)
class MediaWikiDiscoveryResult:
    urls: list[str]
    complete: bool
    reason: str | None = None
    roster_entries: tuple[MediaWikiRosterEntry, ...] = ()
    unresolved_entries: tuple[MediaWikiRosterEntry, ...] = ()
    duplicate_url_count: int = 0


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



def _clean_roster_cell(cell) -> str:
    """Extract readable table text without Wikipedia citation markers."""
    fragment = BeautifulSoup(str(cell), "html.parser")

    for element in fragment.select("sup, .reference, .mw-editsection"):
        element.decompose()

    return " ".join(fragment.get_text(" ", strip=True).split())


def _expand_mediawiki_table_rows(rows) -> list[tuple[str, ...]]:
    """Expand rowspan/colspan cells into a consistent logical table grid.

    MediaWiki often uses rowspan for shared join dates or other membership
    details. Reading only each row's direct cells shifts later values into the
    wrong headers. This helper carries spanning values into their logical
    columns before the roster parser assigns field names.
    """
    active_rowspans: dict[int, tuple[str, int]] = {}
    expanded_rows: list[tuple[str, ...]] = []

    for row in rows:
        values: dict[int, str] = {}
        next_rowspans: dict[int, tuple[str, int]] = {}

        # Values inherited from earlier rows occupy their original columns.
        for column, (value, remaining_rows) in active_rowspans.items():
            values[column] = value
            if remaining_rows > 1:
                next_rowspans[column] = (value, remaining_rows - 1)

        column = 0
        for cell in row.find_all(["th", "td"], recursive=False):
            try:
                colspan = max(1, int(cell.get("colspan", 1)))
            except (TypeError, ValueError):
                colspan = 1

            try:
                rowspan = max(1, int(cell.get("rowspan", 1)))
            except (TypeError, ValueError):
                rowspan = 1

            # Find the next contiguous free range wide enough for this cell.
            while any(index in values for index in range(column, column + colspan)):
                column += 1

            value = _clean_roster_cell(cell)
            for offset in range(colspan):
                target_column = column + offset
                values[target_column] = value
                if rowspan > 1:
                    next_rowspans[target_column] = (value, rowspan - 1)

            column += colspan

        active_rowspans = next_rowspans

        if values:
            width = max(values) + 1
            expanded_rows.append(
                tuple(values.get(index, "") for index in range(width))
            )
        else:
            expanded_rows.append(())

    return expanded_rows


def _find_roster_article_link(
    cell,
    *,
    roster_url: str,
    roster_origin: str,
    roster_path: str,
) -> tuple[str, str] | None:
    """Find the first valid internal Wikipedia article link in a character cell."""
    for anchor in cell.find_all("a", href=True):
        rel = anchor.get("rel") or []
        if isinstance(rel, str):
            rel = rel.split()

        if "mw:WikiLink" not in rel:
            continue

        absolute_url = urljoin(roster_url, anchor["href"])
        parts = urlsplit(absolute_url)

        try:
            target_origin = _origin(parts)
        except MediaWikiError:
            continue

        if target_origin != roster_origin:
            continue

        if not parts.path.startswith("/wiki/"):
            continue

        # Footnotes and self-links must not become character documents.
        if parts.path == roster_path:
            continue

        # A fragment may identify an alternate identity inside the same
        # article. It must not create a separate ingestion job.
        article_url = urlunsplit((
            parts.scheme.lower(),
            parts.netloc.lower(),
            parts.path,
            "",
            "",
        ))

        article_title = (
            anchor.get("title")
            or anchor.get_text(" ", strip=True)
            or None
        )

        return article_title, article_url

    return None


def parse_avengers_roster_page(
    roster_page: MediaWikiPage,
) -> MediaWikiDiscoveryResult:
    """Parse Earth-616 Avengers membership records from an already-fetched page."""
    canonical_url = roster_page.canonical_url
    roster_parts = urlsplit(canonical_url)
    roster_origin = _origin(roster_parts)
    roster_path = roster_parts.path

    soup = BeautifulSoup(roster_page.html, "html.parser")

    entries: list[MediaWikiRosterEntry] = []
    unresolved: list[MediaWikiRosterEntry] = []
    article_urls: list[str] = []
    url_counts: dict[str, int] = {}
    seen_sections: set[str] = set()

    for table in soup.select("table.wikitable"):
        heading = table.find_previous(["h2", "h3"])
        section = (
            " ".join(heading.get_text(" ", strip=True).split())
            if heading
            else ""
        )

        if section not in AVENGERS_MEMBERSHIP_SECTIONS:
            continue

        rows = table.find_all("tr")
        expanded_rows = _expand_mediawiki_table_rows(rows)
        header_index = next(
            (
                index for index, row in enumerate(rows)
                if row.find_all("th", recursive=False)
                and not row.find_all("td", recursive=False)
            ),
            None,
        )
        row_headers = (
            expanded_rows[header_index]
            if header_index is not None
            else ()
        )

        section_entry_count = 0

        for row_index, row in enumerate(rows):
            cells = row.find_all(["th", "td"], recursive=False)

            if not cells or all(cell.name == "th" for cell in cells):
                continue

            row_columns = expanded_rows[row_index]
            character_name = (
                row_columns[0]
                if row_columns and row_columns[0]
                else _clean_roster_cell(cells[0])
            )

            if not character_name or character_name.casefold() == "character":
                continue

            section_entry_count += 1

            link = _find_roster_article_link(
                cells[0],
                roster_url=canonical_url,
                roster_origin=roster_origin,
                roster_path=roster_path,
            )

            if link is None:
                entry = MediaWikiRosterEntry(
                    character_name=character_name,
                    article_title=None,
                    article_url=None,
                    membership_section=section,
                    row_columns=row_columns,
                    row_headers=row_headers,
                )
                entries.append(entry)
                unresolved.append(entry)
                continue

            article_title, article_url = link

            entries.append(
                MediaWikiRosterEntry(
                    character_name=character_name,
                    article_title=article_title,
                    article_url=article_url,
                    membership_section=section,
                    row_columns=row_columns,
                    row_headers=row_headers,
                )
            )

            url_counts[article_url] = url_counts.get(article_url, 0) + 1

            if url_counts[article_url] == 1:
                article_urls.append(article_url)

        if section_entry_count:
            seen_sections.add(section)

    missing_sections = AVENGERS_MEMBERSHIP_SECTIONS - seen_sections
    complete = not missing_sections

    reason = None
    if missing_sections:
        reason = (
            "Avengers roster is missing expected membership sections: "
            + ", ".join(
                section for section in AVENGERS_MEMBERSHIP_SECTION_ORDER
                if section in missing_sections
            )
        )

    duplicate_url_count = sum(
        1 for count in url_counts.values() if count > 1
    )

    # Keep every membership record (including aliases and unresolved entries)
    # in roster_entries, while queuing each linked article only once.
    urls = [canonical_url, *article_urls]

    return MediaWikiDiscoveryResult(
        urls=urls,
        complete=complete,
        reason=reason,
        roster_entries=tuple(entries),
        unresolved_entries=tuple(unresolved),
        duplicate_url_count=duplicate_url_count,
    )


def render_avengers_roster_markdown(
    entries: tuple[MediaWikiRosterEntry, ...]
    | list[MediaWikiRosterEntry],
) -> str:
    """Render one self-contained, searchable record per Avengers membership."""
    lines = [
        "# Avengers membership roster (Earth-616)",
        "",
        "This structured roster records Avengers comic-book membership by the "
        "period shown in the source article. Each entry is a membership record; "
        "the same character or article may appear more than once.",
    ]

    for section in AVENGERS_MEMBERSHIP_SECTION_ORDER:
        section_entries = [
            entry for entry in entries
            if entry.membership_section == section
        ]
        if not section_entries:
            continue

        lines.extend(["", f"## {section}"])

        for entry in section_entries:
            lines.extend([
                "",
                f"### {entry.character_name}",
                f"- Membership period: {entry.membership_section}",
            ])

            # The first column is already represented by the member heading.
            # Preserve remaining table values with their original column names.
            for index, value in enumerate(entry.row_columns[1:], start=1):
                if not value:
                    continue
                label = (
                    entry.row_headers[index]
                    if index < len(entry.row_headers) and entry.row_headers[index]
                    else f"Roster detail {index + 1}"
                )
                lines.append(f"- {label}: {value}")

            if entry.article_title:
                lines.append(f"- Character article: {entry.article_title}")
            if entry.article_url:
                lines.append(f"- Article URL: {entry.article_url}")
            else:
                lines.append(
                    "- Character article: no linked article was present in the roster"
                )

    if not entries:
        lines.extend(["", "No membership records were parsed from this revision."])

    return "\n".join(lines)


def is_avengers_roster_url(page_url: str) -> bool:
    """Return whether a URL points to the configured Avengers roster article."""
    parts = urlsplit(page_url)
    if not parts.path.startswith("/wiki/"):
        return False
    title = unquote(parts.path[len("/wiki/"):]).replace("_", " ")
    return title.casefold() == "list of avengers members"


async def discover_avengers_roster_page_urls(
    roster_url: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    request_interval: float = REQUEST_INTERVAL_SECONDS,
) -> MediaWikiDiscoveryResult:
    """Fetch and discover article URLs from the Earth-616 Avengers roster."""
    roster_page = await fetch_mediawiki_page(
        roster_url,
        transport=transport,
        request_interval=request_interval,
    )
    return parse_avengers_roster_page(roster_page)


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
