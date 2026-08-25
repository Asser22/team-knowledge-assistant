"""The counting path must know what "today" is.

Found during a live demonstration. Asked "how many tasks did I complete this year"
against a reference date of 16 August 2026, the model generated a range covering 2024.
The answer it produced was zero, and zero was also the correct answer for 2026, so a
wrong query returned a right-looking number. That is the worst way for a defect to
present itself: nothing about the output invites suspicion.

The cause was that generate_sql took only the question. The search path has always
received the reference date, for date filtering; the counting path never did, so any
relative expression was resolved against whatever year the model inferred from its
training data.

Neither test set caught it, because all eighteen counting questions across both of them
use an explicit year or no date at all. That gap is the reason these tests exist.
"""

from __future__ import annotations

from datetime import date

from src.generate import prompts
from src.sql import counting


def test_the_sql_prompt_carries_the_reference_date():
    filled = prompts.SQL_GENERATION.format(
        schema_description="…",
        worked_examples="…",
        question="كام تاسك انا انجزت السنه دي",
        today="2026-08-16",
    )
    assert "2026-08-16" in filled


def test_the_prompt_says_relative_time_is_relative_to_that_date():
    text = prompts.SQL_GENERATION.lower()
    assert "relative" in text
    assert "this year" in text, "the rule has to name the case that broke"


def test_the_prompt_forbids_current_date():
    """CURRENT_DATE resolves to the machine's clock, not the run's reference date, so a
    query using it is not reproducible and disagrees with every recorded result."""
    assert "current_date" in prompts.SQL_GENERATION.lower()


def test_generate_sql_passes_the_date_it_was_given(monkeypatch):
    seen = {}

    def fake_generate(prompt, **kwargs):
        seen["prompt"] = prompt
        return "SELECT COUNT(*) FROM TaskGroups"

    from src.generate import llm

    monkeypatch.setattr(llm, "generate", fake_generate)
    counting.generate_sql("كام تاسك انا انجزت السنه دي", today=date(2026, 8, 16))

    assert "2026-08-16" in seen["prompt"]
    assert "2024" not in seen["prompt"], "the year the model invented must not appear"


def test_generate_sql_without_a_date_still_works(monkeypatch):
    """Callers that have no reference date fall back to the real one rather than
    failing. A missing date should degrade to today, not to an exception inside a
    request."""
    seen = {}

    def fake_generate(prompt, **kwargs):
        seen["prompt"] = prompt
        return "SELECT COUNT(*) FROM TaskGroups"

    from src.generate import llm

    monkeypatch.setattr(llm, "generate", fake_generate)
    counting.generate_sql("how many tasks do I have")
    assert date.today().isoformat() in seen["prompt"]


def test_answer_counting_question_forwards_the_date(monkeypatch):
    seen = {}

    def fake_generate_sql(question, today=None):
        seen["today"] = today
        return "SELECT COUNT(*) FROM TaskGroups"

    monkeypatch.setattr(counting, "generate_sql", fake_generate_sql)
    from sqlalchemy import create_engine

    counting.answer_counting_question(
        create_engine("sqlite://"), "كام تاسك السنه دي", "9001", today=date(2026, 8, 16)
    )
    assert seen["today"] == date(2026, 8, 16)
