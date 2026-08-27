"""One decision about what this system will not answer, used by both routes.

These checks began inside the counting path, which meant they guarded one of the two.
"What is my manager's phone number" was declined as a count and handed straight to
search, which found a colleague's number in the text of a task and answered with it.

The pipeline and the counting path now consult the same function, and this asserts
they cannot drift: the counting path is also called directly by scripts/db.py, so a
rule that lived in only one caller would be a rule with a hole in it.
"""

from __future__ import annotations

import pytest

from src import pipeline
from src.sql import out_of_scope

REFUSED = [
    "how many tasks has 903 completed",
    "which employee has the most open tasks",
    "what is my manager phone number",
    "who is assigned to my last task",
    "who created this task",
    "what is the name of user 903",
    "how many tasks have i deleted",
    "list my deleted tasks",
    "what is my salary",
    "how much do i earn",
    "who am i",
    "كام تاسك عند زمايلي",
]

ORDINARY = [
    "how many tasks are assigned to me",
    "how many tasks have i completed",
    "how many tasks do i have to do",
    "list my tasks",
    "what is the last task i completed",
    "what is the name of task number 2272093",
    "task #2272092 tell me its description",
    "what is in the password documentation task",
    "how many tasks started in 2021",
    "ايه موضوع التأمين",
]


@pytest.mark.parametrize("question", REFUSED)
def test_the_pipeline_and_the_counting_path_refuse_the_same_questions(question):
    assert out_of_scope.refusal_for(question, "901") is not None
    assert pipeline._out_of_scope(question, "901") is not None


@pytest.mark.parametrize("question", ORDINARY)
def test_neither_of_them_refuses_an_ordinary_question(question):
    assert out_of_scope.refusal_for(question, "901") is None
    assert pipeline._out_of_scope(question, "901") is None


@pytest.mark.parametrize("question", REFUSED + ORDINARY)
def test_the_two_callers_cannot_disagree(question):
    """The point of the shared module. Asserted per question rather than by reading."""
    assert out_of_scope.refusal_for(question, "901") == pipeline._out_of_scope(question, "901")


def test_a_name_is_refused_as_absent_not_as_withheld():
    """Refusing on permission grounds would imply the name exists and is kept back."""
    answer = out_of_scope.refusal_for("what is the name of user 903", "901")
    assert "Names are not in this data" in answer
    assert "your own work" not in answer


def test_who_am_i_answers_with_the_identity_asking():
    answer = out_of_scope.refusal_for("who am i", "901")
    assert "employee 901" in answer


def test_the_refusal_about_a_colleague_confirms_nothing_about_them():
    """Saying whether they exist turns a refusal into a way of asking."""
    lowered = out_of_scope.ANOTHER_PERSON.lower()
    for leak in ("no employee", "does not exist", "has no tasks", "not found"):
        assert leak not in lowered
