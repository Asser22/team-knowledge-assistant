"""Splitting spreadsheet attachments, design doc 8.2.

Spreadsheets are kept row by row or table by table. The column headings must stay
with the numbers, otherwise the numbers lose their meaning: a piece reading
"4200, 3800, closed" tells the model nothing without knowing which column is which.

Whether attachments are needed in phase 1 is an open question in section 20 of the
design doc, so this is not wired into the default ingestion path. It is enabled by
setting ingestion.include_attachments in config.yaml once the question is answered
and the real file types are known from Phase 0.
"""

from __future__ import annotations

from datetime import datetime

from src.ingest import clean, ids, split
from src.models import Attachment, ContentPiece, ExtractedTask

SPREADSHEET_TYPES = {"xlsx", "xls", "csv", "tsv", "ods"}


def is_spreadsheet(attachment: Attachment) -> bool:
    declared = (attachment.type or "").lower()
    if declared in SPREADSHEET_TYPES or "spreadsheet" in declared:
        return True
    suffix = attachment.name.rsplit(".", 1)[-1].lower() if "." in attachment.name else ""
    return suffix in SPREADSHEET_TYPES


def render_rows(headings: list[str], rows: list[list[str]]) -> str:
    """Render rows with their headings attached to each value.

    Rows shorter or longer than the headings are truncated rather than rejected,
    because real spreadsheets have ragged rows and trailing blank columns. A value
    with no heading cannot be labelled, so it is dropped rather than guessed at.
    """
    lines = []
    for row in rows:
        pairs = [
            f"{heading}: {value}"
            for heading, value in zip(headings, row, strict=False)
            if str(value).strip()
        ]
        lines.append(", ".join(pairs))
    return "\n".join(lines)


def split_table(
    headings: list[str],
    rows: list[list[str]],
    max_tokens: int,
) -> list[str]:
    """Group rows into pieces, repeating the headings in every piece.

    A small table stays whole, table by table. A large one is split row by row into
    groups that fit the budget, and each group carries the headings.
    """
    if not rows:
        return []

    whole = render_rows(headings, rows)
    if split.estimate_tokens(whole) <= max_tokens:
        return [whole]

    pieces: list[str] = []
    current: list[list[str]] = []

    for row in rows:
        candidate = [*current, row]
        if current and split.estimate_tokens(render_rows(headings, candidate)) > max_tokens:
            pieces.append(render_rows(headings, current))
            current = [row]
        else:
            current = candidate

    if current:
        pieces.append(render_rows(headings, current))
    return pieces


def build_attachment_pieces(
    task: ExtractedTask,
    attachment: Attachment,
    headings: list[str],
    rows: list[list[str]],
    max_tokens: int = 400,
) -> list[ContentPiece]:
    """Build indexable pieces from one parsed spreadsheet attachment.

    Parsing the file into headings and rows is the caller's job, because the real
    file formats are not known until Phase 0 and reading them needs credentials
    for wherever the files are stored.
    """
    texts = split_table(headings, rows, max_tokens)

    pieces: list[ContentPiece] = []
    for index, text in enumerate(texts):
        description = (
            f"This is part of the spreadsheet '{attachment.name}' attached to task '{task.title}'."
        )
        pieces.append(
            ContentPiece(
                piece_id=ids.piece_id("attachment", task.task_id, attachment.ref, str(index)),
                text_for_search=f"{description}\n\n{clean.clean_text(text)}",
                text_for_display=f"{attachment.name}\n\n{text}",
                source_type="attachment",
                task_id=task.task_id,
                creator_id=task.creator_id,
                assignee_ids=list(task.assignee_ids),
                timestamp=_attachment_timestamp(task),
                author_id=task.creator_id,
                task_status=task.status,
                parent_ref=ids.parent_ref("attachment", task.task_id, index),
                original_ref=f"attachment:{task.task_id}:{attachment.ref}",
            )
        )
    return pieces


def _attachment_timestamp(task: ExtractedTask) -> datetime:
    """Attachments carry no date of their own in the current export, so the task's
    creation date is used. Corrected in Phase 0 if the export does carry one."""
    return task.created_at
