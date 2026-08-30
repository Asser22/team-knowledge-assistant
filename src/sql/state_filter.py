"""Removing a state condition the question never asked for.

The third of the same family, after the invented identity condition and the invented
date range. The model narrows a question and answers the narrower one, and nothing in
the number says it did.

Asked "what was my last task title", the model wrote `s.Title = 'Completed'` and
returned the last task the person *finished*. That is a different question. Their last
task might be one they have not started, and the answer looked exactly as confident
either way. The schema description already carries the rule, under ONLY FILTER BY
STATE WHEN THE QUESTION ASKS, and the model breaks it anyway, which is the same lesson
every other guard in this directory records.

What counts as asking for a state. Any of the state names, the ordinary words people
use for them, and the Arabic equivalents. Deliberately generous: a word missing from
that list leaves a state condition in place, so the count is narrower than intended and
the criteria line says which state was applied. A word wrongly included would strip a
condition the question asked for, which is the direction that hides things.

Safety is the same as the rest. This runs before `safety.check_query` and before the
permission scope, so it can only widen within a scope our code applies afterwards, and
a botched removal produces malformed SQL that is rejected rather than run.
"""

from __future__ import annotations

import re

from src.router import question_text
from src.sql import prune, vocabulary

# A comparison between the state table's title and a literal, in any of the forms the
# model writes. TaskGroups.Title is deliberately excluded: that is the task's name, and
# a query filtering on it is searching by name.
_STATE_CONDITION = re.compile(
    r"\b(?:s|st|state|states|ts|taskstates)\s*\.\s*Title\s*"
    r"(?:=|<>|!=|\bNOT\s+IN\b|\bIN\b|\bLIKE\b)\s*"
    r"(?:'[^']*'|\([^)]*\))",
    re.IGNORECASE,
)

_NAMES_A_STATE = re.compile(
    # the states themselves
    r"\b(?:completed|complete|completes|completing|completion"
    r"|finished|finish|finishes|done|closed|close"
    r"|new|pending|outstanding|unfinished|incomplete|remaining|left"
    # Obligation. "How many tasks do I have to do" names a state without naming a
    # state name, and leaving these out stripped the not-completed condition and
    # turned 718 into 873, the count of everything assigned whatever its state.
    r"|\bto\s*do\b|\btodo\b|\bstill\b|\byet\b|\bwaiting\s+on\b|\bon\s+my\s+plate\b"
    r"|لسه|باقي|متبقي|مطلوب|عليا"
    # "Started" is deliberately absent. It reads as a state, and it is far more often
    # temporal: "how many tasks started in 2021" is a question about a period, and
    # treating it as a state question left an invented state condition in place.
    r"|open|active|ongoing|current|in\s*progress"
    r"|cancelled|canceled|rejected|refused|declined"
    r"|waiting|approve|approved|approval"
    r"|overdue|late|due|missed"
    r"|status|state|states)\b"
    # and in Arabic
    # Arabic has many verbs for finishing and the list only had two of them. Asked
    # "كام مهمه انا انجزت", the model wrote the right query, with the assignee and the
    # completed state in it, and this guard did not recognise انجزت, decided the state
    # had not been asked for, and stripped it: 2,665 where the answer is 1,731. A
    # correct query broken by our own correction is worse than anything the model does,
    # because nothing downstream can tell it happened.
    # The finishing verbs come from src/sql/vocabulary.py, because identity_filter
    # needs the same ones and the two lists drifted apart once already.
    rf"|{vocabulary.arabic_completion_alternatives()}"
    r"|مكتمل|مكتمله|منتهي|منتهيه"
    r"|مفتوح|مفتوحه|جديد|جديده|شغال|شغاله|لسه|باقي|متبقي"
    r"|ملغي|ملغيه|مرفوض|مرفوضه|متاخر|متاخره|منتظر"
    r"|حاله|حالة|الحاله|الحالة",
    re.IGNORECASE | re.UNICODE,
)


def names_a_state(question: str) -> bool:
    """Whether the question asked about a state at all.

    Matched against the normalised question, which corrects near misses of the words
    that change behaviour. That correction once lived beside the router alone, so the
    router understood "compeleted" and this did not: the state condition was stripped
    and 155 became 873.
    """
    return bool(_NAMES_A_STATE.search(question_text.for_matching(question)))


def drop_unrequested_state_filter(sql: str, question: str) -> tuple[str, str | None]:
    """Strip state conditions when the question named no state.

    Returns the query and, when something was removed, a note for the request log.
    """
    if names_a_state(question):
        return sql, None
    if not _STATE_CONDITION.search(sql):
        return sql, None

    rewritten = prune.remove_predicates(sql, _STATE_CONDITION)
    if rewritten == sql:
        return sql, None

    note = (
        "removed a state condition the question did not ask for, which would have "
        "answered a narrower question than the one asked"
    )
    return rewritten, note
