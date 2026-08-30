"""Noticing when something the question named never reached the query.

Most of the wrong numbers this system has produced share one shape. The question names
a restriction, the model writes a query without it, and the count answers a broader
question than the one asked. Every guard here was written for one instance of that:
identity dropped, state dropped, date range dropped, subject dropped. Each catches the
instance it was built for and nothing else, and the next one arrives in a form nobody
anticipated.

Asked "how many tasks did I complete in month 7", the query carried no month and the
answer was 155, the count of everything completed. Asked about tasks starting at
midnight it answered 20,962, the count of everything. In both the number is real, the
criteria line is true, and the question has been quietly replaced with a broader one.

Rather than guess which restriction was dropped, this checks the plainest evidence
that one was: a number the person wrote down that appears nowhere in the query that
answered them. A year, a month, a threshold, a task number. If somebody says 7 and no
7 reaches the SQL, the 7 did not affect the answer, whatever it was for.

It is a warning rather than a refusal, for the same reason `sanity` is. The number may
be right and the omission harmless, and a person shown both the figure and the fact
that their "month 7" never reached the query can tell in seconds which it is. Refusing
would take that judgement away and would refuse correct answers to get there.
"""

from __future__ import annotations

import re

from src.router import question_text

# Numbers written as digits, after Arabic-Indic digits have been folded to ASCII by the
# shared normaliser. Bare digits only: a number inside a word is not a quantity.
_NUMBER = re.compile(r"(?<![\w.])(\d{1,10})(?![\w.])")

# Numbers that mean something other than a restriction on the rows.
_NOT_A_RESTRICTION = re.compile(
    # A count being asked for rather than applied: "top 10", "first 3", "last 2".
    r"\b(?:top|first|last|latest|newest|oldest|next|previous)\s+\d+"
    r"|\b\d+\s*(?:most|least)\b",
    re.IGNORECASE,
)


def numbers_not_used(question: str, sql: str, user_id: str) -> list[str]:
    """Numbers the question names that the query never uses."""
    normalised = question_text.for_matching(question)
    without_limits = _NOT_A_RESTRICTION.sub(" ", normalised)

    # Digits anywhere in the query, including inside a date literal, so "2020" in the
    # question matches ">= '2020-01-01'" and is not reported.
    in_the_query = set(_NUMBER.findall(sql))

    missing: list[str] = []
    for value in _NUMBER.findall(without_limits):
        if value == str(user_id):
            continue  # the asker's own number, which the scope supplies
        if value in in_the_query:
            continue
        if any(value in used for used in in_the_query):
            continue  # part of a longer number the query does use, such as a year
        if value not in missing:
            missing.append(value)
    return missing


# Whether the query restricts by state at all. Deliberately broad: this decides
# whether to say nothing, and saying nothing is the quiet outcome.
_FILTERS_BY_STATE = re.compile(
    r"TaskStates|TaskStateId|\bTitle\s*(?:=|<>|!=|\bIN\b|\bNOT\s+IN\b)", re.IGNORECASE
)


def state_not_used(question: str, sql: str) -> bool:
    """Whether the question names a state and the query filters on none.

    The question that prompted this is "كام مهمه انا انجزت". The model wrote the right
    query, with the assignee and the completed state in it. A guard here did not
    recognise انجزت as a word for finishing, decided the state had not been asked for,
    and removed it: 2,665 where the answer is 1,731.

    The vocabulary was extended, and it will be incomplete again. Arabic has more verbs
    for finishing than any list will hold, so this asks the question the list cannot:
    the person named a state, and nothing in the query restricts by one, whoever
    dropped it.
    """
    from src.sql.state_filter import names_a_state

    return names_a_state(question) and not _FILTERS_BY_STATE.search(sql)


def warning_for(question: str, sql: str, user_id: str) -> str | None:
    """What to say when the question carries something the query does not."""
    if state_not_used(question, sql):
        return (
            "Note: the question names a state, and the query that produced this number "
            "does not restrict by one, so this figure covers every state rather than "
            "the one asked about."
        )

    missing = numbers_not_used(question, sql, user_id)
    if not missing:
        return None

    if len(missing) == 1:
        named = missing[0]
        return (
            f"Note: the question mentions {named}, and the query that produced this "
            f"number does not use it anywhere. If {named} was meant to narrow the "
            f"answer, it did not, and this figure covers more than was asked for."
        )
    named = ", ".join(missing)
    return (
        f"Note: the question mentions {named}, and the query that produced this number "
        f"uses none of them. If they were meant to narrow the answer, they did not, and "
        f"this figure covers more than was asked for."
    )
