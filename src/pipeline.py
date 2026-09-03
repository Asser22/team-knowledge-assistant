"""End to end question answering: route, retrieve or count, generate, log.

This is the single path every question takes, used by both the API and the
evaluation harness so that what is measured is what runs in production.
"""

from __future__ import annotations

import contextlib
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from qdrant_client import QdrantClient
from sqlalchemy.engine import Engine

from src import config
from src.generate import answer as answer_module
from src.generate import meta
from src.logging.audit import RequestLog, detect_language
from src.models import Citation
from src.permissions import identity
from src.router import router
from src.search import retrieve
from src.sql import out_of_scope, summary


@dataclass
class Answer:
    answer: str
    citations: list[Citation] = field(default_factory=list)
    route: str = "search"
    sql_used: str | None = None
    sql_criteria: str | None = None
    coverage: str = "none"
    conversation_id: str = ""
    retrieved_piece_ids: list[str] = field(default_factory=list)
    retrieved_task_ids: list[str] = field(default_factory=list)
    log: RequestLog | None = None


# Generous for anything a person types and far below what breaks the embedder: the
# longest real question in any test set here is under 300 characters.
_LONGEST_QUESTION = 2000


def _tell_nobody(stage: str) -> None:
    """The default progress reporter, for every caller that does not want one."""


def _reporter(on_stage):
    """Wrap a caller's reporter so a fault in it cannot fail the request.

    Progress is a courtesy to whoever is watching. A listener that has gone away, or
    a callback that raises, must not turn a working answer into an error.
    """
    if on_stage is None:
        return _tell_nobody

    def report(stage: str) -> None:
        with contextlib.suppress(Exception):
            on_stage(stage)

    return report


def ask(
    question: str,
    user_id: str,
    *,
    qdrant: QdrantClient | None = None,
    engine: Engine | None = None,
    history: str = "",
    conversation_id: str | None = None,
    use_model_router: bool | None = None,
    today: date | None = None,
    collection_name: str | None = None,
    write_log: bool = True,
    on_stage: Callable[[str], None] | None = None,
) -> Answer:
    """Answer one question as user_id.

    user_id is required and comes from the authenticated session. The privacy
    filter is applied on this call regardless of what was retrieved for earlier
    questions in the same conversation (Phase 4 Step 4).
    """
    started = time.monotonic()
    stage = _reporter(on_stage)
    stage("reading")
    conversation_id = conversation_id or str(uuid.uuid4())

    # None means "whatever config says", so the switch is a config value like every
    # other technique and can be overridden per run with --set routing.use_model=...
    # An explicit argument still wins, which is what the tests use.
    if use_model_router is None:
        use_model_router = bool(config.get("routing", "use_model", default=False))

    log = RequestLog(
        user_id=user_id,
        question=question,
        detected_language=detect_language(question),
    )

    result = Answer(answer="", route="search", conversation_id=conversation_id, log=log)

    # Everything that can fail happens inside the try, so a request that raises
    # still leaves a log line with its error. A failure nobody can see is worse
    # than a failure, and routing is one of the things that can fail.
    try:
        # An identity nobody recognises is answered here, before any model call. A
        # confident "0" for a person who does not exist is worse than no answer.
        if not identity.is_known(engine, user_id):
            log.route = "rejected"
            result.route = "rejected"
            result.answer = identity.unknown_identity_message(user_id)
            result.coverage = "none"
            return result

        # A question too long to be one. The embedding model sizes its work from the
        # input, and a thirty thousand character paste asked it for eight gigabytes on
        # a machine with sixteen: the request died inside the embedder and the caller
        # got an Internal Server Error. Anybody who can reach the interface can do that
        # deliberately, and somebody will do it by accident with a pasted document.
        #
        # Refused rather than truncated. Cutting a question in half and answering the
        # half is worse than saying it was too long, because the person is never told
        # which half was answered.
        if len(question) > _LONGEST_QUESTION:
            log.route = "rejected"
            result.route = "rejected"
            result.answer = (
                f"That question is {len(question):,} characters long, and this answers "
                f"questions rather than documents. Ask it in a sentence or two.\n\n"
                f"السؤال ده طويل جدًا. اكتبه في جملة أو اتنين."
            )
            result.coverage = "none"
            return result

        # A question with nothing in it is answered here. "?" spent 132 seconds
        # embedding, retrieving, re-ranking and generating, and produced eight
        # citations for a question that asked nothing, which reads as the system
        # inventing relevance. There is no answer to find and nothing to search for.
        if not _has_a_question_in_it(question):
            log.route = "rejected"
            result.route = "rejected"
            result.answer = (
                "There is no question here to answer. Ask about your tasks: what is "
                "assigned to you, what you have completed, when something started, or "
                "what a particular task says.\n\n"
                "مفيش سؤال هنا. اسأل عن التاسكات بتاعتك."
            )
            result.coverage = "none"
            return result

        # The scope of the question is decided before the route, not inside the
        # counting path. It was inside, which meant it guarded one of the two routes:
        # "what is my manager's phone number" was declined as a count and then handed
        # to search, which found a colleague's number in the text of a task and
        # answered with it. Nothing was disclosed that the person could not already
        # open, but the refusal only ever applied to half the system, and a boundary
        # that holds on one path is not a boundary.
        # A question about the system rather than about the tasks. Answered here
        # because the answer is known without looking anything up, and because
        # searching for it wastes two minutes and arrives at nonsense: "how do you
        # know that number" was answered with "the records do not contain information
        # on how to know a number".
        explanation = meta.answer_for(question)
        if explanation is not None:
            log.route = "explained"
            result.route = "explained"
            result.answer = explanation
            result.coverage = "full"
            result.citations = []
            return result

        # "How is my work going" has no single answer to look up, so it went to the
        # search path, which read task descriptions for three minutes and reported
        # that there is no information about how your work is going. There is, and it
        # comes from queries written by hand, so it is immediate and cannot disagree
        # with the answers to the individual questions.
        if engine is not None and summary.asks_for_an_overview(question):
            log.route = "counting"
            result.route = "counting"
            result.answer = summary.workload(engine, user_id)
            result.coverage = "full"
            result.citations = []
            return result

        refusal = _out_of_scope(question, user_id)
        if refusal is not None:
            log.route = "rejected"
            result.route = "rejected"
            result.answer = refusal
            result.coverage = "none"
            result.citations = []
            return result

        stage("routing")
        chosen_route = router.route(question, use_model=use_model_router)
        log.route = chosen_route
        result.route = chosen_route

        # The service this question needs is not there. Falling back to the other path
        # is what produced the worst answers this system has given: a counting question
        # with no database reached the search path and reported that the records do not
        # contain the number, and a search question with no index reported that nothing
        # matched. Both are findings about the data from a system that never reached
        # it, and neither is distinguishable from a real answer.
        #
        # Falling back is right when the service is present and one query failed. It is
        # never right when the service is absent, because then there is nothing to
        # fall back to and nothing to report except that.
        missing = _missing_service(chosen_route, engine, qdrant)
        if missing is not None:
            log.route = "failed"
            result.route = "failed"
            result.coverage = "none"
            result.answer = missing
            return result

        counting_output = None
        if chosen_route in ("counting", "both"):
            counting_output = _run_counting(engine, question, user_id, log, today, stage, history)

        # A question about somebody else is answered here and goes no further. Search
        # would spend a minute or two arriving at the same refusal by a worse route:
        # the records it can reach are the asker's own, so it would report an absence
        # where the truth is a boundary, and it would cite whatever happened to rank
        # highest while doing so.
        if counting_output is not None and counting_output.refusal_message:
            result.answer = counting_output.refusal_message
            result.citations = []
            result.coverage = "none"
            result.route = "rejected"
            log.route = "rejected"
            log.coverage = "none"
            result.sql_used = counting_output.sql_executed
            result.sql_criteria = counting_output.criteria
            return result

        # Neither path could run. Answered here because the alternative is the shape
        # of failure this whole system has been fixed for: with no database a counting
        # question fell through to search and reported that the records do not contain
        # the number, and with neither service it reported that nothing matched. Both
        # are answers about the data given by a system that never reached the data.
        if engine is None and qdrant is None:
            log.route = "failed"
            result.route = "failed"
            result.coverage = "none"
            result.answer = _NOTHING_TO_ASK
            return result

        search_output = None
        # Search also runs when the count did not work out. A rejected or failed
        # query otherwise leaves nothing to answer from, and the person gets a dead
        # end for a question the records may well cover: "how much is the CEO paid"
        # routes to counting, gets rejected, and never reaches the records that
        # would have let it answer honestly that salaries are not recorded.
        counting_unusable = counting_output is None or not counting_output.succeeded
        if chosen_route in ("search", "both") or counting_unusable:
            stage("searching")
            search_output = _run_search(
                qdrant, question, user_id, history, today, collection_name, log
            )

        # The log records which paths actually ran, not what the router asked for.
        # A counting question falls back to search when no database is configured,
        # and debugging a wrong answer against the wrong path wastes the log.
        # When nothing ran at all there is nothing better to record than the
        # router's decision, so it stands.
        executed = [
            name
            for name, output in (("counting", counting_output), ("search", search_output))
            if output is not None
        ]
        if executed:
            effective_route = "both" if len(executed) == 2 else executed[0]
            log.route = effective_route
            result.route = effective_route

        stage("composing")
        result.answer, result.citations, result.coverage = _combine(
            question, counting_output, search_output, result
        )

        if counting_output is not None:
            result.sql_used = counting_output.sql_executed
            result.sql_criteria = counting_output.criteria

        log.coverage = result.coverage
    except Exception as exc:
        log.error = f"{type(exc).__name__}: {exc}"
        if not _is_service_failure(exc):
            raise

        # A service that is down or slow is not a fault in the question, and raising
        # here leaves the person with a stack trace where an explanation belongs. The
        # error is still recorded; what changes is that the answer says what happened
        # rather than the process ending. One adversarial run came back as an
        # exception rather than an answer purely because the machine was busy.
        log.route = "failed"
        result.route = "failed"
        result.coverage = "none"
        result.citations = []
        # Named, rather than always blaming the model. Pointing at a collection that
        # does not exist reported that the language model could not be reached, which
        # sends whoever is debugging it to the wrong service entirely.
        result.answer = (
            f"This question was not answered because {_in_plain_words(exc)}.\n\n"
            "Nothing is wrong with the question, and nothing here is a statement about "
            "your tasks. Ask it again, and if it keeps happening check the services "
            "with GET /health, or with: curl -s localhost:6333/readyz && ollama ps"
            "\n\n"
            "السؤال ده مااتجاوبش بسبب مشكلة في النظام، مش في السؤال."
        )
        return result
    finally:
        log.duration_ms = int((time.monotonic() - started) * 1000)
        if write_log:
            log.write()

    return result


_SERVICE_FAILURES = (
    "does not exist in this vector store",
    "timed out",
    "timeout",
    "connection refused",
    "connection error",
    "server loading",
    "no slots available",
    "temporarily unavailable",
    "max retries",
)


_NOTHING_TO_ASK = """This system has nothing to read.

Neither the task database nor the search index is available to it, so no question can be answered: not a count, and not a search. Nothing here is a statement about your tasks.

Check the services with GET /health, or on the command line with:

    curl -s localhost:6333/readyz && ollama ps

النظام مش قادر يوصل لأي بيانات دلوقتي."""


def _missing_service(route: str, engine, qdrant) -> str | None:
    """What to say when the route chosen has no service behind it."""
    if route in ("counting", "both") and engine is None:
        return _NO_DATABASE
    if route in ("search", "both") and qdrant is None:
        return _NO_INDEX
    return None


_NO_DATABASE = """The task database is not available, so no count can be produced.

This is a fault in the system, not an answer about your tasks. Nothing here says anything about how many you have.

Check it with GET /health, which reports the database separately.

قاعدة بيانات التاسكات مش متاحة دلوقتي، فمش هينفع يطلع أي رقم."""

_NO_INDEX = """The search index is not available, so the records cannot be read.

This is a fault in the system, not an answer about your tasks. Nothing here says the records are empty or that they do not cover the question.

Check it with GET /health, or with: curl -s localhost:6333/readyz

فهرس البحث مش متاح دلوقتي، فمش هينفع يتقرا أي سجل."""


# What to call a failure when telling somebody about it. The exception's own text is
# written for whoever wrote the code: with the vector store stopped, a question came
# back saying it was not answered because of "[Errno 61] Connection refused", which is
# true, unhelpful, and arrives at the moment somebody most needs to know what to do.
_PLAIN_WORDS = (
    ("does not exist in this vector store", "the search index does not have that collection"),
    ("connection refused", "the search index could not be reached"),
    ("connection error", "a service could not be reached"),
    ("max retries", "a service could not be reached"),
    ("timed out", "the language model took too long to answer"),
    ("timeout", "the language model took too long to answer"),
    ("no slots available", "the language model was busy with another question"),
    ("server loading", "the language model was still starting up"),
    ("temporarily unavailable", "a service was temporarily unavailable"),
)


def _in_plain_words(error: Exception) -> str:
    """The failure said the way somebody who did not write this would say it."""
    text = str(error).lower()
    for marker, plain in _PLAIN_WORDS:
        if marker in text:
            return plain
    return str(error)


def _is_service_failure(error: Exception) -> bool:
    """Whether the failure is a service being slow or absent, not a fault in our code.

    A programming error must still raise, loudly and with its traceback, because
    turning one into a polite sentence is how a real defect goes unnoticed for weeks.
    """
    return any(marker in str(error).lower() for marker in _SERVICE_FAILURES)


def _out_of_scope(question: str, user_id: str) -> str | None:
    """What to say when the question is one this system must not answer.

    The decision itself lives in src/sql/out_of_scope.py, so that the counting path,
    which is also called directly by scripts/db.py, applies exactly the same rule. It
    was once decided inside the counting path only, which meant it guarded one of the
    two routes: a question about a colleague was declined as a count and handed to
    search, which answered it.
    """
    return out_of_scope.refusal_for(question, user_id)


def _has_a_question_in_it(question: str) -> bool:
    """Whether there is anything here to answer.

    Two letters of a real word is the bar. It is low on purpose: the cost of turning
    away a short real question is worse than the cost of searching for a meaningless
    one, and "ايه؟" is a question while "?" is not.
    """
    return len(re.sub(r"[^\w\u0600-\u06FF]+", "", question)) >= 2


def _run_counting(
    engine, question: str, user_id: str, log: RequestLog, today=None, stage=None, history: str = ""
):
    if engine is None:
        return None

    from src.sql import counting

    output = counting.answer_counting_question(
        engine, question, user_id, today=today, on_stage=stage, history=history
    )
    log.sql_generated = output.sql_generated
    log.sql_executed = output.sql_executed
    log.sql_rejected_reason = output.rejected_reason
    log.sql_corrections = list(output.notes)
    return output


def _retrieve_or_none(qdrant, question, user_id, *, history, today, collection_name):
    """Retrieval, with a missing collection treated as a service fault rather than a crash.

    Pointing at a collection that does not exist raised a 404 out of the client and
    ended the request with a stack trace. That is a configuration mistake, not a
    programming error, and it is one somebody will make: the collection name is a
    setting, and a rebuilt index under a new name leaves the old one in config.
    """
    from qdrant_client.http.exceptions import UnexpectedResponse

    try:
        return retrieve.search(
            qdrant,
            question,
            user_id,
            history=history,
            today=today,
            collection_name=collection_name,
        )
    except UnexpectedResponse as exc:
        if exc.status_code == 404:
            raise RuntimeError(
                f"the collection {collection_name!r} does not exist in this vector "
                "store, so nothing could be searched"
            ) from exc
        raise


def _run_search(
    qdrant,
    question: str,
    user_id: str,
    history: str,
    today: date | None,
    collection_name: str | None,
    log: RequestLog,
):
    if qdrant is None:
        return None

    outcome = _retrieve_or_none(
        qdrant,
        question,
        user_id,
        history=history,
        today=today,
        collection_name=collection_name,
    )
    if outcome is None:
        return None
    log.rewritten_queries = outcome.queries_used
    log.retrieved_piece_ids = outcome.candidate_piece_ids
    log.reranked_piece_ids = [p.piece_id for p in outcome.pieces]
    if outcome.date_range:
        log.date_filter = {
            "from": outcome.date_range.start.isoformat(),
            "to": outcome.date_range.end.isoformat(),
        }
    return outcome


def _combine(question, counting_output, search_output, result: Answer):
    """Merge the two paths' results into one answer."""
    search_pieces = search_output.pieces if search_output else []
    result.retrieved_piece_ids = [p.piece_id for p in search_pieces]
    # The tasks the search found. Kept separate from the tasks the answer cites:
    # an answer that mentions fewer of them is a terser answer, not a worse search,
    # and measuring recall against citations confuses the two.
    result.retrieved_task_ids = list(dict.fromkeys(p.task_id for p in search_pieces))

    counting_text = None
    if counting_output is not None and counting_output.succeeded:
        counting_text = answer_module.format_counting_answer(
            question,
            counting_output.rows,
            counting_output.criteria,
            counting_output.single_number,
            counting_output.examples,
        )
        # A number that contradicts its own scope is shown with the contradiction
        # attached rather than withheld. Both figures in front of a reader settle
        # it faster than any explanation, and hiding the answer would take that
        # away. See src/sql/sanity.py.
        if counting_output.warning:
            counting_text = f"{counting_text}\n\n{counting_output.warning}"

    if counting_output is not None and not counting_output.succeeded and not search_pieces:
        # The query was rejected by a safety check and there is nothing to fall back on.
        # Saying so is correct; producing a number that looks precise would not be.
        # The reason is written to the log rather than shown: "the generated query
        # references TaskGroups 2 times in FROM or JOIN clauses" tells the person
        # nothing they can act on and describes our internals to them.
        return (
            "I could not work out a reliable number for this question, and I did not "
            "find records that answer it another way. Try asking it a different way, "
            "or more specifically.",
            [],
            "none",
        )

    if counting_text and not search_pieces:
        return counting_text, [], "full"

    generated = answer_module.generate_answer(question, search_pieces)
    result.log.verification_passed = generated.verification_passed if result.log else True

    if counting_text:
        combined = f"{counting_text}\n\n{generated.answer}"
        return combined, generated.citations, generated.coverage

    return generated.answer, generated.citations, generated.coverage
