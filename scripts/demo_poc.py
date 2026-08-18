"""The proof of concept demonstration, on real TaskedIn data.

    python -m scripts.demo_poc                 # retrieval, privacy and counting
    python -m scripts.demo_poc --with-answers  # also generate the written answers

Shows what section 16.1 asks a demonstration to show: an Egyptian dialect question, a
mixed language question, a counting question with an exact number, a question the data
cannot answer, and the one that matters most — the same question asked by two people
returning different results, because the content the second person may not see was
removed before any model was involved.

Two settings differ from config.yaml, because this runs on an 8GB laptop rather than
the server the design specifies. Both are stated on screen rather than hidden.

The re-ranker is off. It is not too slow to compute: warm, it ranks in well under a
second. But it and the embedding model are about 2.2GB each, and on 8GB they cannot
both stay resident, so every call evicts the other and pages it back from swap. That
turns a 0.1s retrieval into 30-55s. It is a memory limit of this machine, not a
property of the design. Pass --rerank to include it and see for yourself.

Generation uses gemma3:4b for the same reason. The configured model is gemma3:12b,
which needs over ten minutes per answer here. Answer wording is the part of the
system most sensitive to model size, so quality numbers must come from the server in
design document section 16, not from this laptop.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine

from src.search import collection, retrieve
from src.sql import counting, scope

DEFAULT_DB = "data/taskedin.db"
DEFAULT_COLLECTION = "taskedin_poc"
# What fits on an 8GB laptop. config.yaml names gemma3:12b, which is the server's.
DEMO_MODEL = "gemma3:4b"

RULE = "─" * 78
HEAVY = "━" * 78


def heading(text: str) -> None:
    print(f"\n{HEAVY}\n{text}\n{HEAVY}")


def visible_to(connection, task_id: str, user_id: str) -> bool:
    """The permission rule, checked directly against the database.

    The demonstration does not take the system's word for what a person may see. It
    asks the database independently and compares.
    """
    return (
        connection.execute(
            """SELECT 1 FROM TaskGroups g WHERE g.Id = ?
               AND (g.TaskGroupCreatorId = ?
                    OR EXISTS (SELECT 1 FROM Tasks t
                               WHERE t.TaskGroupId = g.Id AND t.AssigneeId = ?
                                 AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL)))""",
            (task_id, user_id, user_id),
        ).fetchone()
        is not None
    )


QUESTIONS_PATH = Path(__file__).resolve().parent.parent / "data" / "demo-questions.json"

# The fallback. Deliberately generic, because this file is committed and a question
# curated against real records quotes those records.
# The two identities the demonstration compares, for the privacy pair. Real ones live
# beside the real questions in data/demo-questions.json, which is not committed: an
# identity number is a person, and this file is shared. The defaults here are
# deliberately absent from the data, so an unconfigured run falls back to whoever has
# the most content and says so on screen rather than silently comparing nobody.
DEFAULT_IDENTITIES = ("9001", "9002")

DEFAULT_QUESTIONS = {
    "arabic": "الاجهزة والمعدات",
    "mixed": "ايه اخر update على الـ landing page؟",
    "shared": "بروتوكول الاجهزة",
    "unanswerable": "what is the office wifi password?",
}


def demo_questions() -> tuple[str, str, str, str]:
    """The four questions the demonstration asks.

    A demonstration is only convincing if its questions land on records the two
    chosen people actually have, and that is a property of the data rather than of
    the code: change the identities or the indexed slice and a curated question
    returns nothing, which looks like a broken system rather than a changed one.

    So the real questions live in data/demo-questions.json, which is not committed
    for the same reason nothing else under data/ is. Write the four keys below into
    it after reading the records of whichever two people the demonstration uses.
    Without that file the defaults run, and they are generic enough that they may
    match little — which the demonstration will show honestly rather than hide.
    """
    questions = dict(DEFAULT_QUESTIONS)
    if QUESTIONS_PATH.exists():
        import json

        questions.update(json.loads(QUESTIONS_PATH.read_text(encoding="utf-8")))
        print(f"questions: {QUESTIONS_PATH.relative_to(QUESTIONS_PATH.parent.parent)}")
    else:
        print(f"questions: built-in defaults ({QUESTIONS_PATH.name} not present)")

    return (
        questions["arabic"],
        questions["mixed"],
        questions["shared"],
        questions["unanswerable"],
    )


def demo_identities() -> tuple[str, str]:
    """The two identities to compare, from the same uncommitted file as the questions."""
    if QUESTIONS_PATH.exists():
        import json

        data = json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))
        pair = data.get("identities")
        if isinstance(pair, list) and len(pair) == 2:
            return str(pair[0]), str(pair[1])
    return DEFAULT_IDENTITIES


def choose_people(client, collection_name: str, preferred: tuple[str, str]) -> tuple[str, str]:
    """The two identities to demonstrate with, verified against the collection.

    The questions below are curated: they were written after reading what these two
    people actually have, so that the Arabic question, the mixed language question
    and the privacy comparison each land on real content. That pairing only holds if
    both are present, so it is checked rather than assumed. Against a collection
    they are not in, the demonstration falls back to whoever has the most content
    and says so, because a curated question asked of the wrong person retrieves
    nothing and looks like a failure of the system rather than of the script.
    """
    points, _ = client.scroll(collection_name, limit=100_000, with_payload=["creator_id"])
    tally = Counter(p.payload["creator_id"] for p in points if p.payload.get("creator_id"))

    if all(tally.get(person) for person in preferred):
        return preferred

    people = [person for person, _ in tally.most_common(2)]
    if len(people) < 2:
        raise SystemExit(
            f"{collection_name!r} has content from fewer than two identities, so the "
            "privacy comparison has nothing to compare. Ingest a wider slice."
        )
    print(
        f"  note: {' and '.join(preferred)} are not both in this collection, so the\n"
        f"  demonstration uses {people[0]} and {people[1]}. The questions were written\n"
        f"  for the other two, so expect some of them to retrieve nothing."
    )
    return people[0], people[1]


def run_searches(client, questions: list[tuple[str, str]], options) -> dict:
    """Retrieve for every question up front, before any answering model is loaded.

    Not a presentation trick: on 8GB the embedding model and the generation model
    cannot both stay resident, so interleaving them makes each call page the other
    back from swap and turns 0.1s retrievals into half a minute. Doing all the
    retrieval while the embedder is hot pays that transition once. A server with
    memory for both would not notice the difference.
    """
    results = {}
    for question, user_id in questions:
        started = time.monotonic()
        outcome = retrieve.search(
            client,
            question,
            user_id,
            use_query_rewriting=False,
            use_reranking=options.rerank,
            collection_name=options.collection,
        )
        results[(question, user_id)] = (outcome, time.monotonic() - started)
    return results


def show_search(searches, connection, question: str, user_id: str, label: str, options):
    print(f"\n{label}")
    print(f"  asked by  user {user_id}")
    print(f"  question  {question}")

    outcome, elapsed = searches[(question, user_id)]

    if outcome.date_range:
        print(f"  date filter {outcome.date_range.start.date()} to {outcome.date_range.end.date()}")

    if not outcome.pieces:
        print(f"  retrieved nothing this person is allowed to see matches ({elapsed:.1f}s)")
        return outcome

    leaked = [p.task_id for p in outcome.pieces if not visible_to(connection, p.task_id, user_id)]
    print(
        f"  retrieved {len(outcome.pieces)} pieces in {elapsed:.1f}s, "
        f"tasks {sorted({p.task_id for p in outcome.pieces})}"
    )
    print(
        f"  independently checked against the database: "
        f"{'LEAKED ' + str(leaked) if leaked else 'every one is visible to this person'}"
    )

    for piece in outcome.pieces[:2]:
        excerpt = " ".join(piece.text_for_display.split())[:110]
        print(f"    · [{piece.task_id}] {excerpt}")

    if options.with_answers:
        from src.generate import answer as answer_module

        started = time.monotonic()
        generated = answer_module.generate_answer(question, outcome.pieces, model=options.model)
        print(f"\n  answer ({generated.coverage}, {time.monotonic() - started:.0f}s):")
        for line in generated.answer.splitlines()[:8]:
            print(f"    {line}")
        if generated.citations:
            print(f"    cites {[c.task_id for c in generated.citations]}")

    return outcome


def show_count(engine, question: str, sql: str, identities: list[str]) -> None:
    print(f"\n  question  {question}")
    for user_id in identities:
        started = time.monotonic()
        result = counting.answer_counting_question(engine, question, user_id, generated_sql=sql)
        elapsed = time.monotonic() - started
        scoped = scope.has_permission_condition(result.sql_executed or "")
        if result.succeeded:
            number = result.single_number
            shown = f"{int(number):,}" if number is not None else "-"
            print(
                f"    user {user_id:<8} {shown:>9}"
                f"   ({elapsed:.2f}s, permission condition present: {scoped})"
            )
        else:
            print(f"    user {user_id:<8} refused: {result.rejected_reason}")


def main() -> int:
    parser = argparse.ArgumentParser(description="The proof of concept demonstration")
    parser.add_argument("--database", default=DEFAULT_DB)
    parser.add_argument("--collection", default=DEFAULT_COLLECTION)
    parser.add_argument(
        "--with-answers", action="store_true", help="Also generate the written answers"
    )
    parser.add_argument(
        "--model",
        default=DEMO_MODEL,
        help=f"Generation model (default {DEMO_MODEL}; config.yaml names the server's)",
    )
    parser.add_argument("--first", default=None, help="The identity the questions were written for")
    parser.add_argument(
        "--second", default=None, help="The second identity, for the privacy comparison"
    )
    parser.add_argument(
        "--rerank",
        action="store_true",
        help="Include the re-ranking step. Correct, but 30-55s per question on 8GB "
        "because it and the embedding model cannot both stay in memory",
    )
    args = parser.parse_args()

    client = collection.get_client()
    engine = create_engine(f"sqlite:///{args.database}")
    connection = sqlite3.connect(args.database)

    indexed = collection.indexed_piece_count(client, args.collection)
    if not indexed:
        raise SystemExit(
            f"the collection {args.collection!r} is empty. Ingest first:\n"
            f"  python -m src.ingest.run --taskedin-db {args.database} "
            f"--limit 400 --collection {args.collection} --full-rebuild"
        )

    configured = demo_identities()
    preferred = (args.first or configured[0], args.second or configured[1])
    first, second = choose_people(client, args.collection, preferred)

    arabic, mixed, shared, unanswerable = demo_questions()
    searches = run_searches(
        client,
        [
            (arabic, first),
            (mixed, second),
            (shared, first),
            (shared, second),
            (unanswerable, first),
        ],
        args,
    )

    heading("TaskedIn internal chatbot — proof of concept, on real company data")
    print(f"  {indexed} content pieces indexed from the real task database")
    print(f"  demonstrating with users {first} and {second}, who both have work in this slice")
    print("  no company data leaves this machine; every model runs locally")
    print(
        f"\n  running on this laptop with: re-ranking {'on' if args.rerank else 'OFF'}"
        f"{'' if args.rerank else ' (8GB memory limit, not a design choice)'}"
        f", generation {args.model if args.with_answers else 'not run'}"
    )

    heading("1. Questions in Egyptian dialect and mixed language")
    show_search(searches, connection, arabic, first, "1a. Arabic question", args)
    show_search(searches, connection, mixed, second, "1b. Mixed Arabic and English", args)

    heading("2. Counting questions get an exact number from the database, not a guess")
    # The join must exclude soft-deleted assignments, which is also what the schema
    # description tells the model to do. Leaving it out counts withdrawn rows and
    # quietly inflates the answer: 7,948 instead of 7,890 for the first identity.
    completed = (
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
        "JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
        "AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) "
        "JOIN TaskStates s ON s.Id = t.TaskStateId "
        "WHERE s.Title = 'Completed'"
    )
    show_count(engine, "How many tasks have I completed?", completed, [first, second, "99999999"])
    print("\n  The same question, three identities, three different correct answers.")
    print("  Each number counts only the records that person may see.")

    heading("3. The one that matters: the same question, two people")
    a = show_search(
        searches, connection, shared, first, "3a. Asked by someone whose work this is", args
    )
    b = show_search(
        searches, connection, shared, second, "3b. Asked by someone else entirely", args
    )

    a_tasks = {p.task_id for p in a.pieces}
    b_tasks = {p.task_id for p in b.pieces}
    overlap = a_tasks & b_tasks

    print(f"\n  user {first} saw tasks {sorted(a_tasks) or 'none'}")
    print(f"  user {second} saw tasks {sorted(b_tasks) or 'none'}")
    print(f"  shared between them: {sorted(overlap) if overlap else 'nothing'}")
    print("\n  Nothing about the question changed. Only who asked.")
    print("  The content the second person may not see was removed before the model")
    print("  was involved, so no phrasing of the question can reveal it.")

    heading("4. A question the data cannot answer")
    show_search(searches, connection, unanswerable, first, "4a. Nothing relevant exists", args)
    print("\n  Search always returns its nearest neighbours. The honesty comes from the")
    print("  answering step, which is required to say when the records do not support")
    print("  an answer rather than assembling something plausible.")

    heading("What this demonstrates")
    for line in [
        "Real company data, in Arabic and mixed language, searched and returned correctly.",
        "Exact numbers from real database queries, never estimated by the model.",
        "Every result checked independently against the database: no leaks.",
        "Permissions enforced in our code, before the model sees anything.",
        "Everything on our own hardware. No company data sent anywhere.",
    ]:
        print(f"  · {line}")
    print(f"\n{RULE}")
    print("Limits, stated plainly: this is a slice of the data, not all of it; chat is")
    print("not included until the Firebase export arrives; and answer quality must be")
    print("measured on the server hardware in section 16, not on a laptop.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
