"""Tests for reading whatever format the sample data arrives in.

The design document names a SQL database and Firebase as the real sources, but a
sample handed over under an NDA is an export, and which export was not knowable in
advance. Assuming JSON would have failed at the very first step, so every plausible
export format is covered here, each checked for Arabic surviving intact.
"""

from __future__ import annotations

import csv
import json

import pytest

from src.ingest.formats import UnsupportedFormat, load_records

ROWS = [
    {"task_id": "T-1", "title": "Cairo onboarding", "status": "closed", "creator_id": "u1"},
    {"task_id": "T-2", "title": "ترحيل بيانات العميل القديم", "status": "open", "creator_id": "u2"},
]


def write_json(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def test_a_plain_json_list(tmp_path):
    path = write_json(tmp_path / "tasks.json", ROWS)
    assert load_records(path) == ROWS


def test_json_wrapping_the_list_in_an_object(tmp_path):
    """Exports often look like {"tasks": [...]} rather than a bare list."""
    path = write_json(tmp_path / "tasks.json", {"tasks": ROWS, "exported_at": "2026-08-12"})
    assert load_records(path) == ROWS


def test_a_firebase_style_map_keyed_by_identifier(tmp_path):
    """Firebase exports as an object keyed by id. The key is often the only place the
    record's own identifier appears, so it must not be thrown away."""
    path = write_json(tmp_path / "chat.json", {"abc123": ROWS[0], "def456": ROWS[1]})

    records = load_records(path)

    assert len(records) == 2
    assert {r["_key"] for r in records} == {"abc123", "def456"}
    assert records[0]["task_id"] == "T-1"


def test_json_lines(tmp_path):
    path = tmp_path / "tasks.jsonl"
    path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in ROWS) + "\n", encoding="utf-8"
    )
    assert load_records(path) == ROWS


def test_json_lines_ignores_blank_lines(tmp_path):
    path = tmp_path / "tasks.ndjson"
    path.write_text(
        json.dumps(ROWS[0]) + "\n\n" + json.dumps(ROWS[1], ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    assert len(load_records(path)) == 2


def test_csv(tmp_path):
    path = tmp_path / "tasks.csv"
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(ROWS[0]))
        writer.writeheader()
        writer.writerows(ROWS)

    records = load_records(path)
    assert len(records) == 2
    assert records[1]["title"] == "ترحيل بيانات العميل القديم"


def test_csv_saved_by_excel_with_a_byte_order_mark(tmp_path):
    """Excel prefixes a BOM, which otherwise becomes part of the first column name and
    makes task_id silently missing."""
    path = tmp_path / "tasks.csv"
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(ROWS[0]))
        writer.writeheader()
        writer.writerows(ROWS)

    records = load_records(path)
    assert "task_id" in records[0], f"the BOM corrupted the first column: {list(records[0])}"


def test_tab_separated(tmp_path):
    path = tmp_path / "tasks.tsv"
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(ROWS[0]), delimiter="\t")
        writer.writeheader()
        writer.writerows(ROWS)

    assert len(load_records(path)) == 2


def test_excel(tmp_path):
    pd = pytest.importorskip("pandas")
    pytest.importorskip("openpyxl")

    path = tmp_path / "tasks.xlsx"
    pd.DataFrame(ROWS).to_excel(path, index=False)

    records = load_records(path)
    assert len(records) == 2
    assert records[1]["title"] == "ترحيل بيانات العميل القديم"


def test_excel_empty_cells_become_none_not_nan(tmp_path):
    """NaN is not JSON serialisable and would break the pipeline at the first
    optional field, which real exports are full of."""
    pd = pytest.importorskip("pandas")
    pytest.importorskip("openpyxl")

    path = tmp_path / "tasks.xlsx"
    pd.DataFrame([{"task_id": "T-1", "client": None}]).to_excel(path, index=False)

    records = load_records(path)
    assert records[0]["client"] is None
    json.dumps(records)  # must not raise


def test_a_file_with_no_extension_is_sniffed(tmp_path):
    """Exports are often handed over without one."""
    path = write_json(tmp_path / "tasks_export", ROWS)
    assert load_records(path) == ROWS


def test_a_sql_dump_says_what_to_do_instead(tmp_path):
    path = tmp_path / "taskedin.sql"
    path.write_text("INSERT INTO tasks VALUES ('T-1');", encoding="utf-8")

    with pytest.raises(UnsupportedFormat) as raised:
        load_records(path)

    message = str(raised.value)
    assert "psql" in message and "sqlite3" in message, "the error must say how to proceed"


def test_a_missing_file_says_so_clearly(tmp_path):
    with pytest.raises(UnsupportedFormat, match="no such file"):
        load_records(tmp_path / "nothing.json")


def test_json_that_is_not_records_says_what_is_wrong(tmp_path):
    path = write_json(tmp_path / "tasks.json", {"count": 3, "status": "ok"})

    with pytest.raises(UnsupportedFormat, match="not a list of records"):
        load_records(path)


def test_malformed_json_lines_names_the_line(tmp_path):
    path = tmp_path / "tasks.jsonl"
    path.write_text(json.dumps(ROWS[0]) + "\nnot json at all\n", encoding="utf-8")

    with pytest.raises(UnsupportedFormat, match="line 2"):
        load_records(path)


# --- The field map, which is how the real schema is adapted to ---


def test_the_file_source_renames_export_columns_to_the_internal_names(tmp_path):
    """Phase 0 will find the real column names differ. Correcting that is a mapping,
    not a code change."""
    from src.ingest.extract import FileSource

    export = [
        {
            "id": "T-1",
            "name": "Cairo onboarding",
            "description": "d",
            "status": "closed",
            "created_at": "2026-03-02T09:00:00",
            "updated_at": "2026-03-03T09:00:00",
            "owner": "user_alice",
            "assignee_ids": ["user_alice"],
        }
    ]
    path = write_json(tmp_path / "tasks.json", export)

    source = FileSource(path, field_map={"id": "task_id", "name": "title", "owner": "creator_id"})
    tasks = source.tasks()

    assert tasks[0].task_id == "T-1"
    assert tasks[0].title == "Cairo onboarding"
    assert tasks[0].creator_id == "user_alice"


def test_without_a_field_map_the_records_are_used_as_they_are(tmp_path):
    from src.ingest.extract import FileSource

    path = write_json(
        tmp_path / "tasks.json",
        [
            {
                "task_id": "T-1",
                "title": "t",
                "description": "d",
                "status": "open",
                "created_at": "2026-03-02T09:00:00",
                "updated_at": "2026-03-02T09:00:00",
                "creator_id": "u1",
                "assignee_ids": [],
            }
        ],
    )

    assert FileSource(path).tasks()[0].task_id == "T-1"


def test_the_old_name_still_works(tmp_path):
    """Docs and existing callers refer to JsonFileSource."""
    from src.ingest.extract import FileSource, JsonFileSource

    assert JsonFileSource is FileSource


# --- Assignee coercion. This is privacy-critical: assignee_ids is half the rule. ---


@pytest.mark.parametrize(
    "written,expected",
    [
        (["u1", "u2"], ["u1", "u2"]),  # already a list, from JSON
        ('["u1","u2"]', ["u1", "u2"]),  # JSON inside a spreadsheet cell
        ("u1,u2", ["u1", "u2"]),  # comma joined
        ("u1, u2", ["u1", "u2"]),  # comma with spaces
        ("u1;u2", ["u1", "u2"]),  # semicolon, common in European locales
        ("u1|u2", ["u1", "u2"]),  # pipe
        ("u1", ["u1"]),  # a single assignee, no separator
        ("", []),  # nobody assigned
        (None, []),  # column absent
        ("  ", []),  # whitespace only
        ('["u1", ""]', ["u1"]),  # a stray empty entry
    ],
)
def test_assignees_are_read_however_the_export_wrote_them(written, expected):
    """A spreadsheet cannot hold a list, so this arrives as a string in several
    shapes. Getting it wrong does not raise, it silently produces a filter that shows
    the wrong people the wrong tasks."""
    from src.models import coerce_id_list

    assert coerce_id_list(written) == expected


def test_a_csv_export_ingests_end_to_end_with_a_field_map(tmp_path):
    """The whole chain, from a spreadsheet with unfamiliar column names through to
    labelled content pieces carrying the right permission labels."""
    from src.ingest import pipeline
    from src.ingest.extract import FileSource

    path = tmp_path / "tasks.csv"
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["id", "name", "details", "state", "created", "modified", "owner", "assigned_to"]
        )
        writer.writerow(
            [
                "TSK-1",
                "Cairo onboarding",
                "وصف بالعربي mixed with English",
                "closed",
                "2026-03-02 09:00:00",
                "2026-03-03 09:00:00",
                "user_alice",
                "user_alice;user_carla",
            ]
        )

    source = FileSource(
        path,
        field_map={
            "id": "task_id",
            "name": "title",
            "details": "description",
            "state": "status",
            "created": "created_at",
            "modified": "updated_at",
            "owner": "creator_id",
            "assigned_to": "assignee_ids",
        },
    )

    tasks = source.tasks()
    assert len(tasks) == 1
    assert tasks[0].assignee_ids == ["user_alice", "user_carla"]

    pieces = pipeline.build_pieces_for_task(tasks[0])
    assert pieces[0].creator_id == "user_alice"
    assert pieces[0].assignee_ids == ["user_alice", "user_carla"]
    assert "وصف" in pieces[0].text_for_display


def test_a_task_with_no_description_still_parses():
    """Real exports have empty cells everywhere, and a missing description must not
    stop the task being indexed by its title."""
    from src.models import ExtractedTask

    task = ExtractedTask.model_validate(
        {
            "task_id": "T-1",
            "title": "Has a title but no description",
            "status": "open",
            "created_at": "2026-03-02T09:00:00",
            "updated_at": "2026-03-02T09:00:00",
            "creator_id": "u1",
            "assignee_ids": "u1",
        }
    )
    assert task.description == ""
