"""The locally running model used as judge for the scored metrics.

Its judgement must be checked against your own on 10 answers before the numbers
are trusted (Phase 3 Step 4). judge_report below prints the material for that
check.
"""

from __future__ import annotations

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
    return {
        "correct": 1.0,
        "partially_correct": 0.5,
        "incorrect": 0.0,
    }.get(str(verdict.get("verdict", "")).lower(), 0.0)


def unanswerable_handled(answer: str) -> float:
    """For questions the data cannot answer, the correct behaviour is to say so.

    Checked in code rather than by the judge: the required behaviour is a specific
    statement, not a matter of degree.
    """
    lowered = answer.lower()
    markers = [
        "do not contain",
        "does not contain",
        "no information",
        "could not find",
        "not available",
        "cannot answer",
        "no direct answer",
        "لا توجد",
        "مفيش",
        "لم أجد",
        "مش موجود",
        "غير متوفر",
    ]
    return 1.0 if any(marker in lowered for marker in markers) else 0.0
