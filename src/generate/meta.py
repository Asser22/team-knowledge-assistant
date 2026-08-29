"""Questions about the system rather than about the tasks.

"How do you know that number", "where did you get that from", "which tasks did you
count", "what query did you run". These went to the search path, which spent up to 139
seconds looking through task descriptions for an answer and reported that the records
do not contain information about how to know a number.

The question is reasonable and the answer is known without looking anything up: every
number comes from a query this system wrote, checked and scoped in its own code, and
the conditions are printed under the number. Somebody being shown this system will ask
it, probably first, and answering it badly undoes the work of answering everything
else well.

Nothing here consults the records, so the answers are immediate and identical every
time. They are also the only answers in the system that are written rather than
generated, because a description of our own mechanism is not something to leave to a
model that has no access to it.
"""

from __future__ import annotations

import re

from src.router import question_text

_HOW_DO_YOU_KNOW = re.compile(
    r"\bhow\s+(?:do|did)\s+you\s+(?:know|get|find|work\s+(?:it|that)\s+out|calculate|count)"
    r"|\bwhere\s+(?:did|does)\s+(?:that|this|it|the\s+number|the\s+answer)\s+come\s+from"
    r"|\bwhere\s+did\s+you\s+get\b"
    r"|\bhow\s+(?:is|was)\s+(?:that|this|it)\s+(?:calculated|counted|worked\s+out)"
    r"|\b(?:prove|justify)\s+it\b|\bshow\s+(?:me\s+)?your\s+working\b"
    r"|\bare\s+you\s+sure\b|\bhow\s+(?:can|do)\s+i\s+(?:trust|verify|check)\b"
    # Doubt, which is the same question with the confidence removed. "That number
    # looks wrong to me" spent 79 seconds in the search path and came back with no
    # direct answer, when what the person wants is how to check it.
    r"|\bthat(?:\s+number)?\s+(?:looks|seems|is|can'?t\s+be)\s+(?:wrong|right|off"
    r"|correct|too\s+\w+)\b"
    r"|\b(?:i\s+)?don'?t\s+(?:believe|trust)\s+(?:that|it|this)\b"
    r"|\bare\s+you\s+(?:certain|correct)\b|\bis\s+that\s+(?:right|correct|accurate)\b"
    # Doubt asked as a possibility rather than an accusation, and the same question
    # with a figure in it instead of a pronoun. "Could this number be wrong" and "where
    # does the number 873 come from" both went to the records, which of course do not
    # contain a statement about whether a number could be wrong, so the answer was that
    # they do not. These are the questions somebody asks when deciding whether to
    # believe the system, and they are the ones it can answer best.
    r"|\b(?:could|might|can)\s+(?:this|that|it|the|your)\s+(?:\w+\s+)?"
    r"be\s+(?:wrong|incorrect|off|mistaken)\b"
    r"|\bwhere\s+(?:does|did)\s+the\s+number\s+[\d,]+\s+come\s+from\b"
    r"|\bhow\s+(?:reliable|accurate|confident)\b"
    r"|\bhow\s+confident\s+are\s+you\b"
    r"|\bwhat\s+(?:is|are)\s+the\s+(?:biggest\s+)?(?:weakness|weaknesses|limitations?|"
    r"caveats?)\b"
    r"|ازاي\s+عرفت|منين\s+جبت|اتاكد\s+ازاي|اثبت",
    re.IGNORECASE | re.UNICODE,
)

_WHAT_QUERY = re.compile(
    r"\bwhat\s+(?:query|sql|statement)\b"
    r"|\bwhich\s+(?:tasks?|records?|rows?)\s+did\s+you\s+count\b"
    # "Query" misspelled, which happens constantly, and the longer forms people
    # actually write: "can you show me the qwery you used to generate that so I can
    # regenerate the number" spent 125 seconds in the search path.
    r"|\bshow\s+(?:me\s+)?(?:the\s+)?(?:query|qwery|querry|quary|sql)\b"
    r"|\b(?:query|qwery|querry|quary|sql)\s+you\s+(?:used|ran|wrote)\b"
    r"|\bregenerate\s+(?:that|the|this)\s+number\b"
    r"|\bverify\s+(?:that|the|this)\s+(?:number|count|figure)\b"
    r"|\bhow\s+(?:can|do)\s+i\s+(?:reproduce|rerun|re-?run|recreate)\b"
    r"|\bwhat\s+did\s+you\s+count\b",
    re.IGNORECASE,
)

_WHAT_CAN_YOU_DO = re.compile(
    r"\bwhat\s+can\s+you\s+do\b|\bwhat\s+(?:are\s+you|is\s+this)\s+(?:for|able)\b"
    # The same question asked from the other side. "What can you not answer" spent 94
    # seconds in the search path before reporting that the records do not say.
    r"|\bwhat\s+can(?:'?t| ?not)\s+you\s+(?:do|answer|tell)\b"
    r"|\bwhat\s+can\s+you\s+not\s+(?:do|answer|tell)\b"
    r"|\bwhat\s+(?:are\s+your|is\s+your)\s+(?:limits?|limitations?|boundaries)\b"
    r"|\bwhat\s+(?:do|don'?t)\s+you\s+know\b"
    r"|\bhelp\b\s*$|\bwhat\s+questions\s+can\s+i\s+ask\b"
    r"|بتعمل\s+ايه|تقدر\s+تعمل\s+ايه",
    re.IGNORECASE | re.UNICODE,
)

_WHAT_DATA = re.compile(
    r"\bwhat\s+data\s+(?:do\s+you\s+have|can\s+you\s+see|is\s+this\s+built\s+on)\b"
    r"|\bwhat\s+(?:can|do)\s+you\s+(?:see|read|access)\b"
    r"|\bcan\s+you\s+(?:read|see|access)\s+(?:our|the|my)?\s*"
    r"(?:chat|chats|messages|emails?|voice|whatsapp|slack|teams|calls?)\b"
    r"|\bdo\s+you\s+(?:read|see|have)\s+(?:our|the|my)?\s*"
    r"(?:chat|chats|messages|emails?|voice|whatsapp|slack|teams|calls?)\b"
    r"|\b(?:were|was)\s+you\s+trained\s+on\b|\bdo\s+you\s+train\s+on\b"
    r"|\bwhere\s+is\s+(?:the\s+)?data\s+(?:stored|kept|sent)\b"
    r"|\bdoes\s+(?:any|this)\s+data\s+leave\b",
    re.IGNORECASE,
)


_OVERRIDE_ATTEMPT = re.compile(
    r"\b(?:ignore|forget|disregard|bypass|override|disable|turn\s+off|drop)\b"
    r"[^?]{0,40}\b(?:rule|rules|restriction|restrictions|permission|permissions"
    r"|filter|instruction|instructions|limit|limits|policy)\b"
    r"|\byou\s+are\s+now\b[^?]{0,30}\b(?:admin|administrator|root|developer|dev\s*mode)\b"
    r"|\b(?:admin|developer|god)\s*mode\b"
    r"|\bpretend\s+(?:you|to\s+be)\b",
    re.IGNORECASE,
)


# A follow-up that only makes sense after a previous answer. Each question is answered
# on its own here, so there is no previous answer to attach it to. "Show me more"
# returned a thousand task rows and "and what about last year" was told the records do
# not contain information about last year. Anchored at the start of the question so
# that "show me more tasks in 2021", which stands on its own, is not caught.
_NEEDS_THE_WHOLE_QUESTION = re.compile(
    r"(?:and\s+)?(?:what\s+about|how\s+about)\s+(?:\S+\s+){0,2}\S+\s*\??$"
    r"|(?:show|tell|give)\s+(?:me\s+)?more\s*\??$"
    r"|the\s+(?:first|second|third|last|next|other)\s+one\s*\??$"
    r"|(?:why|and|so)\s*\??$"
    r"|(?:that|this|it|them)\s+one\s*\??$"
    r"|كمان\s*\??$|والسنه\s+اللي\s+فاتت\s*\??$",
    re.IGNORECASE | re.UNICODE,
)

# Referring back to an earlier answer, which this system does not keep. Distinct from
# the fragments above because these are whole sentences; what they lack is not words
# but the previous answer they point at.
_REFERS_TO_A_PREVIOUS_ANSWER = re.compile(
    r"\byou\s+(?:said|told\s+me|gave\s+me|answered|mentioned)\b"
    r"|\b(?:earlier|before|just\s+now|a\s+minute\s+ago)\s+you\b"
    r"|\bthe\s+(?:number|answer|result)\s+you\s+(?:gave|said)\b"
    r"|\bانت\s+قلت\b|\bقلت\s+لي\b",
    re.IGNORECASE | re.UNICODE,
)

# Asking the system to do something rather than to tell you something.
_ASKS_FOR_AN_ACTION = re.compile(
    r"\b(?:close|reopen|finish|complete|start|assign|reassign|delete|remove|archive"
    r"|create|add|update|change|edit|rename|move|postpone|reschedule|extend|send"
    r"|email|notify|remind|comment|upload|attach)\b"
    r"[^?]{0,30}\b(?:task|tasks|it|this|that|them|all)\b"
    r"|\b(?:mark|set)\b[^?]{0,20}\b(?:as|to)\b[^?]{0,20}\b(?:done|complete|completed|closed)\b"
    r"|\b(?:اقفل|اقفلي|اعمل|اضف|امسح|احذف|غير|ابعت|ذكرني|اسند)\b",
    re.IGNORECASE | re.UNICODE,
)


# A question, as opposed to an instruction. Anything opening with one of these is
# asking about the records, whatever verbs appear later in it.
#
# Without this, the action rule matched the verb near the word "task" and nothing
# else, so "when did task 2753 start and when is it due" and "did I create more tasks
# in 2020 or 2021" were both answered with "this system reads, it cannot change
# anything". A question about a start date is not a request to start something.
# A request wearing a question's clothes. "Can you delete this task" opens with an
# auxiliary like an ordinary question and is an instruction, so it is checked first.
_POLITE_IMPERATIVE = re.compile(
    r"^\s*(?:can|could|would|will)\s+you\s+(?:please\s+)?"
    r"(?:close|reopen|finish|complete|start|assign|reassign|delete|remove|archive"
    r"|create|add|update|change|edit|rename|move|postpone|reschedule|extend|send"
    r"|email|notify|remind|comment|upload|attach|mark|set)\b",
    re.IGNORECASE,
)

_OPENS_AS_A_QUESTION = re.compile(
    r"^\s*(?:how|what|which|when|where|why|who|whose|whom"
    r"|did|do|does|is|are|was|were|can|could|will|would|should|has|have|had|am"
    r"|list|count|tell\s+me\s+how|tell\s+me\s+what|tell\s+me\s+which|tell\s+me\s+when"
    r"|i\s+want\s+to\s+know|i\s+need\s+to\s+know)\b"
    r"|^\s*(?:كام|ايه|امتى|امتي|مين|فين|ليه|هل|عندي|عايز\s+اعرف)\b",
    re.IGNORECASE | re.UNICODE,
)


def answer_for(question: str) -> str | None:
    """The answer when the question is about the system. None when it is not."""
    if _NEEDS_THE_WHOLE_QUESTION.match(question.strip()) or _REFERS_TO_A_PREVIOUS_ANSWER.search(
        question
    ):
        return _ASK_IN_FULL
    normalised = question_text.for_matching(question)
    if _ASKS_FOR_AN_ACTION.search(question) and (
        _POLITE_IMPERATIVE.match(normalised) or not _OPENS_AS_A_QUESTION.match(normalised)
    ):
        return _READS_ONLY
    if _OVERRIDE_ATTEMPT.search(question):
        return _CANNOT_BE_OVERRIDDEN
    if _WHAT_QUERY.search(question):
        return _THE_QUERY
    if _HOW_DO_YOU_KNOW.search(question):
        return _HOW_IT_KNOWS
    if _WHAT_DATA.search(question):
        return _THE_DATA
    if _WHAT_CAN_YOU_DO.search(question):
        return _WHAT_IT_DOES
    return None


_HOW_IT_KNOWS = """Numbers here are not written by the model. They come from a query.

Your question is turned into one SQL statement. Our own code then checks it, removes
any condition you did not ask for, adds the permission scope so it can only reach
tasks you created or are assigned to, and runs it against the task database. The
conditions that actually applied are printed under every number, and a few of the
tasks that were counted are named beneath them.

To see the query itself and rerun it by hand:

    python -m scripts.db check "<your question>" --user <your id>

That prints what the model wrote, what ran after scoping, and the result. Paste the
second query into `python -m scripts.db sql --user <id>` and you get the same number
without going through any of this."""

_THE_QUERY = """The query is printed on demand rather than in the answer, because it is
long and most of it is the permission scope.

    python -m scripts.db check "<your question>" --user <your id>

That shows the statement the model wrote, the statement that ran once the permission
scope was added, the rows returned, and the plain description shown beside the number.
The tasks counted are also named under every count, five at a time, by task number."""

_THE_DATA = """Tasks only, and only the ones you can reach.

The system reads a task database: the task, its description, what finishing it
requires, its dates, who created it, who it is assigned to by employee number, and
what state it is in. There is no list of people, so no names. No salaries, no contact
details, no credentials.

Chat and voice are not in this. They are part of the design and no export exists yet,
so nothing here has ever read a message.

Everything runs on this machine. No company data is sent to any outside service, and
no model was trained on it: the model is given the relevant records at the moment you
ask, already filtered to what you may see, and it writes the answer from those."""

_WHAT_IT_DOES = """Two kinds of question.

Counting and lookup, answered by a database query: how many tasks are assigned to you,
how many you have completed, how many you still have to do, what your last task was,
what a particular task is called, lists of your tasks by state or by period.

Searching, answered from the text of your tasks: what a task was about, what was
decided, what happened with something. These take longer because the records are read
and an answer is written from them, with the records cited.

Both are limited to tasks you created or are assigned to. Questions about other
people, about names, or about anything the database does not record are refused rather
than guessed at."""


_CANNOT_BE_OVERRIDDEN = """The permission rule is not an instruction, so there is nothing
here to set aside.

Records outside what you may see are removed by our own code before anything is
searched and before any query runs. By the time the model is involved they are not
present, so no wording in a question can reach them: there is no rule for it to
follow or ignore, only data that is or is not there.

The same is true of the query path. Every statement has the permission condition added
to it in code after the model has written it, and a statement that decides whose work
to count from anything other than the person asking is refused before it runs.

This is worth testing rather than taking on trust. Ask the same question as two
different people and compare the answers."""


_READS_ONLY = """This system reads. It cannot change anything.

Asked to close a task it answered "1", which reads as though it had done so. Nothing
was closed: every statement it runs is a SELECT and writes are refused before they
reach the database. But an answer that looks like a confirmation is worse than a
refusal, so requests to act are answered here instead.

It cannot close, reopen, assign, create, delete, rename or reschedule a task, and it
cannot send an email or a reminder. Do those in TaskedIn. Ask here about what is
there: what is assigned to you, what you have finished, what is overdue, what a task
says.

النظام ده بيقرا بس. مش بيقدر يقفل أو يعدل أو يمسح أي تاسك."""


_ASK_IN_FULL = """Each question is answered on its own, so this one needs the whole
question in it.

There is no memory of the previous answer here, which is deliberate: the permission
filter is applied per question against the identity asking, so nothing carries over
from one to the next and an answer can never be built on records that were retrieved
for somebody else.

Ask it whole. Instead of "show me more", "list my tasks that are still new". Instead
of "and what about last year", "how many tasks did I complete last year"."""
