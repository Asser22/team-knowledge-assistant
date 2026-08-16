"""Reading from the real TaskedIn schema.

The provenance tests here are the important ones. Task commentary reaches the
pipeline through chat_for_tasks, the same door the Firebase export will use, so it
is easy for state reasons and checklist items read out of the SQL database to be
labelled and cited as chat. That would attribute content to an export we do not
have, and present a state reason as something a person said in conversation.
"""

from __future__ import annotations

import sqlite3

import pytest

from src.ingest import pipeline
from src.ingest.taskedin import TaskedInSource

SCHEMA = """
CREATE TABLE TaskGroups (
    Id INTEGER PRIMARY KEY, Title TEXT, Description TEXT, DefinitionOfDone TEXT,
    StartDate TEXT, EndDate TEXT, LastModificationDate TEXT,
    TaskGroupCreatorId INTEGER, TaskGroupChatId TEXT, ProjectId INTEGER, IsDeleted INTEGER
);
CREATE TABLE Tasks (
    Id INTEGER PRIMARY KEY, TaskGroupId INTEGER, AssigneeId INTEGER, TaskStateId INTEGER,
    TaskStateDate TEXT, StateReason TEXT, IsDeleted INTEGER
);
CREATE TABLE TaskStates (Id INTEGER PRIMARY KEY, Title TEXT);
CREATE TABLE TaskGroupReporters (Id INTEGER PRIMARY KEY, TaskGroupId INTEGER,
    ReporterId INTEGER, IsDeleted INTEGER);
CREATE TABLE TaskGroupTodoList (Id INTEGER PRIMARY KEY, TaskGroupId INTEGER,
    TodoText TEXT, CreationDate TEXT, IsDeleted INTEGER);
CREATE TABLE TaskGroupAttachments (Id INTEGER PRIMARY KEY, TaskGroupId INTEGER,
    FileName TEXT, ContentType TEXT, FilePath TEXT, IsDeleted INTEGER);
"""


@pytest.fixture
def database(tmp_path):
    """One task group with a state reason and a checklist item, in Arabic."""
    path = tmp_path / "taskedin.db"
    connection = sqlite3.connect(path)
    connection.executescript(SCHEMA)
    connection.execute(
        "INSERT INTO TaskGroups VALUES (2977, 'بروتوكول كامل للاجهزة', 'تجميع كل المعلومات', "
        "NULL, '2019-06-25 09:00:00', '2019-07-02 09:00:00', '2019-09-04 14:46:00', "
        "4352, NULL, NULL, 0)"
    )
    connection.execute("INSERT INTO TaskStates VALUES (8, 'Rejected')")
    connection.execute(
        "INSERT INTO Tasks VALUES (11, 2977, 4377, 8, '2019-09-04 14:46:00', 'ended', 0)"
    )
    connection.execute(
        "INSERT INTO TaskGroupTodoList VALUES (5, 2977, 'مراجعة الباسوردات', "
        "'2019-06-26 10:00:00', 0)"
    )
    connection.commit()
    connection.close()
    return path


def test_state_reasons_and_checklist_items_are_labelled_as_coming_from_the_database(database):
    messages = TaskedInSource(database).chat_for_tasks(["2977"])["2977"]

    assert {m.source for m in messages} == {"task_db"}, (
        "commentary read from the SQL database must not claim to be the Firebase "
        "chat export, which does not exist yet"
    )


def test_a_citation_for_task_commentary_names_the_database_not_the_chat_export(database):
    source = TaskedInSource(database)
    task = source.tasks()[0]
    pieces = pipeline.build_pieces_for_task(task, source.chat_for_tasks(["2977"])["2977"])

    commentary = [p for p in pieces if p.source_type == "chat"]
    assert commentary, "the state reason and checklist item should produce a piece"
    for piece in commentary:
        assert piece.original_ref.startswith("task_db:"), (
            f"cited as {piece.original_ref!r}, which points at a source we do not have"
        )


def test_commentary_says_in_the_text_what_kind_of_record_it_is(database):
    messages = TaskedInSource(database).chat_for_tasks(["2977"])["2977"]
    texts = " ".join(m.text for m in messages)

    # A reader of the answer must be able to tell these apart from conversation.
    assert "[state changed to Rejected]" in texts
    assert "[checklist item]" in texts


def test_a_chat_message_still_defaults_to_the_firebase_export(database):
    """The default must stay put, or real chat would be mislabelled once it lands."""
    from src.models import ExtractedChatMessage

    message = ExtractedChatMessage(
        message_id="m1", task_id="2977", author_id="4352", text="hi", sent_at="2019-06-25 09:00:00"
    )
    assert message.source == "firebase_chat"


def test_the_state_of_the_work_comes_from_the_most_recent_assignment(database):
    task = TaskedInSource(database).tasks()[0]
    assert task.status == "Rejected"


def test_deleted_task_groups_are_not_read(database):
    connection = sqlite3.connect(database)
    connection.execute("UPDATE TaskGroups SET IsDeleted = 1 WHERE Id = 2977")
    connection.commit()
    connection.close()

    assert TaskedInSource(database).tasks() == []
