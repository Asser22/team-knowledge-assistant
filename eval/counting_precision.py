"""Whether a count is right, and whether it is right for the right reason.

Accuracy on a counting question is a weak signal on its own. A query carrying the
wrong conditions can land on the correct number by coincidence, and one carrying the
right conditions can still be reported under a description that says something else.
Both happened here. "How many tasks have I completed" returned a number that was
arithmetically correct for the query written and wrong for the question asked, and it
was displayed beside criteria that named no person, so nothing about the output
revealed the mistake.

So this measures three things per question, and reports them separately:

  number      the count equals the one produced by a reference query written by hand
              and stored in the test set, which is checked against the database on
              every run so it cannot rot
  conditions  the query that ran carries the same conditions as the reference: the
              same identity role, the same state filter, the same date bounds, and
              no extras
  criteria    the sentence shown beside the number names those conditions, so a
              reader can tell what was counted without reading SQL

A question passes only when all three hold. Precision is that figure. Accuracy, the
number alone, is reported next to it, and the gap between them is the interesting
part: it is how many answers were right by luck or right but unverifiable.

    python -m eval.counting_precision
    python -m eval.counting_precision --testset eval/testset-recent.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine, text

from src.sql import counting


@dataclass(frozen=True)
class Conditions:
    """The conditions a counting query carries, independent of how it is written.

    Reduced to a comparable shape so a reference query written by hand and a query
    written by the model can be judged equal without demanding identical SQL. Two
    queries with the same conditions answer the same question.
    """

    assignee: bool = False
    creator: bool = False
    states: frozenset[str] = frozenset()
    excluded_states: frozenset[str] = frozenset()
    dates: frozenset[str] = frozenset()

    def differences(self, other: Conditions) -> list[str]:
        out = []
        if self.assignee != other.assignee:
            out.append(
                "assignee condition present" if self.assignee else "assignee condition missing"
            )
        if self.creator != other.creator:
            out.append("creator condition present" if self.creator else "creator condition missing")
        if self.states != other.states:
            out.append(f"states {sorted(self.states)} instead of {sorted(other.states)}")
        if self.excluded_states != other.excluded_states:
            out.append(
                f"excluded states {sorted(self.excluded_states)} "
                f"instead of {sorted(other.excluded_states)}"
            )
        if self.dates != other.dates:
            out.append(f"date bounds {sorted(self.dates)} instead of {sorted(other.dates)}")
        return out


def read_conditions(sql: str, user_id: str) -> Conditions:
    """Extract the comparable conditions from a query.

    The permission scope is deliberately not read. Our own code adds it to every
    query regardless of what the model wrote, so including it would make every
    comparison pass on a term neither side chose.
    """
    body = _strip_permission_scope(sql)
    lowered = body.lower()
    identity = rf"(?::permitted_user_id|{re.escape(user_id)})"

    states = frozenset(
        m.group(1) for m in re.finditer(r"title\s*=\s*'([^']+)'", body, re.IGNORECASE)
    )
    excluded: set[str] = set()
    for m in re.finditer(r"title\s+not\s+in\s*\(([^)]*)\)", body, re.IGNORECASE):
        excluded.update(v.strip().strip("'") for v in m.group(1).split(","))

    return Conditions(
        assignee=bool(re.search(rf"assigneeid\s*=\s*{identity}", lowered)),
        creator=bool(re.search(rf"taskgroupcreatorid\s*=\s*{identity}", lowered)),
        states=states,
        excluded_states=frozenset(excluded),
        dates=frozenset(
            f"{op} {value}"
            for op, value in re.findall(
                r"startdate\s*(>=|<|>|<=)\s*'([0-9]{4}-[0-9]{2}-[0-9]{2})", lowered
            )
        ),
    )


def _strip_permission_scope(sql: str) -> str:
    """Remove the permission boundary, leaving only the question's own conditions.

    Our code adds the scope to every query regardless of what the model wrote, and a
    reference query written by hand has to state the same scope for its number to
    mean anything, so it is present on both sides of every comparison and tells us
    nothing about either. Worse, it mentions both identity columns, so leaving it in
    makes every query look as though it asked about both roles.

    The two sides express it differently. Ours is a subquery over TaskGroups; a
    hand-written one is usually an inline disjunction with the identifier spelled out.
    Rather than match either spelling, this removes any bracketed group that joins a
    creator test to an assignee test with OR, which is what the boundary is in both.
    """
    while True:
        removed = _remove_first_scope_group(sql)
        if removed is None:
            return sql
        sql = removed


def _remove_first_scope_group(sql: str) -> str | None:
    """Drop the outermost bracketed group that is a creator-or-assignee disjunction."""
    for opening in (m.start() for m in re.finditer(r"\(", sql)):
        closing = _matching_bracket(sql, opening)
        if closing is None:
            continue
        inner = sql[opening + 1 : closing].lower()
        if "creatorid" in inner and "assigneeid" in inner and " or " in inner:
            return sql[:opening] + " " + sql[closing + 1 :]
    return None


def _matching_bracket(sql: str, opening: int) -> int | None:
    depth = 0
    for i in range(opening, len(sql)):
        if sql[i] == "(":
            depth += 1
        elif sql[i] == ")":
            depth -= 1
            if depth == 0:
                return i
    return None


@dataclass
class Outcome:
    question_id: str
    question: str
    user_id: str
    expected: int | None = None
    actual: int | None = None
    number_ok: bool = False
    conditions_ok: bool = False
    criteria_ok: bool = False
    criteria: str = ""
    problems: list[str] = field(default_factory=list)

    @property
    def precise(self) -> bool:
        return self.number_ok and self.conditions_ok and self.criteria_ok


def criteria_mentions(criteria: str, wanted: Conditions) -> tuple[bool, list[str]]:
    """Whether the displayed sentence names the conditions that actually applied.

    Checked because the sentence is the only part a person reads. A correct count
    described as something else is not a correct answer to anybody who has to trust
    it, which was the whole of the failure this file exists to catch.
    """
    lowered = criteria.lower()
    missing = []
    if wanted.assignee and "assigned to you" not in lowered.split("within")[0]:
        missing.append("does not say the count was limited to work assigned to you")
    if wanted.creator and "created by you" not in lowered.split("within")[0]:
        missing.append("does not say the count was limited to work you created")
    for state in wanted.states:
        if state.lower() not in lowered:
            missing.append(f"does not name the state {state}")
    for bound in wanted.dates:
        if bound.split()[1] not in criteria:
            missing.append(f"does not name the date bound {bound}")
    return not missing, missing


def evaluate(engine, questions: list[dict], today: date) -> list[Outcome]:
    results = []
    for q in questions:
        outcome = Outcome(q["id"], q["question"], str(q["asking_user_id"]))

        with engine.connect() as connection:
            outcome.expected = connection.execute(text(q["verification_query"])).scalar()
        if outcome.expected != q.get("expected_number"):
            outcome.problems.append(
                f"the test set says {q.get('expected_number')} but its own reference "
                f"query returns {outcome.expected}; the test set is stale"
            )

        result = counting.answer_counting_question(
            engine, q["question"], outcome.user_id, today=today
        )
        if result.rejected_reason:
            outcome.problems.append(f"refused: {result.rejected_reason}")
            results.append(outcome)
            continue

        outcome.actual = int(result.single_number) if result.single_number is not None else None
        outcome.number_ok = outcome.actual == outcome.expected
        outcome.criteria = result.criteria

        wanted = read_conditions(q["verification_query"], outcome.user_id)
        got = read_conditions(result.sql_executed or "", outcome.user_id)
        differences = got.differences(wanted)
        outcome.conditions_ok = not differences
        outcome.problems.extend(differences)

        outcome.criteria_ok, missing = criteria_mentions(result.criteria, wanted)
        outcome.problems.extend(missing)
        results.append(outcome)
    return results


def report(results: list[Outcome]) -> int:
    total = len(results)
    for r in results:
        mark = "pass" if r.precise else "FAIL"
        print(f"\n{mark}  {r.question_id}  [{r.user_id}]  {r.question}")
        print(f"      expected {r.expected}   got {r.actual}")
        print(f"      counted  {r.criteria}")
        for problem in r.problems:
            print(f"      - {problem}")

    accurate = sum(r.number_ok for r in results)
    precise = sum(r.precise for r in results)
    print("\n" + "=" * 70)
    print(f"  questions            {total}")
    print(f"  number correct       {accurate}/{total}  ({accurate / total:.0%})")
    print(f"  conditions correct   {sum(r.conditions_ok for r in results)}/{total}")
    print(f"  criteria adequate    {sum(r.criteria_ok for r in results)}/{total}")
    print(f"  precise (all three)  {precise}/{total}  ({precise / total:.0%})")
    print("=" * 70)
    return 0 if precise == total else 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--testset", default="eval/testset.json")
    parser.add_argument("--db", default="sqlite:///data/taskedin.db")
    parser.add_argument("--today", default=date.today().isoformat())
    parser.add_argument("--out", help="write the outcomes to this JSON file")
    args = parser.parse_args()

    questions = [
        q
        for q in json.loads(Path(args.testset).read_text())
        if q.get("category") == "counting" and q.get("verification_query")
    ]
    if not questions:
        raise SystemExit("no counting questions with a verification query")

    engine = create_engine(args.db)
    results = evaluate(engine, questions, date.fromisoformat(args.today))
    if args.out:
        Path(args.out).write_text(
            json.dumps([r.__dict__ for r in results], ensure_ascii=False, indent=2, default=str)
        )
    raise SystemExit(report(results))


if __name__ == "__main__":
    main()
