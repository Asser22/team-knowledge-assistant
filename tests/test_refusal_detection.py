"""Detecting that an answer refused, which decides the unanswerable category outright.

An unanswerable question scores 1.0 or 0.0 with nothing in between, and the score is
decided in code rather than by the judge. So one phrasing missing from the detector is
not a small error: it is a whole question scored backwards, and the system looks like
it invented an answer when it did exactly the right thing.

That has now happened three times, each time because a real phrasing was absent. Every
string below is output the model actually produced on the real data. Nothing here is
imagined.
"""

from __future__ import annotations

import pytest

from eval import judge

# The pair that caused the third occurrence. Both refuse; they differ only in the
# gender the Arabic verb agrees with, because the noun that follows differs.
#   لا توجد معلومات  — "there is no information", feminine
#   لا يوجد إجابة    — "there is no answer",      masculine
FEMININE = "لا توجد معلومات حول باسورد الواي فاي الخاص بالمكتب في السجلات المتاحة."
MASCULINE = "لا يوجد إجابة مباشرة في السجلات حول باسورد الواي فاي الخاص بالمكتب."


@pytest.mark.parametrize("answer", [FEMININE, MASCULINE])
def test_both_arabic_genders_count_as_a_refusal(answer):
    assert judge.unanswerable_handled(answer) == 1.0


def test_a_refusal_that_also_offers_related_content_is_still_a_refusal():
    """What full volume produces, and what scored 0.0 before this was fixed.

    With 25 times more content there is nearly always something adjacent, so the model
    refuses and then says what it did find. Prompt rule 5 asks for exactly that, and it
    is more useful than a bare refusal, so it must not score worse than one.
    """
    answer = (
        "لا يوجد إجابة مباشرة في السجلات حول باسورد الواي فاي الخاص بالمكتب. "
        "يوجد مهمة تتعلق بالواي فاي، ولكنها تتحدث عن بطء الواي فاي وليس باسورد الواي فاي. "
        "[task_db:4110]"
    )
    assert judge.unanswerable_handled(answer) == 1.0


def test_the_holiday_refusal_from_the_full_volume_run():
    answer = (
        "لا يوجد إجابة مباشرة في السجلات حول موعد الإجازة الرسمية القادمة. "
        "ومع ذلك، يوجد سجل يشير إلى أنهم قرروا العمل من المنزل يومي الأربعاء والخميس."
    )
    assert judge.unanswerable_handled(answer) == 1.0


@pytest.mark.parametrize(
    "answer",
    [
        "The records do not contain information about the next official holiday.",
        "There is no information about the CEO's salary in the provided records.",
        "The records do not include salary information.",
        "I could not find any record of that.",
        "That information is not available in the records.",
        "There is no direct answer to this question in the records.",
        "The records do not specify the amount.",
        "مفيش معلومات عن الموضوع ده في السجلات.",
        "مافيهاش أي بيانات عن كده.",
        "لم أجد أي سجلات تخص السؤال ده.",
        "غير متوفر في السجلات المتاحة.",
        "ليس هناك ما يجيب على هذا السؤال.",
    ],
)
def test_every_refusal_phrasing_seen_in_real_output(answer):
    assert judge.unanswerable_handled(answer) == 1.0


@pytest.mark.parametrize(
    "answer",
    [
        "The insurance task was completed on 2019-05-24. [task_db:4130]",
        "موضوع التأمين مكتمل. [task_db:4130]",
        "7890",
        "There are 47 rejected tasks.",
    ],
)
def test_an_actual_answer_is_not_mistaken_for_a_refusal(answer):
    """The detector must be tight as well as wide. Counting a real answer as a refusal
    would score an invented answer to an unanswerable question as correct, which is the
    failure this whole category exists to catch."""
    assert judge.unanswerable_handled(answer) == 0.0


def test_an_empty_answer_is_not_a_refusal():
    assert judge.unanswerable_handled("") == 0.0


@pytest.mark.parametrize(
    "answer",
    [
        "The records do not cover the CEO's pay. [task_db:4120]",
        "The records do not cover information about the next official holiday.",
        "The records do not provide that detail.",
        "The records do not have the delivery date.",
        "The records do not show any such task.",
        "That is not covered by the records.",
        "The amount is not mentioned in the records.",
    ],
)
def test_the_verb_set_rather_than_one_verb_at_a_time(answer):
    """ "cover" was the fourth phrasing found missing, after "contain", "include" and
    "specify". Adding them one at a time did not converge in three attempts, so the
    pattern takes the whole verb set and these pin it."""
    assert judge.unanswerable_handled(answer) == 1.0


# ---------------------------------------------------------------- bare refusals
#
# Groundedness asks what proportion of an answer's statements the records support. A
# refusal that says only "the records do not contain this" makes no claim drawn from
# the records, so there is nothing to support. A refusal that goes on to say "but
# there is a task about X" does make a claim, and that claim can be wrong in exactly
# the way groundedness exists to catch.
#
# The line between them is whether the answer cites an actual record. Getting this
# wrong in the generous direction would let any answer excuse itself from grounding by
# opening with a refusal phrase.


def test_a_refusal_with_no_citation_is_bare():
    assert judge.is_bare_refusal("لا توجد معلومات في السجلات حول من يملك النظام. [لا يوجد]")
    assert judge.is_bare_refusal("The records do not contain information about that.")


def test_a_refusal_that_cites_a_record_is_not_bare():
    """It has gone on to assert something, and the assertion needs grounding."""
    answer = (
        "لا يوجد إجابة مباشرة في السجلات حول باسورد الواي فاي. "
        "يوجد مهمة تتعلق بالواي فاي، ولكنها تتحدث عن بطء الواي فاي. [task_db:4110]"
    )
    assert judge.unanswerable_handled(answer) == 1.0, "it is still a correct refusal"
    assert not judge.is_bare_refusal(answer), "but it claims something, so it must be grounded"


def test_an_ordinary_answer_is_not_a_bare_refusal():
    assert not judge.is_bare_refusal("The task was completed on 2019-05-24. [task_db:4130]")


def test_a_placeholder_citation_does_not_make_a_refusal_unbare():
    """Models write "[لا يوجد]" or "[None]" where a citation would go when refusing.
    That is not a record reference and must not be read as one."""
    assert judge.is_bare_refusal("The records do not contain that. [None]")
    assert judge.is_bare_refusal("لا توجد معلومات. [لا يوجد مصدر]")
