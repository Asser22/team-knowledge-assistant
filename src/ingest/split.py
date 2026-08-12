"""Splitting content into pieces, Phase 2 Step 3.

Content is split along its natural structure rather than by one fixed rule.
Pieces must be small enough to match a question precisely and large enough to
make sense on their own.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from src.models import ExtractedChatMessage, ExtractedTask


def estimate_tokens(text: str) -> int:
    """Rough token estimate that works for both Arabic and English.

    A real tokeniser is model-specific and slow to load; for chunking decisions a
    word-based estimate is close enough, and Arabic words average more tokens
    than English ones so the factor is deliberately above one.
    """
    words = len(text.split())
    return int(words * 1.6) + 1


@dataclass
class TaskPieceDraft:
    task_id: str
    text: str
    part_index: int = 0


@dataclass
class ChatPieceDraft:
    task_id: str
    messages: list[ExtractedChatMessage] = field(default_factory=list)
    group_index: int = 0

    @property
    def message_ids(self) -> list[str]:
        return [m.message_id for m in self.messages]

    @property
    def start_time(self) -> datetime:
        return self.messages[0].sent_at

    @property
    def end_time(self) -> datetime:
        return self.messages[-1].sent_at

    @property
    def author_ids(self) -> list[str]:
        seen: list[str] = []
        for m in self.messages:
            if m.author_id not in seen:
                seen.append(m.author_id)
        return seen


def render_task_text(task: ExtractedTask) -> str:
    """Task fields written out as readable text rather than raw key-value pairs."""
    lines = [
        f"Task: {task.title}",
        f"Status: {task.status}",
        f"Created: {task.created_at.date().isoformat()}",
    ]
    if task.due_date:
        lines.append(f"Due: {task.due_date.date().isoformat()}")
    if task.closed_at:
        lines.append(f"Closed: {task.closed_at.date().isoformat()}")
    if task.client:
        lines.append(f"Client: {task.client}")
    if task.attachments:
        lines.append("Attachments: " + ", ".join(a.name for a in task.attachments))
    lines.append("")
    lines.append(task.description)
    return "\n".join(lines)


def split_task(task: ExtractedTask, max_tokens: int) -> list[TaskPieceDraft]:
    """One piece per task. Very long descriptions split further, each part
    repeating the task title at the top so it stands alone."""
    text = render_task_text(task)
    if estimate_tokens(text) <= max_tokens:
        return [TaskPieceDraft(task_id=task.task_id, text=text, part_index=0)]

    header = f"Task: {task.title}"
    paragraphs = [p for p in task.description.split("\n\n") if p.strip()]
    if not paragraphs:
        paragraphs = [task.description]

    drafts: list[TaskPieceDraft] = []
    current: list[str] = []
    # The first part keeps the full field header; later parts repeat only the title.
    prefix = render_task_text(task).split("\n\n")[0]

    def flush() -> None:
        if not current:
            return
        head = prefix if not drafts else header
        drafts.append(
            TaskPieceDraft(
                task_id=task.task_id,
                text=head + "\n\n" + "\n\n".join(current),
                part_index=len(drafts),
            )
        )
        current.clear()

    for para in paragraphs:
        candidate = [*current, para]
        if current and estimate_tokens("\n\n".join(candidate)) > max_tokens:
            flush()
            current.append(para)
        else:
            current.append(para)
    flush()

    return drafts or [TaskPieceDraft(task_id=task.task_id, text=text, part_index=0)]


def split_chat(
    messages: list[ExtractedChatMessage],
    messages_per_piece: int,
    max_tokens: int,
    overlap_pct: int,
    time_gap_break_hours: int,
) -> list[ChatPieceDraft]:
    """Group chat by task, then into groups of messages with a small overlap.

    A long gap in time starts a new piece, because that usually means the
    conversation moved on. A message is never split across two pieces.
    """
    if not messages:
        return []

    ordered = sorted(messages, key=lambda m: (m.sent_at, m.message_id))
    gap = timedelta(hours=time_gap_break_hours)
    overlap_count = max(0, round(messages_per_piece * overlap_pct / 100))

    drafts: list[ChatPieceDraft] = []
    current: list[ExtractedChatMessage] = []

    def flush() -> None:
        if not current:
            return
        drafts.append(
            ChatPieceDraft(
                task_id=current[0].task_id,
                messages=list(current),
                group_index=len(drafts),
            )
        )

    for message in ordered:
        if current:
            time_gap_exceeded = message.sent_at - current[-1].sent_at >= gap
            would_exceed_count = len(current) >= messages_per_piece
            would_exceed_tokens = (
                estimate_tokens(render_chat_text([*current, message])) > max_tokens
                and len(current) > 0
            )
            if time_gap_exceeded or would_exceed_count or would_exceed_tokens:
                flush()
                # Overlap carries the tail of the previous group into the next one,
                # except across a time gap where continuity is not implied.
                current = [] if time_gap_exceeded else current[len(current) - overlap_count :]
        current.append(message)

    flush()
    return drafts


def render_chat_text(messages: list[ExtractedChatMessage]) -> str:
    """Author label kept with each message, per Phase 2 Step 3."""
    return "\n".join(
        f"[{m.sent_at.strftime('%Y-%m-%d %H:%M')}] {m.author_id}: {m.text}" for m in messages
    )
