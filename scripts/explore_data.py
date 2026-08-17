"""Phase 0, data exploration. Run this first, before any pipeline code touches the data.

    python -m scripts.explore_data --tasks data/tasks.json --chat data/chat.json
    python -m scripts.explore_data --db-url "$TASKEDIN_DB_URL"

Produces the written summary required by section 6.2 into docs/03-phase0-data-summary.md.

This script deliberately reads the raw export rather than the internal format, so
it can report what the data actually looks like instead of what we assumed. The
single most important thing it answers is how the creator and the assignees are
stored, because the privacy filter depends on it.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import PROJECT_ROOT
from src.ingest import formats

OUTPUT_PATH = PROJECT_ROOT / "docs" / "phase0-data-summary.md"

ARABIC_RANGE = ("؀", "ۿ")


def load_json_records(path: Path) -> list[dict[str, Any]]:
    """Read the export, whatever format it is in. See src/ingest/formats.py."""
    return formats.load_records(path)


def field_report(records: list[dict[str, Any]]) -> list[str]:
    """Full field list with types and how often each is present."""
    if not records:
        return ["(no records)"]

    types: dict[str, Counter] = {}
    present: Counter = Counter()

    for record in records:
        for key, value in record.items():
            types.setdefault(key, Counter())[type(value).__name__] += 1
            if value not in (None, "", [], {}):
                present[key] += 1

    lines = ["| field | types seen | present | example |", "| --- | --- | --- | --- |"]
    for key in sorted(types):
        type_text = ", ".join(f"{name} ({count})" for name, count in types[key].most_common())
        example = next(
            (repr(r[key])[:60] for r in records if r.get(key) not in (None, "", [], {})), ""
        )
        lines.append(f"| `{key}` | {type_text} | {present[key]}/{len(records)} | {example} |")
    return lines


def permission_report(records: list[dict[str, Any]]) -> list[str]:
    """How the creator and the assignees are represented.

    This is the single most important detail in the entire project.
    """
    creator_candidates = [
        k
        for k in _all_keys(records)
        if any(
            term in k.lower() for term in ("creator", "created_by", "owner", "author", "reporter")
        )
    ]
    assignee_candidates = [
        k
        for k in _all_keys(records)
        if any(term in k.lower() for term in ("assign", "responsible", "member", "participant"))
    ]

    lines = [
        f"Creator field candidates: {creator_candidates or 'NONE FOUND — investigate'}",
        f"Assignee field candidates: {assignee_candidates or 'NONE FOUND — investigate'}",
        "",
    ]

    for key in assignee_candidates:
        shapes = Counter(type(r.get(key)).__name__ for r in records)
        lines.append(f"`{key}` shape: {dict(shapes)}")
        sample = next((r[key] for r in records if r.get(key)), None)
        lines.append(f"`{key}` example: {json.dumps(sample, ensure_ascii=False)[:200]}")
        if isinstance(sample, list):
            lines.append(
                f"`{key}` is a list, so a task can have several assignees. "
                "The permission filter uses MatchAny on this field."
            )
        elif isinstance(sample, str):
            lines.append(
                f"`{key}` is a single value. Confirm whether a task can have more than one "
                "assignee elsewhere, for example in a separate table."
            )
        lines.append("")

    counts = [
        len(r[key]) for key in assignee_candidates for r in records if isinstance(r.get(key), list)
    ]
    if counts:
        lines.append(
            f"Assignees per task: min {min(counts)}, max {max(counts)}, "
            f"mean {sum(counts) / len(counts):.1f}"
        )
        lines.append(f"Tasks with no assignee: {sum(1 for c in counts if c == 0)}")
    return lines


def date_range_report(records: list[dict[str, Any]], date_fields: list[str]) -> list[str]:
    lines = []
    for field in date_fields:
        values = [r.get(field) for r in records if r.get(field)]
        parsed = []
        for value in values:
            try:
                parsed.append(_parse_date(value))
            except (ValueError, TypeError):
                continue
        if parsed:
            lines.append(
                f"`{field}`: {min(parsed).date()} to {max(parsed).date()} "
                f"({len(parsed)}/{len(records)} parsed)"
            )
            unparsed = len(values) - len(parsed)
            if unparsed:
                lines.append(f"  WARNING: {unparsed} values in `{field}` could not be parsed")
    return lines


def language_report(
    records: list[dict[str, Any]], text_fields: list[str], sample_size: int = 400
) -> list[str]:
    """Rough count of Arabic only, English only, and mixed within a single item."""
    texts = [
        str(r[field])
        for r in records
        for field in text_fields
        if r.get(field) and str(r[field]).strip()
    ]
    if not texts:
        return ["(no text found in the given fields)"]

    sample = random.sample(texts, min(sample_size, len(texts)))
    counts = Counter()
    examples: dict[str, str] = {}

    for text in sample:
        arabic = sum(1 for c in text if ARABIC_RANGE[0] <= c <= ARABIC_RANGE[1])
        latin = sum(1 for c in text if c.isascii() and c.isalpha())
        if arabic and latin:
            ratio = min(arabic, latin) / max(arabic, latin)
            label = (
                "mixed"
                if ratio > 0.15
                else ("arabic mostly" if arabic > latin else "english mostly")
            )
        elif arabic:
            label = "arabic only"
        elif latin:
            label = "english only"
        else:
            label = "no letters"
        counts[label] += 1
        examples.setdefault(label, text[:160])

    lines = [f"Sampled {len(sample)} texts of {len(texts)} total.", ""]
    for label, count in counts.most_common():
        lines.append(f"- {label}: {count} ({count / len(sample):.0%})")
    lines.append("")
    lines.append("Examples:")
    for label, example in examples.items():
        lines.append(f"- {label}: {example}")
    return lines


def quality_report(
    records: list[dict[str, Any]], text_fields: list[str], status_field: str
) -> list[str]:
    lines = []

    statuses = Counter(str(r.get(status_field)) for r in records if r.get(status_field))
    lines.append(f"Values of `{status_field}`: {dict(statuses)}")
    missing_status = sum(1 for r in records if not r.get(status_field))
    if missing_status:
        lines.append(f"WARNING: {missing_status} records have no `{status_field}`")
    lines.append("")

    for field in text_fields:
        lengths = [len(str(r[field])) for r in records if r.get(field)]
        if not lengths:
            lines.append(f"`{field}`: always empty")
            continue
        lengths.sort()
        lines.append(
            f"`{field}` length: min {lengths[0]}, median {lengths[len(lengths) // 2]}, "
            f"max {lengths[-1]}, empty in {len(records) - len(lengths)} records"
        )
        very_long = sum(1 for length in lengths if length > 5000)
        if very_long:
            lines.append(
                f"  {very_long} records exceed 5000 characters and will split into several pieces"
            )
    return lines


def chat_link_report(chat: list[dict[str, Any]], task_ids: set[str]) -> list[str]:
    if not chat:
        return ["(no chat records provided)"]

    task_key_candidates = [
        k for k in _all_keys(chat) if "task" in k.lower() and "id" in k.lower()
    ] or [k for k in _all_keys(chat) if "task" in k.lower()]

    lines = [
        f"Task link field candidates in chat: {task_key_candidates or 'NONE FOUND — investigate'}"
    ]

    for key in task_key_candidates:
        linked = [r for r in chat if r.get(key)]
        matched = [r for r in linked if str(r[key]) in task_ids]
        lines.append(
            f"`{key}`: {len(linked)}/{len(chat)} messages have a value, "
            f"{len(matched)} match a known task id"
        )
        if linked and not matched:
            lines.append(
                "  WARNING: no chat message matched a task id. The identifiers may be "
                "formatted differently between the two systems; this must be resolved "
                "before ingestion, because privacy and context both depend on the link."
            )

    author_candidates = [
        k
        for k in _all_keys(chat)
        if any(t in k.lower() for t in ("author", "sender", "user", "from"))
    ]
    lines.append(f"Author field candidates: {author_candidates or 'NONE FOUND — investigate'}")

    thread_candidates = [
        k for k in _all_keys(chat) if any(t in k.lower() for t in ("thread", "parent", "reply"))
    ]
    lines.append(
        f"Thread structure fields: {thread_candidates or 'none, so chat is a flat list per task'}"
    )

    per_task = (
        Counter(str(r.get(task_key_candidates[0])) for r in chat)
        if task_key_candidates
        else Counter()
    )
    if per_task:
        counts = sorted(per_task.values())
        lines.append(
            f"Messages per task: min {counts[0]}, median {counts[len(counts) // 2]}, max {counts[-1]}"
        )
        lines.append(f"Tasks with chat: {len(per_task)} of {len(task_ids)} tasks")
    return lines


def attachment_report(records: list[dict[str, Any]]) -> list[str]:
    keys = [k for k in _all_keys(records) if "attach" in k.lower() or "file" in k.lower()]
    if not keys:
        return ["No attachment fields found."]

    lines = []
    for key in keys:
        values = [r[key] for r in records if r.get(key)]
        lines.append(f"`{key}`: present in {len(values)}/{len(records)} records")
        types: Counter = Counter()
        for value in values:
            if isinstance(value, list):
                for item in value:
                    types[_file_type(item)] += 1
            else:
                types[_file_type(value)] += 1
        if types:
            lines.append(f"  file types: {dict(types.most_common())}")
            spreadsheets = sum(c for t, c in types.items() if t in ("xlsx", "xls", "csv"))
            lines.append(
                f"  spreadsheets: {spreadsheets} "
                "(section 20 asks whether people need answers from their contents)"
            )
    return lines


def _file_type(item: Any) -> str:
    text = item.get("name", "") if isinstance(item, dict) else str(item)
    return text.rsplit(".", 1)[-1].lower() if "." in text else "unknown"


def field_map_suggestion(tasks: list[dict[str, Any]], chat: list[dict[str, Any]]) -> list[str]:
    """A first draft of the field map, from the names actually in the export.

    Correcting for the real schema is a mapping rather than a code change, so this
    guesses the mapping and shows it ready to paste. Every guess needs checking: a
    column called "owner" might be the creator or it might be the account manager,
    and only reading the data tells you which.
    """
    # Internal name, and the export names that commonly mean it.
    task_candidates = {
        "task_id": ("task_id", "id", "taskid", "task", "_key", "key", "number"),
        "title": ("title", "name", "subject", "summary", "task_name"),
        "description": ("description", "body", "details", "content", "notes"),
        "status": ("status", "state", "stage", "task_status"),
        "created_at": ("created_at", "created", "createdat", "creation_date", "date_created"),
        "updated_at": ("updated_at", "updated", "modified", "last_modified", "updatedat"),
        "closed_at": ("closed_at", "closed", "completed_at", "finished_at", "done_at"),
        "due_date": ("due_date", "due", "deadline", "duedate", "target_date"),
        "creator_id": ("creator_id", "creator", "created_by", "owner", "reporter", "author"),
        "assignee_ids": ("assignee_ids", "assignees", "assigned_to", "assignee", "members"),
        "client": ("client", "customer", "account", "company", "client_name"),
    }
    chat_candidates = {
        "message_id": ("message_id", "id", "_key", "key", "msg_id"),
        "task_id": ("task_id", "task", "taskid", "parent_task", "thread_id"),
        "author_id": ("author_id", "author", "sender", "user_id", "from", "sender_id"),
        "text": ("text", "message", "body", "content", "msg"),
        "sent_at": ("sent_at", "timestamp", "created_at", "time", "date", "sent"),
    }

    def guess(records: list[dict[str, Any]], candidates: dict) -> tuple[dict, list[str]]:
        present = {k.lower(): k for k in _all_keys(records)}
        mapping: dict[str, str] = {}
        unmatched: list[str] = []
        for internal, options in candidates.items():
            found = next((present[o] for o in options if o in present), None)
            if found and found != internal:
                mapping[found] = internal
            elif not found:
                unmatched.append(internal)
        return mapping, unmatched

    task_map, task_missing = guess(tasks, task_candidates)
    chat_map, chat_missing = guess(chat, chat_candidates) if chat else ({}, [])

    lines = [
        "A first guess at the mapping from this export to the internal names of",
        "Appendix A. **Check every line.** A column called `owner` might be the creator",
        "or the account manager, and only reading the data tells you which. The creator",
        "and assignee guesses matter most: the privacy filter depends on them.",
        "",
        "```python",
        "from src.ingest.extract import FileSource",
        "",
        "source = FileSource(",
        '    "data/<tasks file>",',
        '    "data/<chat file>",',
        f"    field_map={json.dumps(task_map, ensure_ascii=False, indent=8)[:-1]}    }},"
        if task_map
        else "    field_map={},  # the export already uses the internal names",
        f"    chat_field_map={json.dumps(chat_map, ensure_ascii=False, indent=8)[:-1]}    }},"
        if chat_map
        else "    chat_field_map={},",
        ")",
        "```",
        "",
    ]

    if task_missing:
        lines.append(
            f"**No column found for: {', '.join(f'`{m}`' for m in task_missing)}.** "
            "Either the export omits them, or they are named something this did not "
            "guess. Check the field list above before assuming they are absent; "
            "`creator_id` and `assignee_ids` missing would block the privacy filter "
            "entirely."
        )
    if chat and chat_missing:
        lines.append(
            f"**No chat column found for: {', '.join(f'`{m}`' for m in chat_missing)}.** "
            "`task_id` missing would mean chat cannot be linked to tasks, which the "
            "whole design depends on (design document 6.2)."
        )

    return lines


def _all_keys(records: list[dict[str, Any]]) -> list[str]:
    keys: list[str] = []
    for record in records:
        for key in record:
            if key not in keys:
                keys.append(key)
    return keys


def _parse_date(value: Any) -> datetime:
    if isinstance(value, (int, float)):
        # Firebase timestamps are often milliseconds since the epoch.
        seconds = value / 1000 if value > 1e11 else value
        return datetime.fromtimestamp(seconds)
    text = str(value).replace("Z", "+00:00")
    return datetime.fromisoformat(text)


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 0 data exploration")
    parser.add_argument("--tasks", required=True, help="Task export file, JSON")
    parser.add_argument("--chat", help="Chat export file, JSON")
    parser.add_argument("--status-field", default="status")
    parser.add_argument(
        "--task-text-fields",
        default="title,description",
        help="Comma separated text fields on tasks",
    )
    parser.add_argument("--chat-text-field", default="text")
    parser.add_argument("--output", help="Where to write the summary")
    args = parser.parse_args()

    tasks = load_json_records(Path(args.tasks))
    chat = load_json_records(Path(args.chat)) if args.chat else []
    text_fields = [f.strip() for f in args.task_text_fields.split(",") if f.strip()]

    task_id_key = next(
        (k for k in _all_keys(tasks) if k.lower() in ("task_id", "id", "taskid", "_key")), "id"
    )
    task_ids = {str(t[task_id_key]) for t in tasks if t.get(task_id_key)}

    sections: list[tuple[str, list[str]]] = [
        (
            "Record counts",
            [
                f"- Tasks: {len(tasks)}",
                f"- Chat messages: {len(chat)}",
                f"- Task id field: `{task_id_key}`",
                f"- Task file: `{args.tasks}` ({Path(args.tasks).suffix or 'no extension'})",
            ],
        ),
        ("The field map to write next", field_map_suggestion(tasks, chat)),
        ("Task fields", field_report(tasks)),
        ("How permissions are represented", permission_report(tasks)),
        (
            "Date ranges",
            date_range_report(
                tasks,
                [
                    k
                    for k in _all_keys(tasks)
                    if any(
                        t in k.lower() for t in ("date", "_at", "time", "created", "closed", "due")
                    )
                ],
            ),
        ),
        ("Language mix in tasks", language_report(tasks, text_fields)),
        ("Data quality", quality_report(tasks, text_fields, args.status_field)),
        ("Chat fields", field_report(chat) if chat else ["(no chat provided)"]),
        ("How chat links to tasks", chat_link_report(chat, task_ids)),
        (
            "Language mix in chat",
            language_report(chat, [args.chat_text_field]) if chat else ["(no chat provided)"],
        ),
        ("Attachments", attachment_report(tasks)),
    ]

    lines = [
        "# Phase 0: data summary",
        "",
        f"Generated {datetime.now().isoformat(timespec='seconds')} from "
        f"`{args.tasks}`" + (f" and `{args.chat}`" if args.chat else ""),
        "",
        "This file answers the questions in section 6.2 of the implementation plan.",
        "Read it fully before writing any pipeline code, and correct",
        "`src/ingest/extract.py` and `src/sql/schema_description.py` to match.",
        "",
    ]
    for title, body in sections:
        lines.append(f"## {title}")
        lines.append("")
        lines.extend(body)
        lines.append("")

    lines.extend(
        [
            "## Still to do by hand",
            "",
            "- [ ] Read at least 30 real chat threads yourself. This is not optional (6.3).",
            "- [ ] State the permission rule in terms of the actual field names above.",
            "- [ ] Confirm you can link a chat message to its task in code.",
            "- [ ] Note anything surprising here, per ground rule 6.",
            "",
        ]
    )

    output_path = Path(args.output) if args.output else OUTPUT_PATH
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines), encoding="utf-8")

    print(f"wrote {output_path}")
    print(f"tasks: {len(tasks)}, chat messages: {len(chat)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
