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
    return config


def get(*keys: str, default: Any = None) -> Any:
    node: Any = load_config()
    for key in keys:
        if not isinstance(node, dict) or key not in node:
            return default
        node = node[key]
    return node
