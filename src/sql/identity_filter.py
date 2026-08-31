"""Removing an identity restriction the question did not ask for.

The problem, measured on 17 August 2026. Counting accuracy was 0.60 against a target
of 0.85, and three of the four failures were the same mistake: the model added
`AssigneeId = :permitted_user_id` to a query whose scope our own code already covers.

The permission scope is creator **or** assignee. Adding an assignee condition on top
narrows it, so the count comes back too small, 155 instead of 7,890 on one question.
Every wrong count was too small rather than too large, which is the safe direction,
but a confidently wrong number is worse than a refusal.

One of the four was misdiagnosed, and it took a demonstration to find out. "How many
tasks have I completed" was recorded as 237-instead-of-622, and 622 was taken as the
right answer. It is not. 622 counts every task the person can see in which anybody
finished a task, including work assigned to other people and tasks the person merely
created. Shown next to "how many are assigned to me", which is 238, it reads as
nonsense: nobody completes more tasks than they hold. 237 was right all along.

The distinction the module now draws is between claiming work loosely and naming an
act performed. "My tasks" and "how many tasks do I have" are the permission scope,
everything a person can see. "How many have I completed" names something the person
did, and work is carried out by the person it is assigned to, so it needs the assignee
condition. Both readings are first person; only one of them is about the individual.

The model was not disobeying. `SQL_GENERATION` told it to write `:permitted_user_id`
"when the question is specifically about the person asking, such as 'tasks I created'
or 'tasks assigned to me'", and "how many tasks have I completed" *is* specifically
about the person asking. The rule was ambiguous, the model resolved the ambiguity the
wrong way, and it did so consistently. That rule now distinguishes naming a **role**
from merely speaking in the first person.

So why keep a deterministic guard as well. Because the same prompt already carried
one of the failing questions verbatim as a worked example, correctly written, and that
was not enough; and because a wrong count is the one output of this system that looks
exactly as authoritative as a right one. A prompt change alone cannot be verified
except by measurement, whereas this can be tested.

Why this is safe, which is the part that matters in a module that touches scoping.
`counting.answer_counting_question` runs this first, then `safety.check_query`, then
`scope.add_permission_condition`. So:

  - This function can only ever **widen** a query, and only within the permission
    scope, because the permission scope is added afterwards by our code and does not
    consult the model's query at all.
  - A botched removal produces malformed SQL, which `check_query` rejects. It cannot
    produce a query that returns rows the person may not see.
  - It refuses to touch anything joined with OR, where removing a term changes meaning
    rather than widening it.

The failure mode is therefore "the count is unavailable", never "the count includes
somebody else's work".
"""

from __future__ import annotations

import re

from src.router import spelling
from src.sql import prune, vocabulary

# The two columns that carry an identity. These are the only things this module will
# consider removing, and both are compared against our own bind parameter, so a
# literal id written by the model is left alone for safety.check_query to reject.
_IDENTITY_PREDICATE = re.compile(
    r"(?:[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?"  # optional table or alias qualifier
    r"(?P<column>AssigneeId|TaskGroupCreatorId)"
    r"\s*=\s*:permitted_user_id",
    re.IGNORECASE,
)

# What makes the restriction the question's own request rather than the model's
# invention.
#
# These were plain substrings until an auxiliary verb walked straight through them.
# "How many tasks i created" was recognised and "how many tasks i have created" was
# not, because "i created" does not appear in the second one. The count came back as
# 20,962, the number of tasks the person can see, when the answer was 20,147, the
# number they created. Nothing about the output suggested a word had been missed.
#
# That is the third marker list in this project to be wrong by one phrasing, so they
# are patterns now. The subject and the verb are what carry the meaning; whatever sits
# between them does not. Anything unrecognised still falls back to the permission
# scope, which is wider rather than narrower, so a missed phrasing over-counts and is
# visible, rather than leaking.
#
# Deliberately absent: "ليا" and "عندي" ("mine", "I have"). Those are the permission
# scope, which is what a person means by "my tasks": everything they can see, not only
# what was formally assigned to them.

# Auxiliaries and adverbs that may sit between the subject and the verb. Adverbs are
# matched by their ending rather than listed, because the list was always going to be
# short by one: "how many tasks i have actually finished" was recognised and "how many
# tasks i have fully completed" was not, so the same question with one word added
# answered 7,890 where it had answered 155.
_FILLER = (
    # "do", "does" and "did" belong here as much as "have". "How many tasks i do have
    # completed" answered 2,272 where "how many tasks i have completed" answers 2,271,
    # because one auxiliary was on the list and the other was not.
    r"(?:\s+(?:have|has|had|do|does|did|already|just|personally|myself|only|ever|still"
    r"|yet|now|[A-Za-z]+ly))*"
)
_SUBJECT = rf"\b(?:i|we){_FILLER}\s+"

_CREATOR_PATTERN = re.compile(
    rf"{_SUBJECT}(?:created|create|raised|raise|made|make|opened|open|added|add)\b"
    r"|\bcreated\s+by\s+(?:me|us)\b"
    r"|\bdid\s+(?:i|we)\s+(?:create|raise|make|open|add)\b"
    r"|انشات|انشات|عملتها|انا اللي عملت|انا اللي عملت",
    re.IGNORECASE | re.UNICODE,
)

_ASSIGNEE_PATTERN = re.compile(
    # the work was formally assigned to them
    r"\bassigned\s+to\s+(?:me|us)\b"
    r"|\bassigned\s+me\b"
    r"|\b(?:i|we)\s+(?:am|are|was|were)\s+assigned\b"
    r"|\bmy\s+assigned\b"
    r"|مسند|مسنده|مسنده|مكلف|متكلف"
    # a verb the person performed themselves. Work is carried out by the person it is
    # assigned to, so these are requests for the assignee condition just as much as
    # the phrases above, and this module originally missed that. See the note on 622
    # in the module docstring.
    rf"|{_SUBJECT}(?:completed|complete|finished|finish|closed|close|delivered|deliver"
    r"|done|did|worked\s+on|handled|solved)\b"
    r"|\bdid\s+(?:i|we)\s+(?:complete|finish|close|deliver|do|handle|solve)\b"
    # Work done on somebody's behalf is work assigned to them. "How many tasks are
    # completed for me" and "how many tasks are not completed for me" both read as the
    # whole visible scope without this, so the second answered 13,075 where the tasks
    # actually owed to that person number 718.
    r"|\bfor\s+(?:me|us)\b"
    # Obligation. "How many tasks I have to do" is work assigned to the person, not
    # everything they can see: it returned 13,073 where the answer was 718.
    # Obligation, in the shape people use for it. "How many tasks are not completed i
    # have to work on" counted everything unfinished that person could see, 13,075 of
    # it, where the work actually owed to them is 718.
    rf"|{_SUBJECT}(?:to\s+do|need\s+to|must|to\s+work\s+on|to\s+finish|to\s+complete)\b"
    r"|\bon\s+my\s+plate\b|\bmy\s+to-?do\b"
    # A missed deadline is owed work. "How many of my tasks are overdue" reads as
    # loose possession by the letter of the rule, and by the letter of the rule the
    # answer was every unfinished task the person could see, 13,075 of them, most
    # belonging to other people. Nobody is late on work that was never theirs.
    r"|\bmy\b[^?]{0,20}\b(?:overdue|late|missed|expired)\b"
    r"|\b(?:overdue|late|missed)\b[^?]{0,12}\b(?:for|on)\s+me\b"
    r"|\bam\s+i\s+late\b"
    # The same in Arabic. "عندي كام مهمه متأخره" answered 13,066 where the English
    # "how many of my tasks are overdue" answered 718, because only the English
    # phrasing was written down. The same question in two languages must not give
    # two answers.
    r"|عندي[^؟]{0,24}متاخر"
    r"|متاخر[^؟]{0,16}(?:عليا|ليا)"
    r"|عليا[^؟]{0,16}متاخر"
    r"|عليا|مطلوب\s+مني|لازم\s+اعمل"
    # The verbs themselves come from src/sql/vocabulary.py, because state_filter needs
    # the same ones and the two lists drifted apart once already.
    rf"|{vocabulary.arabic_completion_alternatives()}",
    re.IGNORECASE | re.UNICODE,
)


def _normalised(question: str) -> str:
    """One spelling of the question, so one spelling of a phrase is enough to match it.

    Three kinds of variance. English contractions are expanded, Arabic letter forms
    are unified, and near misses of the words that decide behaviour are corrected.

    That last one is not cosmetic here. "How many tasks i have compeleted" failed to
    match the assignee pattern, so this module concluded the model had invented the
    assignee condition and stripped it, and the answer was 7,890 rather than 155. The
    router already corrected typos before matching its own patterns; these patterns
    did not, and they are the ones that decide whose work is counted.

    Matching only. The model always receives the question as it was typed, because it
    reads misspellings perfectly well and rewriting somebody's question before
    answering it is a good way to answer a different one.
    """
    lowered = spelling.normalise_for_routing(question).lower()
    for contraction, expanded in (
        ("i've", "i have"),
        ("we've", "we have"),
        ("i'd", "i had"),
        ("i'm", "i am"),
        ("we're", "we are"),
    ):
        lowered = lowered.replace(contraction, expanded)
    return lowered


def _requested(question: str, column: str) -> bool:
    pattern = _ASSIGNEE_PATTERN if column.lower() == "assigneeid" else _CREATOR_PATTERN
    return bool(pattern.search(_normalised(question)))


def _inside_a_subquery(sql: str, position: int) -> bool:
    """Whether the predicate sits inside a nested SELECT, where removal is not local.

    The OR guard inspects a predicate's immediate neighbours, which is enough when the
    predicate stands in the WHERE clause. It is not enough when the predicate is
    buried in a subquery that is itself one side of an OR.

    A model wrote this for "how many tasks I have assigned and created":

        WHERE TaskGroupCreatorId = :permitted_user_id
           OR EXISTS (SELECT 1 FROM Tasks t
                       WHERE t.TaskGroupId = TaskGroups.Id
                         AND t.AssigneeId = :permitted_user_id)

    The assignee predicate is joined by AND to its neighbours, so the OR guard saw
    nothing and allowed the removal. What was left asked whether the task group has
    **any** assignment at all, which is true of nearly all of them, and the count came
    back as 20,962 rather than 20,147. The removal was local; its effect was not.

    Reasoning about that properly means understanding the query. This does not try.
    Anything inside a nested SELECT is left exactly as the model wrote it, which at
    worst leaves a narrowing condition in place: the count is then too small, the
    direction this module already treats as safe, and it stays visible in the criteria
    because the predicate is still there to be described.
    """
    index = 0
    while True:
        opening = sql.find("(", index)
        if opening == -1 or opening >= position:
            return False
        closing = _matching_bracket(sql, opening)
        if closing is not None and closing > position:
            if re.match(r"\(\s*SELECT\b", sql[opening:], re.IGNORECASE):
                return True
            index = opening + 1
        else:
            index = (closing if closing is not None else opening) + 1


def _matching_bracket(sql: str, opening: int) -> int | None:
    depth = 0
    for i in range(opening, len(sql)):
        if sql[i] == "(":
            depth += 1
        elif sql[i] == ")":
            depth -= 1
            if depth == 0:
                return i
    return None


def drop_unrequested_identity_filter(sql: str, question: str) -> tuple[str, str | None]:
    """Strip identity restrictions the question never asked for.

    Returns the query and, when something was removed, a note naming the column, for
    the request log. The query is returned unchanged when there is nothing to do,
    which is the overwhelmingly common case.
    """
    removed: list[str] = []

    def replace(match: re.Match[str]) -> str:
        column = match.group("column")
        if (
            _requested(question, column)
            or prune.joined_with_or(sql, match.start(), match.end())
            or prune.inside_case(sql, match.start())
            or _inside_a_subquery(sql, match.start())
        ):
            return match.group(0)
        removed.append(column)
        return prune.PLACEHOLDER

    rewritten = _IDENTITY_PREDICATE.sub(replace, sql)
    if not removed:
        return sql, None

    note = (
        f"removed {' and '.join(sorted(set(removed)))} = :permitted_user_id, which the "
        "question did not ask for and the permission scope already covers"
    )
    return prune.repair(rewritten), note


# Adding the condition back, when the question asked for it and the model left it out.
# Removing an unrequested condition was only ever half the problem. "How many do I
# still have to do" came back as 13,075, every unfinished task the person could see,
# because the model wrote no assignee condition at all; the same question phrased as
# "how many tasks do I have to do" came back as 718. One word of difference in the
# question, two answers differing by a factor of eighteen, and both looked ordinary.
#
# Prompting alone cannot fix that. The worked examples already carry the phrasing, and
# the model still generalises inconsistently, which is what `identity_filter` was
# written to say about the opposite mistake.
#
# Why adding is safe. It only ever **narrows**, and narrowing inside the permission
# scope cannot reveal anything: the scope is applied afterwards regardless. The worst
# outcome is a count that is smaller than intended, which the criteria line then
# reports as "assigned to you" so a reader can see what happened. A botched insertion
# produces malformed SQL, which check_query rejects.
_TASKS_ALIAS = re.compile(
    r"\bJOIN\s+Tasks\s+(?:AS\s+)?(?P<alias>(?!ON\b)[A-Za-z_][A-Za-z0-9_]*)\b",
    re.IGNORECASE,
)
_OUTER_WHERE = re.compile(r"\bWHERE\b", re.IGNORECASE)


def add_requested_identity_filter(sql: str, question: str) -> tuple[str, str | None]:
    """Add the assignee condition when the question named that role and it is missing.

    Returns the query and, when it changed, a note for the request log. Both roles are
    handled. The creator was left out on the reasoning that its column lives on
    TaskGroups, needs no join, and had not been seen dropped; then "كام تاسك انا اللي
    عملتها" came back as 20,962, the whole visible scope, where the answer is 20,147.
    """
    # A question naming both roles is asking for everything the person can see, which
    # is the permission scope itself. Adding either half narrows it to that half: asked
    # for "the count of all my tasks, this includes assigned to me and created by me",
    # the creator condition was added and the answer became the number of tasks that
    # person had raised, which for somebody who raises none is nought.
    if _requested(question, "AssigneeId") and _requested(question, "TaskGroupCreatorId"):
        return sql, None

    if _requested(question, "TaskGroupCreatorId") and not re.search(
        r"taskgroupcreatorid\s*=\s*:permitted_user_id", sql, re.IGNORECASE
    ):
        where = _OUTER_WHERE.search(sql)
        if where is not None:
            condition = "TaskGroups.TaskGroupCreatorId = :permitted_user_id"
            return (
                f"{sql[: where.end()]} {condition} AND{sql[where.end() :]}",
                "added the creator condition, which the question asked for and the "
                "query did not carry: without it the count covers everything the "
                "person can see, not what they raised",
            )

    if not _requested(question, "AssigneeId"):
        return sql, None
    if re.search(r"assigneeid\s*=\s*:permitted_user_id", sql, re.IGNORECASE):
        return sql, None

    match = _TASKS_ALIAS.search(sql)
    if match is None:
        # No join on Tasks, so there is nothing to attach the condition to. Building
        # one means rewriting the query's shape, which is beyond what a guard should
        # attempt; the count stays wider than intended and the criteria says so.
        return sql, None

    alias = match.group("alias")
    condition = f"{alias}.AssigneeId = :permitted_user_id"

    where = _OUTER_WHERE.search(sql, match.end())
    if where is None:
        return sql, None

    rewritten = f"{sql[: where.end()]} {condition} AND{sql[where.end() :]}"
    note = (
        "added the assignee condition, which the question asked for and the query did "
        "not carry: without it the count covers everyone's work, not the person's own"
    )
    return rewritten, note


# The asker's own number, written out rather than left as the parameter.
#
# Asked "how many tasks user <id> has completed" by employee <id>, the model wrote
# `AssigneeId = <id>`. The safety rule refuses any literal in an identity column, so
# the question was refused with a message saying the query decides whose work to count
# from somebody who is not the person asking. It was the person asking.
#
# Rewriting it to the bind parameter changes nothing about which rows the query
# returns, since the parameter is filled with that same number, and it lets the safety
# rule keep its simple shape: a literal identity is always refused, because by the time
# it is checked there are none left that belong to the asker.
_OWN_IDENTIFIER = (
    r"(?:(?P<table>[A-Za-z_][A-Za-z0-9_]*)\s*\.\s*)?"
    r"(?P<column>AssigneeId|TaskGroupCreatorId|ReporterId)\s*=\s*{user}(?![0-9])"
)


def substitute_own_identifier(sql: str, user_id: str) -> tuple[str, str | None]:
    """Replace the asker's own number in an identity column with the bind parameter.

    Returns the query and, when it changed, a note for the request log. Only an exact
    match on the asker's own identifier is touched; every other literal is left for the
    safety check to refuse.
    """
    if not str(user_id).isdigit():
        return sql, None

    pattern = re.compile(_OWN_IDENTIFIER.format(user=re.escape(str(user_id))), re.IGNORECASE)

    def replace(match: re.Match[str]) -> str:
        table = match.group("table")
        name = f"{table}.{match.group('column')}" if table else match.group("column")
        return f"{name} = :permitted_user_id"

    rewritten, count = pattern.subn(replace, sql)
    if not count:
        return sql, None

    note = (
        f"replaced your own employee number, written out as {user_id}, with the "
        "parameter our code fills in. The query is unchanged in what it returns"
    )
    return rewritten, note
