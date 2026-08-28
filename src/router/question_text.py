"""One spelling of a question, for every pattern in the system to match against.

Arabic is written several ways. "اللي" and "اللى" are the same word with a different
final letter, "السنة" and "السنه" the same word with a different last letter, and
people use both within one sentence. Every pattern here that mentions Arabic was
written with whichever spelling the author happened to type.

The consequence, found by asking "وريني التاسكات اللي خلصتها السنة اللي فاتت", show me
the tasks I completed last year. The period marker in `date_filter` was spelled with
"اللى" and the question used "اللي", so the question was read as naming no period at
all, and the guard that removes an invented date range removed a correct one. The
answer was the person's all time total presented as last year's.

Listing both spellings of every phrase would work until the next phrase. Normalising
instead means a pattern can be written once, in any spelling, and match all of them.
The normalised form is used for matching only; the model always receives the question
as it was typed.

Latin text passes through untouched, so this is safe to apply to every question
regardless of language.
"""

from __future__ import annotations

import re

from src.ingest.clean import normalise_arabic

# Arabic-Indic and extended Arabic-Indic digits, mapped to the Latin ones every
# pattern here is written with.
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


# The words whose spelling changes what the system does. A near miss on one of these
# is not a cosmetic problem: "how many tasks i have compeleted" failed to match the
# assignee pattern, so the guard concluded the model had invented the assignee
# condition and stripped it, and the answer was 7,890 instead of 155.
#
# Only these words are corrected. A general speller would rewrite task titles and
# transliterated names into whatever it thought was nearest, which is a worse failure
# than the one being fixed, and a silent one.
_VOCABULARY = frozenset(
    (
        "completed",
        "complete",
        "finished",
        "finish",
        "created",
        "create",
        "assigned",
        "assign",
        "deleted",
        # The bare imperative forms as well as the participles. Without "delete" here it
        # was one edit from "deleted" and got corrected into it, so "can you delete this
        # task" stopped matching the rule that recognises a request to act.
        "delete",
        "close",
        "assign",
        "remove",
        "cancel",
        "update",
        "overdue",
        "cancelled",
        "rejected",
        "pending",
        "tasks",
        "task",
        "many",
        "much",
        "list",
        "show",
        "query",
        "number",
    )
)


def _distance(word: str, target: str, allowed: int) -> int | None:
    """Damerau-Levenshtein distance, or None once it is certain to exceed `allowed`.

    Transpositions count as one edit rather than two, because they are what fast
    typing produces: "mnay" for "many" is a single slip and two substitutions.
    """
    if abs(len(word) - len(target)) > allowed:
        return None

    previous, current = list(range(len(target) + 1)), []
    before_previous: list[int] = []
    for i, letter in enumerate(word, start=1):
        current = [i]
        for j, other in enumerate(target, start=1):
            cost = 0 if letter == other else 1
            step = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            if (
                i > 1
                and j > 1
                and letter == target[j - 2]
                and word[i - 2] == other
                and before_previous
            ):
                step = min(step, before_previous[j - 2] + 1)
            current.append(step)
        if min(current) > allowed:
            return None
        before_previous, previous = previous, current
    return previous[-1] if previous[-1] <= allowed else None


# Ordinary words that sit one edit from something in the vocabulary and must never be
# rewritten into it. "Last" is one letter from "list", and correcting it turned "last
# month" into "list month", which stopped every relative period being recognised.
#
# Short words are the whole problem: one substitution on four letters usually lands on
# a different real word, while one on nine letters lands on nothing. This list only
# needs to cover the short ones, and each entry earns its place by colliding with
# something in the vocabulary above.
_LEAVE_ALONE = frozenset(
    (
        "last",
        "past",
        "next",
        "best",
        "most",
        "least",
        "than",
        "then",
        "that",
        "this",
        "what",
        "when",
        "with",
        "from",
        "have",
        "been",
        "does",
        "done",
        "they",
        "them",
        "your",
        "more",
        "less",
        "over",
        "into",
        "name",
        "date",
        "time",
        "year",
        "week",
        "days",
        "made",
        "make",
        "take",
        "took",
        "test",
        "tests",
        "cost",
        "case",
        "cases",
        "note",
        "notes",
        "team",
        "teams",
        # One edit from "assigned", and they mean a person rather than a state, so
        # rewriting them stopped "tell me the assignee names" being seen as a question
        # about who somebody is.
        "assignee",
        "assignees",
        "creator",
        "creators",
    )
)


def _nearest(word: str) -> str | None:
    """The vocabulary word this is a near miss for, or None.

    The tolerance grows with length because a long word has more room to go wrong and
    less chance of colliding with a different one: two edits on four letters reaches
    most of the dictionary, two edits on nine letters reaches almost nothing.

    The closest candidate wins, and ties are broken alphabetically. Returning the
    first match instead made the correction depend on iteration order, which turned
    "compeleted" into "complete" on one run and "completed" on another.
    """
    if len(word) < 4 or word in _VOCABULARY or word in _LEAVE_ALONE:
        # Checked against the whole vocabulary before any fuzzy matching. Scanning in
        # order and returning the first near miss rewrote "task 2753" into "tasks
        # 2753", because "tasks" is one edit away.
        return None

    allowed = 1 if len(word) < 8 else 2
    scored = [
        (distance, target)
        for target in _VOCABULARY
        if (distance := _distance(word, target, allowed)) is not None
    ]
    # Closest first, then the longer target, then alphabetically. Length breaks a tie
    # the right way more often than not: "taks" is a dropped letter from "tasks" more
    # often than a stray one on "task".
    return min(scored, key=lambda pair: (pair[0], -len(pair[1]), pair[1]))[1] if scored else None


def _correct_near_misses(question: str) -> str:
    """Replace near misses of the vocabulary above, leaving everything else alone."""
    return re.sub(
        r"[A-Za-z]{4,}",
        lambda m: _nearest(m.group(0).lower()) or m.group(0),
        question,
    )


def for_matching(text: str) -> str:
    """The form every pattern in this system should be matched against.

    Digits are converted as well as letters, and for the same reason. Python matches
    Arabic-Indic digits with \\d, so "كام تاسك بدأت في ٢٠٢١" contained a four digit
    run and looked like an employee number, while the rule that recognises a year is
    written with the literal characters "19" and "20" and could not see one. The
    question was refused as being about another person.
    """
    return _correct_near_misses(normalise_arabic(text.translate(_DIGITS)))
