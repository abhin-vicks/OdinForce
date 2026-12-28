
import logging

from urllib.parse import urlsplit

from sqlalchemy.ext.asyncio import AsyncSession
from qdrant_client import AsyncQdrantClient

from backend.models.source import Source
from backend.ingestion.embeddings import EmbeddingService
from backend.ingestion.sources.text import discover_text_files
from backend.ingestion.sources.sitemap import (
    discover_sitemap_urls,
    filter_sitemap_urls,
)
from backend.ingestion.sources.mediawiki import (
    discover_mediawiki_page_urls,
)
from backend.services.documents import ingest_text_document
from backend.ingestion.video import canonicalize_curated_video_url
from backend.services.ingestion_jobs import enqueue_page_jobs


logger = logging.getLogger(__name__)

MEDIAWIKI_MAX_PAGES = 100


def website_path_prefixes(base_uri: str) -> tuple[str, ...]:
    path = urlsplit(base_uri).path
    segments = [segment for segment in path.split("/") if segment]

    if not segments:
        return ()

    return (f"/{segments[0]}/",)


def validate_source_page_url(
    source: Source,
    page_url: str,
) -> str:
    if not source.is_active:
        raise ValueError(f"Source is inactive: {source.name}")

    if not source.base_uri:
        raise ValueError(
            f"Source has no configured location: {source.name}"
        )

    allowed_urls = filter_sitemap_urls(
        [page_url],
        base_url=source.base_uri,
        allowed_path_prefixes=website_path_prefixes(source.base_uri),
        max_urls=1,
    )

    if not allowed_urls:
        raise ValueError(
            f"Page URL is outside the configured source scope: {page_url}"
        )

    return allowed_urls[0]


async def ingest_source(
    db: AsyncSession,
    qdrant: AsyncQdrantClient,
    source: Source,
    embedding_service: EmbeddingService,
) -> list[dict]:
    """Discover and enqueue documents for a registered source."""

    if not source.is_active:
        raise ValueError(f"Source is inactive: {source.name}")

    if not source.base_uri:
        raise ValueError(
            f"Source has no configured location: {source.name}"
        )

    logger.info(
        "Starting source ingestion: name=%s type=%s uri=%s",
        source.name,
        source.source_type,
        source.base_uri,
    )

    if source.source_type == "video":
        video_url = canonicalize_curated_video_url(source.base_uri)
        jobs_created = await enqueue_page_jobs(
            session=db,
            source_id=source.id,
            page_urls=[video_url],
        )
        logger.info(
            "Curated video discovery completed: source=%s jobs_created=%s",
            source.name,
            jobs_created,
        )
        return [{
            "status": "discovered",
            "urls_discovered": 1,
            "jobs_created": jobs_created,
            "already_queued": 1 - jobs_created,
        }]

    if source.source_type == "text":
        files = discover_text_files(source.base_uri)

        if not files:
            raise ValueError(
                f"No text files found for source: {source.name}"
            )

        results = []

        for file_path in files:
            result = await ingest_text_document(
                db=db,
                qdrant=qdrant,
                source=source,
                file_path=file_path,
                embedding_service=embedding_service,
            )
            results.append(result)

        return results

    if source.source_type == "website":
        page_urls = await discover_sitemap_urls(
            base_url=source.base_uri,
            allowed_path_prefixes=website_path_prefixes(
                source.base_uri
            ),
        )

        if not page_urls:
            raise ValueError(
                f"No eligible webpage URLs discovered for source: "
                f"{source.name}"
            )

    elif source.source_type == "mediawiki":
        page_urls = await discover_mediawiki_page_urls(
            category_url=source.base_uri,
            max_pages=MEDIAWIKI_MAX_PAGES,
        )

        if not page_urls:
            raise ValueError(
                f"No articles discovered for MediaWiki source: "
                f"{source.name}"
            )

    else:
        raise ValueError(
            f"Unsupported source type: {source.source_type}"
        )

    jobs_created = await enqueue_page_jobs(
        session=db,
        source_id=source.id,
        page_urls=page_urls,
    )

    logger.info(
        "Source discovery completed: source=%s type=%s "
        "urls=%s jobs_created=%s",
        source.name,
        source.source_type,
        len(page_urls),
        jobs_created,
    )

    return [
        {
            "status": "discovered",
            "urls_discovered": len(page_urls),
            "jobs_created": jobs_created,
            "already_queued": len(page_urls) - jobs_created,
        }
    ]
