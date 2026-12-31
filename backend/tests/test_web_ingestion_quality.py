from backend.ingestion.chunking import chunk_markdown_recursive
from backend.ingestion.extractors.web import extract_web_content
from backend.services.documents import resolve_canonical_source_uri
from backend.services.vector_store import _extract_section_heading


def test_web_extraction_preserves_heading_hierarchy():
    html = """
    <html lang="en">
      <head>
        <title>Batman | DC</title>
        <meta name="description" content="Batman character profile">
      </head>
      <body>
        <main>
          <article>
            <h1>Batman</h1>
            <p>Bruce Wayne protects Gotham City.</p>

            <h2>Origin</h2>
            <p>Bruce Wayne lost his parents.</p>

            <h3>Training</h3>
            <p>He trained extensively to fight crime.</p>

            <h2>Abilities</h2>
            <p>Batman uses intelligence and technology.</p>
          </article>
        </main>
      </body>
    </html>
    """

    page = extract_web_content(
        html,
        "https://www.dc.com/characters/batman",
    )

    chunks = chunk_markdown_recursive(
        page.text,
        chunk_size=100,
        chunk_overlap=20,
    )

    assert page.title == "Batman"
    assert page.description == "Batman character profile"
    assert page.language == "en"

    assert any("Batman > Origin" in chunk for chunk in chunks)
    assert any(
        "Batman > Origin > Training" in chunk
        for chunk in chunks
    )
    assert any("Batman > Abilities" in chunk for chunk in chunks)


def test_canonical_url_accepts_same_origin():
    result = resolve_canonical_source_uri(
        "https://www.dc.com/characters/batman/",
        "https://www.dc.com/characters/batman",
    )

    assert result == "https://www.dc.com/characters/batman/"


def test_canonical_url_rejects_different_host():
    result = resolve_canonical_source_uri(
        "https://evil.example/characters/batman",
        "https://www.dc.com/characters/batman",
    )

    assert result == "https://www.dc.com/characters/batman"


def test_canonical_url_rejects_different_port():
    result = resolve_canonical_source_uri(
        "https://www.dc.com:8443/characters/batman",
        "https://www.dc.com/characters/batman",
    )

    assert result == "https://www.dc.com/characters/batman"


def test_canonical_url_removes_fragment():
    result = resolve_canonical_source_uri(
        "https://www.dc.com/characters/batman#origin",
        "https://www.dc.com/characters/batman",
    )

    assert result == "https://www.dc.com/characters/batman"


def test_extracts_section_heading_from_chunk():
    chunk = """Batman > Origin > Training

Bruce Wayne trained extensively.
"""

    assert _extract_section_heading(chunk) == (
        "Batman > Origin > Training"
    )


def test_returns_no_section_heading_when_missing():
    assert _extract_section_heading(
        "Bruce Wayne protects Gotham City."
    ) is None


def test_web_extraction_can_exclude_low_value_sections():
    html = """
    <html><body><main><article>
      <h1>Iron Man</h1>
      <p>Tony Stark is Iron Man.</p>
      <h2>Origin</h2>
      <p>Tony Stark built the first armor to escape captivity.</p>
      <h2>References <span class="mw-editsection">[edit]</span></h2>
      <p>Reference entry that should not be indexed.</p>
      <h3>External links</h3>
      <p>External link details that should also be excluded.</p>
      <h2>Powers and abilities</h2>
      <p>Iron Man uses powered armor and advanced technology.</p>
    </article></main></body></html>
    """

    page = extract_web_content(
        html,
        "https://en.wikipedia.org/wiki/Iron_Man",
        excluded_section_headings={"References", "External links"},
    )

    assert "Tony Stark is Iron Man" in page.text
    assert "built the first armor" in page.text
    assert "powered armor" in page.text
    assert "Reference entry" not in page.text
    assert "External link details" not in page.text
