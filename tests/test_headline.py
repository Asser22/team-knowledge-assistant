"""The sentence that says what a counted figure means.

The property that matters is that the sentence cannot say more than the count does.
It is composed from the criteria the counting path produced, so it can only ever
restate what was counted, and when the criteria describes something it has no wording
for it says nothing rather than guessing.
"""

from __future__ import annotations

import pytest

from src.generate import headline

# On every criteria the counting path produces, and irrelevant to the wording.
SCOPE = (
    "; within the tasks you can see, meaning you created them or they are assigned "
    "to you; deleted rows excluded"
)


class TestHeadlineWordingCase:
    def test_a_plain_count_of_assigned_work_reads_as_a_sentence(self):
        assert headline.for_count(873, "tasks assigned to you" + SCOPE) == (
            "You have 873 tasks assigned to you."
        )

    def test_completed_work_is_said_as_completed_not_as_assigned(self):
        # "assigned to you, with state Completed" contains "assigned to you", so the
        # more specific reading has to be tried first or every completed count would
        # be described as merely assigned.
        said = headline.for_count(155, "tasks assigned to you, with state Completed" + SCOPE)
        assert said == "You have completed 155 tasks."

    def test_work_created_is_distinguished_from_work_assigned(self):
        assert headline.for_count(20147, "tasks created by you" + SCOPE) == (
            "You created 20,147 tasks."
        )

    def test_a_count_with_no_condition_but_the_permission_scope_is_the_total(self):
        assert headline.for_count(20962, SCOPE.lstrip("; ")) == (
            "You can see 20,962 tasks in total."
        )

    def test_one_task_is_not_one_tasks(self):
        said = headline.for_count(1, "tasks assigned to you" + SCOPE)
        assert "1 task " in said
        assert "1 tasks" not in said

    def test_large_figures_are_grouped(self):
        assert "20,147" in headline.for_count(20147, "tasks created by you" + SCOPE)

    def test_an_overdue_count_says_overdue(self):
        said = headline.for_count(718, "tasks due before 2026-08-29, assigned to you" + SCOPE)
        assert said == "You have 718 overdue tasks."

    def test_a_criteria_with_no_wording_for_it_produces_no_sentence(self):
        # Silence rather than a guess. A sentence that describes the wrong thing is
        # worse than the figure on its own, because the figure is at least honest
        # about saying nothing.
        assert headline.for_count(4, "tasks with priority 2" + SCOPE) is None

    def test_no_criteria_means_no_sentence(self):
        assert headline.for_count(12, None) is None
        assert headline.for_count(12, "") is None


class TestHeadlineAgreesWithTheAnswerCase:
    """The sentence must never state a figure the answer does not."""

    @pytest.mark.parametrize(
        "count,criteria",
        [
            (873, "tasks assigned to you"),
            (155, "tasks assigned to you, with state Completed"),
            (20147, "tasks created by you"),
            (0, "tasks assigned to you"),
            (1, "tasks created by you"),
        ],
    )
    def test_the_figure_in_the_sentence_is_the_figure_that_was_counted(self, count, criteria):
        answer = f"{count}\n\nCounted: {criteria}{SCOPE}"
        said = headline.for_answer(answer, criteria + SCOPE, "counting")

        assert said is not None
        assert f"{count:,}" in said

    def test_only_a_counting_answer_gets_a_sentence(self):
        answer = "873\n\nCounted: tasks assigned to you" + SCOPE
        assert headline.for_answer(answer, "tasks assigned to you" + SCOPE, "search") is None
        assert headline.for_answer(answer, "tasks assigned to you" + SCOPE, "rejected") is None

    def test_an_answer_that_does_not_open_with_one_figure_gets_no_sentence(self):
        # A count that came back as a breakdown has several figures, and a sentence
        # naming one of them would be wrong about the rest.
        breakdown = "Completed 155, in progress 40, new 12.\n\nCounted: tasks assigned to you"
        assert headline.for_answer(breakdown, "tasks assigned to you" + SCOPE, "counting") is None

    def test_a_refusal_is_never_dressed_up_as_a_count(self):
        refusal = "That question is about somebody else's work."
        assert headline.for_answer(refusal, None, "rejected") is None

    def test_an_empty_answer_produces_nothing(self):
        assert headline.for_answer("", "tasks assigned to you", "counting") is None
