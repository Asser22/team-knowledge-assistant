"""Check normalized task and chat JSON locally, without uploading or indexing records."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from pydantic import ValidationError

from src.models import ExtractedChatMessage, ExtractedTask


class ExportError(ValueError):
    """A validation error safe to display without printing record contents."""


def records(path, model):
    try:
        rows = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ExportError("Could not read a UTF-8 JSON file.") from exc
    if not isinstance(rows, list):
        raise ExportError("Expected a JSON array of records.")
    for i, row in enumerate(rows, start=1):
        try:
            yield i, model.model_validate(row)
        except ValidationError as exc:
            fields = sorted(
                {str(err["loc"][0]) if err["loc"] else "record" for err in exc.errors()}
            )
            raise ExportError(f"Row {i}: check {', '.join(fields)}.") from exc


def validate(tasks: Path, chat: Path | None = None) -> tuple[int, int]:
    task_ids = set()
    for i, task in records(tasks, ExtractedTask):
        if not task.task_id.strip() or not task.creator_id.strip():
            raise ExportError(f"Task {i}: missing task or creator ID.")
        if task.task_id in task_ids:
            raise ExportError(f"Task {i}: duplicate task ID.")
        task_ids.add(task.task_id)
    if not task_ids:
        raise ExportError("Supply at least one task.")

    message_ids = set()
    if chat is not None:
        for i, message in records(chat, ExtractedChatMessage):
            if not message.message_id.strip() or not message.author_id.strip():
                raise ExportError(f"Message {i}: missing message or author ID.")
            if message.task_id not in task_ids:
                raise ExportError(f"Message {i}: unknown parent task.")
            if message.message_id in message_ids:
                raise ExportError(f"Message {i}: duplicate message ID.")
            message_ids.add(message.message_id)
    return len(task_ids), len(message_ids)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tasks", type=Path)
    parser.add_argument("--chat", type=Path)
    args = parser.parse_args()
    try:
        tasks, messages = validate(args.tasks, args.chat)
    except ExportError as exc:
        parser.exit(1, f"Invalid export: {exc}\n")
    print(f"Validated {tasks} tasks and {messages} linked messages.")


if __name__ == "__main__":
    main()
