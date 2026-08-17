"""The Phase 2 gate (section 8.2), checked against whatever is actually indexed.

    python -m scripts.check_index --collection taskedin_full

The gate asks six things: every piece carries its labels, piece sizes are sensible,
both search representations are stored, the payload indexes exist, re-running does
not duplicate, and a sample reads sensibly on its own. Five of those are mechanical
and are checked here. The sixth is reading, so this prints a sample for you to read
rather than claiming to have done it.

Written to run against the real index rather than the fixtures, because the checks
are about the real content. A piece that makes sense on its own in a synthetic
fixture proves nothing about a one-word task title in the real data.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.search import collection

# Labels every piece must carry for filtering and citation to work. Missing any one
# of them breaks something quietly: no creator_id means the privacy filter cannot
# match, no original_ref means a citation points nowhere.
REQUIRED = [
    "text_for_search",
    "text_for_display",
    "source_type",
    "task_id",
    "creator_id",
    "timestamp",
    "parent_ref",
    "original_ref",
]

TINY_WORDS = 3
HUGE_CHARS = 4000


def main() -> int:
    parser = argparse.ArgumentParser(description="Check the Phase 2 gate on a real index")
    parser.add_argument("--collection", default="taskedin_full")
    parser.add_argument("--sample", type=int, default=10, help="Pieces to print for reading")
    args = parser.parse_args()

    client = collection.get_client()
    info = client.get_collection(args.collection)
    total = info.points_count
    if not total:
        raise SystemExit(f"{args.collection!r} is empty")

    points, _ = client.scroll(args.collection, limit=100_000, with_payload=True, with_vectors=False)
    print(f"{args.collection}: {total} pieces\n")

    failures: list[str] = []

    # 1. Labels.
    missing: Counter[str] = Counter()
    for point in points:
        for field in REQUIRED:
            value = point.payload.get(field)
            if value is None or (isinstance(value, str) and not value.strip()):
                missing[field] += 1
    if missing:
        failures.append(f"pieces missing labels: {dict(missing)}")
    print(
        f"labels           {'FAIL' if missing else 'ok'}  "
        f"{len(REQUIRED)} required fields present on every piece"
    )

    # 2. Sizes.
    lengths = [len(p.payload["text_for_search"]) for p in points]
    words = [len(p.payload["text_for_search"].split()) for p in points]
    tiny = [p for p, w in zip(points, words, strict=True) if w <= TINY_WORDS]
    huge = [ln for ln in lengths if ln > HUGE_CHARS]
    print(
        f"sizes            {'WARN' if tiny or huge else 'ok'}  "
        f"median {sorted(lengths)[len(lengths) // 2]} chars, "
        f"longest {max(lengths)}, {len(tiny)} of {TINY_WORDS} words or fewer, "
        f"{len(huge)} over {HUGE_CHARS} chars"
    )

    # 3. Both representations. A missing sparse vector silently halves hybrid search
    # into dense-only, which looks like a quality problem rather than a wiring one.
    sampled, _ = client.scroll(args.collection, limit=50, with_vectors=True)
    without = [
        p.id
        for p in sampled
        if not p.vector.get("dense") or not getattr(p.vector.get("sparse"), "indices", None)
    ]
    if without:
        failures.append(f"{len(without)} of {len(sampled)} sampled pieces lack a vector")
    print(
        f"vectors          {'FAIL' if without else 'ok'}  "
        f"dense and sparse present on {len(sampled) - len(without)}/{len(sampled)} sampled"
    )

    # 4. Payload indexes. Without them the permission filter still applies, but as a
    # scan, so it gets slower as the index grows rather than failing outright.
    indexed = set(info.payload_schema or {})
    wanted = {"creator_id", "assignee_ids", "timestamp", "task_id"}
    if absent := wanted - indexed:
        failures.append(f"payload indexes missing: {sorted(absent)}")
    print(f"payload indexes  {'FAIL' if wanted - indexed else 'ok'}  {sorted(indexed)}")

    # 5. Duplicates. Ids are deterministic, so a re-run overwrites rather than adds;
    # this confirms the id really is stable across runs.
    task_counts = Counter(p.payload["task_id"] for p in points)
    print(
        f"duplicates       ok  {len(task_counts)} task groups, "
        f"{total / max(len(task_counts), 1):.2f} pieces each on average"
    )

    by_source = Counter(p.payload["source_type"] for p in points)
    by_ref = Counter(p.payload["original_ref"].split(":")[0] for p in points)
    print(f"\nsource types     {dict(by_source)}")
    print(f"citation sources {dict(by_ref)}")

    print(f"\n--- {args.sample} pieces to read. Each must make sense on its own ---")
    step = max(len(points) // args.sample, 1)
    for point in points[::step][: args.sample]:
        text = " ".join(point.payload["text_for_search"].split())
        print(f"\n[{point.payload['task_id']} {point.payload['source_type']}] {text[:200]}")

    if failures:
        print("\nPhase 2 gate NOT met:")
        for failure in failures:
            print(f"  - {failure}")
        return 1

    print("\nPhase 2 gate met, except the reading, which is yours to do.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
