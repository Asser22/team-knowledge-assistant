"""One sentence saying what a number means, for an interface that shows it large.

The counting path answers with a figure and a line underneath saying what was counted.
That is right for a terminal, where the criteria line is the thing that makes a number
checkable, and wrong for a chat window, where "873" on its own reads as a machine
replying rather than an answer to what somebody asked.

So the figure gets a sentence. It is composed from the criteria the counting path
already produced, not from the question and not from the model: the criteria is the
system's own account of what it counted, so a sentence built from it cannot claim
more than the count does.

Nothing here changes the answer. The terminal still prints what it printed, and this
sits beside it for callers that want a sentence.
"""

from __future__ import annotations

import re

# What the criteria says, and how a person would say it. Order matters: the more
# specific readings are tried first, because "assigned to you, with state Completed"
# also contains "assigned to you".
_READINGS: tuple[tuple[str, str], ...] = (
    ("assigned to you, with state completed", "You have completed {n} {tasks}."),
    ("with state completed, assigned to you", "You have completed {n} {tasks}."),
    ("assigned to you, with state other than completed", "You have {n} {tasks} still to do."),
    ("created by you, with state completed", "You created {n} {tasks} that are completed."),
    ("assigned to you, with state new", "You have {n} new {tasks} assigned to you."),
    ("with state new", "{n} of your {tasks} are new."),
    ("with state other than completed", "{n} of your {tasks} are not completed."),
    ("with state completed", "{n} of your {tasks} are completed."),
    ("with state in progress", "{n} of your {tasks} are in progress."),
    ("assigned to you", "You have {n} {tasks} assigned to you."),
    ("created by you", "You created {n} {tasks}."),
)

_DUE_BEFORE = re.compile(r"due before", re.IGNORECASE)
_STARTING = re.compile(r"starting between ([\d-]+) and ([\d-]+)", re.IGNORECASE)
_LAST_CHANGED = re.compile(r"last changed (?:from|on) ([\d-]+)", re.IGNORECASE)


def for_count(count: int, criteria: str | None) -> str | None:
    """A sentence for a single figure, or None when the criteria does not describe one."""
    if count is None or not criteria:
        return None

    # The permission clause is on every answer and says nothing about this question.
    said = criteria.split("within the tasks you can see")[0].strip(" ;,").lower()
    tasks = "task" if count == 1 else "tasks"
    number = f"{count:,}"

    if _DUE_BEFORE.search(said):
        return f"You have {number} overdue {tasks}."
    period = _STARTING.search(said)
    if period:
        return f"{number} {tasks} started between {period.group(1)} and {period.group(2)}."

    for marker, sentence in _READINGS:
        if marker in said:
            return sentence.format(n=number, tasks=tasks)

    if not said:
        return f"You can see {number} {tasks} in total."
    return None


_LEADING_FIGURE = re.compile(r"^\s*([\d,]+)\s*$")


def for_answer(answer: str, criteria: str | None, route: str) -> str | None:
    """A sentence for a counting answer, or None when there is no single figure to name.

    The counting path puts the figure on its own first line. Anything else, including
    a count that came back with a breakdown instead of one number, is left alone: a
    sentence that names one figure would be wrong about an answer that has several.
    """
    if route != "counting" or not answer:
        return None
    figure = _LEADING_FIGURE.match(answer.splitlines()[0])
    if not figure:
        return None
    return for_count(int(figure.group(1).replace(",", "")), criteria)
