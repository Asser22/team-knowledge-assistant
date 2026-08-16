"""Unit tests for cleaning, Appendix F.2."""

from __future__ import annotations

import pytest

from src.ingest import clean, pipeline


def test_arabic_letter_variants_are_standardised():
    assert clean.normalise_arabic("أحمد") == "احمد"
    assert clean.normalise_arabic("إبراهيم") == "ابراهيم"
    assert clean.normalise_arabic("آخر") == "اخر"
    assert clean.normalise_arabic("على") == "علي"
    assert clean.normalise_arabic("مدرسة") == "مدرسه"


def test_diacritics_and_tatweel_are_removed():
    assert clean.normalise_arabic("مُحَمَّد") == "محمد"
    assert clean.normalise_arabic("كــتــاب") == "كتاب"


def test_mixed_language_text_is_unchanged_apart_from_standardisation():
    original = "الـ API بطيء في وقت الضغط، لازم نعمل profiling"
    cleaned = clean.clean_text(original)

    # Latin words survive exactly as written; nothing is translated.
    assert "API" in cleaned
    assert "profiling" in cleaned
    assert "بطيء" in cleaned


def test_english_only_text_is_untouched_except_whitespace():
    assert clean.clean_text("Fix  the   login bug") == "Fix the login bug"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "task created",
        "Task Updated",
        "status changed to closed",
        "<joined the conversation>",
    ],
)
def test_empty_and_automatic_messages_are_detected(text):
    assert clean.is_automatic_or_empty(text)


@pytest.mark.parametrize(
    "text",
    [
        "تمام، هي الأجندة جاهزة؟",
        "Reproduced the logout issue on Android 13.",
        "ok",
    ],
)
def test_real_messages_are_not_dropped(text):
    assert not clean.is_automatic_or_empty(text)


def test_the_original_text_is_preserved_separately(sample_task):
    task = sample_task.model_copy(update={"description": "مُحَمَّد قال إن العقد جاهز"})
    pieces = pipeline.build_task_pieces(task)

    piece = pieces[0]
    assert "مُحَمَّد" in piece.text_for_display  # original, with diacritics
    assert "محمد" in piece.text_for_search  # cleaned, standardised


def test_automatic_messages_are_removed_during_piece_building(sample_task, fixture_chat):
    from datetime import datetime

    from src.models import ExtractedChatMessage

    messages = [
        ExtractedChatMessage(
            message_id="m1",
            task_id=sample_task.task_id,
            author_id="user_alice",
            text="Real message with content",
            sent_at=datetime(2026, 3, 2, 9, 0),
        ),
        ExtractedChatMessage(
            message_id="m2",
            task_id=sample_task.task_id,
            author_id="user_alice",
            text="task created",
            sent_at=datetime(2026, 3, 2, 9, 5),
        ),
        ExtractedChatMessage(
            message_id="m3",
            task_id=sample_task.task_id,
            author_id="user_alice",
            text="   ",
            sent_at=datetime(2026, 3, 2, 9, 10),
        ),
    ]

    pieces = pipeline.build_chat_pieces(sample_task, messages)

    assert len(pieces) == 1
    assert pieces[0].message_ids == ["m1"]


# Rich text editor output. 61,382 of the 155,732 real task descriptions contain
# markup, and 3,772 of those carry a stylesheet, so this is the ordinary case rather
# than an edge one.


def test_a_stylesheet_pasted_with_the_text_is_not_treated_as_content():
    """The contents of <style> are not words anybody wrote.

    Removing only the tags leaves the rules behind as prose, where they are indexed
    as searchable text and shown in citations as though the author typed them.
    """
    description = (
        "<html><head><style>\n"
        "p.p1 {margin: 0.0px 0.0px 0.0px 0.0px; font: 14.0px 'Geeza Pro'; color: #000000}\n"
        "span.s1 {font-family: 'Geeza Pro'; font-weight: normal}\n"
        "</style></head><body><p class='p1'>تسليم التقرير خلال اسبوع</p></body></html>"
    )

    cleaned = clean.clean_text(description)

    assert "تسليم التقرير خلال اسبوع" in cleaned
    for leaked in ("margin", "font-family", "Geeza Pro", "p.p1", "#000000"):
        assert leaked not in cleaned, f"{leaked!r} was indexed as though it were content"


def test_a_script_body_is_not_treated_as_content():
    cleaned = clean.clean_text("<div>مطلوب<script>var x = 1; alert('hi');</script></div>")

    assert "مطلوب" in cleaned
    assert "alert" not in cleaned and "var x" not in cleaned


def test_a_bare_css_rule_left_without_its_style_tag_is_dropped():
    """Some pastes keep the rule text but lose the <style> element around it."""
    cleaned = clean.clean_text("p.p1 {margin: 0.0px; font: 14.0px 'Geeza Pro'}\nتقرير المخزن")

    assert "تقرير المخزن" in cleaned
    assert "margin" not in cleaned


def test_arabic_written_as_html_entities_is_decoded():
    """Real descriptions store Arabic as numeric character references."""
    cleaned = clean.clean_text("<span>&#x62A;&#x642;&#x631;&#x64A;&#x631;</span>")

    assert cleaned == "تقرير"


def test_ordinary_text_containing_a_brace_is_not_mistaken_for_a_stylesheet():
    """The guard must not eat prose. A brace alone is not CSS."""
    for text in (
        "استخدم القالب {name} في الايميل",
        "The template uses {placeholder} for the client name",
    ):
        assert "{" in clean.clean_text(text), f"content was dropped from {text!r}"
