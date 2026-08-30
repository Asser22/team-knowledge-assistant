"""Retrying the language model calls that fail for timing rather than content.

Ollama loads a model on demand and gives up if the load takes too long. On a machine
where the model has to be paged back in, that occasionally exceeds its patience and
the request fails with "timed out waiting for llama-server to start". The next
attempt succeeds, because by then the load has finished.

This was found the expensive way: an evaluation died on question 16 of 55, an hour
in, and produced no results at all.

Errors about the request itself must still fail immediately. Retrying a bad model
name three times only makes the wait longer before the same error.
"""

from __future__ import annotations

import pytest

from src.generate import llm


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    """The backoff is real in production and pointless in a test."""
    monkeypatch.setattr(llm.time, "sleep", lambda seconds: None)


def _failing_then_working(failures: int, error: Exception):
    calls = {"count": 0}

    def call():
        calls["count"] += 1
        if calls["count"] <= failures:
            raise error
        return {"response": "  the answer  "}

    return call, calls


def test_a_load_timeout_is_retried_and_then_succeeds():
    call, calls = _failing_then_working(
        1, RuntimeError("timed out waiting for llama-server to start -  (status code: 500)")
    )

    assert llm._with_retry(call) == {"response": "  the answer  "}
    assert calls["count"] == 2, "the call was not retried"


def test_retrying_gives_up_after_the_last_attempt():
    error = RuntimeError("timed out waiting for llama-server to start")
    calls = {"count": 0}

    def call():
        calls["count"] += 1
        raise error

    with pytest.raises(RuntimeError):
        llm._with_retry(call)

    assert calls["count"] == llm._ATTEMPTS, "gave up too early or retried too often"


@pytest.mark.parametrize(
    "message",
    [
        "timed out waiting for llama-server to start",
        "Connection refused",
        "server loading model",
        "no slots available",
    ],
)
def test_timing_failures_are_recognised(message):
    assert llm._is_transient(RuntimeError(message))


@pytest.mark.parametrize(
    "message",
    [
        "model 'gemma3:99b' not found",
        "invalid options: num_predict must be an integer",
        "context length exceeded",
    ],
)
def test_failures_about_the_request_are_not_retried(message):
    assert not llm._is_transient(RuntimeError(message))

    calls = {"count": 0}

    def call():
        calls["count"] += 1
        raise RuntimeError(message)

    with pytest.raises(RuntimeError):
        llm._with_retry(call)

    assert calls["count"] == 1, "a permanent failure was retried"


def test_a_call_that_works_first_time_is_not_repeated():
    call, calls = _failing_then_working(0, RuntimeError("unused"))

    llm._with_retry(call)

    assert calls["count"] == 1


def test_generate_returns_the_stripped_response_through_the_retry(monkeypatch):
    """The retry wrapper must not change what a successful call returns."""
    attempts = {"count": 0}

    class FakeClient:
        def generate(self, **kwargs):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise RuntimeError("timed out waiting for llama-server to start")
            return {"response": "  an answer with spaces  "}

    monkeypatch.setattr(llm, "_client", lambda: FakeClient())

    assert llm.generate("a question", model="gemma3:4b") == "an answer with spaces"
    assert attempts["count"] == 2


# A bare read timeout. The transient list checked for "timed out waiting", the longer
# phrase Ollama uses when loading a model, so a plain read timeout on an already
# loaded model matched nothing and the first attempt raised. One question in an
# adversarial sweep came back as an exception rather than an answer, on a machine that
# was only busy.


@pytest.mark.parametrize(
    "message",
    [
        "timed out",
        "Read timed out.",
        "timed out waiting for llama-server to start",
        "connection refused",
        "Connection error",
        "no slots available",
    ],
)
def test_these_failures_are_retried(message):
    assert llm._is_transient(RuntimeError(message))


@pytest.mark.parametrize(
    "message",
    ["invalid model name", "context length exceeded", "unexpected token in template"],
)
def test_a_failure_about_content_is_not_retried(message):
    """Retrying these wastes two more attempts and ends in the same place."""
    assert not llm._is_transient(RuntimeError(message))


def test_the_client_waits_long_enough_for_a_loaded_machine():
    """A counting question takes about forty seconds here, almost all of it the model
    writing one statement, and under load that stretches. Asking questions while an
    evaluation ran against the same model produced "timed out" on questions that
    answer correctly in isolation. The default patience is short enough to reach on a
    busy machine; a question that takes three minutes and answers is better than one
    that fails at ninety seconds."""
    from src.generate import llm

    assert llm._PATIENCE_SECONDS >= 180
    client = llm._client()
    assert client is not None
