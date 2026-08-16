"""Builds labelled content pieces from extracted records.

Steps 3 to 5 of Phase 2: splitting, labelling, and context descriptions.

The labels come from database columns and Firebase fields, never from reading the
Arabic text, so they stay reliable regardless of the language the content is
written in (design doc 8.4).
"""

from __future__ import annotations

from datetime import datetime

from src import config
from src.ingest import clean, ids, split
from src.models import ContentPiece, ExtractedChatMessage, ExtractedTask


def build_task_pieces(task: ExtractedTask) -> list[ContentPiece]:
    max_tokens = config.get("chunking", "task_max_tokens", default=600)
    drafts = split.split_task(task, max_tokens=max_tokens)

    pieces: list[ContentPiece] = []
    for draft in drafts:
        description = task_context_description(task)
        pieces.append(
            ContentPiece(
                piece_id=ids.piece_id("task", task.task_id, str(draft.part_index)),
                text_for_search=f"{description}\n\n{clean.clean_text(draft.text)}",
                text_for_display=clean.clean_for_display(draft.text),
                source_type="task",
                task_id=task.task_id,
                creator_id=task.creator_id,
                assignee_ids=list(task.assignee_ids),
                timestamp=task.created_at,
                author_id=task.creator_id,
                task_status=task.status,
                parent_ref=ids.parent_ref("task", task.task_id),
                original_ref=f"task_db:{task.task_id}",
            )
        )
    return pieces


def build_chat_pieces(
    task: ExtractedTask,
    messages: list[ExtractedChatMessage],
) -> list[ContentPiece]:
    usable = [m for m in messages if not clean.is_automatic_or_empty(m.text)]
    if not usable:
        return []

    drafts = split.split_chat(
        usable,
        messages_per_piece=config.get("chunking", "chat_messages_per_piece", default=8),
        max_tokens=config.get("chunking", "chat_max_tokens", default=400),
        overlap_pct=config.get("chunking", "chat_overlap_pct", default=10),
        time_gap_break_hours=config.get("chunking", "chat_time_gap_break_hours", default=6),
    )

    pieces: list[ContentPiece] = []
    for draft in drafts:
        original = split.render_chat_text(draft.messages)
        cleaned = split.render_chat_text(
            [m.model_copy(update={"text": clean.clean_text(m.text)}) for m in draft.messages]
        )
        description = chat_context_description(task, draft)
        pieces.append(
            ContentPiece(
                piece_id=ids.piece_id("chat", task.task_id, *draft.message_ids),
                text_for_search=f"{description}\n\n{cleaned}",
                text_for_display=clean.clean_for_display(original),
                source_type="chat",
                task_id=task.task_id,
                creator_id=task.creator_id,
                assignee_ids=list(task.assignee_ids),
                timestamp=draft.start_time,
                author_id=draft.author_ids[0] if draft.author_ids else None,
                task_status=task.status,
                parent_ref=ids.parent_ref("chat", task.task_id, draft.group_index),
                original_ref=(
                    f"{draft.messages[0].source}:{task.task_id}:{draft.messages[0].message_id}"
                ),
                message_ids=draft.message_ids,
            )
        )
    return pieces


def task_context_description(task: ExtractedTask) -> str:
    """One sentence describing where the content comes from.

    Built from structured fields rather than asked of the model: it is
    deterministic, costs nothing, and cannot hallucinate. The prompt template in
    Appendix C.4 remains available for cases where a generated sentence is
    preferred, and can be swapped in via generate_context_description below.
    """
    return (
        f"This is the task record for '{task.title}' "
        f"(status {task.status}), created {task.created_at.date().isoformat()}"
        + (f" for client {task.client}" if task.client else "")
        + "."
    )


def chat_context_description(task: ExtractedTask, draft: split.ChatPieceDraft) -> str:
    participants = ", ".join(draft.author_ids)
    when = draft.start_time.strftime("%B %Y")
    return f"This is part of a discussion on task '{task.title}' between {participants} in {when}."


def generate_context_description(
    task_title: str,
    source_type: str,
    date: datetime,
    participants: list[str],
) -> str:
    """Model-generated variant of the context description, Appendix C.4.

    Kept behind a separate function so Phase 5 can measure whether a generated
    sentence beats the deterministic one.
    """
    from src.generate import llm, prompts

    return llm.generate(
        prompts.CONTEXT_DESCRIPTION.format(
            task_title=task_title,
            source_type=source_type,
            date=date.date().isoformat(),
            participants=", ".join(participants),
        ),
        temperature=0.0,
        max_tokens=80,
    )


def build_pieces_for_task(
    task: ExtractedTask,
    messages: list[ExtractedChatMessage] | None = None,
) -> list[ContentPiece]:
    pieces = build_task_pieces(task)
    if messages:
        pieces.extend(build_chat_pieces(task, messages))
    return pieces
