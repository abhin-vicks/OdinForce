from datetime import datetime, timezone
import asyncio
from datetime import datetime

import httpx

from backend.ingestion.sources.mediawiki import (
    MediaWikiPage,
    discover_avengers_roster_page_urls,
    parse_avengers_roster_page,
    render_avengers_roster_markdown,
)


ROSTER_URL = (
    "https://en.wikipedia.org/wiki/List_of_Avengers_members"
)

SECTIONS = [
    "Founding members",
    "1960s",
    "1970s",
    "1980s",
    "1990s",
    "2000s",
    "2010s",
    "2020s",
]


def make_roster_html():
    rows_by_section = {
        "Founding members": """
            <tr>
              <td><a rel="mw:WikiLink" href="./Iron_Man"
                     title="Iron Man">Iron Man</a><sup>[a]</sup></td>
              <td>Tony Stark</td>
            </tr>
        """,
        "1960s": """
            <tr>
              <td><a rel="mw:WikiLink" href="./Captain_America"
                     title="Captain America">Captain America</a></td>
              <td>Steve Rogers</td>
            </tr>
        """,
        "1970s": """
            <tr>
              <td><a rel="mw:WikiLink" href="./Black_Widow"
                     title="Black Widow">Black Widow</a></td>
              <td>Natasha Romanoff</td>
            </tr>
        """,
        "1980s": """
            <tr>
              <td><a rel="mw:WikiLink" href="./Thor_(Marvel_Comics)"
                     title="Thor (Marvel Comics)">Thor</a></td>
              <td>Thor</td>
            </tr>
        """,
        "1990s": """
            <tr>
              <td><a rel="mw:WikiLink" href="./Hawkeye"
                     title="Hawkeye">Hawkeye</a></td>
              <td>Clint Barton</td>
            </tr>
        """,
        "2000s": """
            <tr>
              <td><a rel="mw:WikiLink" href="./Vision_(Marvel_Comics)"
                     title="Vision (Marvel Comics)">Vision</a></td>
              <td>Vision</td>
            </tr>
        """,
        "2010s": """
            <tr>
              <td><a rel="mw:WikiLink" href="./Captain_Universe"
                     title="Captain Universe">Captain Universe</a></td>
              <td>Tamara Devoux</td>
            </tr>
            <tr>
              <td>Avenger X</td>
              <td>Cressida</td>
            </tr>
        """,
        "2020s": """
            <tr>
              <td><a rel="mw:WikiLink" href="./Captain_Universe#Brandy"
                     title="Captain Universe">Captain Beyond</a></td>
              <td>Elijah Jackson</td>
            </tr>
        """,
    }

    sections = []
    for section in SECTIONS:
        sections.append(
            f"""
            <h2>{section}</h2>
            <table class="wikitable">
              <tbody>
                <tr><th>Character</th><th>Name</th></tr>
                {rows_by_section[section]}
              </tbody>
            </table>
            """
        )

    # These sections must not be included in the comic membership roster.
    sections.append("""
        <h2>Honorary members</h2>
        <table class="wikitable">
          <tr>
            <td><a rel="mw:WikiLink" href="./Rick_Jones"
                   title="Rick Jones">Rick Jones</a></td>
          </tr>
        </table>
        <h2>In other media</h2>
        <table class="wikitable">
          <tr>
            <td><a rel="mw:WikiLink" href="./MCU_Character"
                   title="MCU Character">MCU Character</a></td>
          </tr>
        </table>
    """)

    return "<html><body>" + "\n".join(sections) + "</body></html>"


def test_discovers_unique_avengers_articles_and_tracks_unresolved_members():
    html = make_roster_html()

    def handler(request):
        assert request.url.raw_path == (
            b"/w/rest.php/v1/page/"
            b"List%20of%20Avengers%20members/with_html"
        )

        return httpx.Response(
            200,
            json={
                "title": "List of Avengers members",
                "key": "List_of_Avengers_members",
                "description": "Avengers membership roster",
                "language": "en",
                "html": html,
                "license": {
                    "title": "Creative Commons Attribution-Share Alike 4.0",
                    "url": "https://creativecommons.org/licenses/by-sa/4.0/",
                },
                "latest": {
                    "id": 123456,
                    "timestamp": "2026-12-31T10:00:00Z",
                },
            },
        )

    result = asyncio.run(
        discover_avengers_roster_page_urls(
            ROSTER_URL,
            transport=httpx.MockTransport(handler),
            request_interval=0,
        )
    )

    assert result.complete is True
    assert len(result.roster_entries) == 9
    assert len(result.unresolved_entries) == 1
    assert result.unresolved_entries[0].character_name == "Avenger X"

    # Seven unique character articles plus the roster itself.
    assert len(result.urls) == 8
    assert result.urls[0] == ROSTER_URL
    assert result.duplicate_url_count == 1

    assert (
        "https://en.wikipedia.org/wiki/Iron_Man"
        in result.urls
    )
    assert (
        "https://en.wikipedia.org/wiki/Captain_Universe"
        in result.urls
    )

    # The duplicate identity is preserved in roster metadata.
    captain_universe_entries = [
        entry
        for entry in result.roster_entries
        if entry.article_url
        == "https://en.wikipedia.org/wiki/Captain_Universe"
    ]
    assert len(captain_universe_entries) == 2
    assert {
        entry.character_name
        for entry in captain_universe_entries
    } == {"Captain Universe", "Captain Beyond"}

    # Honorary members and other-media characters are excluded.
    assert all(
        "Rick Jones" not in entry.character_name
        for entry in result.roster_entries
    )
    assert all(
        "MCU Character" not in entry.character_name
        for entry in result.roster_entries
    )


def test_marks_roster_incomplete_when_a_membership_section_is_missing():
    html = """
        <html><body>
          <h2>Founding members</h2>
          <table class="wikitable">
            <tr><th>Character</th></tr>
            <tr>
              <td><a rel="mw:WikiLink" href="./Iron_Man"
                     title="Iron Man">Iron Man</a></td>
            </tr>
          </table>
        </body></html>
    """

    def handler(request):
        return httpx.Response(
            200,
            json={
                "title": "List of Avengers members",
                "key": "List_of_Avengers_members",
                "html": html,
                "license": {
                    "title": "CC BY-SA 4.0",
                    "url": "https://creativecommons.org/licenses/by-sa/4.0/",
                },
                "latest": {
                    "id": 123456,
                    "timestamp": "2026-12-31T10:00:00Z",
                },
            },
        )

    result = asyncio.run(
        discover_avengers_roster_page_urls(
            ROSTER_URL,
            transport=httpx.MockTransport(handler),
            request_interval=0,
        )
    )

    assert result.complete is False
    assert result.reason is not None
    assert "1960s" in result.reason



def test_roster_parser_renders_membership_rows_as_searchable_text():
    page = MediaWikiPage(
        title="List of Avengers members",
        canonical_url=ROSTER_URL,
        html=make_roster_html(),
        description="Avengers membership roster",
        language="en",
        license_name="CC BY-SA 4.0",
        license_url="https://creativecommons.org/licenses/by-sa/4.0/",
        revision_id=123456,
        revision_timestamp=datetime.fromisoformat(
            "2026-12-31T10:00:00+00:00"
        ),
    )

    result = parse_avengers_roster_page(page)
    text = render_avengers_roster_markdown(result.roster_entries)

    assert result.complete is True
    assert "## Founding members" in text
    assert "### Iron Man" in text
    assert "- Name: Tony Stark" in text
    assert "## 1970s" in text
    assert "### Black Widow" in text
    assert "- Name: Natasha Romanoff" in text
    assert "### Avenger X" in text
    assert "no linked article" in text
    # Two distinct membership identities remain represented even though they
    # resolve to the same underlying article URL.
    assert "### Captain Universe" in text
    assert "### Captain Beyond" in text


def test_roster_parser_expands_rowspans_without_shifting_column_headers():
    html = """
        <html><body>
          <h2>Founding members</h2>
          <table class="wikitable">
            <tr>
              <th>Character</th>
              <th>Name</th>
              <th>Joined in</th>
              <th>Avengers team</th>
            </tr>
            <tr>
              <td><a rel="mw:WikiLink" href="./Iron_Man"
                     title="Iron Man">Iron Man</a></td>
              <td>Tony Stark</td>
              <td rowspan="2">Avengers #1 (September 1963)</td>
              <td>Avengers</td>
            </tr>
            <tr>
              <td><a rel="mw:WikiLink" href="./Wasp_(character)"
                     title="Wasp (character)">Wasp</a></td>
              <td>Janet van Dyne</td>
              <td>Avengers, West Coast Avengers</td>
            </tr>
          </table>
        </body></html>
    """

    page = MediaWikiPage(
        title="List of Avengers members",
        canonical_url="https://en.wikipedia.org/wiki/List_of_Avengers_members",
        html=html,
        description="Avengers membership roster",
        language="en",
        license_name="CC BY-SA 4.0",
        license_url="https://creativecommons.org/licenses/by-sa/4.0/",
        revision_id=123,
        revision_timestamp=datetime(2026, 12, 31, tzinfo=timezone.utc),
    )

    result = parse_avengers_roster_page(page)
    wasp = next(
        entry for entry in result.roster_entries
        if entry.character_name == "Wasp"
    )

    assert wasp.row_headers == (
        "Character", "Name", "Joined in", "Avengers team"
    )
    assert wasp.row_columns == (
        "Wasp",
        "Janet van Dyne",
        "Avengers #1 (September 1963)",
        "Avengers, West Coast Avengers",
    )

    rendered = render_avengers_roster_markdown([wasp])
    assert "- Name: Janet van Dyne" in rendered
    assert "- Joined in: Avengers #1 (September 1963)" in rendered
    assert "- Avengers team: Avengers, West Coast Avengers" in rendered
