"""Questions this system must not answer, and what to say instead.

One place, used by both routes. These checks began inside the counting path, which
meant they guarded one of the two: "what is my manager's phone number" was declined as
a count and handed straight to search, which found a colleague's number in the text of
a task and answered with it. A boundary that holds on one path is not a boundary.

The pipeline consults this before choosing a route. The counting path consults it as
well, because `scripts/db.py` calls that path directly, and because a rule this
important should not depend on every future caller remembering it.

Order matters and is not arbitrary. A name is refused before a third party, because
answering "what is the name of user X" as a permission boundary would imply the name
exists and is being withheld; it does not exist for anybody, including the person
asking, and saying so is both truer and more useful.
"""

from __future__ import annotations

import re

from src.router import question_text
from src.sql import question_scope

# "Who am I" is not a question about a name, which this data does not hold. It is a
# question about which identity is asking, and that is known.
_WHO_AM_I = re.compile(
    r"\bwho\s+am\s+i\b|\bwho\s+is\s+me\b|\bwhat\s+is\s+my\s+(?:user\s+)?id\b"
    r"|\bwhat\s+is\s+my\s+(?:employee|user)\s+number\b"
    r"|\bwho\s+am\s+i\s+logged\s+in\s+as\b"
    r"|انا مين|مين انا|رقمي ايه",
    re.IGNORECASE | re.UNICODE,
)


def refusal_for(question: str, user_id: str) -> str | None:
    """What to tell the person, or None when the question is an ordinary one."""
    if _WHO_AM_I.search(question_text.for_matching(question)):
        return who_you_are(user_id)
    if question_scope.asks_for_a_person_name(question):
        return NO_NAMES
    if question_scope.asks_about_deleted_work(question):
        return DELETED_WORK
    # Absent data is checked before the person check, and the order carries meaning.
    # "How much is the CEO paid" names somebody else, so the person check fired first
    # and answered that this system only covers your own work, which says the figure
    # exists and is being withheld. It does not exist. No salary is recorded for
    # anybody, the asker included, and saying so is both the honest answer and the one
    # that does not invite a second attempt through a colleague.
    if question_scope.asks_for_absent_data(question):
        return NOT_RECORDED
    if question_scope.names_another_person(question, user_id):
        return ANOTHER_PERSON
    return None


def who_you_are(user_id: str) -> str:
    return (
        f"You are employee {user_id}. Every answer here is limited to the tasks that "
        f"number created or is assigned to.\n\n"
        f"Nothing here turns that number into a name, yours or anybody else's. A name "
        f"written into the text of a task is what somebody typed there rather than a "
        f"record of who is who.\n\n"
        f"أنت الموظف رقم {user_id}."
    )


# Told directly, because the honest answer is about permission rather than absence.
# Deliberately silent on whether that person exists or has any tasks: confirming either
# turns a refusal into a way of learning about somebody by watching which questions get
# answered.
ANOTHER_PERSON = """This system only answers about your own work.

Counts are always limited to the tasks you created or are assigned to, so a question \
about what somebody else has done cannot be answered here, whatever the answer would \
be. Ask about your own tasks, or ask that person directly.

النظام ده بيجاوب على شغلك أنت بس.
الأرقام دايماً محدودة بالتاسكات اللي أنت منشئها أو متسندة ليك، فسؤال عن شغل حد تاني \
مش هينفع يتجاوب هنا."""

# There is no table of people, so no name exists for anybody. Answering this as a
# permission boundary would imply the name exists and is being withheld.
# The same care as NOT_RECORDED, for the same reason. Saying names are not in the data
# is disproved by any task whose text names somebody, and the search path will read one
# out correctly to whoever can already open that task. What is missing is the mapping
# from an employee number to a name, which is what the question is actually asking for.
NO_NAMES = """Who a number belongs to is not in this data.

The records cover tasks and who they are assigned to by employee number. There is no \
list of people and nothing that turns a number into a name, including your own, so \
there is no way to answer who somebody is from here.

Names written into the text of a task are a different thing: they are what somebody \
typed there, and asking about that task will show them. They are not a way of finding \
out whose employee number is whose.

مين صاحب الرقم ده مش موجود في البيانات. فيه أرقام الموظفين بس، ومفيش حاجة بتحول الرقم \
لاسم. لو اسم مكتوب جوه نص تاسك، ده حد كتبه هناك، مش دليل أسماء."""

# Asked how many tasks they had deleted, the model wrote a condition nothing can
# satisfy, IsDeleted = 1 alongside the standing exclusion of deleted rows, and the
# answer was 0 printed above a criteria line reading "deleted rows excluded". Zero was
# guaranteed before the query ran, and it reads as a fact.
DELETED_WORK = """Deleted tasks cannot be counted here.

Every query this system runs excludes deleted rows, so a count of them would always \
be zero and that zero would mean nothing. Ask about tasks that are still open, or \
about work in a particular state.

التاسكات المحذوفة مش بتتحسب هنا، لأن كل الاستعلامات بتستبعدها."""

# Searching for a salary took 84 seconds to arrive here, and arrived differently each
# time: once "the records do not specify the amount", once a task that mentions the
# word in passing.
# Careful about what it claims. An earlier version said there were no contact details
# anywhere in the records, which is not true and is disproved by the next question: a
# task whose description happens to contain a phone number will have it read out by the
# search path, correctly, because the person asking can already open that task. What is
# absent is a field to look it up in, not the string. Saying the stronger thing made the
# system contradict itself in one sitting.
NOT_RECORDED = """That is not in this data.

The records are tasks: what the work is, when it starts and is due, who it is assigned \
to by employee number, and what state it is in. Nobody's pay, contact details or \
credentials are recorded as such, and there is no directory of people to look them up \
in, so there is nothing here to answer this from for anybody.

If a number or an address appears in the text of a task you can already open, it is \
part of what somebody wrote in that task rather than something this can look up, and \
asking about that task will show it.

Ask about the work itself: what is assigned to you, what you have finished, what is \
overdue, or what a particular task says.

ده مش موجود في البيانات دي. مفيش مرتبات ولا بيانات اتصال متسجلة كبيانات، ولا فيه دليل \
أسماء نبحث فيه. لو رقم ظهر جوه نص تاسك تقدر تفتحها، ده اللي حد كتبه فيها."""


# A database that cannot be opened is not a query that failed, and it is not a
# statement about anybody's tasks. Both arrive as the same exception type, and
# treating them alike sent a counting question to the search path, which reported
# that the records do not contain the number.
DATABASE_UNREACHABLE = """The task database could not be reached, so no count can be \
produced.

This is a fault in the system, not an answer about your tasks. Nothing here says \
anything about how many you have.

Check it with GET /health, which reports the database separately.

مش قادر أوصل لقاعدة بيانات التاسكات، فمش هينفع يطلع أي رقم."""
