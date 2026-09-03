"""Minimal API for the proof of concept, Appendix E.

uvicorn src.api.main:app --reload --port 8000
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.engine import Engine

from src import pipeline
from src.api import auth, conversations, stream
from src.api.auth import current_user_id
from src.generate import headline
from src.models import AskRequest, AskResponse
from src.search import collection
from src.sql import connect

app = FastAPI(title="TaskedIn Internal Chatbot", version="0.1.0")
app.include_router(stream.router)

_PAGE = Path(__file__).parent / "web" / "index.html"


@app.get("/logo.png", include_in_schema=False)
async def logo() -> FileResponse:
    """The brand mark, when somebody has put the file here.

    The page draws the mark itself and uses this instead when it loads, so the
    repository carries no image and a real one can be dropped in without a change.
    """
    file = _PAGE.parent / "logo.png"
    if not file.exists():
        raise HTTPException(status_code=404, detail="no logo file")
    return FileResponse(file, media_type="image/png")


@app.get("/", include_in_schema=False)
async def home() -> FileResponse:
    """The chat interface. It calls /ask/stream, so it needs no build step."""
    return FileResponse(_PAGE, media_type="text/html")


_engine: Engine | None = None


def get_engine() -> Engine | None:
    """Read-only connection to the task database, used by the counting path.

    Read-only is enforced by the driver rather than only by the safety check, so a
    query that got past every rule in `safety` still cannot change anything. See
    src/sql/connect.py.

    Returns None when no connection is configured, which makes the counting path
    unavailable rather than making the whole service fail.
    """
    global _engine
    if _engine is None:
        url = os.environ.get("TASKEDIN_DB_URL")
        if not url:
            return None
        _engine = connect.read_only_engine(url, pool_pre_ping=True)
    return _engine


@app.post("/ask", response_model=AskResponse)
async def ask(
    request: AskRequest,
    user_id: str = Depends(current_user_id),
) -> AskResponse:
    """Answer a question as the authenticated user.

    The identity is never taken from the request body. Any identity-looking field
    a client sends is ignored by construction: AskRequest has no such field.
    """
    result = pipeline.ask(
        request.question,
        user_id,
        qdrant=collection.get_client(),
        engine=get_engine(),
        history=conversations.store.history(user_id, request.conversation_id),
        conversation_id=request.conversation_id,
    )

    conversations.store.record(user_id, result.conversation_id, request.question, result.answer)

    return AskResponse(
        answer=result.answer,
        headline=headline.for_answer(result.answer, result.sql_criteria, result.route),
        citations=result.citations,
        route=result.route,  # type: ignore[arg-type]
        sql_used=result.sql_used,
        sql_criteria=result.sql_criteria,
        coverage=result.coverage,  # type: ignore[arg-type]
        conversation_id=result.conversation_id,
    )


class IdentitiesResponse(BaseModel):
    identities: list[str]


@app.get("/identities", response_model=IdentitiesResponse)
async def demo_identities() -> IdentitiesResponse:
    """Identities to ask as, for the development interface.

    Read from the database rather than listed in the code, for the reason in
    src/sql/identities.py: no identifier from the source system belongs in a tracked
    file, and a page that reads them works against whatever data is loaded. Everyone is
    listed, ordered so that the ones who answer every kind of question with a real
    figure come first.

    Only while development auth is on. That mode already lets a caller name any
    identity in a header, so this discloses nothing it does not already allow, and
    with real login in place both go away together.
    """
    if not auth.dev_mode_enabled():
        raise HTTPException(status_code=404, detail="not found")

    engine = get_engine()
    if engine is None:
        return IdentitiesResponse(identities=[])
    from src.sql import identities

    return IdentitiesResponse(identities=identities.for_demonstration(engine))


class HealthResponse(BaseModel):
    status: str
    qdrant: str
    model: str
    database: str
    indexed_pieces: int
    last_ingestion: datetime | None = None


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    qdrant_state, pieces, last_ingestion = _check_qdrant()
    model_state = _check_model()
    database_state = _check_database()

    # The database is part of the verdict. It was not, so a database that could not
    # be reached, or one with no statistics, still reported the system as "ok" while
    # every counting question either failed or timed out.
    parts = (qdrant_state, model_state, database_state)
    overall = "ok" if all(state == "ok" for state in parts) else "degraded"

    return HealthResponse(
        status=overall,
        qdrant=qdrant_state,
        model=model_state,
        database=database_state,
        indexed_pieces=pieces,
        last_ingestion=last_ingestion,
    )


class IngestRequest(BaseModel):
    since: datetime | None = None
    full_rebuild: bool = False


@app.post("/admin/ingest")
async def trigger_ingest(
    request: IngestRequest,
    background_tasks: BackgroundTasks,
    user_id: str = Depends(current_user_id),
) -> dict[str, str]:
    """Restricted to administrators. Runs as a background job."""
    if not _is_administrator(user_id):
        raise HTTPException(status_code=403, detail="administrators only")

    tasks_file = os.environ.get("TASKEDIN_TASKS_FILE")
    if not tasks_file:
        raise HTTPException(
            status_code=503,
            detail="no data source is configured; set TASKEDIN_TASKS_FILE or configure the task database",
        )

    from src.ingest import extract, run

    background_tasks.add_task(
        run.run_ingestion,
        extract.JsonFileSource(tasks_file, os.environ.get("TASKEDIN_CHAT_FILE")),
        since=request.since,
        full_rebuild=request.full_rebuild,
    )
    return {"status": "started"}


def _check_qdrant() -> tuple[str, int, datetime | None]:
    try:
        client = collection.get_client()
        count = collection.indexed_piece_count(client)
        # A reachable but empty collection is reported as empty rather than ok. It
        # answers every question with "I found nothing", which reads as a broken
        # system when it is usually the wrong collection name: config.yaml names the
        # one the server builds, and local data often sits in another. Set
        # QDRANT_COLLECTION to point at it.
        return ("ok" if count else "empty"), count, _last_ingestion()
    except Exception as exc:
        # Reported rather than swallowed. The first health call after a restart came
        # back "unavailable" while Qdrant was up and answering, and the interface drew
        # a red dot on a working system. Without the reason there was nothing to tell
        # a slow first connection apart from a wrong address.
        return f"unavailable: {type(exc).__name__}", 0, None


def _last_ingestion() -> datetime | None:
    from src.ingest import state

    return state.last_run_finished_at()


def _check_model() -> str:
    from src.generate import llm

    return "ok" if llm.is_available() else "unavailable"


def _check_database() -> str:
    """Reachable, and fast enough to answer with.

    Connecting is not enough. The fault that made counting unusable was a database
    with no index statistics: it connects, every table is there, every index is there,
    and the query planner has no idea what is in them, so it guesses. One counting
    query took 18.5 seconds against a 10 second budget, was cancelled, and the question
    fell through to the search path, which answered a counting question out of prose.

    Nothing about that database looks wrong from outside, which is why it belongs here
    rather than in a note somebody has to remember. A rebuilt database reports
    "no statistics" until ANALYZE has run.
    """
    engine = get_engine()
    if engine is None:
        return "not configured"
    try:
        with engine.connect() as connection:
            if not _has_index_statistics(connection):
                return "no statistics: counting queries will be slow, run ANALYZE"
            return "ok"
    except Exception:
        return "unavailable"


def _has_index_statistics(connection) -> bool:
    """Whether ANALYZE has been run on this database."""
    try:
        return bool(
            connection.execute(
                text("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sqlite_stat1'")
            ).scalar()
        )
    except Exception:
        # Not SQLite. Other engines keep statistics of their own and do not expose
        # them here, so this check does not apply and must not fail the health report.
        return True


def _is_administrator(user_id: str) -> bool:
    admins = {
        a.strip() for a in os.environ.get("TASKEDIN_ADMIN_USER_IDS", "").split(",") if a.strip()
    }
    return user_id in admins
