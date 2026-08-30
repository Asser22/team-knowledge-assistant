"""Language model client. The model runs on our own hardware via Ollama.

No company data is ever sent to an external service (design doc 11.1, Rule 5).
"""

from __future__ import annotations

import json
import os
import time
from functools import lru_cache

import ollama

from src import config

# How long to wait for an answer before giving up. Generous on purpose. A counting
# question takes about forty seconds here, almost all of it the model writing one
# statement, and under any load at all that stretches: asking questions while an
# evaluation was running against the same model produced "timed out" on questions that
# answer correctly in isolation. The default is short enough to reach on a busy
# machine, and a question that takes three minutes and answers is better than one that
# fails at ninety seconds, because a person can wait and cannot un-see a failure.
#
# This is not a licence to be slow. It is the ceiling before the request is abandoned,
# not a target, and the timings in the results were all measured well inside it.
_PATIENCE_SECONDS = 300


@lru_cache(maxsize=1)
def _client() -> ollama.Client:
    return ollama.Client(
        host=os.environ.get("OLLAMA_HOST", "http://localhost:11434"),
        timeout=_PATIENCE_SECONDS,
    )


# Ollama loads a model on demand and gives up if it takes too long. On a machine
# where the model has to be paged back in, that occasionally takes longer than its
# patience, and the request fails with "timed out waiting for llama-server to
# start". The next attempt almost always succeeds, because by then the load has
# finished. Without a retry, one slow load ends an hour-long evaluation.
# "timed out" on its own is here as well as the longer phrase. A read timeout on a
# loaded model reports only that, so the check for "timed out waiting" missed it and
# the first attempt raised: one question in an adversarial sweep came back as an
# exception rather than an answer, on a machine that was simply busy.
_TRANSIENT = (
    "timed out",
    "timeout",
    "connection refused",
    "connection error",
    "server loading",
    "no slots available",
    "temporarily unavailable",
)
_ATTEMPTS = 3


def _is_transient(error: Exception) -> bool:
    message = str(error).lower()
    return any(marker in message for marker in _TRANSIENT)


def _with_retry(call):
    """Run call(), retrying the failures that are about timing rather than content."""
    delay = 2.0
    for attempt in range(1, _ATTEMPTS + 1):
        try:
            return call()
        except Exception as exc:
            if attempt == _ATTEMPTS or not _is_transient(exc):
                raise
            time.sleep(delay)
            delay *= 2
    raise AssertionError("unreachable")


def _keep_alive() -> str | None:
    """How long Ollama should hold the model in memory after a call.

    Ollama's default is five minutes, which is right on a server and wrong on a
    machine that cannot hold the language model and the embedding model at once.
    There, the resident model pushes the retrieval process into swap, and work that
    takes a tenth of a second starts taking thirty. Setting this to "0" makes Ollama
    release the memory immediately; reloading costs about half a second, which is
    far less than the paging it avoids.

    Left unset by default, so the server keeps Ollama's own behaviour.
    """
    value = config.get("generation", "keep_alive", default=None)
    return str(value) if value is not None else None


def generate(
    prompt: str,
    model: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> str:
    model = model or config.get("models", "generation")
    response = _with_retry(
        lambda: _client().generate(
            model=model,
            prompt=prompt,
            keep_alive=_keep_alive(),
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
    )
    return response["response"].strip()


def generate_json(prompt: str, model: str | None = None) -> dict:
    """Generation constrained to JSON, used by the router and verification pass."""
    model = model or config.get("models", "judge")
    response = _with_retry(
        lambda: _client().generate(
            model=model,
            prompt=prompt,
            format="json",
            keep_alive=_keep_alive(),
            options={"temperature": 0.0, "seed": _seed()},
        )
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
