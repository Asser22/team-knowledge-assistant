"""Internal data structures shared between pipeline stages.

Field names are kept exactly as specified in the design doc (Appendix A)
so every module agrees on them without translation layers.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, field_validator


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
        return [str(v).strip() for v in value if str(v).strip()]
    if not isinstance(value, str):
        return [str(value)]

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
                return [str(v).strip() for v in parsed if str(v).strip()]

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


class ExtractedChatMessage(BaseModel):
    """A.2 Extracted chat message."""

    message_id: str
    task_id: str
    author_id: str
    text: str
    sent_at: datetime
    source: Literal["firebase_chat"] = "firebase_chat"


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
    context_precision: float = 0.0
    groundedness: float = 0.0
    answer_correctness: float = 0.0
    counting_accuracy: float = 0.0
    privacy_pass_rate: float = 1.0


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

    question: str
    conversation_id: str | None = None


class AskResponse(BaseModel):
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    route: Literal["search", "counting", "both"]
    sql_used: str | None = None
    sql_criteria: str | None = None
    coverage: Literal["full", "partial", "related_only", "none"]
    conversation_id: str
