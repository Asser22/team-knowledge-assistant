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
    # The organisation as a body of people whose work is being asked about, which is
    # not the same as the organisation as an owner of things. "What was asked about
    # the company email being used in job adverts" is a question about a task, and
    # refusing it said the system only answers about your own work, which was both
    # wrong and unhelpful. The difference is the word that follows: a verb means the
    # company is the subject doing the work, a noun means it is describing an object.
    # A closed list of verbs stays right as new objects appear; a list of objects
    # would need extending every time somebody asks about the company car.
    r"|\bthe\s+(?:whole\s+)?(?:company|team|department|office)\b"
    r"(?=\s*(?:$|[?.,;:!]|'s\b|s'|\b(?:have|has|had|is|are|was|were|do|does|did|"
    r"work|works|working|worked|complete|completed|completes|finish|finished|"
    r"assigned|owns?|got|get|gets)\b))"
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
# A number is a person only when the words around it make it one. Two separate
# failures came from treating any long digit run as an identifier.
#
# "What is the name of task number 2272093" was refused as a question about another
# person: the lead group allowed "task" immediately before the digits and the word
# "number" sat between them. And "you said AssignedTasks: 873" was refused for the
# same reason, because 873 is three digits and nothing else was considered.
#
# So the lead now allows the words people put between the noun and the number, and a
# bare number counts as a person only when it sits where a person sits: after "has",
# "of", "for", "assigned to", or before "has completed".
#
# The words between the noun and the digits were whitespace only, so "task with id of
# 105076" fell through: "with" sits between the noun and "id", and "of" between "id"
# and the number. The number was then read as a person, and asking for the description
# of a task the person had just been shown was refused as a question about somebody
# else. "Task #5140" worked, which is what made it look like a data problem rather than
# a wording one.
_BARE_IDENTIFIER = re.compile(
    r"(?<!\w)"
    r"(?P<lead>(?:task|tasks|ticket|item|تاسك|مهمه)\s*"
    r"(?:(?:with|having|whose|the|its|بتاع|بتاعت)\s+)?"
    # "of" is allowed only after a word that names an identifier. On its own it means
    # possession: "tasks of 903" is a question about person 903, and reading it as a
    # task number would hand somebody else's work to whoever asked.
    r"(?:(?:number|no\.?|num|id|identifier|رقم)\s*(?:(?:of|is|=|:)\s*)?|\#\s*)?"
    r"#?\s*"
    r"|(?:رقم|#)\s*)?"
    r"(?P<number>\d{3,})(?!\w)",
    re.IGNORECASE | re.UNICODE,
)

# Where an employee number sits in a sentence. Without this, any long number in a
# question was a person.
_IDENTIFIER_IN_PERSON_POSITION = re.compile(
    # "Is" and "was" are deliberately absent from both halves. They are the commonest
    # verbs in the language and they attach to anything: "the answer was 20962 and I
    # want to check it" was refused as a question about employee 20962. A person needs
    # a verb of possession or an assignment preposition, not the verb to be.
    r"\b(?:has|have|had|does|did|of|for|from|by|to|about|user|employee|person)\s+"
    r"(?:user\s+|employee\s+)?(?P<number>\d{3,})(?!\w)"
    r"|(?<!\w)(?P<number2>\d{3,})\s+(?:has|have|had|completed|created|finished|does)\b",
    re.IGNORECASE,
)
_YEAR = re.compile(r"^(?:19|20)\d{2}$")


def _identifiers_in(question: str) -> list[str]:
    """Numbers in the question that name a person, and not the ones that cannot.

    A number is excluded when it is introduced as a task number, when it is a year,
    or when nothing in the sentence puts it where a person goes.
    """
    excluded = set()
    for match in _BARE_IDENTIFIER.finditer(question):
        number = match.group("number")
        if match.group("lead") or _YEAR.match(number):
            excluded.add(match.start("number"))

    found = []
    for match in _IDENTIFIER_IN_PERSON_POSITION.finditer(question):
        group = "number" if match.group("number") else "number2"
        if match.start(group) in excluded:
            continue
        if _YEAR.match(match.group(group)):
            continue
        found.append(match.group(group))
    return found


# Subjects the database does not record. The schema has no money, no contact details
# and no credentials, so a count over it can never be an answer to one of these, and
# the model produced one anyway.
# Asking for a value the database does not hold, as opposed to mentioning the word.
#
# This was a plain list of nouns, which caught "what is in the password documentation
# task", an ordinary question about a task whose subject happens to be passwords. The
# framing is what distinguishes the two: somebody asking for their own salary writes a
# possessive or "how much", and somebody asking about a task writes the task.
_ABSENT_SUBJECT = re.compile(
    # The possessive may be somebody else's: "my manager's salary" puts a possessed
    # noun between "my" and the thing being asked for. Without the gap this was refused
    # as a question about another person's work, which tells the asker the figure exists
    # and is being withheld from them. It is recorded for nobody, the asker included,
    # and saying so is both truer and more useful than a boundary. This is the same
    # correction the contact details below already carry.
    r"\b(?:my|our|his|her|their|your)\s+(?:[\w'\u2019]+\s+){0,2}"
    # Bare "email" is safe here and only here. It is kept out of the standalone
    # branch below because it appears in task descriptions, and "what was asked about
    # the company email" is a real question about a real task. Behind a personal
    # possessive it is a contact detail, which is recorded for nobody.
    r"(?:salary|salaries|pay|wage|wages|income|earnings|compensation|bonus|payroll"
    r"|phone|mobile|telephone|home address|email address|email|password)\b"
    r"|\bhow\s+much\s+(?:\w+\s+){0,3}(?:paid|earn|earns|make|makes|salary|pay)\b"
    r"|\bwhat\s+(?:am|are)\s+(?:i|we)\s+paid\b"
    # Contact details, whoever they belong to. The possessive had to sit immediately
    # before the noun, so "what is my manager phone number" was refused as a question
    # about somebody else's work, which says the number exists and is being withheld.
    # None of these is recorded for anybody, the asker included, and that is a better
    # answer than a boundary. "Email" on its own is deliberately absent: it appears in
    # task descriptions, and "what was asked about the company email" is a real
    # question about a real task.
    r"|\b(?:phone|mobile|telephone|cell)\s+numbers?\b"
    r"|\bhome\s+address(?:es)?\b"
    r"|\bemail\s+address(?:es)?\b"
    r"|مرتبي|مرتبى|راتبي|راتبى|مكافاتي|رقم تليفوني|عنواني",
    re.IGNORECASE | re.UNICODE,
)


# Deleted work, and the names of people. Neither can be answered, for different
# reasons, and both produced a confident answer instead of a refusal.
_DELETED_WORK = re.compile(
    # Both the participle and the bare verb. "Remove" is protected from correction now
    # that it is an imperative the action rule needs, so "list the removed tasks" is no
    # longer rewritten into the participle before this pattern sees it.
    r"\b(?:deleted|delete|removed|remove|erased|discarded)\s+(?:tasks?|work|items?)\b"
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


# A collective noun, which reads as a third party and often is not one. "How many
# tasks did I complete before I joined the company" is a question about the asker;
# "the company" is where they work, not whose tasks are being counted.
_COLLECTIVE_ONLY = re.compile(
    r"\bthe\s+(?:whole\s+)?(?:company|office|organisation|organization|firm)\b",
    re.IGNORECASE,
)

# The asker claiming the work as their own, in the same sentence. Not merely "my",
# which appears in "my manager": a verb they performed, or work assigned to them.
_CLAIMS_THE_WORK = re.compile(
    r"\b(?:i|we)\s+(?:have\s+|had\s+|already\s+)?"
    r"(?:completed|complete|finished|finish|done|did|created|create|made|closed|close|"
    r"started|start|joined|join|worked)\b"
    r"|\bassigned\s+to\s+(?:me|us)\b"
    r"|\bmy\s+(?:own\s+)?tasks?\b",
    re.IGNORECASE,
)


def names_another_person(question: str, user_id: str) -> bool:
    """Whether the question is about somebody other than the person asking.

    An identifier matching the asker's own is not a third party: "how many tasks does
    <my own id> have" is an ordinary question phrased awkwardly.
    """
    question = question_text.for_matching(question)
    match = _THIRD_PARTY.search(question)
    if match:
        # A collective noun on its own, in a sentence where the person has claimed the
        # work, is not a third party. "How many tasks did I complete before I joined
        # the company" was refused as a question about somebody else.
        only_collective = _COLLECTIVE_ONLY.fullmatch(match.group(0).strip()) is not None
        if only_collective and _CLAIMS_THE_WORK.search(question):
            return False
        return _only_reference_is_the_asker(question, user_id) is False
    return any(found != str(user_id) for found in _identifiers_in(question))


def _only_reference_is_the_asker(question: str, user_id: str) -> bool:
    """True when every identifier in the question is the asker's own."""
    found = _identifiers_in(question)
    return bool(found) and all(item == str(user_id) for item in found)


def asks_for_absent_data(question: str) -> bool:
    """Whether the question is about something the database does not record."""
    return bool(_ABSENT_SUBJECT.search(question_text.for_matching(question)))
