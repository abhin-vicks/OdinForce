import logging
from urllib.parse import urlsplit

from qdrant_client import AsyncQdrantClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.ingestion.embeddings import EmbeddingService
from backend.ingestion.sources.mediawiki import (
    MediaWikiDiscoveryResult,
    discover_avengers_roster_page_urls,
    discover_mediawiki_page_urls,
)
from backend.ingestion.sources.sitemap import discover_sitemap_urls, filter_sitemap_urls
from backend.ingestion.sources.text import discover_text_files
from backend.ingestion.video import canonicalize_curated_video_url
from backend.models.source import Source
from backend.services.documents import ingest_text_document
from backend.services.ingestion_jobs import enqueue_page_jobs
from backend.services.lifecycle import SourceInactiveError

logger = logging.getLogger(__name__)
MEDIAWIKI_MAX_PAGES = 100


def website_path_prefixes(base_uri: str) -> tuple[str, ...]:
    path = urlsplit(base_uri).path
    segments = [segment for segment in path.split("/") if segment]
    return (f"/{segments[0]}/",) if segments else ()


def validate_source_page_url(source: Source, page_url: str) -> str:
    if not source.is_active:
        raise SourceInactiveError(f"Source is inactive: {source.name}")
    if not source.base_uri:
        raise ValueError(f"Source has no configured location: {source.name}")

    allowed_urls = filter_sitemap_urls(
        [page_url],
        base_url=source.base_uri,
        allowed_path_prefixes=website_path_prefixes(source.base_uri),
        max_urls=1,
    )
    if not allowed_urls:
        raise ValueError(f"Page URL is outside the configured source scope: {page_url}")
    return allowed_urls[0]


async def ingest_source(
    db: AsyncSession,
    qdrant: AsyncQdrantClient,
    source: Source,
    embedding_service: EmbeddingService,
    *,
    redis_client=None,
    sync_run_id=None,
) -> list[dict]:
    """Discover a source and enqueue page-level work in PostgreSQL."""
    if not source.is_active:
        raise SourceInactiveError(f"Source is inactive: {source.name}")
    if not source.base_uri:
        raise ValueError(f"Source has no configured location: {source.name}")

    logger.info(
        "Starting source ingestion: name=%s type=%s uri=%s",
        source.name,
        source.source_type,
        source.base_uri,
    )

    discovery_complete = True
    if source.source_type == "video":
        page_urls = [canonicalize_curated_video_url(source.base_uri)]
    elif source.source_type == "text":
        files = discover_text_files(source.base_uri)
        if not files:
            raise ValueError(f"No text files found for source: {source.name}")
        results = []
        for file_path in files:
            results.append(
                await ingest_text_document(
                    db=db,
                    qdrant=qdrant,
                    source=source,
                    file_path=file_path,
                    embedding_service=embedding_service,
                )
            )
        return results
    elif source.source_type == "website":
        page_urls = await discover_sitemap_urls(
            base_url=source.base_uri,
            allowed_path_prefixes=website_path_prefixes(source.base_uri),
        )
        if not page_urls:
            raise ValueError(
                f"No eligible webpage URLs discovered for source: {source.name}"
            )
    elif source.source_type == "mediawiki":
        source_parts = urlsplit(source.base_uri)

        is_avengers_roster = (
            source_parts.hostname == "en.wikipedia.org"
            and source_parts.path.rstrip("/")
            == "/wiki/List_of_Avengers_members"
        )

        if is_avengers_roster:
            discovery = await discover_avengers_roster_page_urls(
                roster_url=source.base_uri,
            )

            if not discovery.complete:
                raise ValueError(
                    discovery.reason
                    or "Avengers roster discovery was incomplete."
                )

            page_urls = discovery.urls
            discovery_complete = True

            logger.info(
                "Avengers roster parsed: membership_entries=%s "
                "unique_character_articles=%s duplicate_article_urls=%s "
                "unresolved_members=%s",
                len(discovery.roster_entries),
                len(page_urls) - 1,
                discovery.duplicate_url_count,
                len(discovery.unresolved_entries),
            )

            if discovery.unresolved_entries:
                logger.warning(
                    "Avengers members without individual Wikipedia articles: %s",
                    ", ".join(
                        entry.character_name
                        for entry in discovery.unresolved_entries
                    ),
                )

        else:
            # Preserve the existing category-discovery behavior for
            # legacy MediaWiki sources. The old Marvel category source
            # remains disabled and will not be scheduled.
            discovery = await discover_mediawiki_page_urls(
                category_url=source.base_uri,
                max_pages=MEDIAWIKI_MAX_PAGES,
                include_metadata=True,
            )

            if isinstance(discovery, MediaWikiDiscoveryResult):
                page_urls = discovery.urls
                discovery_complete = discovery.complete
            else:
                page_urls = discovery
                discovery_complete = (
                    len(page_urls) < MEDIAWIKI_MAX_PAGES
                )

        if not page_urls:
            raise ValueError(
                f"No articles discovered for MediaWiki source: {source.name}"
            )
    else:
        raise ValueError(f"Unsupported source type: {source.source_type}")

    enqueue_kwargs = {}
    if redis_client is not None:
        enqueue_kwargs["redis_client"] = redis_client
    if sync_run_id is not None:
        enqueue_kwargs["sync_run_id"] = sync_run_id
    jobs_created = await enqueue_page_jobs(
        session=db,
        source_id=source.id,
        page_urls=page_urls,
        **enqueue_kwargs,
    )
    logger.info(
        "Source discovery completed: source=%s type=%s urls=%s jobs_created=%s",
        source.name,
        source.source_type,
        len(page_urls),
        jobs_created,
    )
    return [{
        "status": "discovered",
        "urls_discovered": len(page_urls),
        "jobs_created": jobs_created,
        "already_queued": len(page_urls) - jobs_created,
        "discovery_complete": discovery_complete,
    }]
