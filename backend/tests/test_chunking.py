import unittest

from backend.ingestion.chunking import chunk_text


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


if __name__ == "__main__":
    unittest.main()