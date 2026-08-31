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
        # "me". A transposition, and an expensive one: "how many tasks are assigned to
        # em" was refused as a question about somebody else, because the model read
        # "em" as a name and wrote an identity into the query, which the safety check
        # correctly stopped. The person asked about themselves and was told they may
        # not ask about others.
        (r"\bto\s+em\b", "to me"),
        (r"\bfor\s+em\b", "for me"),
    )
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
    return question
