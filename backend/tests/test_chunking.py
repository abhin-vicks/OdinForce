
import unittest

from backend.ingestion.chunking import (
    chunk_text,
    split_markdown_sections,
    chunk_markdown_recursive
)


class TestChunking(unittest.TestCase):

    def test_splits_text_into_chunks(self):
        text = " ".join(f"word{i}" for i in range(12))

        chunks = chunk_text(
            text,
            chunk_size=5,
            chunk_overlap=2,
        )

        self.assertEqual(len(chunks), 4)
        self.assertEqual(
            [len(chunk.split()) for chunk in chunks],
            [5, 5, 5, 3],
        )

    def test_does_not_create_fully_redundant_trailing_chunk(self):
        text = " ".join(f"word{i}" for i in range(11))

        chunks = chunk_text(
            text,
            chunk_size=5,
            chunk_overlap=2,
        )

        self.assertEqual(len(chunks), 3)
        self.assertEqual(
            [len(chunk.split()) for chunk in chunks],
            [5, 5, 5],
        )
        self.assertEqual(
            chunks[-1],
            "word6 word7 word8 word9 word10",
        )

    def test_preserves_overlap(self):
        text = " ".join(f"word{i}" for i in range(10))

        chunks = chunk_text(
            text,
            chunk_size=5,
            chunk_overlap=2,
        )

        first_chunk_words = chunks[0].split()
        second_chunk_words = chunks[1].split()

        self.assertEqual(
            first_chunk_words[-2:],
            second_chunk_words[:2],
        )

    def test_rejects_invalid_chunk_size(self):
        with self.assertRaises(ValueError):
            chunk_text("some text", chunk_size=0)

    def test_rejects_invalid_overlap(self):
        with self.assertRaises(ValueError):
            chunk_text("some text", chunk_size=5, chunk_overlap=5)

    def test_split_markdown_sections_preserves_heading_hierarchy(self):
        text = """# Spider-Man

## Origin

Peter was bitten by a radioactive spider.

### Abilities

He developed extraordinary abilities.

## Enemies

Green Goblin is one of his enemies.
"""

        sections = split_markdown_sections(text)

        self.assertEqual(
            sections[0]["heading"],
            "Spider-Man > Origin",
        )
        self.assertEqual(
            sections[1]["heading"],
            "Spider-Man > Origin > Abilities",
        )
        self.assertEqual(
            sections[2]["heading"],
            "Spider-Man > Enemies",
        )

    
    def test_ignores_headings_inside_code_blocks(self):
        text = """# Spider-Man

## Example

Some explanation.

```python
# This is a Python comment, not a heading.
print("Hello")
```

## Enemies

Green Goblin is an enemy.
"""

        sections = split_markdown_sections(text)

        self.assertEqual(len(sections), 2)
        self.assertEqual(
            sections[0]["heading"],
            "Spider-Man > Example",
        )
        self.assertEqual(
            sections[1]["heading"],
            "Spider-Man > Enemies",
        )
        self.assertIn(
            "# This is a Python comment",
            sections[0]["content"],
        )

    
    def test_chunk_markdown_recursive_preserves_headings(self):
        text = """# Spider-Man

## Origin

Peter Parker was bitten by a radioactive spider.
He developed extraordinary abilities.

## Enemies

Green Goblin is one of Spider-Man's enemies.
"""

        chunks = chunk_markdown_recursive(
            text,
            chunk_size=100,
            chunk_overlap=20,
        )

        self.assertEqual(len(chunks), 2)
        self.assertTrue(chunks[0].startswith(
            "Spider-Man > Origin"
        ))
        self.assertTrue(chunks[1].startswith(
            "Spider-Man > Enemies"
        ))

    def test_chunk_markdown_recursive_splits_large_sections(self):
        paragraphs = [
            " ".join(f"word{i}" for i in range(40))
            for _ in range(5)
        ]

        text = "# Spider-Man\n\n## Origin\n\n" + "\n\n".join(paragraphs)

        chunks = chunk_markdown_recursive(
            text,
            chunk_size=100,
            chunk_overlap=20,
        )

        self.assertGreater(len(chunks), 1)

        for chunk in chunks:
            self.assertTrue(
                chunk.startswith("Spider-Man > Origin")
            )

    def test_chunk_markdown_recursive_respects_chunk_size(self):
        text = """# Spider-Man

## Origin

Peter Parker was bitten by a radioactive spider.
He developed extraordinary abilities.

## Enemies

Green Goblin is one of Spider-Man's enemies.
"""

        chunks = chunk_markdown_recursive(
            text,
            chunk_size=100,
            chunk_overlap=20,
        )

        for chunk in chunks:
            self.assertLessEqual(
                len(chunk.split()),
                100,
            )




if __name__ == "__main__":
    unittest.main()
