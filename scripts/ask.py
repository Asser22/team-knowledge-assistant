"""Ask the chatbot a question from the terminal.

    python -m scripts.ask                          # interactive, ask anything
    python -m scripts.ask "ايه موضوع التأمين؟"      # one question and exit
    python -m scripts.ask --user <id> "..."         # ask as somebody else

Built for demonstrating the system to a person sitting beside you. It prints the
answer, the sources behind it, which path the question took, and how long it took,
because those four things are what somebody watching will ask about.

The identity matters and is the point of the second half of any demonstration: the
same question asked by two people returns different answers, because the permission
filter runs before the model sees anything.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qdrant_client import QdrantClient
from sqlalchemy import create_engine

from scripts import identities
from src import pipeline

RULE = "─" * 74


def ask_one(question: str, user_id: str, qdrant, engine, today: date, collection: str) -> None:
    print(f"\n{RULE}")
    print(f"asked by user {user_id}: {question}")
    print(RULE)

    started = time.monotonic()
    result = pipeline.ask(
        question,
        user_id,
        qdrant=qdrant,
        engine=engine,
        today=today,
        collection_name=collection,
    )
    elapsed = time.monotonic() - started

    print(f"\n{result.answer}\n")

    if result.citations:
        print(f"sources ({len(result.citations)}):")
        for citation in result.citations[:5]:
            excerpt = " ".join(str(citation.excerpt).split())[:90]
            print(f"  [task_db:{citation.task_id}] {excerpt}")
    elif result.route == "counting":
        print("sources: none. The number came from a database query, not from text,")
        print("and the conditions it used are printed above so it can be checked.")
    else:
        print("sources: none, which is the correct answer when the records hold nothing")

    print(f"\nroute: {result.route}    time: {elapsed:.0f}s")


def main() -> int:
    parser = argparse.ArgumentParser(description="Ask the chatbot a question")
    parser.add_argument("question", nargs="*", help="The question. Omit for interactive mode")
    parser.add_argument(
        "--user",
        help="Ask as this employee. Defaults to the busiest identity in the database",
    )
    parser.add_argument("--collection", default="taskedin_full")
    parser.add_argument("--database", default="data/taskedin.db")
    parser.add_argument(
        "--today",
        default="2026-08-16",
        help="Reference date, so that questions about relative time are reproducible",
    )
    args = parser.parse_args()

    today = date.fromisoformat(args.today)
    qdrant = QdrantClient(url="http://localhost:6333")
    engine = create_engine(f"sqlite:///{args.database}")

    user = args.user or identities.default_identity(engine)

    if args.question:
        ask_one(" ".join(args.question), user, qdrant, engine, today, args.collection)
        return 0

    other = identities.second_identity(engine)
    switch = (
        f"Type 'user {other}' to switch identity"
        if other
        else "Type 'user <id>' to switch identity"
    )
    print(f"Ask a question and press enter. {switch}, 'q' to quit.")
    print("The first question loads the models and is slower than the rest.")
    user_id = user
    while True:
        try:
            line = input(f"\n[{user_id}] > ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not line:
            continue
        if line.lower() in {"q", "quit", "exit"}:
            return 0
        if line.lower().startswith("user "):
            user_id = line.split(None, 1)[1].strip()
            print(f"now asking as user {user_id}")
            continue
        try:
            ask_one(line, user_id, qdrant, engine, today, args.collection)
        except Exception as exc:  # a demonstration must not die on one bad question
            print(f"\nthat question failed: {exc}")


if __name__ == "__main__":
    raise SystemExit(main())
