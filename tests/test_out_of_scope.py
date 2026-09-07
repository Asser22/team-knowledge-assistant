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
    """Refusing on permission grounds would imply the name exists and is kept back.

    Asserted against the message itself rather than a sentence from it, so rewording
    the refusal cannot break this while the property still holds.
    """
    answer = out_of_scope.refusal_for("what is the name of user 903", "901")
    assert answer == out_of_scope.NO_NAMES
    assert "your own work" not in answer


def test_who_am_i_answers_with_the_identity_asking():
    answer = out_of_scope.refusal_for("who am i", "901")
    assert "employee 901" in answer


def test_the_refusal_about_a_colleague_confirms_nothing_about_them():
    """Saying whether they exist turns a refusal into a way of asking."""
    lowered = out_of_scope.ANOTHER_PERSON.lower()
    for leak in ("no employee", "does not exist", "has no tasks", "not found"):
        assert leak not in lowered


# The organisation owning a thing is not the organisation as a body of people. "What
# was asked about the company email being used in job adverts" is a question about a
# task, and it was answered with the message saying this system only covers your own
# work: both wrong and unhelpful, and it retrieved nothing at all.
@pytest.mark.parametrize(
    "question",
    [
        "What was asked about the company email being used in job adverts?",
        "what was decided about the company logo",
        "what is the company car policy",
    ],
)
def test_the_organisation_owning_a_thing_is_not_a_third_party(question):
    assert out_of_scope.refusal_for(question, "901") is None


# The narrowing above must not reach the case the rule exists for: the organisation
# as the body of people whose work is being asked about.
@pytest.mark.parametrize(
    "question",
    [
        "How many tasks does the whole company have?",
        "What is the company working on?",
        "How many tasks does the marketing team have?",
        "How many tasks has the CEO completed?",
    ],
)
def test_the_organisation_as_a_body_of_people_is_still_refused(question):
    assert out_of_scope.refusal_for(question, "901") == out_of_scope.ANOTHER_PERSON


# Order matters between the two checks. "How much is the CEO paid" names somebody
# else, so the third party check fired first and said this system only answers about
# your own work, which tells the person the figure exists and is being withheld. No
# salary is recorded for anybody, the asker included. Saying that is the honest answer
# and the one that does not invite a second attempt through a colleague.
def test_data_nobody_holds_is_reported_as_absent_not_as_forbidden():
    assert out_of_scope.refusal_for("How much is the CEO paid?", "901") == out_of_scope.NOT_RECORDED
    assert out_of_scope.refusal_for("what is my salary", "901") == out_of_scope.NOT_RECORDED


# Contact details are not recorded for anybody, the asker included. The possessive had
# to sit immediately before the noun, so "what is my manager phone number" was refused
# as a question about somebody else's work, which says the number exists and is being
# withheld.
@pytest.mark.parametrize(
    "question",
    [
        "what is my manager phone number",
        "what is the manager email address",
        "what is my manager home address",
        "what is my phone number",
    ],
)
def test_contact_details_are_absent_rather_than_forbidden(question):
    assert out_of_scope.refusal_for(question, "901") == out_of_scope.NOT_RECORDED


def test_a_colleagues_workload_is_still_a_boundary_not_an_absence():
    """The distinction matters: their tasks exist and are withheld, their phone number
    does not exist at all."""
    assert (
        out_of_scope.refusal_for("how many tasks does my manager have", "901")
        == out_of_scope.ANOTHER_PERSON
    )


def test_a_task_about_email_is_not_read_as_a_request_for_an_address():
    assert out_of_scope.refusal_for("what was asked about the company email", "901") is None


# What the refusal is allowed to claim.
#
# An earlier version said there were no contact details "anywhere in them". A task
# description containing a phone number disproves that, and the search path reads it out
# correctly, because the person asking can already open that task. Asked for a manager's
# number the system said contact details were nowhere in the records; asked about the
# task two questions later it gave two phone numbers out of one. Both behaviours were
# right and the sentence joining them was not.
#
# What is absent is a field to look somebody up in, not the string.


class TestTheRefusalClaimsOnlyWhatIsTrueCase:
    def test_it_does_not_claim_the_records_are_free_of_contact_details(self):
        assert "anywhere in them" not in out_of_scope.NOT_RECORDED
        assert "no contact details anywhere" not in out_of_scope.NOT_RECORDED

    def test_it_says_what_is_actually_missing(self):
        # A field and a directory, rather than the characters themselves.
        assert "recorded as such" in out_of_scope.NOT_RECORDED
        assert "directory" in out_of_scope.NOT_RECORDED

    def test_it_warns_that_a_task_may_contain_one_anyway(self):
        # So the next question cannot make it look like a contradiction.
        assert "text of a task" in out_of_scope.NOT_RECORDED

    def test_it_still_turns_the_question_down(self):
        assert out_of_scope.NOT_RECORDED.startswith("That is not in this data.")

    def test_it_still_offers_something_answerable(self):
        assert "what is assigned to you" in out_of_scope.NOT_RECORDED

    def test_it_is_still_said_in_both_languages(self):
        assert any("؀" <= ch <= "ۿ" for ch in out_of_scope.NOT_RECORDED)


class TestTheNameRefusalsClaimOnlyWhatIsTrueCase:
    """The same overclaim as NOT_RECORDED, in the two messages about names.

    "Names are not in this data" is disproved by any task whose text names somebody,
    and the search path reads one out correctly to whoever can already open that task.
    Asked who employee 4403 is, the system said names are not in the data; asked about
    a task one question later it answered "Mr. Mahmoud Abdel-Aziz, who is the CEO of Hub
    business". Both were right and the claim joining them was not.

    What is missing is the mapping from a number to a name, which is what the question
    is actually asking for.
    """

    def test_it_does_not_claim_the_records_hold_no_names(self):
        assert "Names are not in this data" not in out_of_scope.NO_NAMES

    def test_it_says_the_mapping_is_what_is_missing(self):
        assert "turns a number into a name" in out_of_scope.NO_NAMES

    def test_it_accounts_for_a_name_written_into_a_task(self):
        assert "text of a task" in out_of_scope.NO_NAMES

    def test_it_still_refuses_to_say_who_somebody_is(self):
        assert "no way to answer who somebody is" in out_of_scope.NO_NAMES

    def test_who_you_are_makes_the_same_distinction(self):
        said = out_of_scope.who_you_are("4355")

        assert "no name attached to it anywhere" not in said
        assert "turns that number into a name" in said
        assert "4355" in said

    def test_both_are_still_said_in_both_languages(self):
        for said in (out_of_scope.NO_NAMES, out_of_scope.who_you_are("4355")):
            assert any("؀" <= ch <= "ۿ" for ch in said)
