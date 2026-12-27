import pytest

from backend.ingestion.extractors.web import extract_web_content


def test_extracts_title_metadata_and_structured_content():
    html = """
    <html lang="en">
      <head>
        <title>Spider-Man | Marvel</title>
        <meta name="description" content="Spider-Man character profile">
        <link rel="canonical" href="/characters/spider-man">
        <script>console.log("ignore me");</script>
      </head>
      <body>
        <nav>Home Characters News</nav>

        <main>
          <article>
            <h1>Spider-Man</h1>
            <p>Peter Parker is Spider-Man.</p>

            <h2>Origin and Abilities</h2>
            <p>Peter gained spider-like abilities.</p>

            <ul>
              <li>Enhanced strength</li>
              <li>Enhanced agility</li>
            </ul>
          </article>
        </main>

        <footer>Footer content should not be extracted.</footer>
      </body>
    </html>
    """

    result = extract_web_content(
        html,
        "https://www.marvel.com/characters/spider-man",
    )

    assert result.title == "Spider-Man"
    assert result.canonical_url == (
        "https://www.marvel.com/characters/spider-man"
    )
    assert result.description == "Spider-Man character profile"
    assert result.language == "en"

    assert "# Spider-Man" in result.text
    assert "## Origin and Abilities" in result.text
    assert "Peter Parker is Spider-Man." in result.text
    assert "- Enhanced strength" in result.text
    assert "- Enhanced agility" in result.text

    assert "Home Characters News" not in result.text
    assert "Footer content" not in result.text
    assert "console.log" not in result.text


def test_uses_page_title_when_h1_is_missing():
    html = """
    <html>
      <head>
        <title>Marvel Character Profile</title>
      </head>
      <body>
        <main>
          <p>Some character information.</p>
        </main>
      </body>
    </html>
    """

    result = extract_web_content(
        html,
        "https://www.marvel.com/example",
    )

    assert result.title == "Marvel Character Profile"


def test_uses_open_graph_title_when_other_titles_are_missing():
    html = """
    <html>
      <head>
        <meta property="og:title" content="Marvel Profile">
      </head>
      <body>
        <main>
          <p>Character information.</p>
        </main>
      </body>
    </html>
    """

    result = extract_web_content(
        html,
        "https://www.marvel.com/example",
    )

    assert result.title == "Marvel Profile"


def test_falls_back_to_generic_div_content():
    html = """
    <html>
      <body>
        <main>
          <div>Character information without paragraphs.</div>
        </main>
      </body>
    </html>
    """

    result = extract_web_content(
        html,
        "https://www.marvel.com/example",
    )

    assert "Character information without paragraphs." in result.text


def test_uses_original_url_when_canonical_is_missing():
    html = """
    <html>
      <body>
        <main><p>Character information.</p></main>
      </body>
    </html>
    """

    url = "https://www.marvel.com/example"

    result = extract_web_content(html, url)

    assert result.canonical_url == url


def test_rejects_empty_html():
    with pytest.raises(ValueError, match="HTML content is empty"):
        extract_web_content(
            "",
            "https://www.marvel.com/example",
        )


def test_rejects_invalid_page_url():
    with pytest.raises(ValueError, match="Invalid webpage URL"):
        extract_web_content(
            "<html><body><p>Content</p></body></html>",
            "file:///tmp/example.html",
        )


def test_rejects_pages_without_readable_content():
    html = """
    <html>
      <body>
        <main><script>console.log("nothing readable");</script></main>
      </body>
    </html>
    """

    with pytest.raises(ValueError, match="No readable content"):
        extract_web_content(
            html,
            "https://www.marvel.com/example",
        )

def test_does_not_duplicate_content_inside_nested_paragraph():
    html = """
    <html>
      <body>
        <main>
          <p class="text-left">
            <h3>OFFICIAL CHARACTER PROFILE</h3>
            <p>Batman is a skilled detective.</p>

            <h2>BATMAN'S ORIGIN</h2>
            <p>Bruce Wayne lost his parents as a child.</p>

            <h2>BATMAN'S POWERS</h2>
            <p>Batman relies on his intelligence and training.</p>
          </p>
        </main>
      </body>
    </html>
    """

    result = extract_web_content(
        html,
        "https://www.dc.com/characters/batman",
    )

    # Every piece of content should appear exactly once.
    assert result.text.count("OFFICIAL CHARACTER PROFILE") == 1
    assert result.text.count("Batman is a skilled detective.") == 1
    assert result.text.count("BATMAN'S ORIGIN") == 1
    assert result.text.count(
        "Bruce Wayne lost his parents as a child."
    ) == 1
    assert result.text.count("BATMAN'S POWERS") == 1
    assert result.text.count(
        "Batman relies on his intelligence and training."
    ) == 1

    # Heading hierarchy must remain intact.
    assert "### OFFICIAL CHARACTER PROFILE" in result.text
    assert "## BATMAN'S ORIGIN" in result.text
    assert "## BATMAN'S POWERS" in result.text