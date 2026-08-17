"""Tests for the evaluation harness around the metrics.

The metrics themselves are tested in test_metrics.py. These cover the parts that
decide whether a test set is usable at all, and whether a comparison between two runs
says the right thing — because a comparison that reports an improvement that did not
happen is worse than no comparison.
"""

from __future__ import annotations

import json

import pytest

from eval import run_eval, validate_testset
from src.models import Language, QuestionCategory, TestSetEntry

ISO = "2026-03-02T09:00:00"


def entry(**overrides) -> TestSetEntry:
    base = {
        "id": "q001",
        "question": "what did we agree?",
        "language": Language.AR,
        "category": QuestionCategory.SEARCH,
        "asking_user_id": "user_alice",
        "expected_answer": "we agreed on 25 March",
        "evidence_task_ids": ["T-1"],
    }
    return TestSetEntry.model_validate({**base, **overrides})


# --- The Phase 1 gate. A test set that slips through cannot measure anything. ---


def test_a_search_question_without_evidence_is_refused():
    """Without evidence identifiers, recall cannot be measured, and recall is what
    separates a search problem from a model problem."""
    problems = validate_testset.validate([entry(evidence_task_ids=[], evidence_piece_ids=[])])
    assert any("evidence identifiers" in p for p in problems)


def test_a_search_question_without_a_verified_answer_is_refused():
    problems = validate_testset.validate([entry(expected_answer="  ")])
    assert any("no verified correct answer" in p for p in problems)


def test_a_counting_question_without_a_verified_number_is_refused():
    """A counting question whose number nobody checked would be graded against
    nothing, and counting_correct scores it zero, which would look like a system
    failure rather than a test set failure."""
    problems = validate_testset.validate(
        [
            entry(
                category=QuestionCategory.COUNTING,
                expected_number=None,
                verification_query="SELECT 1",
            )
        ]
    )
    assert any("no verified number" in p for p in problems)


def test_a_counting_question_without_the_query_used_is_refused():
    """Phase 1 Step 4 says to record both the number and the query. Without the query
    nobody can re-check the number later."""
    problems = validate_testset.validate(
        [entry(category=QuestionCategory.COUNTING, expected_number=5, verification_query=None)]
    )
    assert any("no verification query" in p for p in problems)


def test_a_privacy_question_without_forbidden_records_is_refused():
    """It would pass unconditionally, which is worse than not having it: it would
    contribute a free 1.0 to the privacy rate that means nothing."""
    problems = validate_testset.validate(
        [entry(category=QuestionCategory.PRIVACY, must_not_return_task_ids=[])]
    )
    assert any("no forbidden task ids" in p for p in problems)


def test_duplicate_question_ids_are_refused():
    """Two entries with the same id silently overwrite each other in the per question
    results, so a regression on one becomes invisible."""
    problems = validate_testset.validate([entry(id="q001"), entry(id="q001")])
    assert any("duplicate question ids" in p for p in problems)


def test_a_question_with_no_asking_identity_is_refused():
    problems = validate_testset.validate([entry(asking_user_id=" ")])
    assert any("no asking identity" in p for p in problems)


def test_the_size_and_composition_gates_are_enforced():
    problems = validate_testset.validate([entry()])
    joined = " ".join(problems)
    assert "at least 50 questions" in joined
    assert "at least 5 privacy tests" in joined
    assert "at least 8 counting questions" in joined


def test_a_test_set_meeting_every_criterion_passes():
    """The gate must be passable, or it is not a gate but a wall."""
    entries = []
    # 30 Arabic search, so the majority is Arabic or mixed.
    for i in range(30):
        entries.append(entry(id=f"s{i:03d}", language=Language.AR))
    for i in range(8):
        entries.append(
            entry(
                id=f"c{i:03d}",
                category=QuestionCategory.COUNTING,
                expected_number=float(i),
                verification_query="SELECT COUNT(*) FROM tasks",
            )
        )
    for i in range(6):
        entries.append(
            entry(
                id=f"p{i:03d}",
                category=QuestionCategory.PRIVACY,
                expected_answer="",
                must_not_return_task_ids=["T-9"],
            )
        )
    for i in range(6):
        entries.append(entry(id=f"e{i:03d}", language=Language.EN))

    assert validate_testset.validate(entries) == [], validate_testset.validate(entries)


def test_a_counting_question_needs_no_evidence_identifiers():
    """Its answer comes from a query, so there is nothing to retrieve. Requiring
    evidence would make every counting question unusable."""
    problems = validate_testset.validate(
        [
            entry(
                category=QuestionCategory.COUNTING,
                expected_number=5,
                verification_query="SELECT 1",
                evidence_task_ids=[],
            )
        ]
    )
    assert not any("evidence identifiers" in p for p in problems)


# --- Category keys, which decide how per language results are grouped ---


@pytest.mark.parametrize(
    "category,language,expected",
    [
        (QuestionCategory.SEARCH, Language.AR, "search_ar"),
        (QuestionCategory.SEARCH, Language.EN, "search_en"),
        (QuestionCategory.SEARCH, Language.MIXED, "search_mixed"),
        (QuestionCategory.COUNTING, Language.AR, "counting"),
        (QuestionCategory.PRIVACY, Language.EN, "privacy"),
        (QuestionCategory.TIME, Language.MIXED, "time"),
        (QuestionCategory.UNANSWERABLE, Language.EN, "unanswerable"),
    ],
)
def test_questions_are_grouped_so_arabic_can_be_read_separately(category, language, expected):
    """Phase 5 improvement 3 is judged on the Arabic categories specifically, and
    Phase 8 Step 3 wants correctness on Arabic and mixed separately. Both need this
    grouping to be right."""
    assert run_eval.category_key(entry(category=category, language=language)) == expected


# --- Reading the number out of a counting answer ---


@pytest.mark.parametrize(
    "answer,expected",
    [
        ("47", 47.0),
        ("47\n\nCounted using: status = 'closed'", 47.0),
        ("1,234 records found", 1234.0),  # thousands separator
        ("0", 0.0),
        ("The figure is not available.", None),
        ("", None),
    ],
)
def test_the_counted_figure_is_read_from_the_answer(answer, expected):
    """The answer states the number first, then the conditions. If the conditions
    contained a number and the parser took that instead, every count would be graded
    against the wrong figure."""
    assert run_eval._extract_number(answer) == expected


def test_the_figure_is_taken_from_the_start_not_from_the_conditions():
    answer = "5\n\nCounted using: closed_at >= '2026-04-01' AND closed_at < '2026-07-01'"
    assert run_eval._extract_number(answer) == 5.0


# --- Aggregation, which decides whether a target is met ---


def test_aggregation_averages_each_metric_over_the_questions_that_have_it():
    scored = [
        (entry(id="a"), {"context_recall": 1.0, "answer_correctness": 1.0}),
        (entry(id="b"), {"context_recall": 0.0, "answer_correctness": 0.0}),
        (entry(id="c"), {"counting_accuracy": 1.0}),
    ]

    result = run_eval.aggregate(scored)

    assert result.context_recall == 0.5
    assert result.answer_correctness == 0.5
    # Counting is averaged over the one question that had it, not over all three.
    assert result.counting_accuracy == 1.0


def test_privacy_defaults_to_passing_when_no_privacy_question_ran():
    """A run of only search questions has not failed privacy. Reporting 0.0 would
    look like a leak and block the release for no reason."""
    result = run_eval.aggregate([(entry(), {"context_recall": 1.0})])
    assert result.privacy_pass_rate == 1.0


def test_one_privacy_failure_drags_the_rate_below_the_target():
    """The target is 100 percent with no tolerance, so a single failure must be
    visible in the aggregate rather than averaged into looking acceptable."""
    scored = [
        (entry(id=f"p{i}", category=QuestionCategory.PRIVACY), {"privacy_pass_rate": 1.0})
        for i in range(9)
    ]
    scored.append((entry(id="p9", category=QuestionCategory.PRIVACY), {"privacy_pass_rate": 0.0}))

    assert run_eval.aggregate(scored).privacy_pass_rate < 1.0


# --- Comparing two runs ---


def test_comparing_runs_reads_both_files_and_reports_the_change(tmp_path, capsys):
    """The comparison is what decides whether a Phase 5 technique is kept."""
    from eval import compare

    def write(name, recall, correct):
        path = tmp_path / name
        path.write_text(
            json.dumps(
                {
                    "change_description": name,
                    "timestamp": ISO,
                    "overall": {
                        "context_recall": recall,
                        "context_precision": 0.5,
                        "groundedness": 0.9,
                        "answer_correctness": correct,
                        "counting_accuracy": 0.8,
                        "privacy_pass_rate": 1.0,
                    },
                    "by_category": {"search_ar": {"answer_correctness": correct}},
                    "per_question": [
                        {"id": "q001", "correct": correct, "recall": recall, "grounded": 0.9}
                    ],
                }
            ),
            encoding="utf-8",
        )
        return str(path)

    before = write("before.json", 0.60, 0.50)
    after = write("after.json", 0.85, 0.80)

    import sys

    argv = sys.argv
    sys.argv = ["compare.py", before, after]
    try:
        compare.main()
    finally:
        sys.argv = argv

    output = capsys.readouterr().out
    assert "context_recall" in output
    assert "+0.25" in output, "the improvement in recall should be reported"
    assert "improved: 1" in output


def test_a_missing_results_file_says_so_rather_than_crashing(tmp_path):
    from eval import compare

    with pytest.raises(SystemExit, match="no such results file"):
        compare.load(str(tmp_path / "does-not-exist.json"))


# --- Checking the test set against the database it asks about ---


@pytest.fixture
def small_database(tmp_path):
    """Alice created T-1. Bassem created T-2. Neither can see the other's."""
    import sqlite3

    from tests.test_taskedin_source import SCHEMA

    path = tmp_path / "taskedin.db"
    connection = sqlite3.connect(path)
    connection.executescript(SCHEMA)
    connection.execute("INSERT INTO TaskStates VALUES (2, 'Completed')")
    connection.execute(
        "INSERT INTO TaskGroups VALUES (1, 'alice work', 'd', NULL, "
        "'2019-06-25 09:00:00', NULL, NULL, 'alice', NULL, NULL, 0)"
    )
    connection.execute(
        "INSERT INTO TaskGroups VALUES (2, 'bassem work', 'd', NULL, "
        "'2019-06-25 09:00:00', NULL, NULL, 'bassem', NULL, NULL, 0)"
    )
    connection.commit()
    connection.close()
    return str(path)


def test_evidence_the_asker_cannot_see_is_refused(small_database):
    """Scores zero recall, which reads as a retrieval failure rather than a test
    set that asks somebody about records they were never entitled to."""
    problems = validate_testset.check_against_database(
        [entry(asking_user_id="bassem", evidence_task_ids=["1"])], small_database
    )

    assert any("not visible to bassem" in p for p in problems)


def test_a_privacy_question_naming_a_task_the_asker_may_see_is_refused(small_database):
    """The worse of the two mistakes: it passes, and reports the privacy filter
    working when nothing was ever withheld."""
    problems = validate_testset.check_against_database(
        [
            entry(
                id="q050",
                category=QuestionCategory.PRIVACY,
                asking_user_id="alice",
                evidence_task_ids=[],
                must_not_return_task_ids=["1"],
            )
        ],
        small_database,
    )

    assert any("proves nothing" in p for p in problems)


def test_a_consistent_test_set_passes_the_database_check(small_database):
    problems = validate_testset.check_against_database(
        [
            entry(asking_user_id="alice", evidence_task_ids=["1"]),
            entry(
                id="q002",
                category=QuestionCategory.PRIVACY,
                asking_user_id="alice",
                evidence_task_ids=[],
                must_not_return_task_ids=["2"],
            ),
        ],
        small_database,
    )

    assert problems == []


# --- Routing accuracy ---
# Added because a misroute is invisible in every other measure. One real question,
# "did the 3D render finish", was answered with a count of 7,891 and a fragment of
# SQL. It scored as a wrong answer, and nothing said routing was the cause.


def test_a_counting_question_answered_by_counting_scores_one():
    entry_ = entry(
        id="q100",
        category=QuestionCategory.COUNTING,
        expected_number=5,
        verification_query="SELECT 1",
        evidence_task_ids=[],
    )
    assert run_eval.expected_route_for(entry_) == "counting"


def test_every_other_category_should_reach_search():
    for category in (
        QuestionCategory.SEARCH,
        QuestionCategory.TIME,
        QuestionCategory.PRIVACY,
        QuestionCategory.UNANSWERABLE,
    ):
        entry_ = entry(id="q101", category=category)
        assert run_eval.expected_route_for(entry_) == "search"


def test_routing_is_scored_correct_when_both_paths_ran():
    """ "both" reaches the right path along with another, which is not a misroute."""
    assert run_eval.routing_score("both", "search") == 1.0
    assert run_eval.routing_score("both", "counting") == 1.0


def test_a_search_question_answered_by_counting_scores_zero():
    assert run_eval.routing_score("counting", "search") == 0.0


def test_a_counting_question_answered_by_search_scores_zero():
    assert run_eval.routing_score("search", "counting") == 0.0
