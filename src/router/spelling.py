"""Normalising the handful of words the router keys on, before it looks for them.

The router matches patterns rather than asking a model, which is what makes it
instant and predictable. The cost is that a misspelled trigger word is invisible to
it: "how mnay taks are asigned to me" was routed to search, spent 72 seconds reading
task descriptions, and reported that the records do not say how many tasks are
assigned to you. The answer was one query away.

Somebody typing quickly in front of an audience will produce exactly this. So the
question is normalised before routing, and only before routing: the model still
receives what was actually typed, because it reads misspellings perfectly well and
rewriting a person's question before answering it is a good way to answer a different
one.

Deliberately small. Every entry is a real misspelling of a word the router keys on,
not a general speller, because a general speller would rewrite task titles and Arabic
transliterations into whatever it thought was nearest.
"""

from __future__ import annotations

import re

from src.router import question_text

_CORRECTIONS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE), replacement)
    for pattern, replacement in (
        # "how many", the single most common trigger
        (r"\bhow\s+m[an]{1,4}y\b", "how many"),
        (r"\bhw\s+many\b", "how many"),
        (r"\bhowmany\b", "how many"),
        # "tasks"
        (r"\bt(?:a|)(?:k|sk|ks|aks|asks|sks)s?\b(?<!tasks)(?<!task)", "tasks"),
        (r"\btsak?s?\b", "tasks"),
        # "assigned"
        (r"\bas+ig?n+ed\b", "assigned"),
        (r"\basigned\b", "assigned"),
        # "completed"
        (r"\bcomple?ted\b", "completed"),
        (r"\bcompelted\b", "completed"),
        (r"\bcompleated\b", "completed"),
        # "created"
        (r"\bcreat?ed\b", "created"),
        (r"\bcerated\b", "created"),
        # "list"
        (r"\blsit\b", "list"),
    )
)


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


def _nearest(word: str) -> str | None:
    """The vocabulary word this is a near miss for, or None.

    The tolerance grows with length because a long word has more room to go wrong and
    less chance of colliding with a different one: two edits on four letters reaches
    most of the dictionary, two edits on nine letters reaches almost nothing.

    The closest candidate wins, and ties are broken alphabetically. Returning the
    first match instead made the correction depend on iteration order, which turned
    "compeleted" into "complete" on one run and "completed" on another.
    """
    if len(word) < 4 or word in _VOCABULARY:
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
    return min(scored)[1] if scored else None


def _correct_near_misses(question: str) -> str:
    """Replace near misses of the vocabulary above, leaving everything else alone."""
    return re.sub(
        r"[A-Za-z]{4,}",
        lambda m: _nearest(m.group(0).lower()) or m.group(0),
        question,
    )


def normalise_for_routing(question: str) -> str:
    """The question spelled the way the router's patterns expect.

    Two kinds of variance, one per language. English trigger words get the misspelling
    corrections below. Arabic gets its letter forms unified, because "اللي" and "اللى"
    are the same word and a pattern written with one of them misses the other.
    """
    question = question_text.for_matching(question)
    for pattern, replacement in _CORRECTIONS:
        question = pattern.sub(replacement, question)
    return _correct_near_misses(question)
