"""Loads config.yaml. Every tunable value lives there, not in code."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.yaml"


@lru_cache(maxsize=1)
def load_config(path: str | Path | None = None) -> dict[str, Any]:
    config_path = Path(path) if path else CONFIG_PATH
    with open(config_path, encoding="utf-8") as f:
        config = yaml.safe_load(f)

    # Service URLs may be overridden by environment without editing the file,
    # so the same config works locally and on the TaskedIn server.
    if url := os.environ.get("QDRANT_URL"):
        config["qdrant"]["url"] = url
    # The collection too. config.yaml names the one the server builds; locally the
    # data sits in a demonstration or partial collection, and pointing the API at it
    # should not mean editing the file that records what the server runs. Without
    # this the API answers every question from an empty index and says it found
    # nothing, which looks like a broken system rather than a misconfigured one.
    if name := os.environ.get("QDRANT_COLLECTION"):
        config["qdrant"]["collection"] = name
    # The models, for the same reason. config.yaml names what the server runs; a
    # machine that cannot hold that model needs to run a smaller one without
    # rewriting the record of what the server uses. TASKEDIN_MODEL moves generation,
    # SQL writing and judging together, which is what you want when the reason is
    # memory rather than a deliberate comparison.
    if model := os.environ.get("TASKEDIN_MODEL"):
        for role in ("generation", "sql_generation", "judge"):
            config["models"][role] = model
    return config


# Values set for this process only, keyed by their path: ("models", "generation").
# Kept separate from the loaded file so config.yaml stays the record of what the
# server runs, and an override is always visible as an override.
_overrides: dict[tuple[str, ...], Any] = {}


def override(path: str, value: Any) -> None:
    """Override one setting for this process, given as a dotted path.

        override("models.generation", "gemma3:4b")
        override("retrieval.use_reranking", False)

    Phase 5 measures each retrieval technique on its own, and Phase 8 compares two
    models under otherwise identical conditions. Both need settings changed per run
    rather than per edit, so a run cannot be attributed to a config.yaml that has
    since moved on. Overrides are recorded in the run's config snapshot.
    """
    _overrides[tuple(path.split("."))] = value


def active_overrides() -> dict[str, Any]:
    """What has been overridden, for recording alongside a run's results."""
    return {".".join(path): value for path, value in _overrides.items()}


def clear_overrides() -> None:
    _overrides.clear()


def get(*keys: str, default: Any = None) -> Any:
    if keys in _overrides:
        return _overrides[keys]

    node: Any = load_config()
    for key in keys:
        if not isinstance(node, dict) or key not in node:
            return default
        node = node[key]
    return node
