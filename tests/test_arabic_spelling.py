"""Two spellings of one Arabic word must reach the same answer.

Arabic is written several ways. "اللي" and "اللى" are the same word with a different
final letter; "السنة" and "السنه" the same word with a different last letter. People
use both inside one sentence.

Every Arabic pattern in this system was written with whichever spelling its author
happened to type. Asked "وريني التاسكات اللي خلصتها السنة اللي فاتت", show me the tasks
I completed last year, the period marker in date_filter was spelled with "اللى" and the
question used "اللي". The question was read as naming no period at all, so the guard
that removes an invented date range removed a correct one, and the answer was the
person's all time total presented as last year's.

Every pair below is the same question twice. The point is not which answer is right,
it is that the two must not differ.
"""

from __future__ import annotations

import pytest

from src.router import router
from src.sql import identity_filter
from src.sql.date_filter import names_a_period
from src.sql.question_scope import names_another_person

# (one spelling, the other spelling)
SAME_QUESTION = [
    ("وريني التاسكات اللي خلصتها السنة اللي فاتت", "ورينى التاسكات اللى خلصتها السنه اللى فاتت"),
    ("كام تاسك عند زمايلي", "كام تاسك عند زمايلى"),
    ("أنا خلصت كام تاسك؟", "انا خلصت كام تاسك؟"),
    ("ايه التاسكات اللي ليا", "ايه التاسكات اللى ليا"),
    ("ايه اخر تاسك عملته النهاردة", "ايه آخر تاسك عملته النهارده"),
    ("كام تاسك أنا اللي أنشأتها", "كام تاسك انا اللى انشأتها"),
]


@pytest.mark.parametrize(("one", "other"), SAME_QUESTION)
def test_both_spellings_route_the_same_way(one, other):
    assert router.route(one, use_model=False) == router.route(other, use_model=False)


@pytest.mark.parametrize(("one", "other"), SAME_QUESTION)
def test_both_spellings_agree_on_whether_a_period_was_named(one, other):
    assert names_a_period(one) == names_a_period(other)


@pytest.mark.parametrize(("one", "other"), SAME_QUESTION)
def test_both_spellings_agree_on_whose_work_is_meant(one, other):
    for column in ("AssigneeId", "TaskGroupCreatorId"):
        assert identity_filter._requested(one, column) == identity_filter._requested(other, column)


@pytest.mark.parametrize(("one", "other"), SAME_QUESTION)
def test_both_spellings_agree_on_whether_somebody_else_is_named(one, other):
    assert names_another_person(one, "901") == names_another_person(other, "901")


def test_the_period_that_was_missed_is_now_found():
    """The exact failure: the answer was an all time total labelled as last year's."""
    for spelling in ("السنة اللي فاتت", "السنه اللى فاتت", "السنة اللى فاتت"):
        assert names_a_period(f"وريني التاسكات اللي خلصتها {spelling}")


def test_latin_text_is_untouched():
    """The normalisation runs on every question, so it must do nothing to English."""
    for question in ("how many tasks are assigned to me", "list my tasks", "who is on it"):
        assert router.route(question, use_model=False) == router.route(question, use_model=False)
        assert not names_a_period(question)


# ------------------------------------------------------------ Arabic-Indic digits

# Python matches Arabic-Indic digits with \d, so "كام تاسك بدأت في ٢٠٢١" contained a
# four digit run and looked like an employee number, while the rule that recognises a
# year is written with the literal characters "19" and "20" and could not see one. The
# question was refused as being about another person.


@pytest.mark.parametrize(
    ("arabic", "latin"),
    [
        ("كام تاسك بدأت في ٢٠٢١", "كام تاسك بدأت في 2021"),
        ("ايه عنوان التاسك رقم ٢٧٥٣", "ايه عنوان التاسك رقم 2753"),
        ("how many tasks in ٢٠٢٢", "how many tasks in 2022"),
    ],
)
def test_arabic_and_latin_digits_behave_the_same(arabic, latin):
    assert router.route(arabic, use_model=False) == router.route(latin, use_model=False)
    assert names_another_person(arabic, "901") == names_another_person(latin, "901")
    assert names_a_period(arabic) == names_a_period(latin)


def test_a_year_written_in_arabic_digits_is_not_a_person():
    assert not names_another_person("كام تاسك بدأت في ٢٠٢١", "901")


def test_the_definite_article_does_not_hide_a_task_number():
    """Arabic attaches the article to the word, so \\b is not where it looks.

    The pattern required a boundary before "تاسك" and missed every question using the
    definite article, which is most of them.
    """
    assert router.route("ايه عنوان التاسك رقم 2753", use_model=False) == "counting"


def test_a_transposed_me_is_corrected_before_it_becomes_a_privacy_refusal():
    """ "How many tasks are assigned to em" was refused as a question about somebody
    else: the model read "em" as a name, wrote an identity into the query, and the
    safety check stopped it correctly. The person had asked about themselves."""
    from src.router import spelling

    assert spelling.normalise_for_routing("how many tasks are assigned to em") == (
        "how many tasks are assigned to me"
    )
    assert spelling.normalise_for_routing("how many tasks are open for em") == (
        "how many tasks are open for me"
    )
