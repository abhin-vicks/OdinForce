import re

def chunk_text(
    text: str,
    chunk_size: int = 500,
    chunk_overlap: int = 50,
) -> list[str]:
    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than 0")

    if chunk_overlap < 0:
        raise ValueError("chunk_overlap cannot be negative")

    if chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be smaller than chunk_size")

    words = text.split()

    chunks = []
    start = 0

    while start < len(words):
        end = start + chunk_size

        chunk = " ".join(words[start:end])
        chunks.append(chunk)

        # Stop if this chunk has already reached the end.
        # Otherwise, the next chunk could be entirely redundant.
        if end >= len(words):
            break

        start += chunk_size - chunk_overlap

    return chunks


def chunk_text_by_paragraphs(
    text: str,
    chunk_size: int = 500,
    chunk_overlap: int = 50,
) -> list[str]:
    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than 0")

    if chunk_overlap < 0:
        raise ValueError("chunk_overlap cannot be negative")

    if chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be smaller than chunk_size")

    paragraphs = [
        paragraph.strip()
        for paragraph in text.split("\n\n")
        if paragraph.strip()
    ]

    chunks = []
    current_paragraphs = []
    current_word_count = 0

    for paragraph in paragraphs:
        paragraph_word_count = len(paragraph.split())

        if (
            current_paragraphs
            and current_word_count + paragraph_word_count > chunk_size
        ):
            chunks.append("\n\n".join(current_paragraphs))

            overlap_paragraphs = []
            overlap_word_count = 0

            for previous_paragraph in reversed(current_paragraphs):
                previous_word_count = len(previous_paragraph.split())

                if overlap_word_count + previous_word_count > chunk_overlap:
                    break

                overlap_paragraphs.insert(0, previous_paragraph)
                overlap_word_count += previous_word_count

            current_paragraphs = overlap_paragraphs
            current_word_count = overlap_word_count

        current_paragraphs.append(paragraph)
        current_word_count += paragraph_word_count

    if current_paragraphs:
        chunks.append("\n\n".join(current_paragraphs))

    return chunks



def chunk_text_recursive(
    text: str,
    chunk_size: int = 500,
    chunk_overlap: int = 50,
) -> list[str]:
    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than 0")

    if chunk_overlap < 0:
        raise ValueError("chunk_overlap cannot be negative")

    if chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be smaller than chunk_size")

    # Reserve space for overlap in every final chunk.
    content_size = chunk_size - chunk_overlap

    separators = ["\n\n", ". ", " "]

    def split_text(text: str, separator_index: int = 0) -> list[str]:
        if len(text.split()) <= content_size:
            return [text.strip()] if text.strip() else []

        if separator_index >= len(separators):
            words = text.split()
            return [
                " ".join(words[i : i + content_size])
                for i in range(0, len(words), content_size)
            ]

        separator = separators[separator_index]
        parts = text.split(separator)

        chunks = []
        current_parts = []

        for part in parts:
            candidate = separator.join(current_parts + [part])

            if len(candidate.split()) <= content_size:
                current_parts.append(part)
                continue

            if current_parts:
                current_text = separator.join(current_parts).strip()
                chunks.extend(split_text(current_text, separator_index + 1))
                current_parts = []

            if len(part.split()) > content_size:
                chunks.extend(split_text(part, separator_index + 1))
            else:
                current_parts.append(part)

        if current_parts:
            current_text = separator.join(current_parts).strip()
            chunks.extend(split_text(current_text, separator_index + 1))

        return chunks

    raw_chunks = split_text(text.strip())

    chunks = []

    for chunk in raw_chunks:
        if not chunks:
            chunks.append(chunk)
            continue

        # Extract complete sentences from the previous chunk.
        previous_text = raw_chunks[len(chunks) - 1]
        sentences = re.split(r"(?<=[.!?])\s+", previous_text.strip())

        overlap_sentences = []
        overlap_word_count = 0

        for sentence in reversed(sentences):
            sentence_word_count = len(sentence.split())

            # Keep at least one complete sentence when possible.
            if (
                overlap_sentences
                and overlap_word_count + sentence_word_count > chunk_overlap
            ):
                break

            overlap_sentences.insert(0, sentence)
            overlap_word_count += sentence_word_count

            if overlap_word_count >= chunk_overlap:
                break

        overlap_text = " ".join(overlap_sentences)

        combined = f"{overlap_text} {chunk}".strip() if overlap_text else chunk
        chunks.append(combined)

    return chunks


def split_markdown_sections(text: str) -> list[dict[str, str]]:
    sections = []
    heading_stack = []
    current_content = []
    inside_code_block = False
    code_fence = None

    for line in text.splitlines():
        stripped_line = line.strip()

        # Detect the start or end of a fenced code block.
        if stripped_line.startswith(("```", "~~~")):
            fence = stripped_line[:3]

            if not inside_code_block:
                inside_code_block = True
                code_fence = fence
            elif fence == code_fence:
                inside_code_block = False
                code_fence = None

            current_content.append(line)
            continue

        # Headings inside code blocks are ordinary code.
        if not inside_code_block:
            match = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)

            if match:
                if current_content:
                    sections.append({
                        "heading": " > ".join(heading_stack),
                        "content": "\n".join(current_content).strip(),
                    })
                    current_content = []

                level = len(match.group(1))
                heading = match.group(2).strip()

                heading_stack = heading_stack[:level - 1]
                heading_stack.append(heading)

                continue

        current_content.append(line)

    if current_content:
        sections.append({
            "heading": " > ".join(heading_stack),
            "content": "\n".join(current_content).strip(),
        })

    return [
        section for section in sections
        if section["content"]
    ]


def chunk_markdown_recursive(
    text: str,
    chunk_size: int = 500,
    chunk_overlap: int = 50,
) -> list[str]:
    sections = split_markdown_sections(text)

    chunks = []

    for section in sections:
        heading = section["heading"]
        content = section["content"]

        heading_word_count = len(heading.split())

        # Reserve space for the heading in every chunk.
        effective_chunk_size = chunk_size - heading_word_count

        if effective_chunk_size <= chunk_overlap:
            raise ValueError(
                f"Heading is too long for the configured chunk size: {heading}"
            )

        section_chunks = chunk_text_recursive(
            content,
            chunk_size=effective_chunk_size,
            chunk_overlap=chunk_overlap,
        )

        for chunk in section_chunks:
            if heading:
                chunk = f"{heading}\n\n{chunk}"

            chunks.append(chunk)

    return chunks

