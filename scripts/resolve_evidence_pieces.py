"""Fill in the test set's piece-level evidence, so context_precision can be measured.

    python -m scripts.resolve_evidence_pieces --collection taskedin_work
    python -m scripts.resolve_evidence_pieces --collection taskedin_work --write

`context_precision` is the one metric in section 17 that has never been measured. It
needs to know which *pieces* contain the answer, and the test set records evidence per
*task group* — which is the right thing for a person to write down, because that is
what they read. Nobody can reasonably be asked to write out chunk identifiers by hand.

They do not need to. Piece identifiers are derived from the task group during
ingestion and every piece carries its `task_id` in the payload, so the mapping is a
query rather than a judgement. This resolves it and writes `evidence_piece_ids` into
the test set.

## What "relevant" means here, and why the number will look low

A piece counts as relevant when it belongs to a task group the person who wrote the
question read the answer out of. On this corpus that is very close to exact: ingestion
produces 1.11 pieces per task group, so most evidence groups have exactly one piece
and there is nothing to distinguish.

But precision is `relevant retrieved / total retrieved`, and retrieval always returns
`final_pieces` of them — five by default — however many are actually relevant. A
question with one evidence piece therefore has a **ceiling of 0.20**, and a perfect
system scores 0.20 on it. So a low average precision here is arithmetic, not a
diagnosis, and quoting it without the ceiling beside it would be misleading.

`--report` prints the ceiling alongside, which is the only way the figure means
anything.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qdrant_client import QdrantClient, models

from src import config

TESTSET = Path(__file__).resolve().parent.parent / "eval" / "testset.json"


def pieces_for_tasks(client: QdrantClient, collection: str, task_ids: list[str]) -> list[str]:
    """Every piece belonging to any of these task groups, by payload filter.

    Scrolled rather than searched: this is a lookup by an indexed payload field, so no
    vector and no embedding model is involved.
    """
    found: list[str] = []
    for task_id in task_ids:
        offset = None
        while True:
            points, offset = client.scroll(
                collection_name=collection,
                scroll_filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="task_id", match=models.MatchValue(value=str(task_id))
                        )
                    ]
                ),
                limit=256,
                offset=offset,
                with_payload=False,
                with_vectors=False,
            )
            found.extend(str(point.id) for point in points)
            if offset is None:
                break
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collection", default=None, help="Defaults to the configured collection")
    parser.add_argument("--testset", default=str(TESTSET))
    parser.add_argument("--write", action="store_true", help="Write the ids into the test set")
    args = parser.parse_args()

    collection = args.collection or config.get("qdrant", "collection")
    client = QdrantClient(url=config.get("qdrant", "url"))

    path = Path(args.testset)
    raw = json.loads(path.read_text(encoding="utf-8"))
    questions = raw["questions"] if isinstance(raw, dict) else raw

    resolved = 0
    missing: list[str] = []
    for entry in questions:
        task_ids = entry.get("evidence_task_ids") or []
        if not task_ids:
            continue
        piece_ids = pieces_for_tasks(client, collection, task_ids)
        if not piece_ids:
            # The evidence task is not in this collection. Expected when resolving
            # against a slice that does not contain it, and worth naming rather than
            # silently writing an empty list that would score precision 0.
            missing.append(f"{entry['id']} (tasks {','.join(task_ids)})")
            continue
        entry["evidence_piece_ids"] = piece_ids
        resolved += 1

    print(f"collection: {collection}")
    print(f"resolved piece evidence for {resolved} of {len(questions)} questions")
    if missing:
        print(f"no pieces found for {len(missing)}, whose evidence is not in this collection:")
        for item in missing[:10]:
            print(f"  {item}")

    counts = [
        len(q.get("evidence_piece_ids") or []) for q in questions if q.get("evidence_piece_ids")
    ]
    if counts:
        print(
            f"pieces per question: min {min(counts)}, max {max(counts)}, mean {sum(counts) / len(counts):.2f}"
        )
        final_pieces = config.get("retrieval", "final_pieces", default=5)
        ceiling = sum(min(c, final_pieces) / final_pieces for c in counts) / len(counts)
        print(f"precision ceiling at final_pieces={final_pieces}: {ceiling:.2f}")
        print("  A perfect system scores that, not 1.00. Quote it beside any precision figure.")

    if args.write:
        path.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"written to {path}")
    else:
        print("nothing written; pass --write")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
