"""Routing a question about one specific task to the database rather than to search.

Asked for the title, status or description of a task named by its number, searching
290,903 pieces of prose for a number finds nothing useful, where a one line query
returns the field directly. See `_FIELD_LOOKUP_PATTERNS` in src/router/router.py.
"""

from __future__ import annotations

import pytest

from src.router import router


class TestATaskNamedByItsNumberRoutesToCountingCase:
    @pytest.mark.parametrize(
        "question",
        [
            "what is the task description of task Id: 104730",
            "what is the task description of task #104730",
            "what is the description of task 104730",
            "task with id 104730 description",
            "task whose id is 104730",
            "what is task number 2272093 about",
            "task no. 104730",
        ],
    )
    def test_a_connector_between_task_and_its_number_still_routes_to_counting(self, question):
        # The words between "task" and the digits were whitespace and "#" only, so
        # "task Id: 104730" fell through this pattern and reached search, which cannot
        # look a record up by number at all. Asked for its description right after
        # being shown it by the counting path, search answered that the records do not
        # contain it.
        assert router.route(question, use_model=False) == "counting"

    def test_a_bare_task_number_still_routes_to_counting(self):
        assert router.route("task #104730", use_model=False) == "counting"
