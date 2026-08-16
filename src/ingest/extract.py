"""Extraction, Phase 2 Step 1.

Reads task records and their linked chat into the consistent internal format of
Appendix A. Every source accepts a "changed since" date from the start, so later
updates are incremental rather than full rebuilds.

Sources are separated behind one interface because the real task database and
Firebase connection details are not available until the data arrives. The JSON
source is what runs today against fixtures; the others are wired at the boundary
and take over once credentials exist.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Protocol

from src.ingest import formats
from src.models import ExtractedChatMessage, ExtractedTask


class DataSource(Protocol):
    def tasks(
        self, since: datetime | None = None, limit: int | None = None, offset: int = 0
    ) -> list[ExtractedTask]: ...

    def chat_for_tasks(self, task_ids: list[str]) -> dict[str, list[ExtractedChatMessage]]: ...


class FileSource:
    """Reads tasks and chat from exported files.

    Used for fixtures and for whatever the sample data arrives as. The format is
    detected rather than assumed, since JSON, CSV, and Excel are all plausible
    exports and which one it will be is not known until it arrives.

    A field_map renames the export's columns to the internal names of Appendix A,
    so correcting for the real schema is a mapping rather than a code change:

        FileSource("data/tasks.csv", field_map={"id": "task_id", "owner": "creator_id"})
    """

    def __init__(
        self,
        tasks_path: str | Path,
        chat_path: str | Path | None = None,
        field_map: dict[str, str] | None = None,
        chat_field_map: dict[str, str] | None = None,
    ):
        self.tasks_path = Path(tasks_path)
        self.chat_path = Path(chat_path) if chat_path else None
        self.field_map = field_map or {}
        self.chat_field_map = chat_field_map or {}

    def tasks(
        self, since: datetime | None = None, limit: int | None = None, offset: int = 0
    ) -> list[ExtractedTask]:
        raw = formats.load_records(self.tasks_path)
        records = [ExtractedTask.model_validate(_apply_map(item, self.field_map)) for item in raw]

        if since is not None:
            records = [t for t in records if _naive(t.updated_at) >= _naive(since)]
        records.sort(key=lambda t: t.created_at)
        records = records[offset:]
        return records[:limit] if limit else records

    def chat_for_tasks(self, task_ids: list[str]) -> dict[str, list[ExtractedChatMessage]]:
        if not self.chat_path or not self.chat_path.exists():
            return {}

        raw = formats.load_records(self.chat_path)
        wanted = set(task_ids)
        grouped: dict[str, list[ExtractedChatMessage]] = {}
        for item in raw:
            message = ExtractedChatMessage.model_validate(_apply_map(item, self.chat_field_map))
            if message.task_id in wanted:
                grouped.setdefault(message.task_id, []).append(message)

        for messages in grouped.values():
            messages.sort(key=lambda m: (m.sent_at, m.message_id))
        return grouped


# The original name, kept so existing callers and docs keep working. The class reads
# more than JSON now, which is why the name changed.
JsonFileSource = FileSource


def _apply_map(record: dict, field_map: dict[str, str]) -> dict:
    """Rename the export's fields to the internal names, leaving the rest alone."""
    if not field_map:
        return record
    return {field_map.get(key, key): value for key, value in record.items()}


class TaskDatabaseSource:
    """Reads task records from the TaskedIn task database over a read-only connection.

    Column names are confirmed in Phase 0 against the real schema; the mapping
    below is the single place to correct them.
    """

    def __init__(self, engine, table: str = "tasks", assignee_table: str = "task_assignees"):
        self.engine = engine
        self.table = table
        self.assignee_table = assignee_table

    def tasks(
        self, since: datetime | None = None, limit: int | None = None, offset: int = 0
    ) -> list[ExtractedTask]:
        raise NotImplementedError(
            "Confirm the real column names in Phase 0 (data exploration) before enabling "
            "this source. Field mapping goes here, not in the pipeline."
        )

    def chat_for_tasks(self, task_ids: list[str]) -> dict[str, list[ExtractedChatMessage]]:
        return {}


class FirebaseChatSource:
    """Reads chat messages linked to tasks from Firebase."""

    def __init__(self, credentials_path: str | None = None, project_id: str | None = None):
        self.credentials_path = credentials_path
        self.project_id = project_id

    def tasks(
        self, since: datetime | None = None, limit: int | None = None, offset: int = 0
    ) -> list[ExtractedTask]:
        return []

    def chat_for_tasks(self, task_ids: list[str]) -> dict[str, list[ExtractedChatMessage]]:
        raise NotImplementedError(
            "Confirm the Firebase collection layout and how a message links to its task "
            "in Phase 0 before enabling this source."
        )


def _naive(value: datetime) -> datetime:
    """Compare timestamps without tripping over mixed awareness in exports."""
    return value.replace(tzinfo=None) if value.tzinfo else value
