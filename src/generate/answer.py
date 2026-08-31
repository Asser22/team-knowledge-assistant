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
from src.ingest import clean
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

    coverage = detect_coverage(draft)
    citations = cited_in(draft, citations_for(coverage, pieces))
    result = GeneratedAnswer(
        answer=draft if citations else strip_markers(draft),
        citations=citations,
        coverage=coverage,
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
            result.citations = cited_in(result.answer, citations_for(result.coverage, pieces))
            if not result.citations:
                result.answer = strip_markers(result.answer)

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
    # pass would quietly undo the fix on exactly the answers it touches, which are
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
            # Refusals the model produced that reached here scored as "full", so they
            # kept their citations and were printed as answers resting on records
            # they had just said held nothing. Both were found by reading output.
            r"do(?:es)?\s*not\s*answer",
            r"not\s*in\s*the\s*records",
            r"nothing\s*in\s*the\s*(?:tasks|records)",
            r"لا\s*[يت]وجد",
            r"لا\s*[تي]جيب",
            r"مش\s*بت?جاوب",
            r"لا\s*[يت]تو(?:ا)?فر",
            r"مفيش",
            r"مافيهاش",
            r"مش\s*موجود",
            r"غير\s*(?:متاح|متوفر|موجود)",
        ]
    )
)


def citations_for(coverage: Coverage, pieces: list[RetrievedPiece]) -> list[Citation]:
    """The records behind an answer, and nothing when there is no answer to support.

    Citations used to be built from whatever retrieval returned, whether or not the
    answer rested on any of it. Retrieval always returns its quota, so a refusal came
    back as "there is nothing about this" followed by three task numbers, which reads
    as a contradiction and invites the reader to go and check sources that were never
    consulted.

    It is worse on a question about somebody else's work. Those refusals are correct
    and the reasoning behind them is sound, but printing the tasks that happened to
    score highest underneath makes the system look as though it is showing what it
    was not allowed to say. The listed pieces are inside the asker's own permission
    scope, so nothing leaks, but a person reading it has no way to know that.

    So a refusal cites nothing. Partial and related coverage still cite, because
    there the records genuinely carry part of the answer.
    """
    if coverage == "none":
        return []
    return build_citations(pieces)


def strip_markers(answer: str) -> str:
    """Remove record markers from an answer that cites nothing.

    A refusal keeps no citations, but the model still writes markers into the
    sentence, so "The records do not contain information about your salary
    [task_db:4230]" was printed directly above the line "sources: none". Read
    together those say the answer rests on a record and that it rests on nothing, and
    the reader has no way to tell which is true.

    Only applied where the citation list is empty. Everywhere else the markers are the
    link between a statement and its evidence and must stay.
    """
    # Any trailing bracketed aside, not only the ones written as [task_db:...]. Asked
    # to cite its sources and having none, the model invents a marker rather than
    # omitting one: [جميع السجلات] ("all records") and [لا يوجد] ("none") have both
    # appeared, and a list of known spellings would have missed the next.
    # No length limit on a block of record markers. There was one, of 120 characters,
    # and a refusal arrived carrying seven of them in a single bracket that ran to
    # 215, so it survived and was printed above the line "sources: none". Anything
    # else bracketed is still capped, because an unbounded match would swallow real
    # content that happens to contain a bracket.
    cleaned = re.sub(r"\s*\[(?:\s*(?:task_db|chat)\b[^\]]*)\]", "", answer)
    cleaned = re.sub(r"\s*\[[^\]]{0,120}\]", "", cleaned)
    return re.sub(r"[ \t]+([.,؟?!])", r"\1", cleaned).strip()


def cited_in(answer: str, citations: list[Citation]) -> list[Citation]:
    """Narrow a citation list to the records the answer actually refers to.

    The prompt asks the model to mark each statement with the record it came from, and
    it does. Retrieval, meanwhile, always returns its full quota, so an answer resting
    on one task was published with three sources under it, two of which contributed
    nothing. A reader checking the second and third finds them unrelated to the answer
    and reasonably concludes the system does not know where its own answers came from.

    Only applied when the answer marks at least one record. An answer that marks none
    keeps the full list, because there the retrieved set genuinely is the best account
    available of what the answer was written from.
    """
    # A marker carries the record reference the model was shown, and for anything
    # other than a task's own description that reference has more in it than the task
    # number: a reply is "task_db:<task>:reason-<id>". Comparing the whole of that
    # against the task number matched nothing, so an answer citing three records
    # listed one, and an answer whose markers were all replies listed none while
    # displaying the markers. Only the part before the first colon is the task.
    marked = {reference.split(":")[0] for reference in re.findall(r"\[task_db:([^\]]+)\]", answer)}
    if not marked:
        return citations
    kept = [citation for citation in citations if str(citation.task_id) in marked]
    return kept or citations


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
    # in both genders, since the verb agrees with the noun that follows it, # "لا توجد معلومات" but "لا يوجد رد".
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
    """Nothing relevant at all: say so, and say why the boundary exists.

    A statement of fact about what the filtered index contained, not a judgement the
    model was trusted to make (design doc 13.2).

    The wording is deliberate on one point. It does not say "you do not have access to
    that task", because that would confirm the task exists, which is a disclosure in
    itself: asked about a colleague's work, a person could learn what that work is
    called by watching which questions produce a refusal. It says instead that the
    search covers only their own tasks, which explains the boundary without confirming
    anything on the other side of it.
    """
    return (
        "Nothing in the tasks you have access to answers this.\n\n"
        "Every search runs only over the tasks you created or are assigned to, so if "
        "this concerns work you are not part of, it would not appear here whether or "
        "not it exists. If it is your own work, try naming the task or the time "
        "period directly.\n\n"
        "مفيش في التاسكات اللي ليك صلاحية عليها أي حاجة تجاوب على السؤال ده.\n"
        "البحث بيتم فقط في التاسكات اللي أنت منشئها أو متسند ليك، فلو ده شغل مش أنت "
        "طرف فيه، مش هيظهر هنا أصلاً."
    )


# Matches sql.row_limit in config.yaml, which is what the query was capped at.
_ROW_LIMIT = config.get("sql", "row_limit", default=1000)


def format_counting_answer(
    question: str,
    rows: list[dict],
    criteria: str,
    single_number: float | None,
    examples: list[dict] | None = None,
) -> str:
    """Present a counted result with the conditions used, so it can be checked."""
    if single_number is not None:
        number = int(single_number) if float(single_number).is_integer() else single_number
        return f"{number}\n\nCounted: {criteria}{_examples_block(examples, number)}"

    # One row, one column, and not a number: the answer is a stored value such as a
    # title or a state. The query found it and this used to throw it away, because
    # only numbers were considered answers. Asked for the title of a task the system
    # ran the right query, received the title, discarded it, and fell back to
    # searching prose for a number.
    if len(rows) == 1 and len(rows[0]) == 1:
        value = next(iter(rows[0].values()))
        if value is None or str(value).strip() == "":
            return f"That field is empty on this record. Looked at: {criteria}"
        # Through _readable like every other value. This branch returned the column
        # raw, so asking for one field of one task, which is the most direct question
        # anybody asks, was the one case that printed editor markup: a description
        # came back as `<p dir="rtl">&#1575;...` while the same description shown
        # beside a title was legible.
        return f"{_readable(value)}\n\nFrom: {criteria}"

    if not rows:
        return f"No records match this. Conditions used: {criteria}"

    # One row of several fields is an answer about one thing, usually a task somebody
    # asked to be named. Announcing "1 record(s) found" above it buries the answer
    # under a count of itself.
    if len(rows) == 1:
        rows = [_with_proportion(rows[0], question)]
        fields = "\n".join(
            f"{_column_label(k, rows[0])}: {_readable(v)}" for k, v in rows[0].items()
        )
        return f"{fields}\n\nFrom: {criteria}"

    lines = [
        ", ".join(f"{_column_label(k, row)}: {_readable(v)}" for k, v in row.items())
        for row in rows[:50]
    ]
    more = f"\n(and {len(rows) - 50} more)" if len(rows) > 50 else ""

    # A list that filled the row limit is a page, not a total. "1,000 records found"
    # was printed for a list that had been cut off at exactly the cap, which reads as
    # a count and is the same fault as presenting three retrieved passages as somebody's
    # complete list: the reader has no way to tell it is partial.
    heading = (
        f"At least {len(rows):,} records. The list was cut off at {len(rows):,}, "
        "so there may be more. Ask for a count to get the exact figure, or narrow the "
        "question by state or by period."
        if len(rows) >= _ROW_LIMIT
        else f"{len(rows):,} records found."
    )
    return heading + "\n\n" + "\n".join(lines) + more + f"\n\nConditions used: {criteria}"


def _examples_block(examples: list[dict] | None, number: object) -> str:
    """A few of the counted tasks by name, under the number they add up to.

    A count used to arrive with nothing to check it against, and a note explaining
    that there were no sources because the number came from a query rather than from
    text. That is true and it is not evidence. Naming a few of the tasks that were
    counted is: somebody who recognises them believes the number, and somebody who
    finds one that does not belong has caught a real fault.
    """
    if not examples:
        return ""
    lines = []
    for row in examples:
        title = _readable(row.get("Title") or "").strip() or "(no title)"
        lines.append(f"  task {row.get('Id')}: {title}")
    shown = len(lines)
    heading = (
        f"Among them, {shown} of the {number}:"
        if isinstance(number, int) and number > shown
        else "The tasks counted:"
    )
    return "\n\n" + heading + "\n" + "\n".join(lines)


# A question asking for a share of something, however it is worded.
_ASKS_A_PROPORTION = re.compile(
    r"\b(?:percentage|percent|proportion|share|ratio|rate|fraction)\b|نسبه|نسبة",
    re.IGNORECASE | re.UNICODE,
)


def _with_proportion(row: dict, question: str) -> dict:
    """Work out the percentage when the question asked for one and the row has two counts.

    Asked what proportion of their tasks were still open, the model returned the two
    counts and no percentage. Both figures were there, so the answer was checkable and
    incomplete: the reader had been handed the arithmetic to do themselves.

    Computed here rather than asked for again, because dividing two numbers already on
    the page is not worth a second call to a model, and doing it in code means the
    percentage and the counts can never disagree.
    """
    if not _ASKS_A_PROPORTION.search(question):
        return row
    if any("percent" in key.lower() or "ratio" in key.lower() for key in row):
        return row

    numbers = [(key, value) for key, value in row.items() if isinstance(value, int | float)]
    if len(numbers) != 2:
        return row

    # The larger of the two is the whole; a share is never bigger than what it is a
    # share of. Naming which is which by column name would depend on wording the model
    # chose.
    (_, first), (_, second) = numbers
    whole, part = (first, second) if first >= second else (second, first)
    if not whole:
        return row

    return {**row, "Percent": round(part * 100.0 / whole, 1)}


# What a column is called when it is shown to somebody. The database has two columns
# named Title, one holding a task's name and one holding a state, and a breakdown of
# work by state came back headed "Title: Completed, TaskCount: 622", which reads as a
# task called Completed. The name a query happens to select by is not the name a person
# should be shown.
_COLUMN_LABELS = {
    "title": "State",
    "taskcount": "Tasks",
    "statecount": "Tasks",
    "cnt": "Tasks",
    "taskgroupcreatorid": "Created by",
    "assigneeid": "Assigned to",
    "taskstatedate": "Last changed",
    "startdate": "Starts",
    "enddate": "Due",
}


def _column_label(name: str, row: dict) -> str:
    """A readable heading for a column, or the column's own name when it is already one.

    "Title" is only relabelled when the row also carries a count, which is what a
    breakdown by state looks like. Asked for the title of one task the heading still
    says Title, because there it really is one.
    """
    if name.lower() != "title":
        return name
    counts = any(
        isinstance(value, int) and not isinstance(value, bool) and key.lower() != "id"
        for key, value in row.items()
    )
    return "State" if counts else name


def _readable(value: object) -> str:
    """Make a stored value fit to show somebody.

    Two things get in the way. Dates are stored as '2024-12-01T07:00:00.0000000', and
    seven decimal places of a second are never the answer to anything. And free text
    is stored as editor HTML with Arabic held as numeric character references, so
    asking for a task's description returned a screenful of `&#1578;&#1575;...`, which
    is the right answer rendered unreadable.

    The search path has always cleaned this on the way into the index. The counting
    path reads the columns straight from the database and never did, so the same
    content was legible through one route and not the other.
    """
    if value is None:
        return "not set"
    text_value = str(value)
    if "<" in text_value or "&#" in text_value or "&amp;" in text_value:
        text_value = clean.clean_for_display(text_value)
    match = re.fullmatch(r"(\d{4}-\d{2}-\d{2})T00:00:00(?:\.0+)?", text_value)
    if match:
        return match.group(1)
    match = re.fullmatch(r"(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}):\d{2}(?:\.\d+)?", text_value)
    if match:
        return f"{match.group(1)} {match.group(2)}"
    return text_value
