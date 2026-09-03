"""The router, design doc section 5 and Phase 6 Step 2.

Decides whether a question is answered by searching text, by a database query, or
by both. Every routing decision is logged.

Some questions look like search questions but are really database questions. For
example "what is the status of this task" and "list my open tasks" are both
answered better by a query than by searching text.
"""

from __future__ import annotations

import re
from typing import Literal

from src.generate import llm, prompts
from src.router import spelling

Route = Literal["search", "counting", "both"]

VALID_ROUTES: set[str] = {"search", "counting", "both"}

# Checked before asking the model. These patterns are unambiguous, and answering
# them without a model call is faster and cannot be misclassified.
_COUNTING_PATTERNS = [
    re.compile(r"\bhow many\b", re.IGNORECASE),
    re.compile(r"\bhow much\b", re.IGNORECASE),
    re.compile(r"\bhow often\b", re.IGNORECASE),
    re.compile(r"\b(count|total|number of|average|mean|median)\b", re.IGNORECASE),
    # Ratios. These are arithmetic over the same rows a count reads, so they belong
    # with the database rather than with a text search, which reported that the
    # records do not contain the percentage of tasks completed.
    re.compile(r"\b(percentage|percent|proportion|ratio)\b", re.IGNORECASE),
    # "Rate" and "share" are ordinary nouns before they are arithmetic. "What is the
    # client satisfaction rate based on" and "what is the target turnover rate for this
    # year" are questions about what a record says, and matching the bare word sent both
    # to the database, which has no such column and returned nothing at all. They ask
    # for arithmetic only when they say the rate of what.
    re.compile(r"\b(rate|share)\s+of\b", re.IGNORECASE),
    re.compile(r"\bwhat\s+(?:fraction|share)\s+of\b", re.IGNORECASE),
    # A maximum over a grouping, and a comparison between two periods. Both are
    # arithmetic over the rows a count reads, and both went to a text search that
    # cannot express grouping or ordering at all.
    re.compile(
        r"\b(?:which|what)\s+(?:month|year|week|quarter|day)\b.{0,30}"
        r"\b(?:busiest|most|fewest|least|best|worst|highest|lowest)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:busiest|quietest)\s+(?:month|year|week|quarter|day)\b", re.IGNORECASE),
    re.compile(
        r"\b(?:more|fewer|less|better|worse)\b.{0,40}\bthan\s+(?:last|this|previous)\s+"
        r"(?:year|month|week|quarter)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bper\s+(?:month|year|week|quarter)\b", re.IGNORECASE),
    # The same in Arabic, and it must carry a superlative exactly as the English one
    # does. Without that requirement "اي شهر" matched any question asking which month
    # something happened in, and "الـ broadcast بتاع نون كان في اي شهر" went to the
    # database, which wrote an exact title match on a topic and found nothing. Asking
    # which month a named thing happened in is a question about that thing; asking
    # which month was the busiest is arithmetic over every month.
    re.compile(
        r"(?:انهي|اي|ايه)\s*(?:شهر|سنه|اسبوع)\s*(?:\w+\s*){0,3}"
        r"(?:الاكتر|اكتر|الاعلي|الاقل|اقل|احسن|اسوا)"
        r"|(?:شهر|سنه)\s*(?:كان\s*)?(?:الاكتر|اكتر|الاعلي)"
        r"|اكتر\s*(?:شهر|سنه)"
    ),
    re.compile(r"نسبه|نسبه|متوسط"),
    re.compile(r"كام\b"),
    re.compile(r"\bعدد\b"),
    re.compile(r"\bاجمالي|اجمالي\b"),
    re.compile(r"\bمتوسط\b"),
]

# Enumeration, in the shapes people actually write it. This was one pattern,
# "list my/all/the", which does not match "give me a list of the tasks I have
# completed". That question reached the search path, which retrieved three passages
# and answered "the completed tasks are تست, test, and hello" to somebody with 237 of
# them. A partial list presented as a whole one is worse than a refusal, and there is
# nothing in the answer to suggest it is partial.
_ENUMERATION_PATTERNS = [
    re.compile(r"\blist\b", re.IGNORECASE),
    re.compile(r"\b(show|give|tell)\s+(me|us)\b", re.IGNORECASE),
    re.compile(r"\bwhich\s+tasks\b", re.IGNORECASE),
    re.compile(r"\bwhat\s+tasks\b", re.IGNORECASE),
    # A fragment with no verb in it. "Tasks assigned to me?" is the same question as
    # "how many tasks are assigned to me", written the way somebody types when they
    # are in a hurry, and it went to a text search that cannot answer it.
    re.compile(r"^\s*(?:my\s+)?tasks?\b[^?]{0,40}\?*\s*$", re.IGNORECASE),
    re.compile(r"\ball\s+(?:my|the|of\s+my)\s+tasks\b", re.IGNORECASE),
    re.compile(r"اعرض|وريني|هاتلي|قوللي|قول لي"),
    re.compile(r"\bايه\s+التاسكات|\bالتاسكات\s+اللي"),
]

# What a task is about is not a column. The database holds when a task was made, what
# state it is in, who owns it and how many there are; the subject matter lives in the
# prose. So an enumeration that names a topic is a search question in an
# enumeration's clothes, and answering it from the database means matching the topic
# word against the description with LIKE. Asked which July 2019 tasks concerned a
# named client, that match found nothing and the answer was a confident "0" where the
# truth was several tasks.
#
# This redirects enumeration only. "How many tasks about X" still counts, because a
# question that asks for a number is owed a number.
_TOPIC_PATTERNS = [
    re.compile(r"\b(?:about|regarding|concerning|to\s+do\s+with)\s+\w", re.IGNORECASE),
    re.compile(r"\bعن\s+\S"),
    re.compile(r"بخصوص|بشان|بشأن|في\s*موضوع|خاصه\s*ب"),
]

# Questions whose answer is a field in the database rather than a sentence in a
# description. Version 1.0 section 5 names this case directly: "what is the status of
# this task" and "list my open tasks" are answered better by a query than by searching
# text. Only the counting half of that was ever implemented.
#
# Every pattern here was added after a real question failed. Asked for the title of a
# specific task, the system searched 290,903 pieces of prose for a number, found
# unrelated records, and said it did not know, while a one line query would have
# returned the answer. Asked for the most recent task, it has no way to express "most
# recent" by searching, because ordering is a property of the database and not of the
# text.
_FIELD_LOOKUP_PATTERNS = [
    # A specific record named by its id. The words between "task" and the digits were
    # whitespace and "#" only, so "task Id: 104730" fell through this and reached
    # search, which cannot look a record up by number at all: asked for its
    # description right after being shown it by the counting path, it answered "the
    # records do not contain the task description for task ID 104730". The same words
    # that name an identifier in src/sql/question_scope.py are allowed here too.
    re.compile(
        r"\btask\s*"
        r"(?:(?:with|having|whose|the|its)\s+)?"
        r"(?:number|no\.?|num|id|identifier)?\s*"
        r"(?:[:=]|\bis\b|\bof\b)?\s*"
        r"#?\s*\d{2,}",
        re.IGNORECASE,
    ),
    # No word boundary before the noun: Arabic attaches the article to the word, so
    # "التاسك رقم 2753" has no boundary where \b expects one and the pattern missed
    # every question that used the definite article, which is most of them.
    re.compile(r"(?:تاسك|مهمه)\s*(?:رقم\s*)?\d{2,}"),
    # A field of a task, asked directly.
    re.compile(
        r"\b(what|which)\s+is\s+the\s+(title|name|status|state|owner|creator|"
        r"assignee|due date|start date|deadline)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(title|status|state|due date|deadline)\s+of\s+(the\s+)?task\b", re.IGNORECASE),
    # Ordering, which searching text cannot express.
    re.compile(r"\b(last|latest|most recent|newest|oldest|first)\s+task", re.IGNORECASE),
    re.compile(r"\b(اخر|اخر|احدث|احدث|اول|اول)\s+(تاسك|مهمه|مهمه)"),
    re.compile(r"\btask\s+(i|we)\s+(last|most recently)\b", re.IGNORECASE),
    # Superlatives and comparisons. Both are properties of the data rather than of any
    # sentence in it, so searching text cannot express either. "Did I complete more
    # tasks in 2021 or 2022" went to search and was told the records do not contain
    # the total number of tasks completed in 2021 or 2022, which is a query away.
    re.compile(
        r"\b(?:oldest|newest|longest|shortest|biggest|largest|smallest|earliest"
        r"|most|fewest|least)\b.{0,30}\btasks?\b",
        re.IGNORECASE,
    ),
    re.compile(r"\btasks?\b.{0,30}\b(?:took|takes)\s+the\s+(?:longest|shortest)\b", re.IGNORECASE),
    # The superlative after the noun rather than before it. "Which of my unfinished
    # tasks has been open longest" puts the word at the end, and matching only the
    # forward order sent it to a text search, which cannot express ordering at all.
    re.compile(
        r"\btasks?\b.{0,44}\b(?:longest|shortest|oldest|newest|earliest|latest|most|least)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:more|fewer|less)\s+tasks?\b.{0,40}\bor\b", re.IGNORECASE),
    re.compile(
        r"\bcompare\b.{0,30}\btasks?\b|\btasks?\b.{0,30}\bcompared\s+(?:to|with)\b", re.IGNORECASE
    ),
    re.compile(r"\b(?:اقدم|اقدم|احدث|احدث|اطول|اطول|اكتر|اكتر)\b.{0,20}(?:تاسك|مهمه)"),
]

_EXPLANATION_PATTERNS = [
    re.compile(r"\bwhy\b", re.IGNORECASE),
    re.compile(r"\bwhat (were|was) the reason", re.IGNORECASE),
    re.compile(r"\bexplain\b", re.IGNORECASE),
    re.compile(r"\bليه\b"),
    re.compile(r"\bسبب|اسباب|اسباب\b"),
]


def route(question: str, use_model: bool = True) -> Route:
    """Classify the question. Falls back to search when the model is unavailable.

    Search is the safe fallback: it returns cited records rather than a number,
    so a misroute produces a less direct answer rather than a wrong figure.
    """
    # Spelled the way the patterns expect before they are applied. A misspelled
    # trigger word is invisible to a pattern, and "how mnay taks are asigned to me"
    # went to search and spent 72 seconds arriving nowhere. Only routing sees this;
    # the model is given the question as it was typed. See src/router/spelling.py.
    normalised = spelling.normalise_for_routing(question)

    counting_signal = any(p.search(normalised) for p in _COUNTING_PATTERNS)
    explanation_signal = any(p.search(normalised) for p in _EXPLANATION_PATTERNS)
    field_signal = any(p.search(normalised) for p in _FIELD_LOOKUP_PATTERNS)
    enumeration_signal = any(p.search(normalised) for p in _ENUMERATION_PATTERNS)
    topic_signal = any(p.search(normalised) for p in _TOPIC_PATTERNS)

    # An enumeration that names a topic belongs to search, unless the question also
    # asks for a number, in which case the number is what was asked for.
    if enumeration_signal and not (topic_signal and not counting_signal):
        counting_signal = True

    if counting_signal and explanation_signal:
        return "both"
    if counting_signal:
        return "counting"
    # A field lookup goes to the database too. It is not a count, but the answer is a
    # stored value, and the counting path already returns rows rather than only
    # numbers.
    if field_signal:
        return "counting"

    if not use_model:
        return "search"

    try:
        answer = llm.generate(
            prompts.ROUTER.format(question=question),
            temperature=0.0,
            max_tokens=10,
        )
    except Exception:
        return "search"

    decision = answer.strip().lower().split()[0] if answer.strip() else ""
    decision = decision.strip(".,:;\"'")
    return decision if decision in VALID_ROUTES else "search"  # type: ignore[return-value]
