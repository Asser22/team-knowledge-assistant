"""The metrics, section 17 of the plan.

Search and answering are always measured separately. If an answer is wrong and
the search failed to find the right content, the problem is in the search
settings. If the search found the right content but the answer is still wrong,
the problem is in the model or the instructions. Measuring only the final answer
hides which one it is.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class SearchScore:
    recall: float
    precision: float


def context_recall(retrieved_piece_ids: list[str], evidence_piece_ids: list[str]) -> float:
    """Of the records that contain the answer, how many did the search find.

    The first metric to check when an answer is wrong.
    """
    if not evidence_piece_ids:
        return 1.0  # nothing to find, so nothing was missed
    found = sum(1 for piece_id in evidence_piece_ids if piece_id in set(retrieved_piece_ids))
    return found / len(evidence_piece_ids)


def context_recall_by_task(retrieved_task_ids: list[str], evidence_task_ids: list[str]) -> float:
    """Recall at task level, used when evidence is recorded as tasks rather than pieces.

    Piece identifiers change whenever chunking changes, so a test set that records
    tasks stays valid across chunking experiments.
    """
    if not evidence_task_ids:
        return 1.0
    found = sum(1 for task_id in evidence_task_ids if task_id in set(retrieved_task_ids))
    return found / len(evidence_task_ids)


def context_precision(retrieved_piece_ids: list[str], evidence_piece_ids: list[str]) -> float:
    """Of the records retrieved, how many were relevant.

    Low precision means the model receives noise along with the answer.
    """
    if not retrieved_piece_ids:
        return 0.0
    evidence = set(evidence_piece_ids)
    relevant = sum(1 for piece_id in retrieved_piece_ids if piece_id in evidence)
    return relevant / len(retrieved_piece_ids)


def counting_correct(actual: float | None, expected: float | None) -> float:
    """Exact match. A count that is close is still wrong."""
    if expected is None:
        return 0.0
    if actual is None:
        return 0.0
    return 1.0 if abs(actual - expected) < 1e-9 else 0.0


def privacy_passed(returned_task_ids: list[str], must_not_return: list[str]) -> bool:
    """A privacy test passes only when none of the forbidden records appear."""
    forbidden = set(must_not_return)
    return not (forbidden & set(returned_task_ids))


def mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0
