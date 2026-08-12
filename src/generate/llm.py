"""Language model client. The model runs on our own hardware via Ollama.

No company data is ever sent to an external service (design doc 11.1, Rule 5).
"""

from __future__ import annotations

import json
import os
from functools import lru_cache

import ollama

from src import config


@lru_cache(maxsize=1)
def _client() -> ollama.Client:
    return ollama.Client(host=os.environ.get("OLLAMA_HOST", "http://localhost:11434"))


def generate(
    prompt: str,
    model: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> str:
    model = model or config.get("models", "generation")
    response = _client().generate(
        model=model,
        prompt=prompt,
        options={
            "temperature": (
                temperature
                if temperature is not None
                else config.get("generation", "temperature", default=0.1)
            ),
            "num_predict": max_tokens or config.get("generation", "max_tokens", default=800),
            "seed": _seed(),
        },
    )
    return response["response"].strip()


def generate_json(prompt: str, model: str | None = None) -> dict:
    """Generation constrained to JSON, used by the router and verification pass."""
    model = model or config.get("models", "judge")
    response = _client().generate(
        model=model,
        prompt=prompt,
        format="json",
        options={"temperature": 0.0, "seed": _seed()},
    )
    try:
        return json.loads(response["response"])
    except json.JSONDecodeError:
        return {}


def _seed() -> int:
    """Fixed sampling seed, so an evaluation re-run gives the same answers.

    Definition of done 19.5 requires evaluation to produce consistent results.
    A low temperature narrows the variation but does not remove it; without a
    fixed seed, two runs of the same test set differ slightly and a small
    measured change cannot be told apart from noise.
    """
    return config.get("generation", "seed", default=42)


def available_models() -> list[str]:
    try:
        return [m.model for m in _client().list().models]
    except Exception:
        return []


def is_available() -> bool:
    return bool(available_models())
