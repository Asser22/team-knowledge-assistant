"""Internal data structures shared between pipeline stages.

Field names are kept exactly as specified in the design doc (Appendix A)
so every module agrees on them without translation layers.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from src.ingest import coerce


def utc_now() -> datetime:
    return datetime.now(UTC)


class Attachment(BaseModel):
    name: str
    type: str
    ref: str


def coerce_id_list(value: object) -> list[str]:
    """Accept the several ways a list of ids appears in a real export.

    A spreadsheet cannot hold a list, so a CSV or Excel export writes assignees as
    a string: as JSON, or joined by a comma, semicolon, or pipe. This matters more
    than it looks. assignee_ids is half of the privacy rule, so getting it wrong
    does not produce a parse error further down, it produces a filter that quietly
    shows the wrong people the wrong tasks.
    """
    if value is None or value == "":
        return []
    if isinstance(value, list):
        coerced = [coerce.coerce_id(v) for v in value]
        return [v for v in coerced if v]
    if not isinstance(value, str):
        single = coerce.coerce_id(value)
        return [single] if single else []

    text = value.strip()
    if not text:
        return []

    if text.startswith("["):
        import json as _json

        try:
            parsed = _json.loads(text)
        except ValueError:
            pass
        else:
            if isinstance(parsed, list):
                return [v for v in (coerce.coerce_id(x) for x in parsed) if v]

    for separator in (",", ";", "|"):
        if separator in text:
            return [part.strip() for part in text.split(separator) if part.strip()]

    return [text]


class ExtractedTask(BaseModel):
    """A.1 Extracted task record."""

    task_id: str
    title: str
    description: str = ""
    status: str
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None = None
    due_date: datetime | None = None
    creator_id: str
    assignee_ids: list[str]
    client: str | None = None
    attachments: list[Attachment] = Field(default_factory=list)
    source: Literal["task_db"] = "task_db"

    @field_validator("assignee_ids", mode="before")
    @classmethod
    def _accept_however_the_export_wrote_it(cls, value: object) -> list[str]:
        return coerce_id_list(value)

    @field_validator("task_id", "creator_id", mode="before")
    @classmethod
    def _identifiers_may_arrive_as_numbers(cls, value: object) -> object:
        # A SQL or JSON export writes an id column as a number, and a spreadsheet
        # turns it into a float. Without this the first record stops the run.
        return coerce.coerce_id(value) or value

    @field_validator("status", "client", "title", "description", mode="before")
    @classmethod
    def _text_fields_may_arrive_as_numbers_or_blanks(cls, value: object) -> object:
        if coerce.is_empty(value):
            return None if value is None else ""
        return value if isinstance(value, str) else str(value)

    @field_validator("created_at", "updated_at", "closed_at", "due_date", mode="before")
    @classmethod
    def _timestamps_come_in_many_shapes(cls, value: object) -> object:
        # Returns None for "no value" however the export wrote it, so an empty
        # closed_at cell does not stop ingestion, and detects Excel serials, which
        # would otherwise silently land in 1970.
        if isinstance(value, str | int | float | dict) or value is None:
            return coerce.coerce_datetime(value)
        return value


class ExtractedChatMessage(BaseModel):
    """A.2 Extracted chat message."""

    message_id: str
    task_id: str
    author_id: str
    text: str
    sent_at: datetime
    # Where the text actually came from, which the citation repeats. Task commentary
    # read from the SQL database must not be cited as "firebase_chat": that names an
    # export we do not have yet, so it would attribute the content to a source that
    # does not exist and present a state reason as something somebody said in chat.
    source: Literal["firebase_chat", "task_db"] = "firebase_chat"

    @field_validator("message_id", "task_id", "author_id", mode="before")
    @classmethod
    def _identifiers_may_arrive_as_numbers(cls, value: object) -> object:
        return coerce.coerce_id(value) or value

    @field_validator("text", mode="before")
    @classmethod
    def _text_may_be_blank_or_numeric(cls, value: object) -> object:
        if coerce.is_empty(value):
            return ""
        return value if isinstance(value, str) else str(value)

    @field_validator("sent_at", mode="before")
    @classmethod
    def _timestamps_come_in_many_shapes(cls, value: object) -> object:
        if isinstance(value, str | int | float | dict) or value is None:
            return coerce.coerce_datetime(value)
        return value


SourceType = Literal["task", "chat", "voice", "attachment"]


class ContentPiece(BaseModel):
    """A.3 Content piece, the unit that gets indexed. Central data structure."""

    piece_id: str  # generated, stable across re-runs (hash of source ids)
    text_for_search: str  # context description + cleaned text; what gets embedded
    text_for_display: str  # original text as written; what appears in citations
    source_type: SourceType
    task_id: str
    creator_id: str
    assignee_ids: list[str]
    timestamp: datetime
    author_id: str | None = None
    task_status: str
    parent_ref: str  # identifies the surrounding group, for parent expansion
    original_ref: str  # points back to the source record
    message_ids: list[str] = Field(default_factory=list)  # for chat pieces
    confidence: float | None = None  # voice only
    ingested_at: datetime = Field(default_factory=utc_now)


class QuestionCategory(StrEnum):
    SEARCH = "search"
    COUNTING = "counting"
    TIME = "time"
    PRIVACY = "privacy"
    UNANSWERABLE = "unanswerable"


class Language(StrEnum):
    AR = "ar"
    EN = "en"
    MIXED = "mixed"


class TestSetEntry(BaseModel):
    """A.4 Test set entry, eval/testset.json."""

    id: str
    question: str
    language: Language
    category: QuestionCategory
    asking_user_id: str
    expected_answer: str
    evidence_piece_ids: list[str] = Field(default_factory=list)
    evidence_task_ids: list[str] = Field(default_factory=list)
    verification_query: str | None = None  # counting questions only
    expected_number: float | None = None  # counting questions only
    must_not_return_task_ids: list[str] = Field(default_factory=list)  # privacy only
    notes: str | None = None


class PerQuestionResult(BaseModel):
    id: str
    recall: float
    grounded: float
    correct: float
    retrieved_piece_ids: list[str] = Field(default_factory=list)
    retrieved_task_ids: list[str] = Field(default_factory=list)
    answer: str = ""


class RunConfig(BaseModel):
    embedding_model: str
    generation_model: str
    reranker: str | None = None
    hybrid_search: bool = True
    query_rewriting: bool = True
    reranking: bool = True
    parent_expansion: bool = True
    date_filtering: bool = True
    top_k_retrieved: int = 20
    top_k_after_rerank: int = 5
    chunk_size_tokens: int = 400
    chunk_overlap_pct: int = 10
    verification_pass: bool = True
    seed: int = 42
    recency_weight: float = 0.0


class MetricSet(BaseModel):
    context_recall: float = 0.0
    # None means not measured rather than measured as zero. Precision needs evidence
    # recorded piece by piece; a test set that records it per task cannot produce it.
    context_precision: float | None = None
    groundedness: float = 0.0
    answer_correctness: float = 0.0
    counting_accuracy: float = 0.0
    privacy_pass_rate: float = 1.0
    # How often the question reached the right path. Not in the design's metric list,
    # added because a misroute is invisible in the others: a search question answered
    # with a count scores as a wrong answer, and nothing says the cause was routing.
    routing_accuracy: float | None = None


class EvaluationResult(BaseModel):
    """A.5 Evaluation result record, one file per run in eval/results/."""

    run_id: str
    timestamp: datetime = Field(default_factory=utc_now)
    change_description: str
    config: RunConfig
    # The whole of config.yaml as it was for this run. Appendix D requires every
    # tunable value to appear in the result record so any run can be reproduced, and
    # the named fields above are only the subset A.5 lists. Recording the snapshot
    # means a value added to config.yaml later is captured without anyone having to
    # remember to add it here too.
    config_snapshot: dict = Field(default_factory=dict)
    overall: MetricSet
    by_category: dict[str, MetricSet] = Field(default_factory=dict)
    per_question: list[PerQuestionResult] = Field(default_factory=list)


class Citation(BaseModel):
    task_id: str
    piece_id: str
    excerpt: str
    date: datetime | None = None


class AskRequest(BaseModel):
    """Appendix E.1"""

    # Bounded here as well as in the pipeline. The pipeline refuses a question too long
    # to be one, and this stops it reaching the pipeline at all: a thirty thousand
    # character paste asked the embedding model for eight gigabytes on a machine with
    # sixteen and returned an Internal Server Error.
    question: str = Field(max_length=4000)
    conversation_id: str | None = None


class AskResponse(BaseModel):
    answer: str
    # The same count said as a sentence, for interfaces that show an answer rather than
    # print it. `answer` is unchanged and stays the record: the command line, the
    # regression suite and the question suite all read the figure off its first line.
    headline: str | None = None
    citations: list[Citation] = Field(default_factory=list)
    # Every route the pipeline can report, not only the three the router chooses
    # between. A question that is declined never reaches the router: it is answered by
    # our own code and reported as "rejected", and the same is true of a question about
    # the system itself, and of a request that failed because a service was down.
    #
    # This listed the three routing decisions, so every refusal that left the pipeline
    # failed validation on the way out and the caller got a 500. The command line does
    # not build this model and was unaffected, which is why it went unnoticed: the
    # behaviour this system is most careful about was the behaviour its own interface
    # could not return.
    route: Literal["search", "counting", "both", "rejected", "explained", "failed"]
    sql_used: str | None = None
    sql_criteria: str | None = None
    coverage: Literal["full", "partial", "related_only", "none"]
    conversation_id: str
