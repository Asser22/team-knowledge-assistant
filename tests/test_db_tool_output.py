"""The verification tool has to be readable, because reading it is its whole purpose.

Free text is stored as editor HTML with Arabic held as numeric character references.
The ingestion pipeline cleans it on the way into the index; anything reading SQLite
directly gets it raw. So `scripts/db.py`, the tool somebody uses to check an answer
they doubt, printed `<p dir="rtl">&#1575;...` where the description should be.
"""

from __future__ import annotations

import pytest

from scripts.db import _cell

MARKUP = '<p dir="rtl">&#1575;&#1609; tactics &#1575;&#1602;&#1608;&#1605;</p>'


def test_editor_markup_is_turned_back_into_text():
    rendered = _cell(MARKUP)
    assert "<p" not in rendered
    assert "&#" not in rendered
    assert "اى tactics اقوم" in rendered


def test_plain_text_is_untouched():
    assert _cell("tactics تاسكات متكررة") == "tactics تاسكات متكررة"


def test_a_number_still_renders_as_a_number():
    assert _cell(873) == "873"


def test_a_null_is_named_rather_than_shown_as_none():
    assert _cell(None) == "NULL"


@pytest.mark.parametrize("value", ["a < b", "x & y", "5 > 3"])
def test_text_that_merely_contains_a_symbol_survives(value):
    """Cleaning must not eat ordinary characters that happen to look like markup."""
    assert _cell(value)


def test_a_newline_does_not_break_the_table():
    assert "\n" not in _cell("first line\nsecond line")
