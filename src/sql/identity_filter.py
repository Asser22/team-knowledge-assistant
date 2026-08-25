"""Removing an identity restriction the question did not ask for.

The problem, measured on 17 August 2026. Counting accuracy was 0.60 against a target
of 0.85, and three of the four failures were the same mistake: the model added
`AssigneeId = :permitted_user_id` to a query whose scope our own code already covers.

The permission scope is creator **or** assignee. Adding an assignee condition on top
narrows it, so the count comes back too small, 155 instead of 7,890 on one question.
Every wrong count was too small rather than too large, which is the safe direction,
but a confidently wrong number is worse than a refusal.

One of the four was misdiagnosed, and it took a demonstration to find out. "How many
tasks have I completed" was recorded as 237-instead-of-622, and 622 was taken as the
right answer. It is not. 622 counts every task the person can see in which anybody
finished a task, including work assigned to other people and tasks the person merely
created. Shown next to "how many are assigned to me", which is 238, it reads as
nonsense: nobody completes more tasks than they hold. 237 was right all along.

The distinction the module now draws is between claiming work loosely and naming an
act performed. "My tasks" and "how many tasks do I have" are the permission scope,
everything a person can see. "How many have I completed" names something the person
did, and work is carried out by the person it is assigned to, so it needs the assignee
condition. Both readings are first person; only one of them is about the individual.

The model was not disobeying. `SQL_GENERATION` told it to write `:permitted_user_id`
"when the question is specifically about the person asking, such as 'tasks I created'
or 'tasks assigned to me'", and "how many tasks have I completed" *is* specifically
about the person asking. The rule was ambiguous, the model resolved the ambiguity the
wrong way, and it did so consistently. That rule now distinguishes naming a **role**
from merely speaking in the first person.

So why keep a deterministic guard as well. Because the same prompt already carried
one of the failing questions verbatim as a worked example, correctly written, and that
was not enough; and because a wrong count is the one output of this system that looks
exactly as authoritative as a right one. A prompt change alone cannot be verified
except by measurement, whereas this can be tested.

Why this is safe, which is the part that matters in a module that touches scoping.
`counting.answer_counting_question` runs this first, then `safety.check_query`, then
`scope.add_permission_condition`. So:

  - This function can only ever **widen** a query, and only within the permission
    scope, because the permission scope is added afterwards by our code and does not
    consult the model's query at all.
  - A botched removal produces malformed SQL, which `check_query` rejects. It cannot
    produce a query that returns rows the person may not see.
  - It refuses to touch anything joined with OR, where removing a term changes meaning
    rather than widening it.

The failure mode is therefore "the count is unavailable", never "the count includes
somebody else's work".
"""

from __future__ import annotations

import re

# The two columns that carry an identity. These are the only things this module will
# consider removing, and both are compared against our own bind parameter, so a
# literal id written by the model is left alone for safety.check_query to reject.
_IDENTITY_PREDICATE = re.compile(
    r"(?:[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?"  # optional table or alias qualifier
    r"(?P<column>AssigneeId|TaskGroupCreatorId)"
    r"\s*=\s*:permitted_user_id",
    re.IGNORECASE,
)

# Phrases that make the restriction the question's own request rather than the model's
# invention. Kept deliberately narrow: a marker that fires too easily reintroduces the
# bug, and the cost of missing one is a count that is correct but wider than intended.
#
# "ليا" and "عندي" ("mine", "I have") are deliberately absent. The test set treats
# them as the permission scope, which is what a person means by "my tasks", everything
# they can see, not only what was formally assigned to them.
_ASSIGNEE_MARKERS = (
    # The work was formally assigned to them.
    "assigned to me",
    "assigned me",
    "i am assigned",
    "my assigned",
    "مسند",
    "مسنده",
    "مسندة",
    "مكلف",
    "متكلف",
    # A verb the person performed themselves. Work is carried out by the person it is
    # assigned to, so these are requests for the assignee condition just as much as
    # the phrases above, and this module originally missed that. See the note on 622
    # in the module docstring.
    "i completed",
    "i have completed",
    "i've completed",
    "i finished",
    "i have finished",
    "i've finished",
    "did i complete",
    "did i finish",
    "i closed",
    "i have closed",
    "خلصت",
    "أنهيت",
    "انهيت",
    "قفلت",
)
_CREATOR_MARKERS = (
    "i created",
    "created by me",
    "i raised",
    "أنشأت",
    "انشأت",
    "أنشأتها",
    "انشأتها",
)


def _requested(question: str, column: str) -> bool:
    lowered = question.lower()
    markers = _ASSIGNEE_MARKERS if column.lower() == "assigneeid" else _CREATOR_MARKERS
    return any(marker in lowered for marker in markers)


def _joined_with_or(sql: str, start: int, end: int) -> bool:
    """Whether the predicate sits in an OR, where removal would not simply widen.

    Only the immediate neighbours are inspected. This is a guard rather than an
    analysis: anything it is unsure about, it declines to touch.
    """
    before = sql[max(0, start - 40) : start].lower()
    after = sql[end : end + 40].lower()
    return bool(re.search(r"\bor\s*\(?\s*$", before) or re.match(r"\s*\)?\s*\bor\b", after))


def drop_unrequested_identity_filter(sql: str, question: str) -> tuple[str, str | None]:
    """Strip identity restrictions the question never asked for.

    Returns the query and, when something was removed, a note naming the column, for
    the request log. The query is returned unchanged when there is nothing to do,
    which is the overwhelmingly common case.
    """
    removed: list[str] = []

    def replace(match: re.Match[str]) -> str:
        column = match.group("column")
        if _requested(question, column):
            return match.group(0)
        if _joined_with_or(sql, match.start(), match.end()):
            return match.group(0)
        removed.append(column)
        return "__DROPPED__"

    rewritten = _IDENTITY_PREDICATE.sub(replace, sql)
    if not removed:
        return sql, None

    # Collapse the AND that joined the removed term to its neighbours. Done after the
    # substitution rather than inside it so that a predicate with an AND on both sides
    # loses exactly one of them.
    rewritten = re.sub(r"\bAND\s+__DROPPED__\b", "", rewritten, flags=re.IGNORECASE)
    rewritten = re.sub(r"\b__DROPPED__\s+AND\b", "", rewritten, flags=re.IGNORECASE)

    # What is left is a predicate that was alone in its clause or in its brackets.
    rewritten = re.sub(r"\(\s*__DROPPED__\s*\)", "", rewritten)
    rewritten = re.sub(r"\bWHERE\s+__DROPPED__\b", "WHERE", rewritten, flags=re.IGNORECASE)
    rewritten = rewritten.replace("__DROPPED__", "")

    # Whitespace is normalised before the next step, so that a WHERE left at the very
    # end of the statement is followed by nothing rather than by trailing spaces.
    rewritten = re.sub(r"\s+", " ", rewritten).strip()

    # A WHERE with nothing left after it is not valid SQL, and the permission
    # condition added next needs somewhere to go, so the empty keyword comes out.
    # \s* rather than \s+ because the end-of-statement case has no space at all.
    rewritten = re.sub(
        r"\bWHERE\s*(?=(?:GROUP|ORDER|HAVING|LIMIT)\b|$)", "", rewritten, flags=re.IGNORECASE
    ).strip()

    note = (
        f"removed {' and '.join(sorted(set(removed)))} = :permitted_user_id, which the "
        "question did not ask for and the permission scope already covers"
    )
    return rewritten, note
