"""Tests for the shapes real exported data actually arrives in.

Every case here was confirmed against the code's real behaviour before the fix, not
imagined. They fall into two groups, and the second is the dangerous one:

Loud failures stop the run and get investigated. A numeric id column, an empty
closed_at cell, a Firebase timestamp object — each of these rejected every record.

Silent failures are worse. An Excel date serial read as a Unix timestamp lands in
1970: nothing errors, no record is rejected, and every date question is simply wrong
afterwards while the system looks healthy.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from src.ingest.clean import clean_for_display, clean_text, is_automatic_or_empty
from src.ingest.coerce import coerce_datetime, coerce_id, is_empty
from src.models import ExtractedChatMessage, ExtractedTask

ISO = "2026-03-02T09:00:00"
TASK = {
    "task_id": "T-1",
    "title": "t",
    "status": "open",
    "creator_id": "u1",
    "assignee_ids": "u1",
    "created_at": ISO,
    "updated_at": ISO,
}


# --- Identifiers: a SQL or JSON export writes them as numbers ---


@pytest.mark.parametrize(
    "written,expected",
    [
        (1234, "1234"),  # SQL integer primary key
        (1234.0, "1234"),  # the same column after a spreadsheet round trip
        ("1234", "1234"),
        ("  1234  ", "1234"),  # padded by a fixed-width export
        ("T-1", "T-1"),
        (None, None),
        ("", None),
        ("NULL", None),
    ],
)
def test_identifiers_are_read_however_the_export_typed_them(written, expected):
    assert coerce_id(written) == expected


def test_a_numeric_task_id_does_not_stop_ingestion():
    """Before this, the first record of any export with an integer id column failed."""
    task = ExtractedTask.model_validate({**TASK, "task_id": 1234})
    assert task.task_id == "1234"


def test_numeric_permission_fields_do_not_stop_ingestion():
    """creator_id and assignee_ids are the privacy rule. Numeric user ids are normal."""
    task = ExtractedTask.model_validate({**TASK, "creator_id": 42, "assignee_ids": [42, 43]})
    assert task.creator_id == "42"
    assert task.assignee_ids == ["42", "43"]


def test_numeric_chat_identifiers_do_not_stop_ingestion():
    message = ExtractedChatMessage.model_validate(
        {"message_id": 9, "task_id": 1234, "author_id": 42, "text": "hi", "sent_at": ISO}
    )
    assert (message.message_id, message.task_id, message.author_id) == ("9", "1234", "42")


# --- Missing values: a spreadsheet has no way to write null, so it writes a word ---


@pytest.mark.parametrize(
    "written", ["", "  ", "-", "--", "NULL", "null", "None", "N/A", "na", "nan", "(null)"]
)
def test_the_many_ways_an_export_says_nothing(written):
    assert is_empty(written)


@pytest.mark.parametrize("written", ["", "NULL", "null", "-", "N/A", None])
def test_an_optional_date_left_blank_does_not_stop_ingestion(written):
    """closed_at is empty for every open task, which is most of them."""
    task = ExtractedTask.model_validate({**TASK, "closed_at": written, "due_date": written})
    assert task.closed_at is None
    assert task.due_date is None


def test_a_task_with_no_client_is_fine():
    assert ExtractedTask.model_validate({**TASK, "client": ""}).client == ""


# --- Timestamps. The silent-corruption group. ---


def test_an_excel_date_serial_is_not_read_as_a_unix_timestamp():
    """This is the one that fails silently. Serial 46083 is 2 March 2026. Read as Unix
    seconds it is 1 January 1970, nothing errors, and every date question is then
    wrong while the system looks healthy.

    The serials here were taken from a real spreadsheet written by pandas, not
    calculated by hand.
    """
    assert coerce_datetime(46083).date() == date(2026, 3, 2)
    assert coerce_datetime(43831).date() == date(2020, 1, 1)
    assert coerce_datetime(36525).date() == date(1999, 12, 31)


@pytest.mark.parametrize(
    "written,expected_date",
    [
        ("2026-03-02T09:00:00", date(2026, 3, 2)),
        ("2026-03-02 09:00:00", date(2026, 3, 2)),  # SQL, space separated
        ("2026-03-02T09:00:00Z", date(2026, 3, 2)),
        ("2026-03-02T09:00:00+02:00", date(2026, 3, 2)),  # Cairo offset
        ("2026-03-02", date(2026, 3, 2)),
        (1772449800, date(2026, 3, 2)),  # Unix seconds
        (1772449800000, date(2026, 3, 2)),  # milliseconds, JavaScript and Firebase
        (1772449800000000, date(2026, 3, 2)),  # microseconds
        ("1772449800000", date(2026, 3, 2)),  # the same, as CSV gives every column
        ("02/03/2026", date(2026, 3, 2)),  # day first, the convention in Egypt
        ("٢٠٢٦-٠٣-٠٢", date(2026, 3, 2)),  # Arabic-Indic digits
    ],
)
def test_every_timestamp_shape_a_real_export_uses(written, expected_date):
    parsed = coerce_datetime(written)
    assert parsed is not None, f"{written!r} was rejected"
    assert parsed.date() == expected_date


@pytest.mark.parametrize(
    "written",
    [
        {"_seconds": 1772449800, "_nanoseconds": 0},  # Firebase client export
        {"seconds": 1772449800, "nanos": 0},  # Firestore server export
    ],
)
def test_a_firebase_timestamp_object_is_understood(written):
    """Firebase is one of the two named sources, and it writes timestamps as objects."""
    assert coerce_datetime(written).date() == date(2026, 3, 2)


def test_an_ambiguous_date_can_be_read_month_first_when_that_is_what_it_is():
    """03/02/2026 is 3 February day-first and 2 March month-first. Which it is comes
    from Phase 0, not from guessing, so the choice is a parameter."""
    assert coerce_datetime("03/02/2026", dayfirst=True).date() == date(2026, 2, 3)
    assert coerce_datetime("03/02/2026", dayfirst=False).date() == date(2026, 3, 2)


def test_a_number_too_small_to_be_any_date_is_refused_rather_than_invented():
    """Returning 1970 for a 0 or a 5 would be inventing data."""
    assert coerce_datetime(0) is None
    assert coerce_datetime(5) is None


def test_a_datetime_that_is_already_a_datetime_passes_through():
    original = datetime(2026, 3, 2, 9, 0, tzinfo=UTC)
    assert coerce_datetime(original) == original


# --- Text: what a rich text editor and a copy-paste actually produce ---


def test_html_from_a_rich_text_editor_is_removed():
    """Task descriptions written in a web editor arrive as HTML. Left in place the
    markup is embedded for search and shown in citations as though a person typed it."""
    raw = "<p>العميل طلب <strong>تأجيل</strong> التسليم</p><br/>Delivery moved&nbsp;to March"

    displayed = clean_for_display(raw)
    assert "<" not in displayed and ">" not in displayed
    assert "&nbsp;" not in displayed
    assert "تأجيل" in displayed, "the words must survive, only the markup goes"
    assert "Delivery moved to March" in displayed


def test_html_entities_are_decoded():
    assert "Smith & Co" in clean_for_display("Smith &amp; Co")
    assert '"quoted"' in clean_for_display("&quot;quoted&quot;")


def test_block_tags_become_line_breaks_so_structure_survives():
    displayed = clean_for_display("<p>First point</p><p>Second point</p>")
    assert "First point" in displayed and "Second point" in displayed


def test_invisible_direction_and_zero_width_marks_are_removed():
    """Arabic text copied between applications collects these. An invisible character
    inside a word stops any exact keyword match from finding it, and nothing looks
    wrong because it cannot be seen."""
    raw = "‏العميل‎ طلب​ تأجيل﻿"

    for form in (clean_text(raw), clean_for_display(raw)):
        assert not any(ch in form for ch in "​‎‏﻿")
    assert "العميل" in clean_for_display(raw)


def test_a_non_breaking_space_becomes_an_ordinary_space():
    assert clean_for_display("two words") == "two words"


def test_arabic_digits_are_searchable_as_ascii_but_displayed_as_written():
    """A task written "التاسك رقم ١٢٣٤" should be found by searching 1234, and still
    shown to the reader the way it was written. That is exactly what the two text
    fields are for."""
    raw = "التاسك رقم ١٢٣٤"

    assert "1234" in clean_text(raw), "not findable by an ASCII search"
    assert "١٢٣٤" in clean_for_display(raw), "the reader should see what was written"


def test_a_message_that_is_only_markup_is_dropped():
    assert is_automatic_or_empty("<p></p>")
    assert is_automatic_or_empty("<br/>&nbsp;")
    assert is_automatic_or_empty("​‏")


def test_real_content_is_still_kept():
    assert not is_automatic_or_empty("<p>تمام، هنبعت النهاردة</p>")


# --- The whole record, with everything wrong at once ---


def test_a_thoroughly_messy_record_still_produces_usable_pieces():
    """What a spreadsheet export from a web application plausibly looks like."""
    from src.ingest import pipeline

    task = ExtractedTask.model_validate(
        {
            "task_id": 1234,  # numeric
            "title": "  Cairo onboarding  ",  # padded
            "description": "<p>العميل طلب <b>تأجيل</b>&nbsp;التسليم للتاسك رقم ١٢٣٤</p>",
            "status": 2,  # numeric status code
            "created_at": 46083,  # Excel serial
            "updated_at": 46083,
            "closed_at": "NULL",  # still open
            "due_date": "",
            "creator_id": 42,  # numeric
            "assignee_ids": "42;43",  # semicolon joined
            "client": None,
        }
    )

    assert task.task_id == "1234"
    assert task.created_at.date() == date(2026, 3, 2)
    assert task.closed_at is None
    assert task.assignee_ids == ["42", "43"]

    pieces = pipeline.build_pieces_for_task(task)
    assert pieces, "a messy but valid record must still be indexable"

    piece = pieces[0]
    assert piece.creator_id == "42"
    assert piece.assignee_ids == ["42", "43"]
    assert "<" not in piece.text_for_display, "citations must not show markup"
    assert "1234" in piece.text_for_search, "findable by the ASCII number"
