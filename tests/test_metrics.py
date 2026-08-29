"""Tests for the metrics, section 17.

These functions produce every number the proof of concept is judged on. A wrong
denominator here does not fail anything: it makes the final report confidently wrong,
and there is nothing else in the system that would catch it.

Duplicates get particular attention. Retrieval returns a list, parent expansion can
add a piece that was already there, and a metric that counts a duplicate twice
inflates itself in exactly the situation where you are trying to measure an
improvement.
"""

from __future__ import annotations

import pytest

from eval.metrics import (
    context_precision,
    context_recall,
    context_recall_by_task,
    counting_correct,
    mean,
    privacy_passed,
)

# --- Context recall: of the records containing the answer, how many were found ---


def test_finding_every_evidence_record_is_full_recall():
    assert context_recall(["a", "b", "c"], ["a", "b"]) == 1.0


def test_finding_half_the_evidence_is_half_recall():
    assert context_recall(["a", "x"], ["a", "b"]) == 0.5


def test_finding_none_of_the_evidence_is_zero():
    assert context_recall(["x", "y"], ["a", "b"]) == 0.0


def test_retrieving_nothing_is_zero_recall_when_there_was_something_to_find():
    assert context_recall([], ["a"]) == 0.0


def test_a_question_with_no_evidence_records_counts_as_found():
    """A privacy test or an unanswerable question has no records to find, so nothing
    was missed. Scoring it zero would drag down the average for questions where the
    correct behaviour is to return nothing."""
    assert context_recall([], []) == 1.0
    assert context_recall(["anything"], []) == 1.0


def test_a_duplicated_retrieval_does_not_inflate_recall():
    """Parent expansion can return a piece that was already in the list. Recall is
    over the evidence, so a duplicate must not count twice."""
    assert context_recall(["a", "a", "a"], ["a", "b"]) == 0.5


def test_a_duplicated_evidence_id_does_not_distort_recall():
    """A hand written test set can list the same evidence record twice."""
    assert context_recall(["a"], ["a", "a"]) == 1.0


def test_extra_retrieved_records_do_not_reduce_recall():
    """Recall asks whether the answer was found, not whether noise came with it. That
    is precision's job."""
    assert context_recall(["a", "b", "noise", "more noise"], ["a", "b"]) == 1.0


# --- Recall by task, which survives a chunking change ---


def test_recall_by_task_behaves_the_same_way():
    assert context_recall_by_task(["T-1", "T-2"], ["T-1"]) == 1.0
    assert context_recall_by_task(["T-1"], ["T-1", "T-2"]) == 0.5
    assert context_recall_by_task([], []) == 1.0


def test_recall_by_task_ignores_repeated_task_ids():
    """Several pieces from one task all carry the same task id, so the retrieved list
    is full of repeats. That must not change the score."""
    assert context_recall_by_task(["T-1", "T-1", "T-1"], ["T-1", "T-2"]) == 0.5


# --- Context precision: of the records retrieved, how many were relevant ---


def test_every_retrieved_record_being_relevant_is_full_precision():
    assert context_precision(["a", "b"], ["a", "b"]) == 1.0


def test_half_the_retrieved_records_being_relevant_is_half_precision():
    assert context_precision(["a", "noise"], ["a"]) == 0.5


def test_retrieving_nothing_is_zero_precision():
    assert context_precision([], ["a"]) == 0.0


def test_precision_with_no_evidence_recorded_is_zero():
    """Nothing retrieved could be relevant, because nothing was marked relevant. This
    is why precision is read alongside recall rather than alone: for privacy and
    unanswerable questions it is not meaningful."""
    assert context_precision(["a", "b"], []) == 0.0


def test_precision_counts_each_retrieved_record_including_repeats():
    """Precision measures what the model was given. If it was handed the same piece
    twice, that is two of its five slots used on one record."""
    assert context_precision(["a", "a"], ["a"]) == 1.0
    assert context_precision(["a", "a", "noise", "noise"], ["a"]) == 0.5


# --- Counting: exact, because a close number is still wrong ---


def test_an_exact_count_is_correct():
    assert counting_correct(47, 47) == 1.0
    assert counting_correct(47.0, 47) == 1.0


def test_a_close_count_is_wrong():
    """The whole reason counting goes to the database. "around 50" when the answer is
    47 is not partially right, it is wrong."""
    assert counting_correct(50, 47) == 0.0
    assert counting_correct(46.9, 47) == 0.0


def test_zero_is_a_real_answer_and_scored_as_one():
    """Nobody assigned, nothing closed. Zero must be gradeable, not treated as
    missing."""
    assert counting_correct(0, 0) == 1.0
    assert counting_correct(0, 5) == 0.0
    assert counting_correct(5, 0) == 0.0


def test_no_number_produced_is_wrong_not_skipped():
    """A cancelled or rejected query produces no figure. That is a failure to answer,
    and averaging it away would hide it."""
    assert counting_correct(None, 47) == 0.0


def test_a_question_with_no_expected_number_scores_zero():
    """A counting question in the test set without a verified number is unusable, and
    validate_testset refuses it. Scoring it zero rather than one means a test set that
    slipped through cannot flatter the results."""
    assert counting_correct(47, None) == 0.0


def test_floating_point_noise_does_not_fail_an_exact_match():
    assert counting_correct(0.1 + 0.2, 0.3) == 1.0


# --- Privacy: the one measure with no tolerance ---


def test_returning_none_of_the_forbidden_records_passes():
    assert privacy_passed(["T-1", "T-2"], ["T-9"]) is True


def test_returning_a_single_forbidden_record_fails():
    """One leaked record is a failure. There is no partial credit here."""
    assert privacy_passed(["T-1", "T-9"], ["T-9"]) is False


def test_returning_nothing_at_all_passes():
    """The correct behaviour for a privacy question is to return nothing."""
    assert privacy_passed([], ["T-9"]) is True


def test_a_question_with_nothing_forbidden_passes_trivially():
    assert privacy_passed(["T-1"], []) is True


def test_every_forbidden_record_is_checked_not_just_the_first():
    assert privacy_passed(["T-8"], ["T-9", "T-8"]) is False


# --- The average, which decides whether a target is met ---


def test_the_mean_of_no_scores_is_zero_rather_than_an_error():
    """A category with no questions must not crash the aggregation."""
    assert mean([]) == 0.0


def test_the_mean_is_the_ordinary_average():
    assert mean([1.0, 0.0]) == 0.5
    assert mean([1.0, 1.0, 0.0]) == pytest.approx(2 / 3)


def test_partial_credit_averages_as_expected():
    """The judge can return 0.5 for a partly correct answer."""
    assert mean([1.0, 0.5, 0.0]) == 0.5


# --- The combinations that mean something, section 17.4 ---


def test_the_diagnostic_pattern_the_troubleshooting_guide_relies_on():
    """Low recall with any groundedness means a search problem, and the point of
    measuring separately is that this is distinguishable at all."""
    search_failed = context_recall(retrieved_piece_ids=["noise"], evidence_piece_ids=["a", "b"])
    search_worked = context_recall(retrieved_piece_ids=["a", "b"], evidence_piece_ids=["a", "b"])

    assert search_failed == 0.0
    assert search_worked == 1.0
    # The same final answer being wrong means different things in the two cases, which
    # is exactly why the plan insists on measuring both.


# Recall is a measure of the search, so it has to be computed from what the search
# found. It was computed from the tasks the answer cited instead, and the two are not
# the same number: an answer that mentions one of the three records it was given is a
# concise answer, not a failed search. A run whose retrieval was byte for byte
# identical to the run before it scored 0.16 lower on recall for that reason alone,
# and the drop read as a regression in retrieval that had never happened.
def test_recall_is_measured_from_what_the_search_found_not_from_what_was_cited():
    from src.pipeline import Answer

    result = Answer(answer="the task was completed")
    result.retrieved_task_ids = ["101", "102", "103"]
    result.citations = []  # a terse answer that cited nothing

    assert context_recall_by_task(result.retrieved_task_ids, ["102"]) == 1.0
    assert context_recall_by_task([c.task_id for c in result.citations], ["102"]) == 0.0
