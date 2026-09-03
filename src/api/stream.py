"""The same answer as /ask, reported stage by stage while it is being worked out.

A counting question takes about forty seconds on this hardware, nearly all of it the
model writing one SQL statement. Forty seconds against a spinner reads as a system
that has stopped. The stages here are the real ones: each is emitted by the code that
is about to do that work, so what the screen says is happening is what is happening.

The answer is identical to /ask. This adds no reasoning, no second opinion and no
model call; it narrates the single pass that was always being made.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from src import pipeline
from src.api import conversations
from src.api.auth import current_user_id
from src.generate import headline
from src.models import AskRequest, AskResponse
from src.search import collection

router = APIRouter()

# What each stage of the pipeline is called on screen. A stage with no entry is not
# shown rather than shown by its internal name: the person watching is being told
# what the system is doing, not read its function names.
_IN_PLAIN_WORDS = {
    "reading": "Reading the question",
    "routing": "Deciding how to answer it",
    "writing": "Writing a database query",
    "correcting": "Correcting the query",
    "verifying": "Checking it is safe and in scope",
    "running": "Running it against the task database",
    "searching": "Searching the task records",
    "composing": "Composing the answer",
}


def _event(kind: str, **fields: object) -> str:
    return f"data: {json.dumps({'type': kind, **fields})}\n\n"


@router.post("/ask/stream")
async def ask_stream(
    request: AskRequest,
    user_id: str = Depends(current_user_id),
) -> StreamingResponse:
    """Answer as /ask does, sending each stage as it starts and the answer at the end."""
    loop = asyncio.get_running_loop()
    stages: asyncio.Queue[str | None] = asyncio.Queue()

    def announce(stage: str) -> None:
        # Called from the worker thread, so the put has to be handed back to the loop.
        loop.call_soon_threadsafe(stages.put_nowait, stage)

    def work() -> pipeline.Answer:
        return pipeline.ask(
            request.question,
            user_id,
            qdrant=collection.get_client(),
            engine=_engine(),
            history=conversations.store.history(user_id, request.conversation_id),
            conversation_id=request.conversation_id,
            on_stage=announce,
        )

    async def events() -> AsyncIterator[str]:
        answering = asyncio.get_running_loop().run_in_executor(None, work)
        while True:
            waiting_for_a_stage = asyncio.ensure_future(stages.get())
            done, _ = await asyncio.wait(
                {waiting_for_a_stage, answering}, return_when=asyncio.FIRST_COMPLETED
            )
            if waiting_for_a_stage in done:
                stage = waiting_for_a_stage.result()
                if stage in _IN_PLAIN_WORDS:
                    yield _event("stage", stage=stage, label=_IN_PLAIN_WORDS[stage])
                continue
            waiting_for_a_stage.cancel()
            break

        try:
            result = await answering
        except Exception as exc:
            # The stream has already started, so the status code is long gone and a
            # raised exception would end the response with no explanation at all.
            # The failure is sent as an event instead, and the page can say what
            # happened rather than showing a message that never arrives.
            yield _event("failed", message=f"{type(exc).__name__}: {exc}")
            return

        # Whatever the pipeline emitted after the last stage the browser saw.
        while not stages.empty():
            stage = stages.get_nowait()
            if stage in _IN_PLAIN_WORDS:
                yield _event("stage", stage=stage, label=_IN_PLAIN_WORDS[stage])

        conversations.store.record(user_id, result.conversation_id, request.question, result.answer)

        answer = AskResponse(
            answer=result.answer,
            headline=headline.for_answer(result.answer, result.sql_criteria, result.route),
            citations=result.citations,
            route=result.route,  # type: ignore[arg-type]
            sql_used=result.sql_used,
            sql_criteria=result.sql_criteria,
            coverage=result.coverage,  # type: ignore[arg-type]
            conversation_id=result.conversation_id,
        )
        yield _event("answer", answer=answer.model_dump(mode="json"))

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        # Without this a proxy in front of the service buffers the whole response and
        # delivers every stage at once, after the answer, which is worse than none.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _engine():
    from src.api.main import get_engine

    return get_engine()
