"""Downloads the embedding and re-ranking models ahead of first use.

    python -m scripts.download_models

The language model is pulled separately with Ollama:

    ollama pull gemma3:12b
"""

from __future__ import annotations

import sys

from huggingface_hub import snapshot_download

from src import config


def main() -> int:
    for label, repo in (
        ("embedding", config.get("models", "embedding")),
        ("reranker", config.get("models", "reranker")),
    ):
        print(f"downloading {label} model: {repo}")
        path = snapshot_download(repo_id=repo)
        print(f"  ready at {path}")

    print("\nverifying the models load and handle Arabic")
    from src.search import embedder

    arabic = embedder.embed_one("العميل طلب تأجيل التسليم أسبوع")
    english = embedder.embed_one("the client asked to delay delivery by one week")

    print(f"  dense dimension: {len(arabic.dense)}")
    print(f"  sparse terms, Arabic: {len(arabic.sparse)}, English: {len(english.sparse)}")

    scores = embedder.rerank(
        "why was the delivery delayed?",
        [
            "العميل طلب تأجيل التسليم أسبوع",
            "the office coffee machine is broken",
        ],
    )
    print(f"  reranker scores, relevant vs irrelevant: {scores}")

    if len(arabic.dense) != 1024:
        print(f"unexpected dense dimension {len(arabic.dense)}, expected 1024", file=sys.stderr)
        return 1
    if scores[0] <= scores[1]:
        print("reranker scored the irrelevant passage higher; check the model", file=sys.stderr)
        return 1

    print("\nmodels are ready")
    return 0


if __name__ == "__main__":
    sys.exit(main())
