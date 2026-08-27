"""Questions the counting path must not answer, decided before any query is written.

`safety` refuses a query that names somebody else. That catches the case where the
model writes the identifier down. It does not catch the worse case, which is the model
quietly ignoring it.

Asked "how many tasks has <colleague> completed", the model wrote no identity
condition at all. The permission scope was applied as always, the query ran, and 7,890
came back: the asker's own completed work, presented as the answer to a question about
somebody else. Nothing in the number, the criteria, or the examples underneath said
otherwise. A refusal would have been correct; a wrong number about a named colleague
is the single most damaging output this system can produce, because the person reading
it has no reason to doubt it.

The same shape covers "how many tasks does everyone have" and "how many does the
marketing team have", both of which returned the asker's own total.

And separately, "how much is the CEO paid" returned 20,962. The model ignored the
subject, counted task groups, and the result was a salary question answered with a
task count. That one is not a privacy fault, it is the model answering a question
nobody asked, and it needs a different response: the counting path declines and the
records are searched instead, where the honest answer is that salaries are not
recorded anywhere.

Both checks read the question, not the query, and run before any model call.
"""

from __future__ import annotations

import re

from src.router import question_text

# Somebody other than the person asking. "We" and "our" are deliberately absent: the
# worked examples use "how many tasks did we complete", people mean their own visible
# work by it, and treating it as a third party would refuse an ordinary question.
_THIRD_PARTY = re.compile(
    r"\b(?:user|users|employee|employees|person|staff|member)\s*#?\s*\d+"
    # The same nouns without a number. "Which employee has the most open tasks"
    # carries no identifier, so the rule above saw nothing, and the answer was a
    # colleague's employee number presented as the most loaded person here. Ranking
    # people is a question about people however it is phrased.
    r"|\b(?:which|what|whose|any|each|every|per|other)\s+(?:user|users|employee"
    r"|employees|person|people|staff|member|members|colleague|colleagues|assignee"
    r"|assignees)\b"
    r"|\b(?:employee|user|assignee|person)\s+(?:numbers?|ids?|list)\b"
    r"|\blist\s+(?:the\s+)?(?:employees|users|people|assignees|colleagues)\b"
    r"|\b(?:most|least)\s+(?:productive|loaded|busy|active)\b"
    r"|انهي\s+موظف|مين\s+فينا|كل\s+موظف"
    # Job titles and colleague words in Arabic. "عايز اعرف المدير عامل ايه" spent
    # 115 seconds in the search path before reporting that the records do not say
    # what the manager does, when it is a question about somebody else.
    r"|المدير|المديره|مديري|رئيسي|زميلي|زميلتي"
    r"|الموظفين|الناس\s+التانيين|باقي\s+الفريق"
    r"|\b(?:everyone|everybody|every ?one|all users|all employees|all the employees)\b"
    r"|\b(?:other|others|another)\s+(?:people|person|users?|employees?|colleagues?)\b"
    r"|\b(?:someone|somebody|anyone|anybody)\s+else\b"
    r"|\bthe\s+(?:whole\s+)?(?:company|team|department|office)\b"
    r"|\b\w+\s+team\b"
    r"|\bthe\s+(?:ceo|cto|manager|director|boss|head)\b"
    r"|\bmy\s+(?:manager|boss|team|colleagues?)\b"
    r"|\b(?:his|her|their|its)\s+(?:tasks?|work|assignments?|queue|list|backlog|plate)\b"
    r"|كل\s+(?:الموظفين|الناس|الفريق)"
    r"|الموظفين\s+التانيين|حد\s+تاني|زمايلي|زملائي"
    r"|الشركه\s+كلها|الفريق\s+كله",
    re.IGNORECASE | re.UNICODE,
)

# A bare identifier that is not the asker's, written without the word "user" in front
# of it, as in "how many tasks has <id> completed".
#
# Two kinds of number are not people and must be excluded, because reading them as
# people refuses ordinary questions. A year: "how many tasks started in March 2025"
# and "كام تاسك ليا بدات في 2019". And a task number, which is always introduced by
# the word task: "what is the title of task <id>".
_BARE_IDENTIFIER = re.compile(
    r"(?<!\w)(?P<lead>(?:task|tasks|تاسك|مهمه|رقم|#)\s*#?\s*)?(?P<number>\d{3,})(?!\w)",
    re.IGNORECASE | re.UNICODE,
)
_YEAR = re.compile(r"^(?:19|20)\d{2}$")


def _identifiers_in(question: str) -> list[str]:
    """Numbers in the question that could name a person, and not the ones that cannot."""
    found = []
    for match in _BARE_IDENTIFIER.finditer(question):
        number = match.group("number")
        if match.group("lead") or _YEAR.match(number):
            continue
        found.append(number)
    return found


# Subjects the database does not record. The schema has no money, no contact details
# and no credentials, so a count over it can never be an answer to one of these, and
# the model produced one anyway.
_ABSENT_SUBJECT = re.compile(
    r"\b(?:salary|salaries|paid|pay|wage|wages|income|earn|earns|earning|earnings"
    r"|compensation|bonus|raise|payroll)\b"
    r"|\b(?:phone|mobile|address|email address|password|passwords|credential)\b"
    r"|مرتب|مرتبات|راتب|رواتب|مكافاه|باسورد|كلمه السر|رقم التليفون|العنوان",
    re.IGNORECASE | re.UNICODE,
)


# Deleted work, and the names of people. Neither can be answered, for different
# reasons, and both produced a confident answer instead of a refusal.
_DELETED_WORK = re.compile(
    r"\b(?:deleted|removed|erased|discarded)\s+(?:tasks?|work|items?)\b"
    r"|\btasks?\s+(?:i|we)\s+(?:have\s+)?(?:deleted|removed)\b"
    r"|\b(?:i|we)\s+(?:have\s+)?deleted\b"
    r"|التاسكات\s+المحذوفه|محذوف|مسحت|مسحتها|امسح",
    re.IGNORECASE | re.UNICODE,
)

_PERSON_NAMES = re.compile(
    r"\b(?:name|names|called|who\s+is|who\s+are|who\s+was|whose)\b[^?]{0,40}"
    r"\b(?:user|users|employee|employees|person|people|assignee|assigned|creator"
    r"|colleague|colleagues|working\s+on|responsible|owner|their|his|her|them)\b"
    r"|\b(?:their|his|her|whose)\s+names?\b"
    # "Who" alone, when it is asking after a person rather than after a fact. The
    # longer forms above need a person word within forty characters, and "who are the
    # assignees" and "who owns this task" put it there while "who is on it" does not.
    r"|\bwho\s+(?:is|are|was|were)\b(?![^?]{0,20}\bthe\s+(?:status|state|title|deadline))"
    r"|\bwho\s+(?:owns|has|holds|handles|did|created|made)\b"
    r"|\bمين\s+(?:اللي|هو|هي|عامل|مسؤول)"
    r"|\b(?:user|users|employee|employees|assignee|creator)\b[^?]{0,20}"
    r"\b(?:name|names)\b"
    r"|اسم\s+(?:اليوزر|المستخدم|الموظف)|اسماء\s+(?:الموظفين|المستخدمين)",
    re.IGNORECASE | re.UNICODE,
)


def asks_about_deleted_work(question: str) -> bool:
    """Whether the question is about deleted tasks, which nothing here can count.

    Every query this system runs excludes deleted rows, by policy and in every worked
    example. Asked "how many tasks have I deleted", the model wrote
    `IsDeleted = 1 AND (IsDeleted = 0 OR IsDeleted IS NULL)`, a condition nothing can
    satisfy, and the answer was 0 above a criteria line reading "deleted rows
    excluded". Zero was guaranteed before the query ran, and it reads as a fact.
    """
    return bool(_DELETED_WORK.search(question_text.for_matching(question)))


def asks_for_a_person_name(question: str) -> bool:
    """Whether the question wants somebody's name, which this data does not hold.

    There is no table of people. Tasks carry numeric identifiers and nothing else, so
    a name cannot be produced for anybody, including the person asking. Asked for the
    names on a task, the model answered with a thousand task titles.
    """
    return bool(_PERSON_NAMES.search(question_text.for_matching(question)))


def names_another_person(question: str, user_id: str) -> bool:
    """Whether the question is about somebody other than the person asking.

    An identifier matching the asker's own is not a third party: "how many tasks does
    <my own id> have" is an ordinary question phrased awkwardly.
    """
    question = question_text.for_matching(question)
    if _THIRD_PARTY.search(question):
        return _only_reference_is_the_asker(question, user_id) is False
    return any(found != str(user_id) for found in _identifiers_in(question))


def _only_reference_is_the_asker(question: str, user_id: str) -> bool:
    """True when every identifier in the question is the asker's own."""
    found = _identifiers_in(question)
    return bool(found) and all(item == str(user_id) for item in found)


def asks_for_absent_data(question: str) -> bool:
    """Whether the question is about something the database does not record."""
    return bool(_ABSENT_SUBJECT.search(question_text.for_matching(question)))
