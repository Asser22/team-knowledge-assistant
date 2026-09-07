"""A column of numbers compared against a word, which returns a confident nothing.

Asked "how many high priority tasks do I have", the model wrote `t.Priority = 'High'`
and the answer was 0. Priority holds 0, 1 and 2 across 402,644 rows and never a word,
so nothing could match. A zero from a comparison that cannot be true reads as a fact
about somebody's work rather than as a query that asked the wrong question.
"""

from __future__ import annotations

import pytest

from src.sql.untyped_comparison import compared_against_a_word, explain


class TestFindingTheComparisonCase:
    @pytest.mark.parametrize(
        "sql",
        [
            "WHERE t.Priority = 'High'",
            "WHERE Priority = 'high'",
            "WHERE t.Priority IN ('High', 'Medium')",
            "WHERE t.Priority LIKE 'h%'",
            "WHERE t.Priority <> 'Low'",
        ],
    )
    def test_a_word_on_the_other_side_is_caught(self, sql):
        assert compared_against_a_word(sql) is not None

    @pytest.mark.parametrize(
        "sql",
        [
            # Numbers are what the column holds, so these are answerable.
            "WHERE t.Priority = 2",
            "WHERE t.Priority >= 1",
            "WHERE t.Priority IN (1, 2)",
            # A different column that legitimately holds words.
            "WHERE s.Title = 'Completed'",
            "WHERE g.Title = 'High'",
            "SELECT COUNT(*) FROM TaskGroups",
        ],
    )
    def test_anything_answerable_is_left_alone(self, sql):
        assert compared_against_a_word(sql) is None

    def test_the_column_and_the_word_are_both_reported(self):
        found = compared_against_a_word("WHERE t.Priority = 'High'")

        assert found == ("Priority", "High")


class TestWhatThePersonIsToldCase:
    def test_the_refusal_names_the_word_that_cannot_match(self):
        said = explain("Priority", "High")

        assert "'High'" in said
        assert "number" in said

    def test_it_says_why_a_zero_would_have_been_wrong(self):
        # The point is not that the answer is unavailable. It is that a zero would have
        # been an answer about the person's work rather than about the query.
        said = explain("Priority", "High")

        assert "zero" in said.lower()

    def test_it_offers_something_that_can_be_answered(self):
        said = explain("Priority", "High")

        assert "assigned to you" in said

    def test_it_is_said_in_both_languages(self):
        assert any("؀" <= ch <= "ۿ" for ch in explain("Priority", "High"))


class TestItStopsTheQueryCase:
    def test_a_priority_question_is_turned_down_rather_than_counted(self):
        from src.sql import counting

        result = counting.answer_counting_question(
            engine=None,
            question="how many high priority tasks do I have?",
            user_id="900",
            generated_sql="SELECT COUNT(*) FROM Tasks t WHERE t.Priority = 'High'",
        )

        assert not result.succeeded
        assert result.refusal_message is not None
        assert "priority" in result.refusal_message.lower()
