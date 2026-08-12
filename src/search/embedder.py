"""BGE-M3 embedding and BGE-reranker-v2-m3 re-ranking.

BGE-M3 was chosen because it scored highest on Arabic in published tests and
produces both dense and sparse representations at once, which gives combined
meaning and keyword search without a second system (design doc 9.3).

Models are loaded lazily so the ingestion and API processes only pay the load
cost when they actually embed something, and so tests that do not need the
models can run without them.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from src import config


@dataclass
class EmbeddedText:
    dense: list[float]
    sparse: dict[int, float]


@lru_cache(maxsize=1)
def _bge_m3():
    from FlagEmbedding import BGEM3FlagModel

    return BGEM3FlagModel(config.get("models", "embedding"), use_fp16=False)


@lru_cache(maxsize=1)
def _reranker():
    """The re-ranker is loaded through sentence-transformers rather than
    FlagEmbedding. Both are allowed by the plan; FlagEmbedding's FlagReranker
    calls a tokeniser method that transformers 5 removed, so it fails to load."""
    from sentence_transformers import CrossEncoder

    return CrossEncoder(config.get("models", "reranker"))


def embed(texts: list[str]) -> list[EmbeddedText]:
    """Embed a batch, returning both representations per text."""
    if not texts:
        return []

    output = _bge_m3().encode(
        texts,
        return_dense=True,
        return_sparse=True,
        return_colbert_vecs=False,
    )

    results: list[EmbeddedText] = []
    for dense, sparse in zip(output["dense_vecs"], output["lexical_weights"], strict=True):
        results.append(
            EmbeddedText(
                dense=[float(x) for x in dense],
                sparse={int(token): float(weight) for token, weight in sparse.items()},
            )
        )
    return results


def embed_one(text: str) -> EmbeddedText:
    return embed([text])[0]


def rerank(query: str, passages: list[str]) -> list[float]:
    """Score each passage against the query with the cross-encoder.

    More accurate than the initial search but slower, which is affordable
    because it only runs on the candidate set (design doc 9.6 step 4).
    """
    if not passages:
        return []
    scores = _reranker().predict([(query, passage) for passage in passages])
    return [float(score) for score in scores]


def warm_up() -> None:
    """Force both models to load, used by setup verification."""
    embed_one("warm up")
    rerank("warm up", ["warm up"])
