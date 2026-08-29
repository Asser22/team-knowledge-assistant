"""Checking that the count is about the thing the question named.

Asked "how many gf i do have", the system answered 2,277: every task group that
person can see. Asked how many cars, and how many meetings, it answered 2,277 again.
The noun makes no difference to the number, because there is no column for it, and the
model wrote the count it knows how to write and dropped the subject of the question.

The number is real, the criteria line beneath it is true, and the answer is nonsense.
Nothing else in this directory catches it. `sanity` compares a count against the scope
its criteria claims, and 2,277 is exactly that scope, so the arithmetic is sound. The
guards on identity, dates and states all check that a condition present in the question
survived into the query. Here the question's subject never became a condition at all,
and a check for a missing condition cannot tell that apart from a question that
correctly has none: "how many tasks do I have" also counts everything.

So the test is on the subject rather than on the conditions. This database holds task
groups and the rows hanging off them. If the question counts something else, and the
query holds no condition that could stand for it, then the count is of tasks and the
question was not about tasks.

The consequence of getting this wrong in either direction is not symmetric. A refused
question is retyped; a number attached to a question it does not answer is believed,
because everything around it, the figure, the criteria, the sample rows, is genuine.
"""

from __future__ import annotations

import re

from src.router import question_text

# What this data holds, in both languages, including the words people reach for when
# they mean a task and do not use that word. A count of any of these is a count this
# database can honestly produce.
_THINGS_HELD = frozenset(
    (
        "task",
        "tasks",
        "taskgroup",
        "taskgroups",
        "group",
        "groups",
        "subtask",
        "subtasks",
        "job",
        "jobs",
        "ticket",
        "tickets",
        "item",
        "items",
        "assignment",
        "assignments",
        "request",
        "requests",
        "work",
        "workload",
        "piece",
        "pieces",
        "record",
        "records",
        "row",
        "rows",
        "attachment",
        "attachments",
        "file",
        "files",
        "document",
        "documents",
        "comment",
        "comments",
        "message",
        "messages",
        "note",
        "notes",
        "reply",
        "replies",
        "checklist",
        "checklists",
        "todo",
        "todos",
        "subitem",
        "subitems",
        "reporter",
        "reporters",
        "assignee",
        "assignees",
        "creator",
        "creators",
        "state",
        "states",
        "status",
        "statuses",
        "تاسك",
        "تاسكات",
        "مهمه",
        "مهمات",
        "مهام",
        "شغل",
        "شغلانه",
        "شغلانات",
        "طلب",
        "طلبات",
        "مرفق",
        "مرفقات",
        "ملف",
        "ملفات",
        "تعليق",
        "تعليقات",
        "رساله",
        "رسائل",
        "ملاحظه",
        "ملاحظات",
        "قائمه",
        "قوائم",
        "حاله",
        "حالات",
    )
)

# Words that carry no subject of their own. A question made only of these is asking
# about tasks without saying so, which is ordinary: "how many did I finish last year".
_NOT_A_SUBJECT = frozenset(
    (
        "a",
        "an",
        "the",
        "my",
        "our",
        "your",
        "his",
        "her",
        "their",
        "its",
        "this",
        "that",
        "these",
        "those",
        "i",
        "we",
        "you",
        "he",
        "she",
        "they",
        "me",
        "us",
        "them",
        "do",
        "does",
        "did",
        "done",
        "have",
        "has",
        "had",
        "having",
        "am",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "of",
        "in",
        "on",
        "at",
        "for",
        "from",
        "to",
        "by",
        "with",
        "about",
        "into",
        "over",
        "under",
        "still",
        "open",
        "closed",
        "complete",
        "completed",
        "finished",
        "done",
        "pending",
        "overdue",
        "late",
        "new",
        "old",
        "recent",
        "last",
        "first",
        "next",
        "current",
        "active",
        "inactive",
        "other",
        "others",
        "another",
        "own",
        "total",
        "all",
        "any",
        "some",
        "many",
        "much",
        "more",
        "most",
        "few",
        "fewer",
        "and",
        "or",
        "but",
        "not",
        "no",
        "nor",
        "so",
        "then",
        "than",
        "as",
        "if",
        "when",
        "where",
        "which",
        "who",
        "whom",
        "whose",
        "why",
        "how",
        "left",
        "remaining",
        "outstanding",
        "assigned",
        "created",
        "made",
        "ليا",
        "ليه",
        "عندي",
        "عندى",
        "انا",
        "احنا",
        "انت",
        "هو",
        "هي",
        "هما",
    )
)

# Where the subject sits. In English it follows the count phrase; in Arabic it follows
# كام or عدد. Everything up to a verb or preposition is taken and filtered afterwards,
# because a noun phrase here is short and the alternative is a parser.
# Both alphabets' punctuation, including the Arabic question mark and comma, which are
# letters as far as a word boundary is concerned.
_PUNCTUATION = "?!.,;:'\"()[]{}؟،؛٫«»"

_ENGLISH_SUBJECT = re.compile(r"\bhow\s+(?:many|much)\s+(?P<subject>[\w\s']{0,40})", re.IGNORECASE)
_ARABIC_SUBJECT = re.compile(r"(?:كام|عدد)\s+(?P<subject>[\w\s؀-ۿ]{0,40})")


def unrelated_subject(question: str, sql: str) -> str | None:
    """The subject the count is not about, or None when the question is answerable."""
    subject = _subject_of(question)
    if not subject:
        return None
    if any(word in _THINGS_HELD for word in subject):
        return None
    # A topic the query actually searched for is a real answer, however unusual the
    # noun: "how many tasks about the banks" filters on the word and counts what
    # matched. Only a subject that reached the query at all can stand for itself.
    lowered = sql.lower()
    if any(word in lowered for word in subject):
        return None
    return " ".join(subject)


def _subject_of(question: str) -> list[str]:
    """The head noun of what is being counted, taken from directly after the count.

    One word, because that is where the head of a noun phrase sits in both languages
    and because everything after it is a description of it. Reading further gave
    "posts go" for "how many posts go on the channel" and the whole of
    "بوست مطلوب ينزل علي ال channel" for its Arabic equivalent, which is not a subject
    anybody would recognise being read back to them.

    Reading stops at the first word that carries no subject, rather than dropping
    those words wherever they appear. "How many did I complete last year" would
    otherwise offer "year" as its subject and be refused as a question about years,
    when the year is a period and the subject is the tasks it never named. Stopping
    early also keeps "how many hours did I spend", where hours really is the subject
    and really is not recorded.
    """
    normalised = question_text.for_matching(question)
    match = _ENGLISH_SUBJECT.search(normalised) or _ARABIC_SUBJECT.search(normalised)
    if match is None:
        return []
    subject: list[str] = []
    for word in match.group("subject").split()[:1]:
        # Punctuation comes off first. Arabic punctuation sits in the same Unicode
        # block as Arabic letters, so "كام تاسك؟" leaves the question mark attached
        # and "تاسك؟" matches nothing: the count this data exists to produce was
        # refused as a count of something it does not hold.
        # Lowercased before either set is consulted. Both lists are written in lower
        # case, and without this "HOW MANY TASKS ARE ASSIGNED TO ME" read "TASKS" as a
        # subject this data does not hold: the question that is the first line of the
        # demonstration failed whenever it was typed in capitals, and so did anything
        # a phone had capitalised for the person typing it.
        word = word.strip(_PUNCTUATION).lower()
        if word in _NOT_A_SUBJECT or len(word) < 2:
            break
        subject.append(word)
    return subject
