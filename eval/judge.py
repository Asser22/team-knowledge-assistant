"""The locally running model used as judge for the scored metrics.

Its judgement must be checked against your own on 10 answers before the numbers
are trusted (Phase 3 Step 4). judge_report below prints the material for that
check.
"""

from __future__ import annotations

import re

from src.generate import llm

GROUNDEDNESS_PROMPT = """You are checking whether an answer is supported by the records it \
was written from.

Count the factual statements in the answer. Then count how many of those are
supported by the records below. A statement that is true in reality but not
present in the records counts as unsupported.

Return a JSON object:
{{"total_statements": number, "supported_statements": number,
 "unsupported": ["..."]}}

Records:
{context}

Answer:
{answer}"""


CORRECTNESS_PROMPT = """You are checking whether an answer matches the known correct answer.

Ignore differences in wording, language, and level of detail. Judge only whether
the answer conveys the same facts as the correct answer.

When the correct answer says the records do not contain the information, an answer
that also says it cannot answer is "correct", however it is worded and whatever
language it is in. Saying so is the right behaviour, not a failure to answer.
Citations alongside it do not make it wrong.

That rule is about the correct answer, not about the answer given. When the correct
answer DOES contain the information, an answer that says it cannot answer, or that the
records do not contain it, is "incorrect". It has not answered the question. Declining
is only right when there is nothing there to find, and here there is.

Return a JSON object:
{{"verdict": "correct" or "partially_correct" or "incorrect",
 "reason": "one short sentence"}}

Question: {question}

Known correct answer:
{expected}

Answer given:
{actual}"""


def groundedness(context: str, answer: str) -> float:
    """Proportion of statements in the answer supported by the retrieved content."""
    if not answer.strip():
        return 0.0

    verdict = llm.generate_json(GROUNDEDNESS_PROMPT.format(context=context, answer=answer))
    total = verdict.get("total_statements") or 0
    supported = verdict.get("supported_statements") or 0

    if not total:
        return 0.0
    return min(1.0, supported / total)


def correctness(question: str, expected: str, actual: str) -> float:
    """1.0 correct, 0.5 partially correct, 0.0 incorrect."""
    if not actual.strip():
        return 0.0

    verdict = llm.generate_json(
        CORRECTNESS_PROMPT.format(question=question, expected=expected, actual=actual)
    )
    score = {
        "correct": 1.0,
        "partially_correct": 0.5,
        "incorrect": 0.0,
    }.get(str(verdict.get("verdict", "")).lower(), 0.0)

    # A decline cannot be a correct answer to a question that has one. The prompt says
    # so, and the judge agreed anyway on sixteen questions across the two sets: asked
    # what was needed for a weight sensor, the system said the records do not contain
    # it, the records do contain it, and the judge returned "correct" because declining
    # is often the right behaviour here and it had been told as much.
    #
    # This is not a second opinion on a hard case. It is one rule the judge is not
    # trusted with, applied afterwards, because a measurement that counts "I do not
    # know" as a right answer reports a system that is more capable than it is.
    if score > 0.0 and _declines(actual) and not _declines(expected):
        return 0.0
    return score


# Phrases an answer uses when it is not answering, in both languages. Deliberately
# broad: this only ever turns a score down, and only when the expected answer is a
# real one, so a false positive costs a point on a question that was already odd.
_DECLINING = re.compile(
    r"do(?:es)?\s+not\s+contain|do(?:es)?\s+not\s+(?:answer|say|specify|provide|include)"
    r"|no\s+direct\s+answer|not\s+in\s+this\s+data|nothing\s+recorded\s+here"
    r"|cannot\s+be\s+answered|is\s+not\s+recorded|not\s+available\s+in\s+the\s+records"
    r"|لا\s*تحتوي|لا\s*تجيب|لا\s*يوجد|لا\s*توجد|مافيهاش|مفيهاش|مفيش|مش\s*موجود",
    re.IGNORECASE | re.UNICODE,
)


def _declines(text: str) -> bool:
    return bool(_DECLINING.search(text or ""))


# Arabic agrees its verb with the gender of the noun that follows, so a refusal is
# "لا توجد معلومات" but "لا يوجد إجابة", same statement, different letter. A literal
# list of phrases caught the first and missed the second, and scored two correct
# refusals at full volume as wrong. That is the third time a marker list here has been
# wrong because a real phrasing was missing from it, so this is a pattern rather than
# a list: the verb stem varies, the negation does not.
#
# Every alternative below appears in output the model actually produced. The cost of a
# missing one is not a small error: an unanswerable question is scored 0 or 1 with
# nothing in between, so one missing phrasing is a whole question scored backwards.
REFUSAL = re.compile(
    "|".join(
        [
            # Arabic: negation plus any of the verbs that follow it in real answers,
            # in either gender.
            r"لا\s*[يت]وجد",
            r"لا\s*[يت]تو(?:ا)?فر",
            r"لا\s*تحتوي",
            r"لا\s*تتضمن",
            r"لي(?:س|ست)\s*هناك",
            r"مفيش",
            r"مافيهاش",
            r"ما\s*فيهاش",
            r"مش\s*موجود",
            r"مش\s*متوفر",
            r"لم\s*أجد",
            r"لم\s*يتم\s*العثور",
            r"غير\s*(?:متوفر|متاح|موجود|مذكور)",
            # English
            # One verb set rather than one alternative per verb. "cover" was the
            # fourth phrasing to be found missing, after "contain", "include" and
            # "specify"; chasing them one at a time has not converged in three
            # attempts, so this takes every verb the model has been seen to use for
            # the same statement.
            r"do(?:es)?\s*not\s*(?:contain|include|cover|specify|mention|state|"
            r"provide|have|show|list|indicate|record|reference)",
            r"(?:is|are)\s*not\s*(?:covered|mentioned|specified|recorded|included)",
            r"no\s*information",
            r"no\s*record",
            r"could\s*not\s*find",
            r"not\s*available",
            r"cannot\s*answer",
            r"no\s*direct\s*answer",
            r"there\s*is\s*no\s*answer",
        ]
    )
)


# A citation of an actual record. A refusal that carries one is not a bare refusal:
# it has gone on to assert something about that record, and that assertion has to be
# grounded like any other.
_CITES_A_RECORD = re.compile(r"(?:task_db|firebase_chat)\s*:\s*\d+")


def is_bare_refusal(answer: str) -> bool:
    """Whether the answer only declines, without going on to claim anything.

    The distinction matters for groundedness. "The records do not contain this" makes
    no claim drawn from the records, so there is nothing to support and scoring it as
    unsupported is backwards. But "there is no direct answer, however there is a task
    about X" does make a claim about X, and that claim can be wrong in exactly the way
    groundedness exists to catch. Excusing the second kind would hide real
    ungroundedness behind a refusal phrase.
    """
    return unanswerable_handled(answer) == 1.0 and not _CITES_A_RECORD.search(answer)


def unanswerable_handled(answer: str) -> float:
    """For questions the data cannot answer, the correct behaviour is to say so.

    Checked in code rather than by the judge: the required behaviour is a specific
    statement, not a matter of degree.
    """
    return 1.0 if REFUSAL.search(answer.lower()) else 0.0
