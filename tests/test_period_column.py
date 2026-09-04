"""Which date a period question is about.

The schema description already tells the model to use StartDate for when a task
happened. It reads that and does something else often enough that the instruction
cannot be relied on, which is what the corrections chain is for.
"""

from __future__ import annotations

import pytest

from src.sql import period_column
from src.sql.period_column import correct_period_column as corrected


class TestMovingAPeriodOntoTheWorkDateCase:
    def test_a_state_date_window_becomes_a_start_date_window(self):
        # The fault as it happened: three tasks raised on 1 April 2026 last changed
        # state in 2023 and 2025, so an April 2026 window over the state date matched
        # nothing and the answer was 0, for a month with 426 visible tasks raised in it.
        sql = (
            "SELECT COUNT(*) FROM TaskGroups g JOIN Tasks t ON t.TaskGroupId = g.Id "
            "WHERE t.TaskStateDate >= '2026-04-01' AND t.TaskStateDate < '2026-05-01'"
        )

        out, note = corrected(sql, "ايه التاسكات اللى اتعملت في ابريل 2026؟")

        assert "g.StartDate >= '2026-04-01'" in out
        assert "TaskStateDate" not in out
        assert note is not None

    def test_a_creation_date_window_is_moved_too(self):
        # Two tasks whose work is dated 28 July 2025 were entered on 13 March 2026,
        # eight months later, so the row's own birthday is in the wrong period.
        sql = "SELECT Title FROM TaskGroups WHERE CreationDate >= '2025-07-01'"

        out, _ = corrected(sql, "What KPI work happened in July 2025?")

        assert "TaskGroups.StartDate >= '2025-07-01'" in out

    @pytest.mark.parametrize(
        "clause,expected",
        [
            ("FROM TaskGroups g", "g.StartDate"),
            ("FROM TaskGroups AS tg", "tg.StartDate"),
            ("FROM TaskGroups", "TaskGroups.StartDate"),
        ],
    )
    def test_the_column_is_named_the_way_the_statement_names_the_table(self, clause, expected):
        # Rewriting "t.TaskStateDate" to "t.StartDate" names a column that does not
        # exist: TaskStateDate is on Tasks and StartDate is on TaskGroups.
        out, _ = corrected(
            f"SELECT COUNT(*) {clause} WHERE CreationDate >= '2025-07-01'",
            "what happened in july 2025",
        )

        assert expected in out


class TestWhatIsLeftAloneCase:
    @pytest.mark.parametrize(
        "question",
        [
            "how many tasks did I finish in 2021",
            "how many tasks did I complete in July 2025",
            "كام تاسك خلصتها في 2021",
            "كام تاسك انجزت في مايو 2019",
        ],
    )
    def test_a_question_about_finishing_keeps_the_state_date(self, question):
        # The state date is the right column for these, and moving it would answer a
        # different question than the one asked.
        sql = (
            "SELECT COUNT(*) FROM TaskGroups g JOIN Tasks t ON t.TaskGroupId = g.Id "
            "WHERE t.TaskStateDate >= '2021-01-01' AND t.TaskStateDate < '2022-01-01'"
        )

        out, note = corrected(sql, question)

        assert out == sql
        assert note is None

    def test_a_question_naming_no_period_is_not_a_period_question(self):
        sql = "SELECT COUNT(*) FROM TaskGroups g WHERE g.CreationDate IS NOT NULL"

        out, note = corrected(sql, "how many tasks are assigned to me")

        assert out == sql
        assert note is None

    def test_a_deadline_is_left_where_it_is(self):
        # "Due in April" is a question about EndDate and says so.
        sql = "SELECT COUNT(*) FROM TaskGroups WHERE EndDate >= '2026-04-01'"

        out, note = corrected(sql, "what is due in april 2026")

        assert out == sql
        assert note is None

    def test_a_query_already_on_the_work_date_is_untouched(self):
        sql = "SELECT COUNT(*) FROM TaskGroups WHERE StartDate >= '2019-05-01'"

        out, note = corrected(sql, "ايه التاسكات اللى اتعملت في مايو 2019")

        assert out == sql
        assert note is None

    def test_a_statement_that_cannot_reach_the_column_is_declined(self):
        # Rewriting here would name a table the statement does not have, turning a
        # wrong answer into a failed one.
        sql = "SELECT COUNT(*) FROM Tasks t WHERE t.TaskStateDate >= '2026-04-01'"

        out, note = corrected(sql, "what happened in april 2026")

        assert out == sql
        assert note is None


class TestTheVerbDecidesCase:
    @pytest.mark.parametrize(
        "question", ["how many did I finish in 2021", "كام تاسك خلصتها", "was it completed in May"]
    )
    def test_finishing_is_recognised_in_both_languages(self, question):
        assert period_column.asks_about_finishing(question)

    @pytest.mark.parametrize(
        "question",
        [
            # vocabulary.py records that عملت and عملتها mean made rather than
            # finished, which is why "اتعملت" belongs on the raised side.
            "ايه التاسكات اللى اتعملت في ابريل 2026؟",
            "What KPI work happened in July 2025?",
            "which tasks started in May 2019",
        ],
    )
    def test_raising_work_is_not_finishing_it(self, question):
        assert not period_column.asks_about_finishing(question)

    def test_it_is_in_the_chain_after_the_other_date_corrections(self):
        from src.sql import counting

        names = [c.name for c in counting._CORRECTIONS]

        assert names.index("period reads the wrong date") > names.index("year as a range")
        assert names.index("period reads the wrong date") > names.index("relative period")
