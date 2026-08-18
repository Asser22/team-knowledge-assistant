"""The database description given to the model, Phase 6 Step 1.

This document has more effect on counting accuracy than any other choice in the
phase, so it is written against the real schema rather than an idealised one, and it
tells the model the things that are true but surprising: that a task is two tables,
that "closed" is not a status, and that the creation date cannot be used.

It is deliberately narrower than the database. The model is only told about the four
tables it needs, which matches `sql.allowed_tables` in config.yaml, so a query it
writes against anything else is rejected before it runs.
"""

from __future__ import annotations

SCHEMA_DESCRIPTION = """The database records work as task groups, each assigned to one
or more people. Read this carefully: a task is two tables, not one.

Table: TaskGroups
One row per piece of work. This is what a person means by "a task".
  Id                   int       Unique identifier of the task.
  Title                text      Short title, usually Arabic, sometimes English.
  Description          text      Full description. Arabic, English, or mixed.
  DefinitionOfDone     text      What finishing it requires. Often null.
  StartDate            datetime  When the work starts. USE THIS as the task's date.
  EndDate              datetime  The deadline.
  LastModificationDate datetime  When it was last changed. Often null.
  TaskGroupCreatorId   int       The person who created it.
  IsDeleted            bit       1 when deleted. Deleted rows must never be counted.

Table: Tasks
One row per ASSIGNED PERSON on a task group. A task group with three people has
three rows here. This table does not hold the title or description.
  Id            int       Unique identifier of the assignment.
  TaskGroupId   int       Which task group, matches TaskGroups.Id.
  AssigneeId    int       The person the work is assigned to.
  TaskStateId   int       Current state, matches TaskStates.Id.
  TaskStateDate datetime  When the state last changed.
  StateReason   text      Why it moved to that state.
  Percentage    real      Progress, 0 to 100.
  IsDeleted     bit       1 when deleted. Deleted rows must never be counted.

Table: TaskStates
The eight possible states. Always join to this rather than using a number.
  Id     int     Matches Tasks.TaskStateId.
  Title  text    One of: New, Completed, In Progress, Ended, Draft, Cancelled,
                 Waiting for approve, Rejected.

Table: TaskGroupReporters
Extra people attached to a task group, beyond its creator and assignees.
  TaskGroupId  int   Matches TaskGroups.Id.
  ReporterId   int   The person.
  IsDeleted    bit   1 when deleted.

How the tables relate:
  Tasks.TaskGroupId matches TaskGroups.Id. Join these to count by person or state.
  TaskStates.Id matches Tasks.TaskStateId. Join these to filter by state name.

Rules that matter for counting:

  COUNTING TASKS. To count tasks, count DISTINCT TaskGroups.Id, not rows in Tasks.
  A task group assigned to three people is one task, not three. Counting rows in
  Tasks answers "how many assignments", which is a different question.

  FINISHED WORK. There is no status called "closed". Finished work is
  TaskStates.Title = 'Completed'. 'Ended' is a separate state that also means the
  work stopped. When a question says closed, finished, or done, use 'Completed'.

  DATES. Use StartDate for when a task happened. There is a CreationDate column but
  it is empty on a third of rows and must not be used. Compare with a half-open
  range, StartDate >= start AND StartDate < the day after the end. The stored values
  look like '2019-04-08T23:20:00.0000000', so an equality test against a plain date
  never matches anything.

  ONLY FILTER BY STATE WHEN THE QUESTION ASKS. "How many tasks started in 2019" is
  about every task in that period, whatever state it is in. Adding a state filter
  the question did not ask for silently answers a narrower question, and the number
  looks just as convincing.

  ONLY JOIN Tasks WHEN THE QUESTION NEEDS IT. TaskGroups holds the task itself, so
  a question about how many tasks exist, or when they started, needs TaskGroups
  alone. Join Tasks only when the question is about state or about who the work is
  assigned to. Joining it otherwise quietly drops every task group that has no
  undeleted assignment row: on one real question that was 13 of 714, and the answer
  came back as 701 with nothing to suggest anything was missing. If you need Tasks
  for some other reason and the question is not about assignment, use LEFT JOIN.

  DELETED ROWS. Always exclude them: (IsDeleted = 0 OR IsDeleted IS NULL) on every
  table you read.

  NO CLIENT. There is no client or customer column. A question about a particular
  client cannot be answered by a query and should not be attempted.
"""


WORKED_EXAMPLES = """Question: How many tasks do I have?
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups WHERE (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: كام تاسك خلصت؟
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE s.Title = 'Completed' AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: How many tasks did we complete in 2025?
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE s.Title = 'Completed' AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND TaskGroups.StartDate >= '2025-01-01' AND TaskGroups.StartDate < '2026-01-01' AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: List my tasks that are still new
SQL: SELECT TaskGroups.Id, TaskGroups.Title, TaskGroups.StartDate FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE s.Title = 'New' AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: عندي كام تاسك متأخرة؟
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND TaskGroups.EndDate < CURRENT_DATE AND s.Title NOT IN ('Completed','Ended','Cancelled') AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: How many tasks is each person assigned?
SQL: SELECT t.AssigneeId, COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id WHERE (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL) GROUP BY t.AssigneeId

Question: كام تاسك أنا اللى أنشأتها؟
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups WHERE TaskGroups.TaskGroupCreatorId = :permitted_user_id AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: How many tasks are assigned to me?
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id WHERE t.AssigneeId = :permitted_user_id AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: كام تاسك ليا بدأت في 2019؟
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups WHERE TaskGroups.StartDate >= '2019-01-01' AND TaskGroups.StartDate < '2020-01-01' AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: How many tasks started in March 2025?
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups WHERE TaskGroups.StartDate >= '2025-03-01' AND TaskGroups.StartDate < '2025-04-01' AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)
"""


def schema_description() -> str:
    return SCHEMA_DESCRIPTION


def worked_examples() -> str:
    return WORKED_EXAMPLES
