"""The state, labelled as the state rather than as the title.

Asked "is task 104730 finished", the answer was "Id: 104730 / Title: Completed". The
task is called "بطاقه ضريبيه مليسه"; "Completed" is its state, selected as `s.Title`
from TaskStates and shown under that column's own name. Right, and reading as though
the system does not know what the task is called.

The schema description already asks for `s.Title AS State`. The model reads it and
selects the column bare often enough that the instruction cannot be relied on.
"""

from __future__ import annotations

from src.sql.state_label import name_the_state


class TestNamingTheStateCase:
    def test_a_bare_state_column_is_given_a_name(self):
        out, note = name_the_state(
            "SELECT TaskGroups.Id, s.Title FROM TaskGroups "
            "JOIN TaskStates s ON s.Id = t.TaskStateId"
        )

        assert "s.Title AS State" in out
        assert note is not None

    def test_the_task_title_beside_it_is_untouched(self):
        # Both columns are called Title and only one of them is the state.
        out, _ = name_the_state(
            "SELECT g.Id, g.Title, s.Title FROM TaskGroups g JOIN TaskStates s ON s.Id = 1"
        )

        assert "g.Title," in out
        assert "s.Title AS State" in out
        assert "g.Title AS State" not in out

    def test_a_column_already_named_is_left_alone(self):
        sql = "SELECT s.Title AS State FROM TaskGroups JOIN TaskStates s ON s.Id = 1"

        out, note = name_the_state(sql)

        assert out == sql
        assert note is None

    def test_a_state_in_a_condition_has_no_label_to_get_wrong(self):
        sql = (
            "SELECT COUNT(*) FROM TaskGroups JOIN TaskStates s ON s.Id = 1 "
            "WHERE s.Title = 'Completed'"
        )

        out, note = name_the_state(sql)

        assert out == sql
        assert note is None

    def test_a_query_that_never_joins_the_states_is_left_alone(self):
        sql = "SELECT g.Id, g.Title FROM TaskGroups g"

        out, note = name_the_state(sql)

        assert out == sql
        assert note is None

    def test_it_is_in_the_chain(self):
        from src.sql import counting

        assert "state shown as the title" in [c.name for c in counting._CORRECTIONS]


class TestOnlyABareColumnIsRenamedCase:
    """The regression this caused on its first version.

    Substituting wherever the pattern matched inside the select list turned

        SUM(CASE WHEN s.Title <> 'Completed' THEN 1 ELSE 0 END)

    into `CASE WHEN s.Title AS State <> ...`, which does not parse. The query failed,
    the question fell through to searching prose, and "what proportion of my tasks are
    still open" came back as "the records do not contain information about that".
    """

    def test_a_state_inside_a_case_expression_is_not_renamed(self):
        sql = (
            "SELECT COUNT(DISTINCT TaskGroups.Id) AS Total, "
            "SUM(CASE WHEN s.Title <> 'Completed' THEN 1 ELSE 0 END) AS StillOpen "
            "FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
            "JOIN TaskStates s ON s.Id = t.TaskStateId"
        )

        out, note = name_the_state(sql)

        assert out == sql
        assert note is None

    def test_a_state_inside_any_function_call_is_not_renamed(self):
        sql = "SELECT COUNT(s.Title) FROM TaskGroups JOIN TaskStates s ON s.Id = 1"

        out, _ = name_the_state(sql)

        assert out == sql

    def test_a_bare_column_beside_an_expression_is_still_renamed(self):
        # The expression must not stop the column next to it being named.
        out, _ = name_the_state(
            "SELECT SUM(CASE WHEN s.Title = 'Completed' THEN 1 ELSE 0 END) AS Done, s.Title "
            "FROM TaskGroups JOIN TaskStates s ON s.Id = 1"
        )

        assert "s.Title AS State" in out
        assert "CASE WHEN s.Title = 'Completed'" in out

    def test_the_comma_split_respects_brackets(self):
        # A comma inside a function call is not a boundary between select items.
        out, _ = name_the_state(
            "SELECT COALESCE(s.Title, 'none'), TaskGroups.Id "
            "FROM TaskGroups JOIN TaskStates s ON s.Id = 1"
        )

        assert out.count("AS State") == 0
