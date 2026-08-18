"""Answer generation, grounding, and citations. Design doc section 12, Phase 7.

Two things at once: the system must never invent information, and it must not be
unhelpful by saying "I don't know" when it has partial information.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from src import config
from src.generate import llm, prompts
from src.logging.audit import detect_language
from src.models import Citation
from src.search.retrieve import RetrievedPiece

Coverage = Literal["full", "partial", "related_only", "none"]


@dataclass
class GeneratedAnswer:
    answer: str
    citations: list[Citation] = field(default_factory=list)
    coverage: Coverage = "none"
    verification_passed: bool = True
    unsupported_statements: list[str] = field(default_factory=list)


def format_context(pieces: list[RetrievedPiece]) -> str:
    """Render retrieved pieces for the prompt.

    Content is clearly marked as reference material rather than as instructions,
    which limits the effect of instructions hidden inside company content
    (design doc 14.4).
    """
    blocks = []
    for piece in pieces:
        date_text = piece.timestamp.date().isoformat() if piece.timestamp else "unknown date"
        blocks.append(
            f"--- REFERENCE MATERIAL, record {piece.original_ref} "
            f"(task {piece.task_id}, {piece.source_type}, {date_text}) ---\n"
            f"{piece.text_for_display}"
        )
    return "\n\n".join(blocks)


def build_citations(pieces: list[RetrievedPiece], excerpt_chars: int = 300) -> list[Citation]:
    return [
        Citation(
            task_id=piece.task_id,
            piece_id=piece.piece_id,
            excerpt=piece.text_for_display[:excerpt_chars],
            date=piece.timestamp,
        )
        for piece in pieces
    ]


def generate_answer(
    question: str,
    pieces: list[RetrievedPiece],
    verification_pass: bool | None = None,
    model: str | None = None,
) -> GeneratedAnswer:
    """Write the answer from the retrieved pieces.

    model overrides models.generation in config.yaml for this call only. The
    configured model is the one the server runs; the override exists so a smaller
    model can be used where the full one does not fit in memory, and so the
    evaluation harness can compare two models without editing config.
    """
    if not pieces:
        return GeneratedAnswer(
            answer=_no_content_message(question),
            citations=[],
            coverage="none",
        )

    if verification_pass is None:
        verification_pass = config.get("generation", "verification_pass", default=True)

    context = format_context(pieces)
    # The language is decided here, by the same script-ratio detector the request log
    # uses, and handed to the model as an instruction. It used to be left to the model
    # to infer from the question, which it got wrong 40% of the time and wrong on
    # every single refusal.
    rule = prompts.language_rule(detect_language(question))
    draft = llm.generate(
        prompts.ANSWER_GENERATION.format(context=context, question=question, language_rule=rule),
        model=model,
    )

    result = GeneratedAnswer(
        answer=draft,
        citations=build_citations(pieces),
        coverage=detect_coverage(draft),
    )

    if verification_pass:
        verdict = verify_groundedness(context, draft, model=model)
        result.verification_passed = verdict.get("supported", True)
        result.unsupported_statements = verdict.get("unsupported_statements", []) or []

        if not result.verification_passed and result.unsupported_statements:
            result.answer = regenerate_without_unsupported(
                question, context, draft, result.unsupported_statements, model=model
            )
            result.coverage = detect_coverage(result.answer)

    return result


def verify_groundedness(context: str, answer: str, model: str | None = None) -> dict:
    """Second pass asking whether every statement is supported by the records.

    Response speed is not a constraint at this stage, so this extra check is
    affordable (design doc 12.2).
    """
    return llm.generate_json(
        prompts.GROUNDEDNESS_VERIFICATION.format(context=context, answer=answer), model=model
    )


def regenerate_without_unsupported(
    question: str,
    context: str,
    draft: str,
    unsupported: list[str],
    model: str | None = None,
) -> str:
    """Reduce the answer to the part the records support."""
    instruction = (
        "The following statements in your previous answer are not supported by the "
        "records:\n"
        + "\n".join(f"- {s}" for s in unsupported)
        + "\n\nRewrite the answer, removing those statements. Keep everything the "
        "records do support, keep the citations, and state clearly what the records "
        "do not cover."
    )
    # The correction pass rebuilds the same prompt, so it needs the same rule. Without
    # it the rewrite would drop back to inferring the language, and the verification
    # pass would quietly undo the fix on exactly the answers it touches — which are
    # the ones that state what the records do not support, the worst affected kind.
    rule = prompts.language_rule(detect_language(question))
    return llm.generate(
        prompts.ANSWER_GENERATION.format(context=context, question=question, language_rule=rule)
        + f"\n\nPrevious answer:\n{draft}\n\n{instruction}\n\nCorrected answer:",
        model=model,
    )


_NONE = re.compile(
    "|".join(
        [
            r"do(?:es)?\s*not\s*(?:contain|include|cover|specify|mention|state|"
            r"provide|have|show|list|indicate|record|reference)",
            r"(?:is|are)\s*not\s*available",
            r"no\s*information",
            r"nothing\s*relevant",
            r"cannot\s*answer",
            r"could\s*not\s*find",
            r"لا\s*[يت]وجد",
            r"لا\s*[يت]تو(?:ا)?فر",
            r"مفيش",
            r"مافيهاش",
            r"مش\s*موجود",
            r"غير\s*(?:متاح|متوفر|موجود)",
        ]
    )
)


def detect_coverage(answer: str) -> Coverage:
    """Classify how completely the records answered the question.

    Read from the answer text because the prompt requires the model to state its
    gaps explicitly (rules 1, 4, and 5 of the answer prompt).
    """
    lowered = answer.lower()

    # Every phrasing here was taken from an answer the model actually produced on
    # the real data, not guessed. "does not include" and "is not available" were
    # both missing, and a refusal that reaches no marker is scored "full", which is
    # the worst way to be wrong: it reports confident coverage of a question the
    # records did not answer.
    # A pattern rather than a list, for the reason in the comment above: three
    # separate marker lists in this project have been wrong because a real phrasing
    # was missing, and the last one scored eight correct refusals as failures. The
    # negation is stable across phrasings; the verb after it is not. So the verb set
    # is taken whole rather than extended one word at a time, and Arabic is matched
    # in both genders, since the verb agrees with the noun that follows it —
    # "لا توجد معلومات" but "لا يوجد رد".
    # "not provide a direct answer" is the phrasing models actually produce for
    # this case, which the shorter "no direct answer" alone does not catch. It was
    # found by reading a real answer, not by guessing.
    related_markers = [
        "no direct answer",
        "not provide a direct answer",
        "not provide a direct response",
        "related information",
        "لا يوجد جواب مباشر",
        "لا يوجد رد مباشر",
        "معلومات ذات صله",
    ]
    partial_markers = [
        "does not say",
        "do not say",
        "is not stated",
        "not specified",
        "no mention of",
        "missing",
        "part of",
        "however, the records",
        "مش مذكور",
        "غير مذكور",
        "ناقص",
    ]

    if any(marker in lowered for marker in related_markers):
        return "related_only"
    if _NONE.search(lowered):
        return "none"
    if any(marker in lowered for marker in partial_markers):
        return "partial"
    return "full"


def _no_content_message(question: str) -> str:
    """Nothing relevant at all: say so, and suggest how to rephrase.

    Note this is a statement of fact about what the filtered index contained, not
    a judgement the model was trusted to make (design doc 13.2).
    """
    return (
        "I could not find any records you have access to that relate to this question. "
        "This means either the information is not in the tasks and chat available to you, "
        "or it is recorded in wording quite different from the question. "
        "Try naming the task, the client, or the time period directly.\n\n"
        "لم أجد أي سجلات لديك صلاحية الوصول إليها تتعلق بهذا السؤال. "
        "جرّب تحديد اسم التاسك أو العميل أو الفترة الزمنية."
    )


def format_counting_answer(
    question: str,
    rows: list[dict],
    criteria: str,
    single_number: float | None,
) -> str:
    """Present a counted result with the conditions used, so it can be checked."""
    if single_number is not None:
        number = int(single_number) if float(single_number).is_integer() else single_number
        return f"{number}\n\nCounted using: {criteria}"

    if not rows:
        return f"No records match this. Conditions used: {criteria}"

    lines = [", ".join(f"{k}: {v}" for k, v in row.items()) for row in rows[:50]]
    more = f"\n(and {len(rows) - 50} more)" if len(rows) > 50 else ""
    return (
        f"{len(rows)} record(s) found.\n\n"
        + "\n".join(lines)
        + more
        + f"\n\nConditions used: {criteria}"
    )
