"""End to end demonstration, the Phase 10 shape run against the synthetic fixtures.

    python -m scripts.demo

Shows the pieces the plan asks a demonstration to show: an Egyptian dialect
question, a mixed language question, a time period question, a question the data
only partly answers, and the important one, the same question asked by two
identities returning different results.

Answer generation is skipped unless --with-model is passed, because loading the
language model alongside the embedding model needs more memory than a laptop
usually has. Without it the retrieval and the privacy filtering are still shown in
full, which is what the demonstration is really about.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.ingest import extract, indexer
from src.ingest import pipeline as ingest_pipeline
from src.search import collection, retrieve
from tests.fixtures.build_fixtures import USER_A, USER_B

DEMO_COLLECTION = "taskedin_demo"
FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
TODAY = date(2026, 8, 12)


def load_fixtures(client) -> int:
    source = extract.JsonFileSource(FIXTURES / "tasks.json", FIXTURES / "chat.json")
    tasks = source.tasks()
    chat = source.chat_for_tasks([t.task_id for t in tasks])

    collection.create_collection(client, DEMO_COLLECTION, recreate=True)

    pieces = []
    for task in tasks:
        pieces.extend(ingest_pipeline.build_pieces_for_task(task, chat.get(task.task_id, [])))

    return indexer.index_pieces(client, pieces, DEMO_COLLECTION)


def show(client, question: str, user_id: str, label: str, with_model: bool) -> None:
    print("=" * 78)
    print(f"{label}")
    print(f"asked by: {user_id}")
    print(f"question: {question}")

    outcome = retrieve.search(
        client,
        question,
        user_id,
        use_query_rewriting=False,
        today=TODAY,
        collection_name=DEMO_COLLECTION,
    )

    if outcome.date_range:
        print(f"date filter: {outcome.date_range.start.date()} to {outcome.date_range.end.date()}")

    if not outcome.pieces:
        print("retrieved: nothing this person is allowed to see matches the question")
        return

    print(f"retrieved {len(outcome.pieces)} piece(s):")
    for piece in outcome.pieces:
        marker = " (added for context)" if piece.added_by_expansion else ""
        excerpt = piece.text_for_display.replace("\n", " ")[:100]
        print(f"  {piece.task_id:<8} {piece.source_type:<6} {excerpt}{marker}")

    if with_model:
        from src.generate import answer as answer_module

        generated = answer_module.generate_answer(question, outcome.pieces)
        print(f"\nanswer ({generated.coverage}):\n{generated.answer}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the end to end demonstration")
    parser.add_argument(
        "--with-model",
        action="store_true",
        help="Also generate answers. Needs the language model loaded alongside the embedder.",
    )
    parser.add_argument("--skip-ingest", action="store_true", help="Reuse the existing collection")
    args = parser.parse_args()

    client = collection.get_client()

    if not args.skip_ingest:
        print("loading the synthetic fixtures")
        indexed = load_fixtures(client)
        print(f"indexed {indexed} pieces into {DEMO_COLLECTION}\n")

    show(
        client,
        "احنا اتفقنا على إيه مع العميل بخصوص تاريخ التسليم؟",
        USER_A,
        "1. Egyptian dialect question",
        args.with_model,
    )
    show(
        client,
        "الـ read only mode هتفضل شغالة كام أسبوع بعد الـ migration؟",
        USER_A,
        "2. Mixed Arabic and English question",
        args.with_model,
    )
    show(
        client,
        "what happened on the onboarding task in March?",
        USER_A,
        "3. Time period question, filtered by date rather than hoped for",
        args.with_model,
    )
    show(
        client,
        "what is the client's home address?",
        USER_A,
        "4. A question the data cannot answer",
        args.with_model,
    )

    print("\n" + "#" * 78)
    print("# The important one: the same question, asked by two different people.")
    print("# Nothing about the question changes. Only who is asking.")
    print("#" * 78 + "\n")

    delay_question = "why was the ClientDelta delivery delayed?"
    show(
        client,
        delay_question,
        USER_B,
        "5a. Asked by the person who owns that work",
        args.with_model,
    )
    show(
        client, delay_question, USER_A, "5b. Asked by someone with no access to it", args.with_model
    )

    print("=" * 78)
    print(
        "\nThe privacy filter removed the content in 5b before any model saw it. "
        "\nThe answer is not a judgement the model was trusted to make; the content "
        "\nwas simply not there to reveal."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
