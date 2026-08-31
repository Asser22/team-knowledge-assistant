"""Coverage classification tests, design doc 12.2 and Phase 7 Step 3.

Coverage is what the API reports and what the log records, so a wrong label sends
someone debugging the wrong thing: an answer marked "full" that actually says it
found nothing looks like a retrieval success.

The strings below are real model output where noted. Guessing at phrasings is how
the original marker list missed the most common one.
"""

from __future__ import annotations

import pytest

from src.generate.answer import (
    citations_for,
    cited_in,
    detect_coverage,
    format_counting_answer,
    strip_markers,
)
from src.models import Citation
from src.search.retrieve import RetrievedPiece


@pytest.mark.parametrize(
    "answer",
    [
        # Real output from gemma3, asked a question its permitted records could not
        # answer. The original marker list scored this "full".
        "The records do not provide a direct answer to this question. The information "
        "provided focuses on the contract review process and the client's request for a "
        "revised timeline. There is no mention of any delays or reasons for the delay.",
        "There is no direct answer in the records, but related information exists.",
        "The records do not provide a direct response to this.",
        "لا يوجد جواب مباشر في السجلات، بس فيه معلومات ذات صله.",
    ],
)
def test_an_answer_with_no_direct_answer_is_related_only(answer):
    assert detect_coverage(answer) == "related_only"


@pytest.mark.parametrize(
    "answer",
    [
        "The records do not contain this information.",
        "The provided records does not contain an answer to this question.",
        "There is no information about this in the records.",
        "I could not find any records you have access to that relate to this question.",
        "لا توجد معلومات عن الموضوع ده في السجلات.",
        # Real gemma3 output on the real data, asked for the office wifi password.
        # Scored "full" before "does not include" and "is not available" were added,
        # so a refusal was reported as a confidently answered question.
        "The figure is not available. [task_db:4140] contains information about "
        "documentation for passwords, mobile & back up, but does not include the "
        "office wifi password. [task_db:4150] contains information about printing "
        "costers, but does not include the office wifi password.",
        "The records do not include anything about this.",
        "المعلومات دي غير متاحة في السجلات.",
    ],
)
def test_an_answer_stating_nothing_is_there_is_none(answer):
    assert detect_coverage(answer) == "none"


@pytest.mark.parametrize(
    "answer",
    [
        "We agreed on 25 March. [task_db:T-1001] The records do not say who approved it.",
        "The migration window was the weekend of the 20th, but the new date is not specified.",
        "اتفقنا على 25 مارس. مين وافق مش مذكور في السجلات.",
    ],
)
def test_an_answer_that_names_its_gap_is_partial(answer):
    assert detect_coverage(answer) == "partial"


@pytest.mark.parametrize(
    "answer",
    [
        "We agreed with the client on 25 March as the final delivery date. [task_db:T-1001]",
        "The delay was three weeks, caused entirely by the third party API change. "
        "[task_db:T-2001]",
        "اتفقنا مع العميل على 25 مارس كتاريخ تسليم نهائي. [task_db:T-1001]",
    ],
)
def test_a_complete_answer_is_full(answer):
    assert detect_coverage(answer) == "full"


def test_the_no_content_message_is_classified_as_none():
    """The message the system produces itself when nothing was retrieved must
    classify consistently with what it says."""
    from src.generate.answer import generate_answer

    generated = generate_answer("anything", [])
    assert generated.coverage == "none"
    assert detect_coverage(generated.answer) == "none"


def test_coverage_none_catches_both_arabic_genders():
    """The failure that scored eight correct refusals as wrong lived in the evaluation
    harness's copy of this idea. This is the same idea in the product, so it is pinned
    the same way: Arabic agrees its verb with the noun that follows, and both forms
    mean the records contain nothing."""
    assert detect_coverage("لا توجد معلومات عن الموضوع ده في السجلات.") == "none"
    assert detect_coverage("لا يوجد سجل يخص الموضوع ده.") == "none"


def test_coverage_none_takes_the_verb_set_not_one_verb():
    for answer in [
        "The records do not cover the delivery date.",
        "The records do not provide that detail.",
        "The records do not show any such task.",
        "The records do not contain the answer.",
    ]:
        assert detect_coverage(answer) == "none", answer


def test_a_real_answer_is_still_full_coverage():
    assert (
        detect_coverage("The insurance task was completed on 2019-05-24. [task_db:4130]") == "full"
    )


# ------------------------------------------------------- citations on a refusal

# Retrieval always returns its quota, so an answer resting on none of it used to
# arrive with sources attached anyway. On a question about somebody else's work that
# reads as though the system is displaying what it just declined to discuss.


def _piece(piece_id: str = "p1"):
    return RetrievedPiece(
        piece_id=piece_id,
        text_for_search="unrelated content",
        text_for_display="unrelated content",
        task_id="999",
        source_type="task",
        timestamp=None,
        author_id=None,
        task_status="New",
        parent_ref="task:999",
        original_ref="task:999",
        score=0.4,
    )


def test_a_refusal_cites_nothing():
    assert citations_for("none", [_piece(), _piece("p2")]) == []


def test_partial_coverage_still_cites():
    assert len(citations_for("partial", [_piece()])) == 1


def test_related_coverage_still_cites():
    assert len(citations_for("related", [_piece(), _piece("p2")])) == 2


def test_full_coverage_still_cites():
    assert len(citations_for("full", [_piece(), _piece("p2")])) == 2


# ------------------------------------------- citing only what the answer used

# Retrieval returns its full quota regardless. An answer resting on one task was
# published with three sources beneath it, and a reader who checks the second and
# third finds them unrelated to the answer.


def test_only_the_records_the_answer_marks_are_cited():
    citations = [
        Citation(task_id="4260", piece_id="p4260", excerpt="the subject"),
        Citation(task_id="4265", piece_id="p4265", excerpt="unrelated"),
        Citation(task_id="4266", piece_id="p4266", excerpt="also unrelated"),
    ]
    answer = "الموضوع هو إنهاء الموضوع خلال ٥ ايام عمل [task_db:4260]."
    kept = cited_in(answer, citations)
    assert [c.task_id for c in kept] == ["4260"]


def test_an_answer_marking_several_records_keeps_them_all():
    citations = [
        Citation(task_id="10", piece_id="p10", excerpt="a"),
        Citation(task_id="11", piece_id="p11", excerpt="b"),
        Citation(task_id="12", piece_id="p12", excerpt="c"),
    ]
    answer = "Two things happened [task_db:10] and then [task_db:12]."
    assert [c.task_id for c in cited_in(answer, citations)] == ["10", "12"]


def test_an_answer_marking_nothing_keeps_the_whole_list():
    """The retrieved set is then the best account available of what was used."""
    citations = [Citation(task_id="10", piece_id="p10", excerpt="a")]
    assert cited_in("A plain answer with no markers.", citations) == citations


def test_markers_naming_records_that_were_not_retrieved_do_not_empty_the_list():
    """A model citing something absent must not leave the answer with no sources."""
    citations = [Citation(task_id="10", piece_id="p10", excerpt="a")]
    assert cited_in("See [task_db:999].", citations) == citations


def test_a_long_block_of_markers_is_stripped():
    """There was a 120 character limit, and a refusal arrived carrying seven markers
    in one bracket that ran to 215, so it survived and was printed above the line
    "sources: none"."""
    answer = (
        "The records do not contain information about pay. "
        "[task_db:4280:reason-3897816, task_db:4270:reason-3897663, "
        "task_db:4280:reason-3897823, task_db:4280:reason-3897877, "
        "task_db:4270:reason-3897724, task_db:4270:reason-3897670, "
        "task_db:4280:reason-3897831]"
    )
    assert strip_markers(answer) == "The records do not contain information about pay."


def test_real_content_in_brackets_is_not_swallowed():
    """The unbounded rule is for record markers only."""
    answer = "The task says to send three quotes (see the attached note) before Friday."
    assert strip_markers(answer) == answer


def test_a_single_value_is_cleaned_like_every_other_value():
    """The most direct question anybody asks was the one case printing editor markup.

    Asked for one field of one task, this branch returned the column raw, so a
    description came back as `<p dir="rtl">&#1575;...` while the same description
    shown beside a title was legible.
    """
    raw = '<p dir="rtl">&#1575;&#1609; tactics &#1575;&#1602;&#1608;&#1605;</p>'
    answer = format_counting_answer("q", [{"Description": raw}], "tasks you can see", None)
    assert "<p" not in answer
    assert "&#" not in answer
    assert "اى tactics اقوم" in answer


# A marker carries the record reference the model was shown, and for anything other
# than a task's own description that reference holds more than the task number: a reply
# is "task_db:<task>:reason-<id>". Comparing the whole of it against the task number
# matched nothing, so an answer citing three records listed one source, and an answer
# whose markers were all replies displayed its markers above the line "sources: none".
def test_a_reference_with_more_than_the_task_number_still_finds_its_record():
    citations = [
        Citation(task_id="4260", piece_id="p4260", excerpt="a reply"),
        Citation(task_id="4265", piece_id="p4265", excerpt="a description"),
        Citation(task_id="4266", piece_id="p4266", excerpt="unrelated"),
    ]
    answer = "Two records say so [task_db:4260:reason-229563] and [task_db:4265]."
    assert [c.task_id for c in cited_in(answer, citations)] == ["4260", "4265"]


def test_an_answer_whose_markers_are_all_replies_keeps_its_sources():
    citations = [
        Citation(task_id="4260", piece_id="p4260", excerpt="a reply"),
        Citation(task_id="4266", piece_id="p4266", excerpt="unrelated"),
    ]
    answer = "The reply says so [task_db:4260:reason-1]."
    assert [c.task_id for c in cited_in(answer, citations)] == ["4260"]


# The database has two columns named Title, one holding a task's name and one holding a
# state. A breakdown of work by state came back headed "Title: Completed, TaskCount:
# 622", which reads as a task called Completed.
def test_a_state_in_a_breakdown_is_not_labelled_as_a_title():
    from src.generate.answer import _column_label

    assert _column_label("Title", {"Title": "Completed", "TaskCount": 622}) == "State"


def test_a_task_name_is_still_labelled_a_title():
    from src.generate.answer import _column_label

    assert _column_label("Title", {"Id": 14117, "Title": "a task", "Description": "x"}) == "Title"
