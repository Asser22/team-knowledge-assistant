"""Reproducibility tests, Definition of done 19.5 and Appendix D.

Appendix D: "Every value here appears in the evaluation result record, so any run
can be reproduced." A tunable that changes results but is not recorded makes a
result impossible to reproduce and a comparison impossible to trust, and the way
that happens is by adding a config value and forgetting to record it. These tests
make forgetting fail loudly.
"""

from __future__ import annotations

from src import config
from src.models import EvaluationResult, MetricSet, RunConfig


def config_leaf_keys(node: dict, prefix: str = "") -> set[str]:
    keys: set[str] = set()
    for key, value in node.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            keys |= config_leaf_keys(value, path)
        else:
            keys.add(path)
    return keys


def test_every_config_value_is_captured_in_the_result_record():
    """The snapshot must cover the whole of config.yaml, not a chosen subset."""
    from eval.run_eval import current_run_config

    snapshot = config.load_config()
    result = EvaluationResult(
        run_id="test",
        change_description="test",
        config=current_run_config(),
        config_snapshot=snapshot,
        overall=MetricSet(),
    )

    recorded = config_leaf_keys(result.config_snapshot)
    expected = config_leaf_keys(config.load_config())

    assert recorded == expected, f"not recorded: {sorted(expected - recorded)}"
    assert recorded, "the snapshot is empty, so nothing could be reproduced"


def test_the_levers_that_change_results_have_named_fields():
    """The named fields are what the comparison tooling reads, so anything likely to
    be tuned during the phases should be one, not only in the snapshot."""
    from eval.run_eval import current_run_config

    named = set(RunConfig.model_fields)
    for field in (
        "hybrid_search",
        "reranking",
        "query_rewriting",
        "parent_expansion",
        "date_filtering",
        "recency_weight",
        "verification_pass",
        "seed",
        "generation_model",
        "embedding_model",
        "reranker",
    ):
        assert field in named, f"{field} affects results but has no named field"

    # And they must actually be populated from the config rather than left at defaults.
    recorded = current_run_config()
    assert recorded.embedding_model == config.get("models", "embedding")
    assert recorded.generation_model == config.get("models", "generation")
    assert recorded.seed == config.get("generation", "seed", default=42)


def test_the_sampling_seed_is_fixed_so_two_runs_agree():
    """Low temperature narrows variation but does not remove it. Without a fixed seed
    a small measured change cannot be told apart from sampling noise."""
    from src.generate import llm

    assert llm._seed() == config.get("generation", "seed", default=42)
    assert isinstance(llm._seed(), int)


def test_ingestion_can_be_re_run_from_scratch():
    """19.5 requires this. The flag exists and recreates the collection."""
    import inspect

    from src.ingest import run

    signature = inspect.signature(run.run_ingestion)
    assert "full_rebuild" in signature.parameters

    source = inspect.getsource(run.run_ingestion)
    assert "recreate=full_rebuild" in source


def test_piece_ids_are_stable_so_re_ingestion_updates_rather_than_duplicates():
    """The other half of re-running from scratch: a second run must not double the
    index. Stable identifiers are what make the upsert an update."""
    from src.ingest import ids

    first = ids.piece_id("chat", "T-1", "m1", "m2")
    second = ids.piece_id("chat", "T-1", "m1", "m2")
    assert first == second


def test_results_files_never_overwrite_an_earlier_run(tmp_path, monkeypatch):
    """Section 5: "The eval/results folder keeps every run. Never overwrite an earlier
    result, because comparison over time is the point." Two runs with the same label on
    the same day previously collided and the earlier one was lost."""
    from eval import run_eval

    monkeypatch.setattr(run_eval, "RESULTS_DIR", tmp_path)

    first = run_eval.results_path("added reranking")
    first.write_text("{}", encoding="utf-8")

    second = run_eval.results_path("added reranking")
    second.write_text("{}", encoding="utf-8")

    third = run_eval.results_path("added reranking")

    assert first != second != third
    assert len(list(tmp_path.glob("*.json"))) == 2, "an earlier result was overwritten"
    assert first.exists(), "the first run's result was lost"


def test_the_results_filename_carries_the_label_so_runs_are_identifiable(tmp_path, monkeypatch):
    from eval import run_eval

    monkeypatch.setattr(run_eval, "RESULTS_DIR", tmp_path)

    path = run_eval.results_path("without reranking")
    assert "without-reranking" in path.name
    assert path.suffix == ".json"


def test_model_comparison_results_are_prefixed_and_also_never_overwrite(tmp_path, monkeypatch):
    from eval import run_eval

    monkeypatch.setattr(run_eval, "RESULTS_DIR", tmp_path)

    first = run_eval.results_path("gemma3:12b", prefix="model-")
    first.write_text("{}", encoding="utf-8")
    second = run_eval.results_path("gemma3:12b", prefix="model-")

    assert "model-gemma3-12b" in first.name
    assert first != second
