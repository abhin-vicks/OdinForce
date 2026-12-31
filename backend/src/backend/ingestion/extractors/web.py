import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag


@dataclass(frozen=True)
class ExtractedWebPage:
    title: str
    canonical_url: str
    description: str | None
    language: str | None
    text: str


def extract_web_content(
    html: str,
    page_url: str,
    *,
    excluded_section_headings: set[str] | frozenset[str] | None = None,
) -> ExtractedWebPage:
    """
    Extract readable, structured content and metadata from HTML.

    The function does not perform HTTP requests. It only transforms
    already-fetched HTML into normalized content.
    """
    if not html or not html.strip():
        raise ValueError("HTML content is empty.")

    parsed_url = urlparse(page_url)

    if (
        parsed_url.scheme not in {"http", "https"}
        or not parsed_url.hostname
    ):
        raise ValueError(f"Invalid webpage URL: {page_url}")

    soup = BeautifulSoup(html, "html.parser")

    # Capture metadata before removing page elements.
    h1 = soup.find("h1")
    title_tag = soup.find("title")
    og_title = soup.find("meta", property="og:title")

    title = (
        h1.get_text(" ", strip=True) if h1 else None
    ) or (
        og_title.get("content", "").strip() if og_title else None
    ) or (
        title_tag.get_text(" ", strip=True) if title_tag else None
    ) or parsed_url.hostname

    description_tag = soup.find(
        "meta",
        attrs={"name": re.compile(r"^description$", re.I)},
    )

    if description_tag is None:
        description_tag = soup.find(
            "meta",
            attrs={"property": "og:description"},
        )

    description = (
        description_tag.get("content", "").strip()
        if description_tag
        else None
    ) or None

    html_tag = soup.find("html")
    language = html_tag.get("lang") if html_tag else None

    # Resolve a canonical URL when the page provides one.
    canonical_url = page_url

    for link in soup.find_all("link", href=True):
        rel = link.get("rel", [])

        if isinstance(rel, str):
            rel = rel.split()

        if "canonical" in [value.lower() for value in rel]:
            candidate = urljoin(page_url, link["href"])
            candidate_parts = urlparse(candidate)

            if (
                candidate_parts.scheme in {"http", "https"}
                and candidate_parts.hostname
            ):
                canonical_url = candidate

            break

    # Remove common non-content elements.
    for element in soup.select(
        """
        script, style, noscript, template, svg, canvas,
        iframe, form, nav, footer, header, aside,
        [role="navigation"], [role="contentinfo"],
        [aria-hidden="true"], .mw-editsection, .reference, sup.reference
        """
    ):
        element.decompose()

    # Prefer the page's primary content area.
    content_root = (
        soup.find("article")
        or soup.find("main")
        or soup.body
        or soup
    )

    content_tags = {
        "h1", "h2", "h3", "h4", "h5", "h6",
        "p", "li", "blockquote", "pre",
    }

    blocks = []
    excluded_headings = {
        re.sub(r"\s+", " ", heading).strip().casefold()
        for heading in (excluded_section_headings or set())
    }
    skipped_heading_level: int | None = None
    skipped_section_found = False

    for element in content_root.find_all(content_tags):
        # Skip paragraph containers that wrap other content blocks.
        # Their descendants will be extracted individually.
        if element.name == "p" and element.find(content_tags):
            continue

        # Avoid duplicating text from nested paragraphs and list items.
        if element.find_parent(["li", "blockquote", "pre"]):
            continue

        block_text = element.get_text(" ", strip=True)
        block_text = re.sub(r"\s+", " ", block_text).strip()

        if not block_text:
            continue

        tag_name = element.name

        if tag_name.startswith("h") and len(tag_name) == 2:
            level = int(tag_name[1])

            # A skipped section ends at the next heading of the same or
            # higher level. Nested headings and content remain excluded.
            if skipped_heading_level is not None:
                if level <= skipped_heading_level:
                    skipped_heading_level = None
                else:
                    continue

            normalized_heading = block_text.casefold()
            if normalized_heading in excluded_headings:
                skipped_heading_level = level
                skipped_section_found = True
                continue

            blocks.append(f"{'#' * level} {block_text}")

        elif skipped_heading_level is not None:
            continue

        elif tag_name == "li":
            blocks.append(f"- {block_text}")

        elif tag_name == "blockquote":
            blocks.append(f"> {block_text}")

        elif tag_name == "pre":
            blocks.append(f"```\n{block_text}\n```")

        else:
            blocks.append(block_text)

    # Fallback for pages that use generic div elements instead
    # of semantic article, paragraph and heading elements.
    if not blocks and not skipped_section_found:
        fallback_text = content_root.get_text(" ", strip=True)
        fallback_text = re.sub(
            r"\s+",
            " ",
            fallback_text,
        ).strip()

        if fallback_text:
            blocks.append(fallback_text)

    extracted_text = "\n\n".join(blocks)

    if not extracted_text:
        raise ValueError(
            f"No readable content found at: {page_url}"
        )

    return ExtractedWebPage(
        title=title,
        canonical_url=canonical_url,
        description=description,
        language=language,
        text=extracted_text,
    )
