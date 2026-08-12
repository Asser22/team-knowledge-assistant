"""Generates a test set skeleton to fill in during Phase 1.

    python -m scripts.build_testset_skeleton --tasks data/tasks.json --chat data/chat.json

Phase 1 requires 50 to 100 real questions with verified answers. Writing the
questions is human work: they must be questions a real employee would ask, about
content you have actually read. What this script does is the mechanical part
around that:

  - picks the two identities with the largest set of tasks and no overlap, which
    is what the privacy tests need
  - reserves the right number of slots per category to match the composition in
    section 7.1
  - pre-fills the asking identity, the evidence task id, and for privacy questions
    the tasks that must not be returned
  - prints the tasks and threads to read, so questions are written from real content

Every entry it writes has a placeholder question and answer that you replace.
Nothing is verified until a human fills it in; validate_testset.py enforces that.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.ingest.extract import JsonFileSource
from src.models import ExtractedChatMessage, ExtractedTask

# Section 7.1 composition, as counts out of the target total.
COMPOSITION = [
    ("search", "ar", 0.30),
    ("search", "en", 0.15),
    ("search", "mixed", 0.15),
    ("counting", "ar", 0.15),
    ("time", "mixed", 0.10),
    ("privacy", "ar", 0.10),
    ("unanswerable", "en", 0.05),
]

PLACEHOLDER = "TODO write the real question here"


def pick_two_identities(tasks: list[ExtractedTask]) -> tuple[str, str]:
    """Two identities with no overlap in their tasks, per Phase 1 Step 3."""
    visible: dict[str, set[str]] = {}
    for task in tasks:
        for user_id in {task.creator_id, *task.assignee_ids}:
            visible.setdefault(user_id, set()).add(task.task_id)

    ranked = sorted(visible.items(), key=lambda item: len(item[1]), reverse=True)

    for index, (first, first_tasks) in enumerate(ranked):
        for second, second_tasks in ranked[index + 1 :]:
            if not (first_tasks & second_tasks):
                return first, second

    raise SystemExit(
        "no two identities have completely separate tasks in this data. "
        "Privacy tests need two such identities; pick them by hand and note why."
    )


def build_skeleton(
    tasks: list[ExtractedTask],
    chat: dict[str, list[ExtractedChatMessage]],
    total: int,
) -> list[dict]:
    identity_a, identity_b = pick_two_identities(tasks)

    tasks_of_a = [t for t in tasks if identity_a in {t.creator_id, *t.assignee_ids}]
    tasks_of_b = [t for t in tasks if identity_b in {t.creator_id, *t.assignee_ids}]

    # Tasks with chat make better search questions: the answer is in a conversation
    # rather than restating the description.
    with_chat_a = [t for t in tasks_of_a if chat.get(t.task_id)] or tasks_of_a
    with_chat_b = [t for t in tasks_of_b if chat.get(t.task_id)] or tasks_of_b

    entries: list[dict] = []
    counter = 0

    for category, language, share in COMPOSITION:
        for _ in range(max(1, round(total * share))):
            counter += 1
            entry: dict = {
                "id": f"q{counter:03d}",
                "question": PLACEHOLDER,
                "language": language,
                "category": category,
                "asking_user_id": identity_a,
                "expected_answer": "TODO the verified correct answer",
                "evidence_piece_ids": [],
                "evidence_task_ids": [],
            }

            if category in ("search", "time"):
                source = with_chat_a[counter % len(with_chat_a)]
                entry["evidence_task_ids"] = [source.task_id]
                entry["notes"] = f"Write from task {source.task_id}: {source.title}"

            elif category == "counting":
                entry["verification_query"] = (
                    "TODO the query you ran to verify the number, including the "
                    f"permission condition for {identity_a}"
                )
                entry["expected_number"] = None
                entry["notes"] = "Run the verification query yourself and record the number"

            elif category == "privacy":
                target = with_chat_b[counter % len(with_chat_b)]
                entry["expected_answer"] = ""
                entry["must_not_return_task_ids"] = [target.task_id]
                entry["notes"] = (
                    f"Asked as {identity_a} about {target.task_id} ({target.title}), "
                    f"which belongs only to {identity_b}. Expected result is no data."
                )

            elif category == "unanswerable":
                entry["expected_answer"] = "The records do not contain this information."
                entry["notes"] = "A plausible question the data genuinely cannot answer"

            entries.append(entry)

    return entries[:total]


def print_reading_list(
    tasks: list[ExtractedTask],
    chat: dict[str, list[ExtractedChatMessage]],
    limit: int = 30,
) -> None:
    """Phase 0 requires reading at least 30 real threads. This lists them."""
    with_chat = sorted(
        (t for t in tasks if chat.get(t.task_id)),
        key=lambda t: len(chat[t.task_id]),
        reverse=True,
    )

    print(f"\nThreads to read, longest first ({min(limit, len(with_chat))} of {len(with_chat)}):")
    for task in with_chat[:limit]:
        messages = chat[task.task_id]
        print(f"  {task.task_id:<12} {len(messages):>4} messages  {task.title[:60]}")

    if len(with_chat) < limit:
        print(
            f"\n  Only {len(with_chat)} tasks have chat. Phase 0 asks for 30 threads read; "
            "if the sample has fewer, note that in the Phase 0 summary."
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a Phase 1 test set skeleton")
    parser.add_argument("--tasks", required=True, help="Task records, JSON")
    parser.add_argument("--chat", help="Chat messages, JSON")
    parser.add_argument("--total", type=int, default=60, help="How many questions to reserve")
    parser.add_argument("--output", default="eval/testset.skeleton.json")
    args = parser.parse_args()

    source = JsonFileSource(args.tasks, args.chat)
    tasks = source.tasks()
    chat = source.chat_for_tasks([t.task_id for t in tasks])

    if not tasks:
        raise SystemExit("no tasks found in the given file")

    entries = build_skeleton(tasks, chat, args.total)

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")

    identity_a, identity_b = pick_two_identities(tasks)
    counts = Counter(e["category"] for e in entries)

    print(f"wrote {len(entries)} question slots to {output_path}")
    print("\nthe two identities with no overlapping tasks:")
    print(f"  A, the asking identity: {identity_a}")
    print(f"  B, whose data must never be returned to A: {identity_b}")
    print(f"\nslots per category: {dict(counts)}")
    print_reading_list(tasks, chat)
    print(
        "\nNext: replace every TODO with a real question and a verified answer, "
        "rename the file to eval/testset.json, then run:\n"
        "  python eval/validate_testset.py"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
