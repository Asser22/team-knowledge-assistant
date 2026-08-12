from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from src.models import ExtractedChatMessage, ExtractedTask
from tests.fixtures.build_fixtures import ADMIN, USER_A, USER_B, USER_C

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture(scope="session")
def fixture_paths() -> tuple[Path, Path]:
    tasks = FIXTURE_DIR / "tasks.json"
    chat = FIXTURE_DIR / "chat.json"
    if not tasks.exists() or not chat.exists():
        from tests.fixtures.build_fixtures import write_fixtures

        return write_fixtures(FIXTURE_DIR)
    return tasks, chat


@pytest.fixture(scope="session")
def json_source(fixture_paths):
    from src.ingest.extract import JsonFileSource

    return JsonFileSource(*fixture_paths)


@pytest.fixture(scope="session")
def fixture_tasks(json_source) -> list[ExtractedTask]:
    return json_source.tasks()


@pytest.fixture(scope="session")
def fixture_chat(json_source, fixture_tasks) -> dict[str, list[ExtractedChatMessage]]:
    return json_source.chat_for_tasks([t.task_id for t in fixture_tasks])


@pytest.fixture
def user_a() -> str:
    return USER_A


@pytest.fixture
def user_b() -> str:
    return USER_B


@pytest.fixture
def user_c() -> str:
    return USER_C


@pytest.fixture
def admin_user() -> str:
    return ADMIN


@pytest.fixture
def sample_task() -> ExtractedTask:
    created = datetime(2026, 3, 2, 9, 0)
    return ExtractedTask(
        task_id="T-TEST",
        title="Test task",
        description="A short description.",
        status="open",
        created_at=created,
        updated_at=created + timedelta(days=1),
        creator_id=USER_A,
        assignee_ids=[USER_A, USER_C],
    )


TEST_COLLECTION = "taskedin_test_fixtures"


def _qdrant_available() -> bool:
    try:
        from src.search import collection

        collection.get_client().get_collections()
        return True
    except Exception:
        return False


def _models_available() -> bool:
    """True when the embedding and reranking models are present locally.

    Checked without loading them, so collection setup is not blocked by a
    multi-gigabyte model load in an environment that has no models at all.
    """
    from huggingface_hub import try_to_load_from_cache

    from src import config

    for repo in (config.get("models", "embedding"), config.get("models", "reranker")):
        if try_to_load_from_cache(repo, "config.json") is None:
            return False
    return True


@pytest.fixture(scope="session")
def qdrant_client():
    if not _qdrant_available():
        pytest.skip("Qdrant is not running; start it with docker compose up -d")

    from src.search import collection

    return collection.get_client()


@pytest.fixture(scope="session")
def indexed_collection(qdrant_client, fixture_tasks, fixture_chat) -> str:
    """A Qdrant collection loaded with the fixture pieces, built once per session."""
    if not _models_available():
        pytest.skip(
            "the embedding and reranking models are not downloaded; "
            "run python -m scripts.download_models"
        )

    from src.ingest import indexer, pipeline
    from src.search import collection

    collection.create_collection(qdrant_client, TEST_COLLECTION, recreate=True)

    pieces = []
    for task in fixture_tasks:
        pieces.extend(pipeline.build_pieces_for_task(task, fixture_chat.get(task.task_id, [])))

    indexer.index_pieces(qdrant_client, pieces, TEST_COLLECTION)
    return TEST_COLLECTION


def make_messages(
    task_id: str,
    count: int,
    start: datetime | None = None,
    gap_minutes: float = 30,
    author_ids: list[str] | None = None,
) -> list[ExtractedChatMessage]:
    start = start or datetime(2026, 3, 2, 9, 0)
    authors = author_ids or [USER_A, USER_C]
    return [
        ExtractedChatMessage(
            message_id=f"{task_id}-m{i + 1}",
            task_id=task_id,
            author_id=authors[i % len(authors)],
            text=f"Message number {i + 1} with enough words to be realistic.",
            sent_at=start + timedelta(minutes=gap_minutes * i),
        )
        for i in range(count)
    ]
