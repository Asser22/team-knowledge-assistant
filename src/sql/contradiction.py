"""Questions whose conditions cannot both hold.

"How many completed tasks are not completed" answered 7,890, the count of everything
completed. "How many tasks are both overdue and finished" answered 7,889, because
overdue was read as a deadline in the past and finished as a state, and the two were
applied together as though a task could be both.

Neither is a query fault. The model, faced with two conditions that cannot both hold,
keeps the one it can express and drops the other, and what comes back is a real count
of a real set that is not the set anybody asked about. The same shape as every other
dropped restriction, except that here the restriction was impossible to begin with.

The answer to a contradiction is not a number. It is that the two things cannot both
be true, which is a sentence a person can act on: either they misspoke, or they are
testing, and both are better served by being told than by being handed 7,890.

Only exact opposites are recognised. A question with two conditions that are merely
unlikely together is an ordinary question, and answering it with a count is right.
"""

from __future__ import annotations

import re

from src.router import question_text

# The states this data holds, in both languages, with the words people use for them.
_STATES = {
    "completed": r"completed|complete|finished|done|closed|خلص|خلصت|خلصانه|منتهيه|مكتمله",
    "new": r"\bnew\b|جديده|جديد",
    "in progress": r"in\s+progress|ongoing|started|شغال|جاريه|بتتعمل",
}

# What negation looks like immediately before one of them.
_NEGATION = r"(?:not|isn'?t|aren'?t|never|no|without|مش|ليست|غير)\s+(?:yet\s+)?"


def _affirmed_and_denied(question: str) -> str | None:
    """A state the question both requires and forbids."""
    for name, pattern in _STATES.items():
        denied = re.search(rf"{_NEGATION}(?:{pattern})", question, re.IGNORECASE | re.UNICODE)
        if not denied:
            continue
        # The same word again, somewhere the negation does not reach.
        without = question[: denied.start()] + " " + question[denied.end() :]
        if re.search(pattern, without, re.IGNORECASE | re.UNICODE):
            return name
    return None


# Overdue is defined here as a deadline in the past and the work unfinished, so
# "overdue and completed" is the same contradiction wearing different words.
_OVERDUE = r"overdue|past\s+due|late\b|متاخر|متأخر"


def _overdue_and_finished(question: str) -> str | None:
    if not re.search(_OVERDUE, question, re.IGNORECASE | re.UNICODE):
        return None
    if re.search(_STATES["completed"], question, re.IGNORECASE | re.UNICODE):
        return "overdue and completed"
    return None


def impossible_pair_in(question: str) -> str | None:
    """The two conditions that cannot both hold, or None for an ordinary question."""
    normalised = question_text.for_matching(question)
    both = _affirmed_and_denied(normalised)
    if both:
        return f"both {both} and not {both}"
    return _overdue_and_finished(normalised)


def explain(pair: str) -> str:
    """What to say instead of a number."""
    return (
        f"Nothing can be {pair}, so there is nothing to count.\n\n"
        f"This is not a count of zero. A count of zero would mean the question could "
        f"have had an answer and happened not to. Ask for one of the two and the "
        f"number is there.\n\n"
        f"مفيش حاجة ممكن تكون {pair} في نفس الوقت."
    )
