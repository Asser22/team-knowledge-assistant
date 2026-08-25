"""Is this a person the system knows about?

Asked a question as user 11227896520, an identity that does not exist, the system
answered "0". Every step behaved correctly in isolation: the permission filter matched
no records, the count of no records is zero, and zero was reported. The result is a
system that answers confidently for people who are not there, and in a demonstration it
reads as the system inventing an answer.

Zero and "there is no such person" are different statements and must not look the same.
The check runs before any model is called, because an unknown identity is not a question
worth spending a model call on.
"""

from __future__ import annotations

from functools import lru_cache

from sqlalchemy import text
from sqlalchemy.engine import Engine


@lru_cache(maxsize=4096)
def _known(engine_url: str, user_id: str) -> bool:
    from sqlalchemy import create_engine

    engine = create_engine(engine_url)
    with engine.connect() as connection:
        for statement in (
            "SELECT 1 FROM TaskGroups WHERE TaskGroupCreatorId = :u LIMIT 1",
            "SELECT 1 FROM Tasks WHERE AssigneeId = :u LIMIT 1",
        ):
            if connection.execute(text(statement), {"u": user_id}).fetchone():
                return True
    return False


def is_known(engine: Engine | None, user_id: str) -> bool:
    """Whether this identity appears anywhere in the data as a creator or an assignee.

    A person who exists in the company but has never created or been assigned a task
    is indistinguishable from one who does not exist, and both should be told the same
    thing: there is nothing here for you. That is honest either way, and it is better
    than a confident zero.

    Without a database connection this returns True, because the check cannot be
    performed and refusing everybody would be worse than not checking.
    """
    if engine is None or not str(user_id).strip():
        return True
    try:
        return _known(str(engine.url), str(user_id))
    except Exception:
        # An identity check that fails must not take the request down with it.
        return True


def unknown_identity_message(user_id: str) -> str:
    return (
        f"There is no employee {user_id} in the task records, so there is nothing to "
        "answer from. This is not the same as an employee with no tasks: the identity "
        "itself does not appear as the creator or the assignee of any task.\n\n"
        f"لا يوجد موظف بالرقم {user_id} في سجلات التاسكات، فمفيش بيانات نجاوب منها."
    )
