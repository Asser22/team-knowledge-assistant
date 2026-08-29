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

from datetime import date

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
  TaskStateDate datetime  When the state last changed. USE THIS for when work was
                          finished, together with a state of 'Completed'.
  StateReason   text      Why it moved to that state.
  Percentage    real      Nominally progress from 0 to 100, and in practice a second
                          copy of the state. It is set on 170,090 of 389,307 live
                          rows, and of those 166,793 are exactly 100 and 3,263 are
                          exactly 0: thirty-four rows in the whole database hold
                          anything in between. An average over it is about 98 and
                          means nothing. Do not use it to answer a question about
                          progress; use the state.
  StartDate     datetime  A copy of the task group's start date. Do not use it: it
                          matches TaskGroups.StartDate on all but 6 of 402,644 rows,
                          so it is never the column you want and reading it from here
                          hides which table the date really belongs to.
  EndDate       datetime  The same, for the deadline. Use TaskGroups.EndDate.
  IsDeleted     bit       1 when deleted. Deleted rows must never be counted.

Table: TaskStates
The eight defined states. Always join to this rather than using a number. Only six of
the eight are in use. Draft is never used at all. Ended appears on 12,142 assignment
rows and every one of them is deleted, so it is present in the table and absent from
any correct count. A query that filters on either name returns zero once deleted rows
are excluded, and a query that forgets to exclude them reports tasks in a state that
is supposed to be impossible.
  Id     int     Matches Tasks.TaskStateId.
  Title  text    In use: New, Completed, Rejected, Waiting for approve,
                 In Progress, Cancelled.
                 Defined but unused: Ended, Draft.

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

  FINISHED WORK. Finished work is TaskStates.Title = 'Completed', and nothing else.
  There is no status called "closed". "Ended" is an older name for the same idea that
  survives in the lookup table but was never applied to a task, so a question that
  says ended, closed, finished, or done means 'Completed'. Do not write
  Title = 'Ended' or Title IN ('Completed','Ended'): the first returns zero and the
  second is misleading about what was counted.

  DATES. Use StartDate for when a task happened. There is a CreationDate column but
  it is empty on a third of rows and must not be used. Compare with a half-open
  range, StartDate >= start AND StartDate < the day after the end. The stored values
  look like '2019-04-08T23:20:00.0000000', so an equality test against a plain date
  never matches anything.

  WHO DID THE WORK. A task is carried out by the person it is assigned to. When a
  question uses a verb the asker performed themselves, "how many have I completed",
  "how many did I finish", "how many have I done", "خلصت", that means tasks assigned
  to them in that state, so the query needs both the assignee condition and the state
  condition.

  WORK STILL OWED. The same applies to obligation. "How many tasks do I have to do",
  "what is still on my plate", "عليا كام تاسك" mean work assigned to that person and
  not yet finished. They need the assignee condition as well as the state condition.
  Without it the count includes every unfinished task the person can see, most of
  which belongs to other people: on one question that was 13,073 instead of 718.

  Loose possession is different from both: "my tasks" and "how many tasks do I have"
  mean everything the person can see and take no assignee condition.

  WHICH PERIOD WAS BUSIEST. Group by the period and order by the count. Use
  strftime('%Y', TaskGroups.StartDate) for a year and strftime('%Y-%m', ...) for a
  month, return the period beside its count so the answer can be read, and put a LIMIT
  on it when the question asks for one period rather than all of them.

  COMPARING TWO PERIODS. "Did I complete more this year than last" is two counts, not
  a sentence. Return both, named for the periods they cover, and let the reader see
  which is larger. Do not return a word like "yes" on its own: the two figures are the
  answer and the word is a summary of them.

  A PROPORTION IS TWO COUNTS DIVIDED. "What percentage of my tasks are completed"
  needs the narrower count over the wider one, both taken from the same rows:

    ROUND(COUNT(DISTINCT CASE WHEN <condition> THEN TaskGroups.Id END) * 100.0
          / NULLIF(COUNT(DISTINCT TaskGroups.Id), 0), 1)

  The 100.0 rather than 100 matters, because integer division would give 0 for every
  proportion under one. NULLIF guards against dividing by nothing, which happens when
  the wider condition matches no rows at all. Round to one decimal place: a percentage
  carried to thirteen digits reads as precision that is not there.

  Always return all three, named: the wider count, the narrower one, and the
  percentage. Returning the two counts and leaving the percentage out answers a
  different question and makes the reader do the arithmetic; returning the percentage
  alone leaves them nothing to check it against.

  The wider count must cover every task in scope, so join Tasks with LEFT JOIN unless
  the question itself is about assignment. An inner join drops task groups with no
  undeleted assignment row, 66 of them for one person, and the same question phrased
  two ways then answered 37.6 and 37.8 per cent.

  TWO COUNTS IN ONE QUESTION. "How many do I have and how many are done" wants two
  numbers from one query. Write them as two aggregates over the same rows, using
  COUNT(DISTINCT CASE WHEN <condition> THEN TaskGroups.Id END) for the narrower one.
  Do not write a subquery that selects FROM TaskGroups again: the permission scope can
  only be applied to a single reference to that table, so a query naming it twice is
  rejected before it runs and the question goes unanswered.

  TWO COLUMNS ARE CALLED Title. TaskGroups.Title is the task's name and
  TaskStates.Title is its state, so a query selecting the state without renaming it
  produces a row reading "Title: Completed", which reads as a task called Completed.
  Always write `s.Title AS State` when you select it, and `TaskGroups.Title` for the
  name, so a person reading the answer can tell which is which.

  SELECT EVERY FIELD THE QUESTION NAMES. Asked for "the title and description of task
  12345", return both. Returning one of two is not a partial answer, it is a complete
  looking answer to a question nobody asked, and there is nothing in the output to say
  a column was dropped. When the question asks about a task in general terms, "tell me
  about task 12345", return its Id, Title, Description, StartDate, EndDate and state.

  NAMING A TASK. A question asking which task, what the last task was, or what a
  task is called wants TaskGroups.Title. Never answer it with TaskGroups.Id on its
  own. An identifier is not a name: the person asking cannot tell from it which piece
  of work is meant, and it looks like a count, so a number nobody recognises is
  indistinguishable from a wrong count. Select the Title, and add the Id alongside it
  only when the question asked for the number as well.

  WHEN WORK WAS FINISHED. TaskGroups.StartDate is when a task began. It is not when
  it ended, and a question about finishing is a question about ending. "How many did I
  finish in 2021", "what did I complete last month", "how many did I close between
  March and June" all mean Tasks.TaskStateDate on the row whose state is 'Completed'.
  The two are not interchangeable: on one person the same question answered 115 by
  TaskStateDate and 119 by StartDate, and only one of those is the number of tasks
  they finished that year.

  Use TaskGroups.StartDate when the question is about when work *started* or was
  raised, and Tasks.TaskStateDate when it is about when work *finished*.

  Read which word the period is attached to, not which words the question contains.
  "How many tasks assigned to me are completed and started in 2021" names both, and
  the year belongs to "started", so the range goes on StartDate. Putting it on the
  completion date answered 115 where the answer is 119: both are real numbers, and
  only one of them is the number of tasks that started that year.

  HOW LONG SOMETHING TOOK. Duration is not a column. Compute it with
  JULIANDAY(TaskGroups.EndDate) - JULIANDAY(TaskGroups.StartDate), which gives days as
  a number, and order by that. Sorting by StartDate answers "which is oldest", which
  is a different question: asked which task took the longest, that returned the first
  task the person ever had.

  A STATE NAME IS A STATE NAME. "In progress" is a state called 'In Progress', not a
  shorthand for anything unfinished. Asked how many tasks are in progress, the model
  wrote `s.Title <> 'Completed'` and answered 13,075 where the answer is 3. If a
  question names one of the states, compare against that name.

  Spell them exactly as they appear above. String comparison is case sensitive, so
  'Waiting for Approve' matches nothing at all: there is one task in that state and
  the answer came back as zero, which reads as a fact.

  UNFINISHED MEANS ONE THING. Work that is not finished is TaskStates.Title <>
  'Completed', and nothing else. Do not also exclude Cancelled, or Rejected, or any
  other state, unless the question named it. Excluding a different set each time is
  how "how many are still open" and "how many are not done yet" came back as two
  different numbers for the same person on the same day, and neither of them was
  wrong on its own.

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
  table you read, including Tasks when you join it. The permission scope carries the
  condition for TaskGroups and for nothing else, so a join on Tasks without its own
  condition counts assignment rows that no longer exist. On a breakdown by state that
  produced 81 tasks in a state no live task is in.

  NO CLIENT. There is no client or customer column. A question about a particular
  client cannot be answered by a query and should not be attempted.

  WHAT IS NOT HERE. Attachments and checklist items are in the database and are not in
  the four tables above, so a query cannot reach them. Say the count is unavailable
  rather than counting task groups instead: asked how many tasks have attachments, a
  query counting task groups returned 20,962, which is every task the person can see
  and has nothing to do with attachments.

  Time estimates are the same. ExpectedTime and EstimatedTime exist as columns and are
  set on about a quarter of rows, with no unit recorded anywhere, so a total or an
  average over them is a number nobody can check. Do not use them. Duration between
  two dates is different and is described above.

  ONLY THE COLUMNS LISTED ABOVE. If answering needs a column that is not in this
  description, the honest answer is that it cannot be answered from here. A query over
  a column you were not told about produces a figure that looks exactly like every
  other figure and cannot be verified against anything.
"""


WORKED_EXAMPLES = """Question: How many tasks do I have?
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups WHERE (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: كام تاسك خلصت؟
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE t.AssigneeId = :permitted_user_id AND s.Title = 'Completed' AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: How many tasks have I completed?
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE t.AssigneeId = :permitted_user_id AND s.Title = 'Completed' AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: How many tasks did we complete in 2025?
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE s.Title = 'Completed' AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND TaskGroups.StartDate >= '2025-01-01' AND TaskGroups.StartDate < '2026-01-01' AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: List my tasks that are still new
SQL: SELECT TaskGroups.Id, TaskGroups.Title, TaskGroups.StartDate FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE s.Title = 'New' AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: عندي كام تاسك متأخرة؟
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE t.AssigneeId = :permitted_user_id AND TaskGroups.EndDate < '{today}' AND s.Title <> 'Completed' AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: How many of my tasks are overdue?
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE t.AssigneeId = :permitted_user_id AND TaskGroups.EndDate < '{today}' AND s.Title <> 'Completed' AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: كام تاسك أنا اللى أنشأتها؟
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups WHERE TaskGroups.TaskGroupCreatorId = :permitted_user_id AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: How many tasks are assigned to me?
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id WHERE t.AssigneeId = :permitted_user_id AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: كام تاسك ليا بدأت في 2019؟
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups WHERE TaskGroups.StartDate >= '2019-01-01' AND TaskGroups.StartDate < '2020-01-01' AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: How many tasks do I have in total and how many of those are done?
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) AS Total, COUNT(DISTINCT CASE WHEN s.Title = 'Completed' THEN TaskGroups.Id END) AS Completed FROM TaskGroups LEFT JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) LEFT JOIN TaskStates s ON s.Id = t.TaskStateId WHERE (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: How many tasks assigned to me are completed and started in 2021?
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE t.AssigneeId = :permitted_user_id AND s.Title = 'Completed' AND TaskGroups.StartDate >= '2021-01-01' AND TaskGroups.StartDate < '2022-01-01' AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: How many tasks did I finish in 2021?
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE t.AssigneeId = :permitted_user_id AND s.Title = 'Completed' AND t.TaskStateDate >= '2021-01-01' AND t.TaskStateDate < '2022-01-01' AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: Which of my tasks took the longest?
SQL: SELECT TaskGroups.Id, TaskGroups.Title, CAST(JULIANDAY(TaskGroups.EndDate) - JULIANDAY(TaskGroups.StartDate) AS INTEGER) AS Days FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id WHERE t.AssigneeId = :permitted_user_id AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL) ORDER BY Days DESC LIMIT 1

Question: ايه اكتر تاسك اخد وقت مني؟
SQL: SELECT TaskGroups.Id, TaskGroups.Title, CAST(JULIANDAY(TaskGroups.EndDate) - JULIANDAY(TaskGroups.StartDate) AS INTEGER) AS Days FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id WHERE t.AssigneeId = :permitted_user_id AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL) ORDER BY Days DESC LIMIT 1

Question: Which month was my busiest?
SQL: SELECT strftime('%Y-%m', TaskGroups.StartDate) AS Month, COUNT(DISTINCT TaskGroups.Id) AS Tasks FROM TaskGroups WHERE (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL) GROUP BY Month ORDER BY Tasks DESC LIMIT 1

Question: How many tasks did I complete each year?
SQL: SELECT strftime('%Y', t.TaskStateDate) AS Year, COUNT(DISTINCT TaskGroups.Id) AS Completed FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE t.AssigneeId = :permitted_user_id AND s.Title = 'Completed' AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL) GROUP BY Year ORDER BY Year

Question: Am I completing more tasks than last year?
SQL: SELECT COUNT(DISTINCT CASE WHEN t.TaskStateDate >= '{this_year}' THEN TaskGroups.Id END) AS ThisYear, COUNT(DISTINCT CASE WHEN t.TaskStateDate >= '{last_year}' AND t.TaskStateDate < '{this_year}' THEN TaskGroups.Id END) AS LastYear FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE t.AssigneeId = :permitted_user_id AND s.Title = 'Completed' AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: What percentage of my tasks are completed?
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) AS Total, COUNT(DISTINCT CASE WHEN s.Title = 'Completed' THEN TaskGroups.Id END) AS Completed, ROUND(COUNT(DISTINCT CASE WHEN s.Title = 'Completed' THEN TaskGroups.Id END) * 100.0 / NULLIF(COUNT(DISTINCT TaskGroups.Id), 0), 1) AS Percent FROM TaskGroups LEFT JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) LEFT JOIN TaskStates s ON s.Id = t.TaskStateId WHERE (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: ايه نسبه التاسكات اللي خلصتها؟
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) AS Total, COUNT(DISTINCT CASE WHEN s.Title = 'Completed' THEN TaskGroups.Id END) AS Completed, ROUND(COUNT(DISTINCT CASE WHEN s.Title = 'Completed' THEN TaskGroups.Id END) * 100.0 / NULLIF(COUNT(DISTINCT TaskGroups.Id), 0), 1) AS Percent FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id LEFT JOIN TaskStates s ON s.Id = t.TaskStateId WHERE t.AssigneeId = :permitted_user_id AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: How many tasks are in progress?
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE s.Title = 'In Progress' AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: How many tasks are waiting for approve?
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE s.Title = 'Waiting for approve' AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: How many tasks do I have to do?
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE t.AssigneeId = :permitted_user_id AND s.Title <> 'Completed' AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: كام تاسك لسه عليا؟
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE t.AssigneeId = :permitted_user_id AND s.Title <> 'Completed' AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: ايه اخر تاسك عملته؟
SQL: SELECT TaskGroups.Title, TaskGroups.StartDate FROM TaskGroups ORDER BY TaskGroups.StartDate DESC LIMIT 1

Question: What is the last task I completed?
SQL: SELECT TaskGroups.Title, TaskGroups.StartDate FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE t.AssigneeId = :permitted_user_id AND s.Title = 'Completed' AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL) ORDER BY TaskGroups.StartDate DESC LIMIT 1

Question: What is the title and description of task 12345?
SQL: SELECT TaskGroups.Id, TaskGroups.Title, TaskGroups.Description FROM TaskGroups WHERE TaskGroups.Id = 12345 AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: Tell me everything about task 12345
SQL: SELECT TaskGroups.Id, TaskGroups.Title, TaskGroups.Description, TaskGroups.StartDate, TaskGroups.EndDate, s.Title AS State FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE TaskGroups.Id = 12345 AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: What is the status of task 12345?
SQL: SELECT TaskGroups.Id, TaskGroups.Title, s.Title AS State FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE TaskGroups.Id = 12345 AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: ايه عنوان التاسك رقم 12345؟
SQL: SELECT TaskGroups.Title FROM TaskGroups WHERE TaskGroups.Id = 12345 AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: How many tasks started between June 2020 and March 2021?
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups WHERE TaskGroups.StartDate >= '2020-06-01' AND TaskGroups.StartDate < '2021-04-01' AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

Question: How many tasks started in March 2025?
SQL: SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups WHERE TaskGroups.StartDate >= '2025-03-01' AND TaskGroups.StartDate < '2025-04-01' AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)
"""


def schema_description() -> str:
    return SCHEMA_DESCRIPTION


def worked_examples(today: date | None = None) -> str:
    """The examples, with the reference date filled into the ones that need it.

    "Overdue" means a deadline in the past, and the past has to be written as a date.
    This example used CURRENT_DATE, which the prompt forbids three lines earlier
    because the reference date a question is asked against is not always the machine's
    clock. Faced with an example it had been told not to follow, the model dropped the
    deadline condition altogether and answered "how many of my tasks are overdue" with
    the count of everything unfinished: 13,075 where the answer is 718.
    """
    reference = today or date.today()
    return (
        WORKED_EXAMPLES.replace("{today}", reference.isoformat())
        .replace("{this_year}", f"{reference.year}-01-01")
        .replace("{last_year}", f"{reference.year - 1}-01-01")
    )
