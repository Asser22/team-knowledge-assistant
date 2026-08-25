"""Reading the real TaskedIn database, Phase 2 Step 1.

The sample data is a SQL Server export of `TaskedInLiveV2`, loaded into SQLite by
`scripts/load_sqlserver_dump.py`. Its shape differs from the internal format of
Appendix A in ways `docs/03-phase0-data-summary.md` sets out; this module is where the
two are reconciled, so nothing downstream has to know about either.

Three decisions are made here, each because the data forced it:

**A task is two tables.** `TaskGroups` holds the content and `Tasks` holds one row
per assigned person. One TaskGroup becomes one ExtractedTask, and its assignees are
gathered from the rows beneath it.

**StartDate is the creation date.** `CreationDate` is null on 58,373 rows and only
spans 2026, so it cannot be used for "when did this happen". StartDate is populated
everywhere and spans 2011 to 2026.

**State reasons are carried as task commentary.** `Tasks.StateReason` holds 202,695
notes explaining why work moved state, and `TaskGroupTodoList` holds checklist items.
Both are per-person, timestamped and attached to a task, which is the same shape as
chat, so they travel through the chat path and gain its grouping and context. They
are *not* chat: the real conversations live in Firebase and are not in this export.
Anything shown to a user from them is labelled for what it is.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from src.models import Attachment, ExtractedChatMessage, ExtractedTask

# Whether being listed as a reporter grants read access. Off by default: showing a
# person less than they are entitled to is an annoyance, showing them more is a
# disclosure. Design document section 13.1 names only creators and assignees, and the
# data cannot settle whether reporters were meant to be included. See
# docs/03-phase0-data-summary.md, question 1.
INCLUDE_REPORTERS_DEFAULT = False


# Soft deletes are everywhere and must be excluded from everything. A deleted task
# surfacing in an answer is both wrong and a disclosure of something withdrawn.
def not_deleted(alias: str = "") -> str:
    """The "still exists" condition, qualified by a table alias where one is used."""
    prefix = f"{alias}." if alias else ""
    return f"({prefix}IsDeleted = 0 OR {prefix}IsDeleted IS NULL)"


class TaskedInSource:
    """Reads task groups and their commentary from the loaded TaskedIn database."""

    def __init__(
        self,
        database: str | Path,
        include_reporters: bool = INCLUDE_REPORTERS_DEFAULT,
        include_deleted: bool = False,
    ):
        self.database = str(database)
        self.include_reporters = include_reporters
        self.include_deleted = include_deleted

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database)
        connection.row_factory = sqlite3.Row
        return connection

    def tasks(
        self, since: datetime | None = None, limit: int | None = None, offset: int = 0
    ) -> list[ExtractedTask]:
        where = [] if self.include_deleted else [not_deleted("g")]
        params: list[object] = []

        if since is not None:
            # Anything whose indexed text could have changed, not anything that
            # started recently. Keying this on StartDate alone, as it once did, meant
            # an incremental run saw only newly created work: 123,097 of the 165,838
            # task groups here were edited after the day they started, so three
            # quarters of all updates would have been silently skipped, and the index
            # would have drifted further from the database with every run.
            #
            # A task's text changes when its own fields change and when its state
            # changes, and the state lives in another table, so all three timestamps
            # are considered. Compared as strings, which is sound because every value
            # is stored in the same ISO layout, and COALESCE keeps a NULL in one
            # column from voiding the comparison: LastModificationDate is null on
            # 42,264 rows.
            where.append(
                """MAX(
                    COALESCE(g.LastModificationDate, ''),
                    COALESCE(g.StartDate, ''),
                    COALESCE((SELECT MAX(t.TaskStateDate) FROM Tasks t
                              WHERE t.TaskGroupId = g.Id AND (t.IsDeleted = 0
                                    OR t.IsDeleted IS NULL)), '')
                ) >= ?"""
            )
            params.append(since.isoformat(sep="T"))

        clause = f"WHERE {' AND '.join(where)}" if where else ""
        # Most recent state wins when a group's assignments disagree, which happens on
        # 766 groups. It is the state of the work as a whole, which is what a question
        # about the task means.
        sql = f"""
            SELECT
                g.Id, g.Title, g.Description, g.DefinitionOfDone,
                g.StartDate, g.EndDate, g.LastModificationDate,
                g.TaskGroupCreatorId, g.TaskGroupChatId,
                (SELECT s.Title FROM Tasks t JOIN TaskStates s ON s.Id = t.TaskStateId
                  WHERE t.TaskGroupId = g.Id AND {not_deleted("t")}
                  ORDER BY t.TaskStateDate DESC LIMIT 1) AS StateTitle,
                (SELECT MAX(t.TaskStateDate) FROM Tasks t JOIN TaskStates s ON s.Id = t.TaskStateId
                  WHERE t.TaskGroupId = g.Id AND {not_deleted("t")}
                    AND s.Title IN ('Completed','Ended')) AS FinishedDate
            FROM TaskGroups g
            {clause}
            -- Id breaks ties in StartDate. Without it the order among rows sharing a
            -- date is unspecified, so paging with OFFSET would silently skip some
            -- groups and index others twice.
            ORDER BY g.StartDate, g.Id
            {f"LIMIT {int(limit)}" if limit else "LIMIT -1" if offset else ""}
            {f"OFFSET {int(offset)}" if offset else ""}
        """

        with self._connect() as connection:
            groups = connection.execute(sql, params).fetchall()
            if not groups:
                return []

            ids = [row["Id"] for row in groups]
            assignees = self._assignees(connection, ids)
            attachments = self._attachments(connection, ids)

        return [self._to_task(row, assignees, attachments) for row in groups]

    def _assignees(self, connection, group_ids: list[int]) -> dict[int, list[str]]:
        """Everyone with access to each group, other than its creator.

        This is half of the privacy rule, so it is gathered from the database rather
        than inferred, and deleted assignments do not count.
        """
        by_group: dict[int, list[str]] = {}
        placeholders = ",".join("?" * len(group_ids))

        rows = connection.execute(
            f"""SELECT DISTINCT TaskGroupId, AssigneeId FROM Tasks
                WHERE TaskGroupId IN ({placeholders}) AND AssigneeId IS NOT NULL AND {not_deleted()}""",
            group_ids,
        ).fetchall()
        for row in rows:
            by_group.setdefault(row["TaskGroupId"], []).append(str(row["AssigneeId"]))

        if self.include_reporters:
            rows = connection.execute(
                f"""SELECT DISTINCT TaskGroupId, ReporterId FROM TaskGroupReporters
                    WHERE TaskGroupId IN ({placeholders}) AND ReporterId IS NOT NULL
                      AND {not_deleted()}""",
                group_ids,
            ).fetchall()
            for row in rows:
                people = by_group.setdefault(row["TaskGroupId"], [])
                if str(row["ReporterId"]) not in people:
                    people.append(str(row["ReporterId"]))

        return by_group

    def _attachments(self, connection, group_ids: list[int]) -> dict[int, list[Attachment]]:
        placeholders = ",".join("?" * len(group_ids))
        rows = connection.execute(
            f"""SELECT TaskGroupId, FileName, ContentType, FilePath FROM TaskGroupAttachments
                WHERE TaskGroupId IN ({placeholders}) AND {not_deleted()}""",
            group_ids,
        ).fetchall()

        by_group: dict[int, list[Attachment]] = {}
        for row in rows:
            by_group.setdefault(row["TaskGroupId"], []).append(
                Attachment(
                    name=row["FileName"] or "",
                    type=row["ContentType"] or "",
                    ref=row["FilePath"] or "",
                )
            )
        return by_group

    def _to_task(self, row, assignees, attachments) -> ExtractedTask:
        description = row["Description"] or ""
        # Definition of done is on 110,474 groups and is real content, not metadata.
        # It is labelled so the model can tell it from the description proper.
        if row["DefinitionOfDone"]:
            description = f"{description}\n\nDefinition of done:\n{row['DefinitionOfDone']}".strip()

        return ExtractedTask(
            task_id=str(row["Id"]),
            title=row["Title"] or "",
            description=description,
            status=row["StateTitle"] or "Unknown",
            created_at=row["StartDate"],
            updated_at=row["LastModificationDate"] or row["StartDate"],
            closed_at=row["FinishedDate"],
            due_date=row["EndDate"],
            creator_id=str(row["TaskGroupCreatorId"]),
            assignee_ids=assignees.get(row["Id"], []),
            client=None,  # No client column exists; ProjectId is set on 88 rows of 172,062.
            attachments=attachments.get(row["Id"], []),
        )

    def chat_for_tasks(self, task_ids: list[str]) -> dict[str, list[ExtractedChatMessage]]:
        """Task commentary, standing in for chat until the Firebase export arrives.

        State reasons say why work moved state and todo items say what it involved.
        Neither is conversation, and both are labelled as what they are so nothing is
        ever presented as something somebody said.
        """
        if not task_ids:
            return {}

        numeric = [int(t) for t in task_ids if str(t).isdigit()]
        if not numeric:
            return {}

        placeholders = ",".join("?" * len(numeric))
        grouped: dict[str, list[ExtractedChatMessage]] = {}

        with self._connect() as connection:
            reasons = connection.execute(
                f"""SELECT t.Id, t.TaskGroupId, t.AssigneeId, t.StateReason, t.TaskStateDate,
                           s.Title AS StateTitle
                    FROM Tasks t LEFT JOIN TaskStates s ON s.Id = t.TaskStateId
                    WHERE t.TaskGroupId IN ({placeholders})
                      AND t.StateReason IS NOT NULL AND TRIM(t.StateReason) <> ''
                      AND {not_deleted("t")}""",
                numeric,
            ).fetchall()

            for row in reasons:
                task_id = str(row["TaskGroupId"])
                grouped.setdefault(task_id, []).append(
                    ExtractedChatMessage(
                        message_id=f"reason-{row['Id']}",
                        task_id=task_id,
                        author_id=str(row["AssigneeId"]) if row["AssigneeId"] else "unknown",
                        text=f"[state changed to {row['StateTitle'] or 'unknown'}] {row['StateReason']}",
                        sent_at=row["TaskStateDate"],
                        source="task_db",
                    )
                )

            todos = connection.execute(
                f"""SELECT Id, TaskGroupId, TodoText, CreationDate FROM TaskGroupTodoList
                    WHERE TaskGroupId IN ({placeholders})
                      AND TodoText IS NOT NULL AND TRIM(TodoText) <> ''
                      AND {not_deleted()}""",
                numeric,
            ).fetchall()

            for row in todos:
                task_id = str(row["TaskGroupId"])
                grouped.setdefault(task_id, []).append(
                    ExtractedChatMessage(
                        message_id=f"todo-{row['Id']}",
                        task_id=task_id,
                        author_id="checklist",
                        text=f"[checklist item] {row['TodoText']}",
                        sent_at=row["CreationDate"]
                        or _fallback_time(connection, row["TaskGroupId"]),
                        source="task_db",
                    )
                )

        for messages in grouped.values():
            messages.sort(key=lambda m: (m.sent_at, m.message_id))
        return grouped


def _fallback_time(connection, group_id: int) -> str:
    """Checklist items often have no date; the task's start is the honest stand-in."""
    row = connection.execute(
        "SELECT StartDate FROM TaskGroups WHERE Id = ?", (group_id,)
    ).fetchone()
    return row["StartDate"] if row else "2011-01-01T00:00:00"
