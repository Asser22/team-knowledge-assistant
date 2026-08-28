"""Removing a condition the model added that the question never asked for.

The machinery behind `identity_filter` and `date_filter`. Both remove a predicate the
model invented, and both are safe for the same reason, so the removal itself lives
here rather than being written twice with two sets of edge cases.

Why removing a condition is safe at all, which is the part that matters. Both callers
run inside `counting.answer_counting_question`, before `safety.check_query` and before
`scope.add_permission_condition`. So:

  - Removal can only ever **widen** a query, and only within the permission scope,
    because the scope is added afterwards by our own code and does not consult the
    model's query.
  - A botched removal produces malformed SQL, which `check_query` rejects. It cannot
    produce a query returning rows the person may not see.
  - Anything joined with OR is refused, because there removal changes meaning rather
    than widening it.

The failure mode is "the count is unavailable", never "the count includes somebody
else's work".
"""

from __future__ import annotations

import re

PLACEHOLDER = "__DROPPED__"


def joined_with_or(sql: str, start: int, end: int) -> bool:
    """Whether the predicate sits in an OR, where removal would not simply widen.

    Only the immediate neighbours are inspected. This is a guard rather than an
    analysis: anything it is unsure about, it declines to touch.
    """
    before = sql[max(0, start - 40) : start].lower()
    after = sql[end : end + 40].lower()
    return bool(re.search(r"\bor\s*\(?\s*$", before) or re.match(r"\s*\)?\s*\bor\b", after))


# A CASE expression, which holds conditions that are part of the value being computed
# rather than filters on the rows.
_CASE = re.compile(r"\bCASE\b", re.IGNORECASE)
_END = re.compile(r"\bEND\b", re.IGNORECASE)


def inside_case(sql: str, position: int) -> bool:
    """Whether this position sits inside a CASE expression.

    A condition inside CASE is not a filter, it is the test that decides which value
    the expression produces, and removing it leaves `CASE WHEN THEN`, which does not
    parse. Asked "what is my completion rate" the model wrote a conditional aggregate,
    the guard that removes an unrequested state condition took the condition out of the
    middle of it, and the query failed with a syntax error near THEN.

    Counted rather than matched as a pair, because CASE expressions nest.
    """
    depth = 0
    for token in re.finditer(r"\bCASE\b|\bEND\b", sql[:position], re.IGNORECASE):
        depth += 1 if token.group(0).upper() == "CASE" else -1
    return depth > 0


def remove_predicates(sql: str, pattern: re.Pattern[str], wanted: str | None = None) -> str:
    """Delete every match of `pattern`, then repair the SQL around the holes.

    `wanted` names a regex group whose value is collected and returned by the caller
    through the match objects; this function only rewrites. Returns the query
    unchanged when nothing matched, which is the common case.
    """
    matched = False

    def replace(match: re.Match[str]) -> str:
        nonlocal matched
        if joined_with_or(sql, match.start(), match.end()) or inside_case(sql, match.start()):
            return match.group(0)
        matched = True
        return PLACEHOLDER

    rewritten = pattern.sub(replace, sql)
    if not matched:
        return sql
    return repair(rewritten)


def repair(sql: str) -> str:
    """Close the gaps removed predicates leave behind.

    Done as a loop rather than a fixed sequence of substitutions. The first version
    was a sequence, and it broke on the first query where two removed predicates
    shared a bracket:

        AND (StartDate >= '2026-01-01' AND StartDate < '2027-01-01')

    Both became holes, the inner AND was collapsed, the empty bracket was deleted, and
    what remained was a bare AND with nothing after it. The query failed to run, so the
    count was refused, so the same question phrased four other ways returned a number
    and this one returned nothing. Collapsing repeatedly until the shape stops changing
    handles nesting of any depth without a case for each.
    """
    previous = None
    while previous != sql:
        previous = sql
        # Two holes joined by AND are one hole.
        sql = re.sub(rf"{PLACEHOLDER}\s+AND\s+{PLACEHOLDER}", PLACEHOLDER, sql, flags=re.I)
        # A bracket containing nothing but a hole is a hole.
        sql = re.sub(rf"\(\s*{PLACEHOLDER}\s*\)", PLACEHOLDER, sql)

    # A hole joined to something real loses the AND that joined them. One of the two,
    # not both, so a predicate with an AND on each side keeps one.
    sql = re.sub(rf"\bAND\s+{PLACEHOLDER}\b", "", sql, flags=re.IGNORECASE)
    sql = re.sub(rf"\b{PLACEHOLDER}\s+AND\b", "", sql, flags=re.IGNORECASE)

    # What is left was alone in its clause.
    sql = re.sub(rf"\bWHERE\s+{PLACEHOLDER}\b", "WHERE", sql, flags=re.IGNORECASE)
    sql = sql.replace(PLACEHOLDER, "")

    # Whitespace is normalised before the last step, so that a WHERE at the very end of
    # the statement is followed by nothing rather than by trailing spaces.
    sql = re.sub(r"\s+", " ", sql).strip()

    # Conjunctions left touching nothing. These come from a hole at the start or end of
    # a bracket that still holds something real.
    sql = re.sub(r"\bWHERE\s+AND\b", "WHERE", sql, flags=re.IGNORECASE)
    sql = re.sub(r"\(\s*AND\s+", "(", sql, flags=re.IGNORECASE)
    sql = re.sub(r"\s+AND\s*\)", ")", sql, flags=re.IGNORECASE)
    sql = re.sub(r"\bAND\s+AND\b", "AND", sql, flags=re.IGNORECASE)
    sql = re.sub(r"\(\s*\)", "", sql)

    # A WHERE with nothing after it is not valid SQL, and the permission condition
    # added next needs somewhere to go, so the empty keyword comes out. \s* rather
    # than \s+ because the end-of-statement case has no space at all.
    sql = re.sub(r"\bWHERE\s*(?=(?:GROUP|ORDER|HAVING|LIMIT)\b|$)", "", sql, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", sql).strip()
