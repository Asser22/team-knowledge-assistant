"""Stable piece identifiers.

Generated from the source identifiers rather than randomly, so re-running
ingestion updates existing pieces instead of creating duplicates (Appendix A.3).
"""

from __future__ import annotations

import hashlib
import uuid

_NAMESPACE = uuid.UUID("6f6e1f2a-8b1d-4c5e-9a3b-2d7c4e5f6a7b")


def piece_id(source_type: str, task_id: str, *parts: str) -> str:
    """Deterministic id for a content piece.

    Qdrant point ids must be UUIDs or unsigned integers, so the digest is
    rendered as a UUID string.
    """
    key = "|".join([source_type, task_id, *parts])
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return str(uuid.UUID(digest[:32]))


def parent_ref(source_type: str, task_id: str, group_index: int | None = None) -> str:
    """Identifies the surrounding group, used for parent expansion at retrieval."""
    if group_index is None:
        return f"{source_type}:{task_id}"
    return f"{source_type}:{task_id}:{group_index}"


def stable_namespace_uuid(value: str) -> str:
    return str(uuid.uuid5(_NAMESPACE, value))
