import asyncio

from uuid import uuid4

from sqlalchemy.dialects import postgresql

from backend.services.ingestion_jobs import enqueue_page_jobs


class FakeScalars:
    def all(self):
        return [uuid4(), uuid4()]


class FakeResult:
    rowcount = 2

    def scalars(self):
        return FakeScalars()

class FakeSession:
    def __init__(self):
        self.statement = None
        self.commit_count = 0

    async def execute(self, statement):
        self.statement = statement
        return FakeResult()

    async def commit(self):
        self.commit_count += 1


def test_enqueues_page_jobs_with_duplicate_protection():
    session = FakeSession()
    source_id = uuid4()

    urls = [
        "https://www.dc.com/characters/batman",
        "https://www.dc.com/characters/superman",
        "https://www.dc.com/characters/batman",
    ]

    result = asyncio.run(
        enqueue_page_jobs(
            session=session,
            source_id=source_id,
            page_urls=urls,
        )
    )

    assert result == 2
    assert session.commit_count == 1

    compiled = str(
        session.statement.compile(
            dialect=postgresql.dialect()
        )
    )

    assert "ON CONFLICT" in compiled
    assert "DO NOTHING" in compiled
    assert "job_type = 'page'" in compiled
    assert "status IN ('pending', 'running')" in compiled
    assert "RETURNING ingestion_jobs.id" in compiled


def test_empty_page_list_does_not_execute_or_commit():
    session = FakeSession()

    result = asyncio.run(
        enqueue_page_jobs(
            session=session,
            source_id=uuid4(),
            page_urls=[],
        )
    )

    assert result == 0
    assert session.statement is None
    assert session.commit_count == 0