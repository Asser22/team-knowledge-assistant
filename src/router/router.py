"""The router, design doc section 5 and Phase 6 Step 2.

Decides whether a question is answered by searching text, by a database query, or
by both. Every routing decision is logged.

Some questions look like search questions but are really database questions. For
example "what is the status of this task" and "list my open tasks" are both
answered better by a query than by searching text.
"""

from __future__ import annotations

import re
from typing import Literal

from src.generate import llm, prompts

Route = Literal["search", "counting", "both"]

VALID_ROUTES: set[str] = {"search", "counting", "both"}

# Checked before asking the model. These patterns are unambiguous, and answering
# them without a model call is faster and cannot be misclassified.
_COUNTING_PATTERNS = [
    re.compile(r"\bhow many\b", re.IGNORECASE),
    re.compile(r"\bhow much\b", re.IGNORECASE),
    re.compile(r"\bhow often\b", re.IGNORECASE),
    re.compile(r"\b(count|total|number of|average)\b", re.IGNORECASE),
    re.compile(r"\blist (my|all|the)\b", re.IGNORECASE),
    re.compile(r"كام\b"),
    re.compile(r"\bعدد\b"),
    re.compile(r"\bاجمالي|إجمالي\b"),
    re.compile(r"\bمتوسط\b"),
]

_EXPLANATION_PATTERNS = [
    re.compile(r"\bwhy\b", re.IGNORECASE),
    re.compile(r"\bwhat (were|was) the reason", re.IGNORECASE),
    re.compile(r"\bexplain\b", re.IGNORECASE),
    re.compile(r"\bليه\b"),
    re.compile(r"\bسبب|أسباب|اسباب\b"),
]


def route(question: str, use_model: bool = True) -> Route:
    """Classify the question. Falls back to search when the model is unavailable.

    Search is the safe fallback: it returns cited records rather than a number,
    so a misroute produces a less direct answer rather than a wrong figure.
    """
    counting_signal = any(p.search(question) for p in _COUNTING_PATTERNS)
    explanation_signal = any(p.search(question) for p in _EXPLANATION_PATTERNS)

    if counting_signal and explanation_signal:
        return "both"
    if counting_signal:
        return "counting"

    if not use_model:
        return "search"

    try:
        answer = llm.generate(
            prompts.ROUTER.format(question=question),
            temperature=0.0,
            max_tokens=10,
        )
    except Exception:
        return "search"

    decision = answer.strip().lower().split()[0] if answer.strip() else ""
    decision = decision.strip(".,:;\"'")
    return decision if decision in VALID_ROUTES else "search"  # type: ignore[return-value]
