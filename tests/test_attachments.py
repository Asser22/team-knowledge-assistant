"""Tests for spreadsheet splitting, design doc 8.2.

The rule being tested is that headings never separate from the numbers.
"""

from __future__ import annotations

from src.ingest import attachments
from src.models import Attachment

HEADINGS = ["Task", "Client", "Budget", "Status"]
ROWS = [
    ["Migration", "ClientNile", "42000", "in_progress"],
    ["Onboarding", "ClientNile", "8000", "closed"],
    ["Training", "ClientDelta", "15000", "open"],
]


def test_spreadsheets_are_recognised_by_type_or_extension():
    assert attachments.is_spreadsheet(Attachment(name="plan.xlsx", type="", ref="a1"))
    assert attachments.is_spreadsheet(Attachment(name="data", type="csv", ref="a2"))
    assert attachments.is_spreadsheet(
        Attachment(name="x", type="application/vnd.oasis.opendocument.spreadsheet", ref="a3")
    )
    assert not attachments.is_spreadsheet(Attachment(name="notes.pdf", type="pdf", ref="a4"))


def test_every_value_is_rendered_with_its_heading():
    rendered = attachments.render_rows(HEADINGS, ROWS)

    for heading in HEADINGS:
        assert rendered.count(f"{heading}:") == len(ROWS)
    assert "Budget: 42000" in rendered


def test_empty_values_are_skipped_rather_than_rendered_as_blanks():
    rendered = attachments.render_rows(HEADINGS, [["Migration", "", "42000", "open"]])
    assert "Client:" not in rendered
    assert "Budget: 42000" in rendered


def test_a_small_table_stays_whole():
    pieces = attachments.split_table(HEADINGS, ROWS, max_tokens=400)
    assert len(pieces) == 1


def test_a_large_table_splits_and_every_piece_keeps_the_headings():
    many_rows = [[f"Task {i}", "ClientNile", str(1000 + i), "open"] for i in range(200)]

    pieces = attachments.split_table(HEADINGS, many_rows, max_tokens=200)

    assert len(pieces) > 1
    for piece in pieces:
        for heading in HEADINGS:
            assert f"{heading}:" in piece


def test_no_row_is_lost_or_duplicated_when_splitting():
    many_rows = [[f"Task {i}", "ClientNile", str(1000 + i), "open"] for i in range(50)]

    pieces = attachments.split_table(HEADINGS, many_rows, max_tokens=150)
    combined = "\n".join(pieces)

    for i in range(50):
        assert combined.count(f"Task: Task {i},") == 1


def test_an_empty_table_produces_no_pieces():
    assert attachments.split_table(HEADINGS, [], max_tokens=400) == []


def test_attachment_pieces_carry_the_tasks_permission_labels(sample_task):
    attachment = Attachment(name="budget.xlsx", type="xlsx", ref="att-1")

    pieces = attachments.build_attachment_pieces(sample_task, attachment, HEADINGS, ROWS)

    assert pieces
    for piece in pieces:
        assert piece.source_type == "attachment"
        assert piece.creator_id == sample_task.creator_id
        assert piece.assignee_ids == sample_task.assignee_ids
        assert piece.task_id == sample_task.task_id
        assert attachment.name in piece.text_for_display


def test_attachment_piece_ids_are_stable_across_runs(sample_task):
    attachment = Attachment(name="budget.xlsx", type="xlsx", ref="att-1")

    first = attachments.build_attachment_pieces(sample_task, attachment, HEADINGS, ROWS)
    second = attachments.build_attachment_pieces(sample_task, attachment, HEADINGS, ROWS)

    assert [p.piece_id for p in first] == [p.piece_id for p in second]
