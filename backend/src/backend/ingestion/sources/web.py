import ipaddress
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import httpx


USER_AGENT = "OdinForceBot/0.1"

DEFAULT_TIMEOUT_SECONDS = 15.0
DEFAULT_MAX_RESPONSE_BYTES = 5 * 1024 * 1024
MAX_ROBOTS_BYTES = 512 * 1024
DEFAULT_MAX_REDIRECTS = 5


class WebFetchError(RuntimeError):
    """Raised when a webpage cannot be safely fetched."""


class RobotsDisallowedError(WebFetchError):
    """Raised when robots.txt disallows fetching a URL."""


class WebPageNotFoundError(WebFetchError):
    """A definitive HTTP 404/410 for a discovered page."""

    def __init__(self, status_code: int, url: str):
        self.status_code = status_code
        super().__init__(f"Webpage returned HTTP {status_code}: {url}")


@dataclass(frozen=True)
class FetchedWebPage:
    requested_url: str
    final_url: str
    status_code: int
    content_type: str
    html: str


def _validate_url(
    url: str,
    allowed_hostname: str,
    original_scheme: str,
) -> None:
    """Validate a URL before making an HTTP request."""
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise WebFetchError(f"Invalid URL: {url}") from exc

    if parsed.scheme not in {"http", "https"}:
        raise WebFetchError(
            f"Unsupported URL scheme: {parsed.scheme!r}"
        )

    if not hostname:
        raise WebFetchError("URL must contain a hostname.")

    if parsed.username or parsed.password:
        raise WebFetchError("URLs containing credentials are not allowed.")

    hostname = hostname.lower().rstrip(".")

    if hostname != allowed_hostname:
        raise WebFetchError(
            f"Redirect to an unapproved hostname: {hostname}"
        )

    # Do not allow HTTPS requests to downgrade to HTTP.
    if original_scheme == "https" and parsed.scheme != "https":
        raise WebFetchError("HTTPS-to-HTTP redirects are not allowed.")

    # Reject literal IP addresses, localhost and local network names.
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        if (
            hostname == "localhost"
            or hostname.endswith(".localhost")
            or hostname.endswith(".local")
        ):
            raise WebFetchError(
                f"Local network hostname is not allowed: {hostname}"
            )
    else:
        raise WebFetchError("Direct IP-address URLs are not allowed.")

    if port is not None and not 1 <= port <= 65535:
        raise WebFetchError("Invalid URL port.")


def _robots_url(url: str) -> str:
    parsed = urlsplit(url)

    return urlunsplit((
        parsed.scheme,
        parsed.netloc,
        "/robots.txt",
        "",
        "",
    ))


async def _check_robots(
    client: httpx.AsyncClient,
    url: str,
    user_agent: str,
) -> bool:
    """Return whether robots.txt permits fetching the URL."""
    robots_url = _robots_url(url)

    try:
        async with client.stream("GET", robots_url) as response:
            # A missing robots.txt file means no rules were published.
            if response.status_code == 404:
                return True

            # Fail closed if robots.txt cannot be checked.
            if response.status_code != 200:
                raise WebFetchError(
                    f"Could not verify robots.txt: "
                    f"HTTP {response.status_code}"
                )

            content_length = response.headers.get("content-length")

            if content_length:
                try:
                    if int(content_length) > MAX_ROBOTS_BYTES:
                        raise WebFetchError("robots.txt is too large.")
                except ValueError as exc:
                    raise WebFetchError(
                        "Invalid robots.txt content length."
                    ) from exc

            content = bytearray()

            async for chunk in response.aiter_bytes():
                content.extend(chunk)

                if len(content) > MAX_ROBOTS_BYTES:
                    raise WebFetchError("robots.txt is too large.")

    except httpx.RequestError as exc:
        raise WebFetchError(
            f"Could not retrieve robots.txt: {exc}"
        ) from exc

    parser = RobotFileParser()
    parser.set_url(robots_url)
    parser.parse(content.decode("utf-8", errors="replace").splitlines())

    return parser.can_fetch(user_agent, url)


async def fetch_web_page(
    url: str,
    *,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    user_agent: str = USER_AGENT,
    transport: httpx.AsyncBaseTransport | httpx.BaseTransport | None = None,
) -> FetchedWebPage:
    """
    Fetch one HTML webpage safely.

    Redirects are restricted to the original hostname.
    robots.txt is checked before fetching the page.

    The optional transport is intended for isolated tests using
    httpx.MockTransport.
    """
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be greater than 0.")

    if max_response_bytes <= 0:
        raise ValueError("max_response_bytes must be greater than 0.")

    if max_redirects < 0:
        raise ValueError("max_redirects cannot be negative.")

    if not user_agent.strip():
        raise ValueError("user_agent cannot be empty.")

    original_url = url
    initial_parts = urlsplit(url)

    if not initial_parts.hostname:
        raise WebFetchError("URL must contain a hostname.")

    allowed_hostname = initial_parts.hostname.lower().rstrip(".")
    original_scheme = initial_parts.scheme

    _validate_url(url, allowed_hostname, original_scheme)

    headers = {
        "User-Agent": user_agent,
        "Accept": "text/html,application/xhtml+xml",
    }

    robots_cache: dict[str, bool] = {}

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(timeout_seconds),
        headers=headers,
        follow_redirects=False,
        transport=transport,
    ) as client:

        current_url = url

        for redirect_count in range(max_redirects + 1):
            _validate_url(
                current_url,
                allowed_hostname,
                original_scheme,
            )

            # Check robots.txt once for this origin.
            parts = urlsplit(current_url)
            origin = f"{parts.scheme}://{parts.netloc}"

            if origin not in robots_cache:
                robots_cache[origin] = await _check_robots(
                    client,
                    current_url,
                    user_agent,
                )

            if not robots_cache[origin]:
                raise RobotsDisallowedError(
                    f"robots.txt disallows URL: {current_url}"
                )

            try:
                async with client.stream(
                    "GET",
                    current_url,
                ) as response:

                    if response.status_code in {
                        301, 302, 303, 307, 308
                    }:
                        location = response.headers.get("location")

                        if not location:
                            raise WebFetchError(
                                "Redirect response has no Location header."
                            )

                        if redirect_count >= max_redirects:
                            raise WebFetchError(
                                "Maximum redirect count exceeded."
                            )

                        current_url = urljoin(current_url, location)
                        continue

                    if response.status_code in {404, 410}:
                        raise WebPageNotFoundError(response.status_code, current_url)

                    response.raise_for_status()

                    content_type = (
                        response.headers
                        .get("content-type", "")
                        .split(";")[0]
                        .strip()
                        .lower()
                    )

                    if content_type not in {
                        "text/html",
                        "application/xhtml+xml",
                    }:
                        raise WebFetchError(
                            f"Unsupported content type: {content_type!r}"
                        )

                    content_length = response.headers.get(
                        "content-length"
                    )

                    if content_length:
                        try:
                            if int(content_length) > max_response_bytes:
                                raise WebFetchError(
                                    "Webpage exceeds maximum response size."
                                )
                        except ValueError as exc:
                            raise WebFetchError(
                                "Invalid response content length."
                            ) from exc

                    content = bytearray()

                    async for chunk in response.aiter_bytes():
                        content.extend(chunk)

                        if len(content) > max_response_bytes:
                            raise WebFetchError(
                                "Webpage exceeds maximum response size."
                            )

                    html = bytes(content).decode(
                        response.encoding or "utf-8",
                        errors="replace",
                    )

                    if not html.strip():
                        raise WebFetchError(
                            "Webpage returned empty HTML."
                        )

                    return FetchedWebPage(
                        requested_url=original_url,
                        final_url=current_url,
                        status_code=response.status_code,
                        content_type=content_type,
                        html=html,
                    )

            except httpx.TimeoutException as exc:
                raise WebFetchError(
                    f"Webpage request timed out: {current_url}"
                ) from exc

            except httpx.HTTPStatusError as exc:
                raise WebFetchError(
                    f"Webpage returned HTTP {exc.response.status_code}: "
                    f"{current_url}"
                ) from exc

            except httpx.RequestError as exc:
                raise WebFetchError(
                    f"Webpage request failed: {exc}"
                ) from exc

    raise WebFetchError("Unable to fetch webpage.")
