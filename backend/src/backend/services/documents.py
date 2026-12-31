
import hashlib

from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urldefrag, urlsplit

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from qdrant_client import AsyncQdrantClient

from backend.models.document import Document
from backend.models.source import Source
from backend.ingestion.pipeline import ingest_text_file
from backend.ingestion.chunking import chunk_markdown_recursive
from backend.ingestion.embeddings import EmbeddingService
from backend.ingestion.extractors.web import extract_web_content
from backend.ingestion.sources.web import fetch_web_page
from backend.ingestion.sources.mediawiki import (
    fetch_mediawiki_page,
    is_avengers_roster_url,
    parse_avengers_roster_page,
    render_avengers_roster_markdown,
)
from backend.services.vector_store import (
    index_document_chunks,
    sync_document_active_payload_from_db,
)


WEB_CHUNK_SIZE = 500
WEB_CHUNK_OVERLAP = 50

WEB_CHUNKING_VERSION = "markdown-recursive-v1"
MEDIAWIKI_CHUNKING_VERSION = "mediawiki-markdown-recursive-v1"

AVENGERS_ROSTER_PARSER_VERSION = "avengers-roster-grid-v2"

MEDIAWIKI_EXCLUDED_SECTION_HEADINGS = frozenset({
    "References",
    "External links",
    "Further reading",
    "Notes",
    "Bibliography",
    "Citations",
    "Sources",
    "See also",
    "In other media",
})


def _get_origin(url: str) -> tuple[str, str, int] | None:
    try:
        parts = urlsplit(url)

        if (
            parts.scheme.lower() not in {"http", "https"}
            or not parts.hostname
            or parts.username
            or parts.password
        ):
            return None

        scheme = parts.scheme.lower()
        hostname = parts.hostname.lower().rstrip(".")
        port = parts.port or (443 if scheme == "https" else 80)

        return scheme, hostname, port

    except ValueError:
        return None


def resolve_canonical_source_uri(
    canonical_url: str,
    final_url: str,
) -> str:
    """Accept a canonical URL only from the exact fetched origin."""

    canonical_origin = _get_origin(canonical_url)
    final_origin = _get_origin(final_url)

    if canonical_origin is not None and canonical_origin == final_origin:
        return urldefrag(canonical_url)[0]

    return urldefrag(final_url)[0]


async def _ingest_prepared_document(
    db: AsyncSession,
    qdrant: AsyncQdrantClient,
    source: Source,
    embedding_service: EmbeddingService,
    *,
    title: str,
    source_uri: str,
    media_type: str,
    content_type: str,
    checksum: str,
    chunks: list[str],
    chunk_metadata: list[dict] | None = None,
    description: str | None = None,
    language: str | None = None,
    original_filename: str | None = None,
    license_name: str | None = None,
    license_url: str | None = None,
    attribution: str | None = None,
    external_revision_id: int | None = None,
    external_revision_timestamp: datetime | None = None,
    source_discovery_uri: str | None = None,
) -> dict:
    """Shared persistence and indexing logic."""

    if not chunks:
        raise ValueError(
            f"No text chunks extracted from document: {source_uri}"
        )

    discovery_uri = source_discovery_uri or source_uri
    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(Document).where(
            Document.source_id == source.id,
            or_(
                Document.source_uri == source_uri,
                Document.source_discovery_uri == discovery_uri,
            ),
        )
    )

    document = result.scalar_one_or_none()

    if (
        document is not None
        and document.checksum == checksum
        and document.status == "indexed"
    ):
        document.source_discovery_uri = discovery_uri
        document.last_seen_at = now
        document.missing_discovery_count = 0
        # A document automatically removed by reconciliation may be restored
        # after a successful fetch. An admin-disabled document stays disabled.
        if document.removal_confirmed_at is not None:
            document.is_active = True
        document.removal_confirmed_at = None
        await db.commit()
        # An unchanged document may have been deactivated by a previous
        # reconciliation. Re-enable its existing vectors without re-embedding.
        await sync_document_active_payload_from_db(db, qdrant, document.id)
        await db.commit()
        return {
            "document_id": str(document.id),
            "filename": original_filename or title,
            "title": title,
            "source_uri": source_uri,
            "status": "skipped",
            "sync_outcome": "unchanged",
            "chunks_indexed": 0,
        }

    metadata = {
        "title": title,
        "description": description,
        "language": language,
        "source_type": source.source_type,
        "media_type": media_type,
        "original_filename": original_filename,
        "content_type": content_type,
        "checksum": checksum,
        "license_name": license_name,
        "license_url": license_url,
        "attribution": attribution,
        "external_revision_id": external_revision_id,
        "external_revision_timestamp": external_revision_timestamp,
    }

    is_new_document = document is None
    if document is None:
        document = Document(
            source_id=source.id,
            source_uri=source_uri,
            source_discovery_uri=discovery_uri,
            last_seen_at=now,
            missing_discovery_count=0,
            status="processing",
            **metadata,
        )
        db.add(document)

    else:
        for field, value in metadata.items():
            setattr(document, field, value)
        document.source_discovery_uri = discovery_uri
        document.last_seen_at = now
        document.status = "processing"

    await db.commit()
    await db.refresh(document)

    document_id = document.id

    try:
        chunks_indexed = await index_document_chunks(
            db=db,
            qdrant=qdrant,
            document_id=document_id,
            chunks=chunks,
            embedding_service=embedding_service,
            chunk_metadata=chunk_metadata,
        )

        document = await db.get(Document, document_id)

        if document is None:
            raise RuntimeError(
                f"Document disappeared during indexing: {document_id}"
            )

        document.status = "indexed"
        # Preserve the lifecycle state written with the indexed Qdrant payload.
        # A concurrent admin deactivation may have happened after the upsert.
        document.source_discovery_uri = discovery_uri
        document.last_seen_at = datetime.now(timezone.utc)
        document.last_ingested_at = datetime.now(timezone.utc)
        document.missing_discovery_count = 0
        document.removal_confirmed_at = None
        await db.commit()

        # The points were upserted with is_active=False. Reconcile payloads
        # only after PostgreSQL has committed, preserving fail-closed behavior.
        await sync_document_active_payload_from_db(db, qdrant, document_id)
        await db.commit()

        return {
            "document_id": str(document_id),
            "filename": original_filename or title,
            "title": title,
            "source_uri": source_uri,
            "status": "indexed",
            "sync_outcome": "new" if is_new_document else "changed",
            "chunks_indexed": chunks_indexed,
        }

    except Exception:
        await db.rollback()

        document = await db.get(Document, document_id)

        if document is not None:
            document.status = "failed"
            await db.commit()

        raise


async def ingest_text_document(
    db: AsyncSession,
    qdrant: AsyncQdrantClient,
    source: Source,
    file_path: Path,
    embedding_service: EmbeddingService,
) -> dict:
    """Ingest a local text file."""

    file_bytes = file_path.read_bytes()

    checksum = hashlib.sha256(file_bytes).hexdigest()
    source_uri = file_path.as_uri()
    chunks = ingest_text_file(str(file_path))

    return await _ingest_prepared_document(
        db=db,
        qdrant=qdrant,
        source=source,
        embedding_service=embedding_service,
        title=file_path.stem,
        source_uri=source_uri,
        media_type="text",
        content_type="text/plain",
        checksum=checksum,
        chunks=chunks,
        original_filename=file_path.name,
    )


async def ingest_web_document(
    db: AsyncSession,
    qdrant: AsyncQdrantClient,
    source: Source,
    page_url: str,
    embedding_service: EmbeddingService,
) -> dict:
    """Fetch, extract, chunk and index one ordinary webpage."""

    fetched_page = await fetch_web_page(page_url)

    extracted_page = extract_web_content(
        html=fetched_page.html,
        page_url=fetched_page.final_url,
    )

    source_uri = resolve_canonical_source_uri(
        extracted_page.canonical_url,
        fetched_page.final_url,
    )

    chunks = chunk_markdown_recursive(
        extracted_page.text,
        chunk_size=WEB_CHUNK_SIZE,
        chunk_overlap=WEB_CHUNK_OVERLAP,
    )

    checksum_content = "\n\n".join([
        extracted_page.title,
        extracted_page.description or "",
        extracted_page.language or "",
        source_uri,
        extracted_page.text,
        f"chunking_version={WEB_CHUNKING_VERSION}",
        f"chunk_size={WEB_CHUNK_SIZE}",
        f"chunk_overlap={WEB_CHUNK_OVERLAP}",
    ])

    checksum = hashlib.sha256(
        checksum_content.encode("utf-8")
    ).hexdigest()

    return await _ingest_prepared_document(
        db=db,
        qdrant=qdrant,
        source=source,
        embedding_service=embedding_service,
        title=extracted_page.title,
        description=extracted_page.description,
        language=extracted_page.language,
        source_uri=source_uri,
        source_discovery_uri=page_url,
        media_type="webpage",
        content_type=fetched_page.content_type,
        checksum=checksum,
        chunks=chunks,
    )


async def ingest_mediawiki_document(
    db: AsyncSession,
    qdrant: AsyncQdrantClient,
    source: Source,
    page_url: str,
    embedding_service: EmbeddingService,
) -> dict:
    """Fetch and ingest a licensed MediaWiki article."""

    wiki_page = await fetch_mediawiki_page(page_url)

    extracted_page = extract_web_content(
        html=wiki_page.html,
        page_url=wiki_page.canonical_url,
        excluded_section_headings=MEDIAWIKI_EXCLUDED_SECTION_HEADINGS,
    )

    # MediaWiki's generic prose extractor intentionally does not turn HTML
    # tables into text. The Avengers roster is table-driven, so parse the
    # already-fetched revision and append one explicit text record per row.
    extracted_text = extracted_page.text
    if is_avengers_roster_url(wiki_page.canonical_url) or is_avengers_roster_url(page_url):
        roster_result = parse_avengers_roster_page(wiki_page)
        roster_markdown = render_avengers_roster_markdown(
            roster_result.roster_entries
        )
        extracted_text = f"{extracted_text}\n\n{roster_markdown}"
        if not roster_result.complete:
            extracted_text += (
                "\n\n## Roster discovery warning\n\n"
                f"{roster_result.reason or 'The roster may be incomplete.'}"
            )

    source_uri = wiki_page.canonical_url

    title = extracted_page.title or wiki_page.title
    description = (
        extracted_page.description
        or wiki_page.description
    )
    language = (
        extracted_page.language
        or wiki_page.language
    )

    chunks = chunk_markdown_recursive(
        extracted_text,
        chunk_size=WEB_CHUNK_SIZE,
        chunk_overlap=WEB_CHUNK_OVERLAP,
    )

    attribution = (
        f"{title} by Wikipedia contributors. "
        f"Source: {source_uri}. "
        f"Revision ID: {wiki_page.revision_id}. "
        f"Revision timestamp: {wiki_page.revision_timestamp.isoformat()}. "
        f"License: {wiki_page.license_name} "
        f"({wiki_page.license_url}). "
        "Changes: article HTML extracted, low-value sections excluded, and "
        "content segmented into heading-aware chunks for retrieval. "
        + (
            "Avengers membership table rows were converted into structured text."
            if is_avengers_roster_url(wiki_page.canonical_url)
            or is_avengers_roster_url(page_url)
            else ""
        )
    )

    checksum_components = [
        title,
        description or "",
        language or "",
        source_uri,
        extracted_text,
        wiki_page.license_name,
        wiki_page.license_url,
        str(wiki_page.revision_id),
        wiki_page.revision_timestamp.isoformat(),
        f"chunking_version={MEDIAWIKI_CHUNKING_VERSION}",
        f"chunk_size={WEB_CHUNK_SIZE}",
        f"chunk_overlap={WEB_CHUNK_OVERLAP}",
    ]
    if (
        is_avengers_roster_url(wiki_page.canonical_url)
        or is_avengers_roster_url(page_url)
    ):
        checksum_components.append(
            f"roster_parser_version={AVENGERS_ROSTER_PARSER_VERSION}"
        )
    checksum_content = "\n\n".join(checksum_components)

    checksum = hashlib.sha256(
        checksum_content.encode("utf-8")
    ).hexdigest()

    return await _ingest_prepared_document(
        db=db,
        qdrant=qdrant,
        source=source,
        embedding_service=embedding_service,
        title=title,
        description=description,
        language=language,
        source_uri=source_uri,
        source_discovery_uri=page_url,
        media_type="webpage",
        content_type="text/html",
        checksum=checksum,
        chunks=chunks,
        license_name=wiki_page.license_name,
        license_url=wiki_page.license_url,
        attribution=attribution,
        external_revision_id=wiki_page.revision_id,
        external_revision_timestamp=wiki_page.revision_timestamp,
    )
