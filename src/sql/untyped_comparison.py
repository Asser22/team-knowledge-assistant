"""A column of numbers compared against a word.

Asked "how many high priority tasks do I have", the model wrote

    t.Priority = 'High'

and the answer was 0. Priority holds 0, 1 and 2 across 402,644 rows and never holds a
word, so nothing could match. A zero from a comparison that cannot be true is the worst
answer this system gives: it is confident, it is specific, and it reads as a fact about
somebody's work rather than as a query that asked the wrong question.

The schema description does not say what those numbers mean, and nothing in this
project records it. Mapping "high" onto one of them would be a guess dressed as an
answer, and a wrong guess here is silent in exactly the same way the zero was.

So the question is turned down and says why. That is worse than an answer and better
than a number, and it is the same choice made for pay and contact details: the honest
statement that the data does not hold this is more use than a figure that does not mean
anything.
"""

from __future__ import annotations

import re

# Columns that hold a number and are compared against a word by a model that has been
# told nothing about them. Only Priority so far, and the pattern is written so another
# can be added without changing the logic.
_NUMERIC_COLUMNS = ("Priority",)

_COMPARED_TO_A_WORD = re.compile(
    r"(?:[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?(?P<column>" + "|".join(_NUMERIC_COLUMNS) + r")"
    r"\s*(?:=|<>|!=|>=|<=|>|<|\bLIKE\b|\bIN\b\s*\()\s*"
    r"'(?P<value>[^']*[A-Za-z؀-ۿ][^']*)'",
    re.IGNORECASE,
)


def compared_against_a_word(sql: str) -> tuple[str, str] | None:
    """The column and the word it was compared against, or None when there is none."""
    match = _COMPARED_TO_A_WORD.search(sql or "")
    if match is None:
        return None
    return match.group("column"), match.group("value")


def explain(column: str, value: str) -> str:
    """What to tell somebody who asked, in both languages."""
    return (
        f"That question asks for {column.lower()} by name, and this data records "
        f"{column.lower()} as a number with nothing written down about what the numbers "
        f"mean. Nothing in the records equals {value!r}, so any count would be zero "
        f"whatever the truth is, and a zero here would say something about your work "
        f"that it does not mean.\n\n"
        f"Ask for the work itself instead: what is assigned to you, what is finished, "
        f"what is overdue, or what a particular task says.\n\n"
        f"البيانات دي بتسجل الأولوية كرقم من غير أي شرح لمعنى الأرقام، فمينفعش نجاوب "
        f"على السؤال ده برقم."
    )
