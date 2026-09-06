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


def _questions_in(history: str) -> list[str]:
    """Every question asked so far, oldest first.

    Only the questions are read: the previous answer is this system's own output, and
    letting it back in as context is how a wrong number becomes the premise of the next
    one.
    """
    return [
        match.group(1).strip()
        for line in (history or "").splitlines()
        if (match := _A_QUESTION.match(line.strip())) and match.group(1).strip()
    ]


def conversation_so_far(history: str) -> list[str]:
    """The questions a follow-up needs, back to the last one that stood on its own.

    Taking only the most recent question is right for the second question in a
    conversation and wrong for the third. Asked "how many tasks are assigned to me",
    then "and how many of those are completed", then "and how many of those are not",
    the third resolved "those" against the second, which is itself a fragment naming no
    subject. Neither sentence said "assigned to me", so the query dropped the assignee
    condition and counted 6,243 unfinished tasks out of everything visible where the
    answer is 6,119 out of the 7,963 assigned. The three numbers stopped reconciling,
    which is the one thing a chain of counts is for.

    So the chain is carried whole: back to the most recent question that names its own
    subject, and everything narrowing it since. When every question in the history
    points back, all of them are returned rather than guessing which is the anchor.
    """
    asked = _questions_in(history)
    if not asked:
        return []
    for index in range(len(asked) - 1, -1, -1):
        if not looks_back(asked[index]):
            return asked[index:]
    return asked


def most_recent_question(history: str) -> str | None:
    """The last question asked in this conversation, or None when there was none."""
    asked = _questions_in(history)
    return asked[-1] if asked else None


def with_the_earlier_question(question: str, earlier: str | list[str]) -> str:
    """The chain, written so the model resolves the pointer rather than ignoring it."""
    asked = [earlier] if isinstance(earlier, str) else list(earlier)
    numbered = "\n".join(f"  {n}. {text}" for n, text in enumerate(asked, start=1))
    return (
        f"Earlier in this conversation the person asked, in order:\n{numbered}\n"
        f"They are now asking this, which narrows that same set again: {question}\n"
        f"Write one query for the narrowed set, keeping every condition from the "
        f"questions above and adding the new one."
    )


NOTHING_TO_POINT_AT = (
    "That question refers to a set of tasks from an earlier question, and this is the "
    "first question in the conversation, so there is nothing for it to refer to. Ask "
    'it in full: say which tasks you mean, for example "how many tasks assigned to me '
    'are completed".\n\n'
    "السؤال ده بيشير لتاسكات من سؤال قبله، ومفيش سؤال قبله. اسأله كامل."
)
