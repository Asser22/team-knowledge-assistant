"""A question that only makes sense after the one before it.

The counting path had never seen the conversation. Every question reached it as though
it were the first, which is right for the command line, where each question is typed
whole, and wrong the moment there is a chat window, because the second thing anybody
types is a refinement of the first.

Asked "how many tasks are assigned to me" and then "and how many of those are
completed", it answered 3,708: the completed work among everything the person can see,
where the answer is 1,844, the completed work among the 7,963 assigned to them. The
number was arithmetically right for the query that ran and wrong for the question that
was asked, and it was larger than the truth, which is the shape of failure this project
has spent the most effort on.

Two rules, and the second matters more than the first.

A question is treated as looking back only on an unambiguous quantifier: "of those",
"of them", "منهم". Not a bare pronoun. "How many tasks have people assigned to me and
completed them" ends in "them" and is a whole question, and treating it as a fragment
would break a question that works today.

When it does look back and there is nothing to look back at, it is refused rather than
answered. Counting everything is the wrong answer to "how many of those", and it is
wrong in the direction that reads as correct.
"""

from __future__ import annotations

import re

# Quantifiers that point at a set named earlier. Each one is a phrase rather than a
# pronoun, because a pronoun on its own appears in plenty of whole questions.
_POINTS_BACK = re.compile(
    r"\bof (?:those|them|these|that)\b"
    r"|\bfrom (?:those|them|these)\b"
    r"|\bامتى منهم\b|\bمنهم\b|\bمن دول\b|\bفيهم\b",
    re.IGNORECASE,
)

_A_QUESTION = re.compile(r"^Q:\s*(.+)$")


def looks_back(question: str) -> bool:
    """Whether this question names its subject only by pointing at an earlier one."""
    return bool(_POINTS_BACK.search(question or ""))


def most_recent_question(history: str) -> str | None:
    """The last question asked in this conversation, or None when there was none.

    The history is rendered as alternating `Q:` and `A:` lines. Only the questions are
    read: the previous answer is this system's own output, and letting it back in as
    context is how a wrong number becomes the premise of the next one.
    """
    found = [
        match.group(1).strip()
        for line in (history or "").splitlines()
        if (match := _A_QUESTION.match(line.strip())) and match.group(1).strip()
    ]
    return found[-1] if found else None


def with_the_earlier_question(question: str, earlier: str) -> str:
    """The pair, written so the model resolves the pointer rather than ignoring it."""
    return (
        f"Earlier in this conversation the person asked: {earlier}\n"
        f"They are now asking this, which narrows that same set: {question}\n"
        f"Write one query for the narrowed set, keeping every condition from the "
        f"earlier question and adding the new one."
    )


NOTHING_TO_POINT_AT = (
    "That question refers to a set of tasks from an earlier question, and this is the "
    "first question in the conversation, so there is nothing for it to refer to. Ask "
    'it in full: say which tasks you mean, for example "how many tasks assigned to me '
    'are completed".\n\n'
    "السؤال ده بيشير لتاسكات من سؤال قبله، ومفيش سؤال قبله. اسأله كامل."
)
