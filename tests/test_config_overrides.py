"""Per-run configuration overrides.

Phase 5 measures one retrieval technique at a time and Phase 8 compares two models
under otherwise identical conditions. Both need settings changed per run rather than
by editing config.yaml, so that a recorded result cannot be attributed to a file that
has since moved on.

The type parsing is the part worth pinning. A switch turned off on the command line
that arrives as the string "false" is truthy, so the run measures the technique on
while its label says off, and the number is wrong in a way nothing reveals.
"""

from __future__ import annotations

import pytest

from eval.run_eval import _parse_setting
from src import config


@pytest.fixture(autouse=True)
def _no_leaking_overrides():
    """Overrides are process-wide, so a test that sets one must not affect the next."""
    config.clear_overrides()
    yield
    config.clear_overrides()


def test_an_override_replaces_the_configured_value():
    assert config.get("models", "generation") != "gemma3:4b"
    config.override("models.generation", "gemma3:4b")
    assert config.get("models", "generation") == "gemma3:4b"


def test_settings_that_were_not_overridden_are_untouched():
    before = config.get("models", "embedding")
    config.override("models.generation", "gemma3:4b")
    assert config.get("models", "embedding") == before


def test_clearing_restores_the_configured_value():
    original = config.get("models", "generation")
    config.override("models.generation", "gemma3:4b")
    config.clear_overrides()
    assert config.get("models", "generation") == original


def test_an_override_can_turn_a_switch_off():
    config.override("retrieval.use_reranking", False)
    assert config.get("retrieval", "use_reranking") is False


def test_an_override_is_reported_for_the_results_file():
    config.override("retrieval.use_reranking", False)
    config.override("models.generation", "gemma3:4b")
    assert config.active_overrides() == {
        "retrieval.use_reranking": False,
        "models.generation": "gemma3:4b",
    }


def test_a_default_still_applies_to_a_key_that_does_not_exist():
    assert config.get("retrieval", "no_such_setting", default=7) == 7


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("false", False),
        ("False", False),
        ("off", False),
        ("no", False),
        ("true", True),
        ("on", True),
        ("null", None),
        ("20", 20),
        ("0.15", 0.15),
        ("gemma3:4b", "gemma3:4b"),
    ],
)
def test_a_setting_is_read_as_the_type_it_looks_like(raw, expected):
    assert _parse_setting(raw) == expected


def test_a_switch_turned_off_is_a_boolean_not_a_truthy_string():
    """The bug this guards: "false" as a string is truthy."""
    assert _parse_setting("false") is False
    assert bool(_parse_setting("false")) is False


# --- Environment overrides for the service settings ---


def test_the_collection_can_be_set_from_the_environment(monkeypatch):
    """config.yaml names the collection the server builds. Local data usually sits
    in another one, and pointing the API at it must not mean editing that file.

    Without this the API searches an empty collection and answers every question
    with "I found nothing", which looks like a broken system rather than a
    misconfigured one.
    """
    monkeypatch.setenv("QDRANT_COLLECTION", "taskedin_poc")
    config.load_config.cache_clear()

    assert config.get("qdrant", "collection") == "taskedin_poc"

    config.load_config.cache_clear()


def test_without_the_variable_the_configured_collection_is_used(monkeypatch):
    """The point is that config.yaml decides, not that it says any particular name.

    This used to pin the literal string, and the string it pinned was one nothing ever
    built: every ingestion command and both experiment queues pass --collection
    explicitly, so a configured name that matched no collection stayed invisible until
    the API was started against real data and reported an empty index. A test that
    asserts the value in the file cannot catch that — it only agrees with the file.
    """
    monkeypatch.delenv("QDRANT_COLLECTION", raising=False)
    config.load_config.cache_clear()

    configured = config.get("qdrant", "collection")
    assert configured, "a collection must be configured"
    assert configured == config.load_config()["qdrant"]["collection"]

    config.load_config.cache_clear()
