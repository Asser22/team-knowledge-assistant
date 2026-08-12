"""Unit tests for identifier generation, Appendix F.2."""

from __future__ import annotations

from src.ingest import ids, pipeline


def test_the_same_source_record_always_produces_the_same_piece_id():
    first = ids.piece_id("chat", "T-1001", "m1", "m2", "m3")
    second = ids.piece_id("chat", "T-1001", "m1", "m2", "m3")
    assert first == second


def test_two_different_records_never_produce_the_same_piece_id():
    generated = {
        ids.piece_id("chat", "T-1001", "m1"),
        ids.piece_id("chat", "T-1001", "m2"),
        ids.piece_id("chat", "T-1002", "m1"),
        ids.piece_id("task", "T-1001", "0"),
        ids.piece_id("task", "T-1001", "1"),
    }
    assert len(generated) == 5


def test_piece_id_is_a_valid_uuid_string():
    import uuid

    value = ids.piece_id("task", "T-1001", "0")
    assert str(uuid.UUID(value)) == value


def test_message_order_affects_the_id():
    # A different grouping of messages is a different piece, even on the same task.
    assert ids.piece_id("chat", "T-1", "m1", "m2") != ids.piece_id("chat", "T-1", "m2", "m1")


def test_rebuilding_pieces_from_the_same_task_reproduces_the_same_ids(sample_task, fixture_chat):
    first = pipeline.build_task_pieces(sample_task)
    second = pipeline.build_task_pieces(sample_task)
    assert [p.piece_id for p in first] == [p.piece_id for p in second]


def test_parent_ref_identifies_the_surrounding_group():
    assert ids.parent_ref("task", "T-1") == "task:T-1"
    assert ids.parent_ref("chat", "T-1", 0) == "chat:T-1:0"
    assert ids.parent_ref("chat", "T-1", 3) == "chat:T-1:3"


def test_fixture_pieces_have_unique_ids(fixture_tasks, fixture_chat):
    pieces = []
    for task in fixture_tasks:
        pieces.extend(pipeline.build_pieces_for_task(task, fixture_chat.get(task.task_id, [])))

    piece_ids = [p.piece_id for p in pieces]
    assert len(piece_ids) == len(set(piece_ids))
