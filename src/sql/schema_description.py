"""The database description given to the model, Phase 6 Step 1.

This document has more effect on counting accuracy than any other choice in the
phase. Every table and column is described in plain words, along with the
possible values of status fields and how the tables relate.

The description below is written against the internal format of Appendix A. It is
confirmed and corrected against the real schema in Phase 0, and correcting it is
the first thing to try when counting accuracy is low.
"""

from __future__ import annotations

SCHEMA_DESCRIPTION = """Table: tasks
One row per task.
  task_id      text     Unique identifier of the task.
  title        text     Short title, written by the creator, Arabic or English.
  description  text     Full description, Arabic, English, or mixed.
  status       text     Current state of the task. See allowed values below.
  created_at   datetime When the task was created.
  updated_at   datetime When the task was last changed.
  closed_at    datetime When the task was closed. Null while the task is open.
  due_date     datetime The deadline. Null if none was set.
  creator_id   text     The user who created the task.
  client       text     The client the task belongs to. Null for internal work.

Table: task_assignees
One row per person assigned to a task. A task can have several assignees.
  task_id      text     The task, matches tasks.task_id.
  user_id      text     The assigned person.

How the tables relate:
  task_assignees.task_id matches tasks.task_id. Join them to find who is assigned
  to a task, or to count tasks for a given person.

Allowed values of tasks.status:
  open, in_progress, blocked, closed, cancelled

Notes for writing queries:
  A task counts as closed when status = 'closed'. Use closed_at for when it
  closed, and created_at for when it was created.
  A task is overdue when due_date is in the past and status is not 'closed'.
  Dates are stored as datetimes; compare with a range rather than equality.
"""


WORKED_EXAMPLES = """Question: How many tasks did we close last quarter?
SQL: SELECT COUNT(*) FROM tasks WHERE status = 'closed' AND closed_at >= '2026-04-01' AND closed_at < '2026-07-01'

Question: كام تاسك خلصنا للعميل ده الشهر اللي فات؟
SQL: SELECT COUNT(*) FROM tasks WHERE status = 'closed' AND client = 'ClientName' AND closed_at >= '2026-07-01' AND closed_at < '2026-08-01'

Question: List my open tasks
SQL: SELECT task_id, title, status, due_date FROM tasks WHERE status IN ('open', 'in_progress')

Question: What is the status of task 1234?
SQL: SELECT task_id, title, status FROM tasks WHERE task_id = '1234'

Question: How many tasks are overdue?
SQL: SELECT COUNT(*) FROM tasks WHERE due_date < CURRENT_DATE AND status <> 'closed'

Question: How many tasks is each person assigned to?
SQL: SELECT ta.user_id, COUNT(*) FROM tasks JOIN task_assignees ta ON ta.task_id = tasks.task_id GROUP BY ta.user_id
"""


def schema_description() -> str:
    return SCHEMA_DESCRIPTION


def worked_examples() -> str:
    return WORKED_EXAMPLES
