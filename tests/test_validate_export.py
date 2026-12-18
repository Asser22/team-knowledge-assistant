import json

import pytest

from scripts.validate_export import ExportError, validate


def test_fixture_export(fixture_paths):
    assert validate(*fixture_paths) == tuple(len(json.loads(p.read_text())) for p in fixture_paths)


def test_duplicate_task(fixture_paths, tmp_path):
    first = json.loads(fixture_paths[0].read_text())[0]
    tasks = tmp_path / "tasks.json"
    tasks.write_text(json.dumps([first, first]))
    with pytest.raises(ExportError, match="duplicate task ID"):
        validate(tasks)


def test_unknown_task(fixture_paths, tmp_path):
    first = json.loads(fixture_paths[1].read_text())[0]
    chat = tmp_path / "chat.json"
    chat.write_text(json.dumps([dict(first, task_id="unknown")]))
    with pytest.raises(ExportError, match="unknown parent"):
        validate(fixture_paths[0], chat)


@pytest.mark.parametrize("rows", [[], {}, [None], [{"description": "confidential"}]])
def test_invalid_input_never_echoes_content(rows, tmp_path):
    tasks = tmp_path / "tasks.json"
    tasks.write_text(json.dumps(rows))
    with pytest.raises(ExportError) as exc:
        validate(tasks)
    assert "confidential" not in str(exc.value)
