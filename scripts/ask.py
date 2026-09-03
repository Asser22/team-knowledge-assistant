"""Ask the chatbot a question from the terminal.

    python -m scripts.ask                          # interactive
    python -m scripts.ask "<question>"             # ask that, then stay interactive
    python -m scripts.ask --once "<question>"      # ask that and exit
    python -m scripts.ask --user <id> "<question>"

A question on the command line does not end the session. It is asked first and then
the prompt appears, because the models take about half a minute to load and quitting
after one question throws that away.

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

from scripts import (
    quiet,  # noqa: F401  imported for its side effect, before the rest
)
from src import pipeline
from src.permissions import identity
from src.sql import identities

RULE = "─" * 74


def _discard_pending_input() -> None:
    """Drop anything typed while the previous answer was being produced."""
    try:
        import termios

        termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
    except Exception:
        # Not a terminal, or a platform without termios. Nothing to flush and nothing
        # that should stop the session.
        pass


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
        # The tasks behind the number are printed as part of the answer, so repeating
        # "sources: none" underneath them reads as a contradiction.
        print("evidence: the tasks counted are named above, and the query that")
        print("produced them is reproducible with: python -m scripts.db check")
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
    parser.add_argument("--once", action="store_true", help="Ask the question given and exit")
    parser.add_argument("--collection", default="taskedin_full")
    parser.add_argument("--database", default="data/taskedin.db")
    parser.add_argument(
        "--today",
        default=date.today().isoformat(),
        help="Reference date for relative time. Defaults to today; pass a fixed date "
        "only when reproducing a recorded run",
    )
    args = parser.parse_args()

    today = date.fromisoformat(args.today)
    qdrant = QdrantClient(url="http://localhost:6333")
    engine = create_engine(f"sqlite:///{args.database}")

    user = args.user or identities.default_identity(engine)
    if args.user and not identity.is_known(engine, args.user):
        print(f"no employee {args.user} in the task records.")
        print("Identities with the most completed work:")
        for candidate in identities.busiest(engine, wanted=5):
            print(f"  {candidate}")
        return 1

    if args.question:
        # Wrapped for the same reason the loop below is. This is the smoke test the
        # runbook says to run before a demonstration, and a stack trace at that moment
        # reads as a broken system rather than as one question that did not work.
        try:
            ask_one(" ".join(args.question), user, qdrant, engine, today, args.collection)
        except Exception as exc:
            print(f"\nthat question failed: {exc}")
            if args.once:
                return 1
        if args.once:
            return 0

    other = identities.second_identity(engine)
    print(f"\n{RULE}")
    print("  <question>      ask it")
    print(f"  user <id>       ask as somebody else{f'   (try {other})' if other else ''}")
    print("  who             identities with the most completed work")
    print("  q               quit")
    print(RULE)
    if not args.question:
        print("The first question loads the models and is slower than the rest.")

    user_id = user
    while True:
        try:
            # Anything typed while the previous question was running is discarded.
            # A question takes up to two minutes, the terminal buffers keystrokes
            # throughout, and whatever was typed then arrives joined to the next line:
            # one session asked "what is the name of the last task i worked onwhat is
            # the name of the last task i worked on", which is not a question anybody
            # asked and not one the system should try to answer.
            _discard_pending_input()
            line = input(f"\n[{user_id}] > ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not line:
            continue
        if line.lower() in {"q", "quit", "exit"}:
            return 0
        if line.lower() == "who":
            for candidate in identities.busiest(engine, wanted=5):
                print(f"  {candidate}")
            continue
        if line.lower().startswith("user "):
            wanted = line.split(None, 1)[1].strip()
            # Checked here rather than left to the pipeline. The pipeline refuses an
            # unknown identity per question, which is right, but in a session it would
            # refuse every question from then on with no hint that the identity itself
            # was the problem.
            if not identity.is_known(engine, wanted):
                print(f"no employee {wanted} in the task records. Still asking as {user_id}.")
                print("Type 'who' for identities with the most completed work.")
                continue
            user_id = wanted
            print(f"now asking as user {user_id}")
            continue
        try:
            ask_one(line, user_id, qdrant, engine, today, args.collection)
        except Exception as exc:  # a demonstration must not die on one bad question
            print(f"\nthat question failed: {exc}")


if __name__ == "__main__":
    raise SystemExit(main())
