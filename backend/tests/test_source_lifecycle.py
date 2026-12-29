from backend.services.source_sync import (
    calculate_failure_backoff,
    default_sync_interval_seconds,
    summarize_sync_results,
)


def test_default_source_sync_intervals():
    assert default_sync_interval_seconds("mediawiki") == 12 * 60 * 60
    assert default_sync_interval_seconds("website") == 24 * 60 * 60
    assert default_sync_interval_seconds("video") == 24 * 60 * 60
    assert default_sync_interval_seconds("unknown") == 24 * 60 * 60


def test_failure_backoff_grows_exponentially_and_is_capped():
    assert calculate_failure_backoff(1, 300, 21600) == 300
    assert calculate_failure_backoff(2, 300, 21600) == 600
    assert calculate_failure_backoff(3, 300, 21600) == 1200
    assert calculate_failure_backoff(20, 300, 21600) == 21600
    assert calculate_failure_backoff(0, 300, 21600) == 0


def test_sync_result_summary_counts_discovery_jobs():
    summary = summarize_sync_results([
        {
            "status": "discovered",
            "urls_discovered": 12,
            "jobs_created": 8,
            "already_queued": 4,
        }
    ])
    assert summary == {
        "discovered_count": 12,
        "queued_count": 8,
        "already_queued_count": 4,
        "failed_count": 0,
    }


def test_sync_result_summary_handles_directly_ingested_text_files():
    summary = summarize_sync_results([
        {"status": "indexed", "chunks_indexed": 4},
        {"status": "skipped", "chunks_indexed": 0},
    ])
    assert summary["discovered_count"] == 2
