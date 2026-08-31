"""Tests for the prompt templates, Appendix C.

Prompts are content rather than logic, so there is not much to assert about what they
say. But a template with a mistyped placeholder, `{contex}` for `{context}`, imports
perfectly and fails only when a real question is asked, which is the worst time to
find out. These tests make that a test failure instead.

The plan also requires specific things of two of these prompts, and those are checked
here so that editing a prompt cannot quietly drop them.
"""

from __future__ import annotations

import string
from datetime import date

import pytest

from src.generate import prompts
from src.router import router
from src.sql import schema_description

# Every template, with the placeholders the calling code actually fills.
TEMPLATES = {
    "ANSWER_GENERATION": {"context", "question", "language_rule"},
    "QUESTION_REWRITING": {"history", "question"},
    "ROUTER": {"question"},
    "CONTEXT_DESCRIPTION": {"task_title", "source_type", "date", "participants"},
    "SQL_GENERATION": {"schema_description", "worked_examples", "question", "today"},
    "GROUNDEDNESS_VERIFICATION": {"context", "answer"},
}


def placeholders_in(template: str) -> set[str]:
    return {
        name for _, name, _, _ in string.Formatter().parse(template) if name is not None and name
    }


@pytest.mark.parametrize("name,expected", TEMPLATES.items())
def test_a_template_declares_exactly_the_placeholders_its_caller_fills(name, expected):
    """A placeholder the caller does not fill raises KeyError at answer time. One the
    caller fills but the template lacks is silently dropped, which is worse: the model
    never sees the records and nobody is told."""
    template = getattr(prompts, name)
    assert placeholders_in(template) == expected


@pytest.mark.parametrize("name,expected", TEMPLATES.items())
def test_every_template_formats_without_raising(name, expected):
    template = getattr(prompts, name)
    filled = template.format(**dict.fromkeys(expected, "x"))
    assert "{" not in filled or "}" not in filled or filled.count("{") == filled.count("}")


def test_the_groundedness_prompt_keeps_its_literal_json_braces():
    """It asks for a JSON object, so its braces are doubled to survive format(). If
    that doubling is lost, the template raises KeyError on "supported" instead."""
    filled = prompts.GROUNDEDNESS_VERIFICATION.format(context="c", answer="a")
    assert '"supported"' in filled
    assert '"unsupported_statements"' in filled


def test_the_router_prompt_has_arabic_examples():
    """The plan's note on C.3: "Include Arabic examples in this prompt as well." The
    router decides between a text answer and a real database count, and dialect
    questions are the ones it is most likely to get wrong."""
    arabic_lines = [
        line for line in prompts.ROUTER.splitlines() if any("؀" <= c <= "ۿ" for c in line)
    ]
    assert len(arabic_lines) >= 4, f"only {len(arabic_lines)} Arabic examples in the router prompt"

    # Every category the router can return needs at least one Arabic example.
    arabic_text = "\n".join(arabic_lines)
    for category in ("counting", "search", "both"):
        assert f"-> {category}" in arabic_text, f"no Arabic example maps to {category}"


def test_the_router_prompt_covers_every_category_it_may_return():
    from src.router.router import VALID_ROUTES

    for route in VALID_ROUTES:
        assert route in prompts.ROUTER


def test_the_answer_prompt_states_the_rules_the_design_depends_on():
    """Four behaviours the rest of the system assumes. Losing one of them in an edit
    would not break any other test, it would just quietly change what the model does."""
    text = prompts.ANSWER_GENERATION.lower()

    assert "only the provided records" in text or "only the information provided" in text
    assert "cite" in text, "citations are required by R5"
    assert "{language_rule}" in text, "answering in the language asked is R3"
    assert "never guess a number" in text, "the counting rule protects against invented figures"


def test_every_language_gets_a_rule_naming_that_language():
    """R3 is filled in by our code rather than inferred by the model, so the detector's
    every output has to map to something. A missing key would silently fall back to
    English, which is the bug this replaced."""
    from src.logging.audit import detect_language

    for text, expected in [
        ("ايه موضوع التسليم؟", "ar"),
        ("What was requested?", "en"),
        ("الـ landing page بتاعة الشركة fully اتعملت ولا لسه؟", "mixed"),
    ]:
        assert detect_language(text) == expected
        rule = prompts.language_rule(expected)
        assert rule and rule in prompts.LANGUAGE_RULES.values()

    assert "arabic" in prompts.language_rule("ar").lower()
    assert "english" in prompts.language_rule("en").lower()


def test_an_unknown_language_still_produces_a_rule():
    """The detector returns three values today. If it ever returns a fourth, the
    prompt must still be formattable rather than raising inside a request."""
    assert prompts.language_rule("xx") == prompts.LANGUAGE_RULES["en"]


def test_the_language_rule_binds_on_refusals():
    """Where it actually broke. Every refusal to an Arabic question came back in
    English, so the rule says in words that it covers them."""
    text = prompts.ANSWER_GENERATION.lower()
    assert "do not contain" in text and "no direct" in text
    assert "wrong language" in text, "the rule has to name the failure it prevents"


def test_the_sql_prompt_forbids_writes_and_tells_the_model_not_to_add_permissions():
    """Our code adds the permission condition. A model that adds its own as well
    produces two conditions that conflict."""
    text = prompts.SQL_GENERATION

    assert "SELECT statements only" in text
    for forbidden in ("INSERT", "UPDATE", "DELETE", "DROP", "ALTER"):
        assert forbidden in text
    assert "Do not add permission filtering" in text

    # The one identity reference the model may write, and the ones it may not.
    # Without an allowed form it invents "[user_id]", which is rejected, and every
    # question about the person's own work fails. Two real counting questions did.
    assert ":permitted_user_id" in text
    assert "[user_id]" in text, "the rejected forms should be named, not just implied"


def test_the_context_description_prompt_does_not_ask_for_a_summary():
    """It describes where a piece came from. If it summarised the content instead, the
    generated sentence would be embedded as though it were the content."""
    assert "Do not summarise" in prompts.CONTEXT_DESCRIPTION


def test_the_worked_examples_show_the_bound_parameter_for_my_own_work():
    """Rules alone did not stop gemma3 writing "[user_id]"; the examples did.

    A question about "tasks I created" is narrower than "tasks I may see", so the
    permission scoping our code adds does not answer it on its own. The model needs
    a way to say "the person asking", and it follows examples more reliably than
    instructions.
    """
    examples = schema_description.worked_examples()

    assert ":permitted_user_id" in examples
    assert examples.count(":permitted_user_id") >= 2, "one example is easy to overlook"


def test_the_schema_says_a_task_is_named_by_its_title_not_its_id():
    """Asked which task was last, the model answered with a bare Id.

    An identifier is not a name. It also looks like a count, so a number nobody
    recognises cannot be told apart from a wrong count.
    """
    described = schema_description.schema_description()
    assert "NAMING A TASK" in described
    assert "Never answer it with TaskGroups.Id" in described


def test_the_worked_examples_cover_naming_a_task_in_both_languages():
    examples = schema_description.worked_examples()
    assert "ايه اخر تاسك عملته؟" in examples
    assert "What is the last task I completed?" in examples
    for block in examples.split("Question: ")[1:]:
        if "اخر تاسك" in block or "last task I completed" in block:
            assert "TaskGroups.Title" in block


# --------------------------------------------------- routing without the model

# Every test here passes use_model=False, because that is what the pipeline passes and
# what config sets. Earlier routing checks used the default, which is True, so they
# exercised the model branch and proved nothing about production. One of them reported
# that "give me a list of the tasks I have completed" routed to counting while the
# running system sent it to search, where three retrieved passages were presented as
# somebody's complete list of 237 completed tasks.

ROUTES_TO_DATABASE = [
    "give me a list of the tasks i have completed",
    "list my tasks",
    "give me a list of my tasks",
    "show me all my completed tasks",
    "what tasks have i completed",
    "which tasks are assigned to me",
    "list the tasks assigned to me",
    "how many tasks are assigned to me",
    "what is the title of task 5551234",
    "ايه اخر تاسك عملته",
    "اعرضلي التاسكات بتاعتي",
    "ايه التاسكات اللى خلصتها",
]

ROUTES_TO_SEARCH = [
    "ايه موضوع التأمين؟",
    "what happened with the insurance task",
    "what is in the password documentation task",
    "امتى الاجازة الرسمية الجاية",
]


@pytest.mark.parametrize("question", ROUTES_TO_DATABASE)
def test_these_are_answered_from_the_database(question):
    assert router.route(question, use_model=False) in ("counting", "both")


@pytest.mark.parametrize("question", ROUTES_TO_SEARCH)
def test_these_are_answered_from_the_records(question):
    assert router.route(question, use_model=False) == "search"


# What a task is about is not a column. Asked which July 2019 tasks concerned a named
# subject, the enumeration patterns sent the question to the database, which matched
# the topic against the description with LIKE, found nothing, and answered "0" where
# the truth was several tasks. Two evaluation questions failed this way, both of which
# had been answered correctly before enumeration was added.
@pytest.mark.parametrize(
    "question",
    [
        "ايه التاسكات بتاعة يوليو 2019 عن الشحن؟",
        "ايه التاسكات اللى اتعملت في مايو 2019 عن التدريب؟",
        "which tasks about the training programme are still open",
    ],
)
def test_an_enumeration_that_names_a_topic_is_searched(question):
    assert router.route(question, use_model=False) == "search"


# The redirect above is deliberately narrow. An enumeration with no topic in it is
# still the database's question, and this is the case the enumeration patterns were
# written for: a partial list from a text search, presented as though it were whole.
@pytest.mark.parametrize(
    "question",
    [
        "وريني التاسكات اللي خلصتها السنة اللي فاتت",
        "give me a list of the tasks I have completed",
        "list my open tasks",
        "show me all my tasks",
    ],
)
def test_an_enumeration_without_a_topic_still_reaches_the_database(question):
    assert router.route(question, use_model=False) in ("counting", "both")


# "Rate" and "share" are ordinary nouns before they are arithmetic. Matching the bare
# word sent "what is the client satisfaction rate based on" to the database, which has
# no such column, and the question that had been answered from the records returned
# nothing at all.
@pytest.mark.parametrize(
    "question",
    [
        "What is the client satisfaction rate based on?",
        "What is the target turnover rate for this year?",
    ],
)
def test_a_rate_that_names_a_business_measure_is_searched(question):
    assert router.route(question, use_model=False) == "search"


# And the arithmetic those words do introduce still reaches the database.
@pytest.mark.parametrize(
    "question",
    [
        "what percentage of my tasks are completed",
        "what proportion of my tasks are still open",
        "what is the completion rate of my tasks",
        "what share of my tasks are overdue",
    ],
)
def test_a_ratio_over_the_rows_a_count_reads_still_counts(question):
    assert router.route(question, use_model=False) in ("counting", "both")


# A question that asks for a number is owed a number, topic or no topic.
@pytest.mark.parametrize("question", ["how many tasks about training", "كام تاسك عن الشحن؟"])
def test_a_count_with_a_topic_is_still_counted(question):
    assert router.route(question, use_model=False) in ("counting", "both")


def test_the_schema_covers_work_still_owed():
    """ "How many tasks do I have to do" returned 13,073 where the answer was 718.

    Obligation is the mirror of a performed verb: both mean work assigned to the
    person, one finished and one not. Only the first was written down.
    """
    described = schema_description.schema_description()
    assert "WORK STILL OWED" in described
    assert "13,073 instead of 718" in described


def test_the_worked_examples_cover_it_in_both_languages():
    examples = schema_description.worked_examples()
    for question in ("How many tasks do I have to do?", "كام تاسك لسه عليا؟"):
        assert question in examples
        block = examples.split(question)[1].split("Question:")[0]
        assert "t.AssigneeId = :permitted_user_id" in block
        assert "s.Title <> 'Completed'" in block


# ------------------------------------------------ dates, durations, and which table

# Three faults from one place. The schema told the model to use StartDate for
# chronology and said nothing about the rest, so it used StartDate for finishing,
# which is a different date; it sorted by StartDate when asked which task took the
# longest, which answers "which is oldest"; and it read StartDate off the Tasks alias,
# which does hold that column but is never the one meant.


def test_the_schema_says_when_work_was_finished_is_a_different_column():
    """Finishing in 2021 answered 115 by completion date and 119 by start date."""
    described = schema_description.schema_description()
    assert "WHEN WORK WAS FINISHED" in described
    assert "Tasks.TaskStateDate" in described
    assert "115" in described and "119" in described


def test_the_schema_explains_the_duplicated_date_columns_on_tasks():
    """Saying the column does not exist would be false: it does, on every row."""
    described = schema_description.schema_description()
    assert "A copy of the task group's start date" in described
    assert "402,644" in described


def test_the_schema_says_how_to_compute_a_duration():
    described = schema_description.schema_description()
    assert "HOW LONG SOMETHING TOOK" in described
    assert "JULIANDAY" in described


def test_the_schema_requires_every_named_field_to_be_returned():
    """Returning one of two columns is a complete looking answer to a question
    nobody asked, and nothing in the output says a column was dropped."""
    described = schema_description.schema_description()
    assert "SELECT EVERY FIELD THE QUESTION NAMES" in described


@pytest.mark.parametrize(
    ("question", "must_contain"),
    [
        ("How many tasks did I finish in 2021?", "t.TaskStateDate"),
        ("Which of my tasks took the longest?", "JULIANDAY"),
        ("ايه اكتر تاسك اخد وقت مني؟", "JULIANDAY"),
        ("What is the title and description of task 12345?", "TaskGroups.Description"),
        ("Tell me everything about task 12345", "TaskGroups.Description"),
    ],
)
def test_the_worked_examples_show_each_of_them(question, must_contain):
    examples = schema_description.worked_examples(date(2026, 8, 27))
    assert question in examples
    block = examples.split(question)[1].split("Question:")[0]
    assert must_contain in block


# Asking which month a named thing happened in is a question about that thing. Asking
# which month was the busiest is arithmetic over every month. The English pattern
# required a superlative and the Arabic one did not, so "الـ broadcast بتاع نون كان في
# اي شهر" went to the database, which wrote an exact title match on a topic and found
# nothing.
@pytest.mark.parametrize(
    "question",
    ["الـ broadcast بتاع نون كان في اي شهر؟", "التاسك ده كان في اي سنه؟"],
)
def test_which_month_something_happened_is_searched(question):
    assert router.route(question, use_model=False) == "search"


@pytest.mark.parametrize(
    "question",
    ["اي شهر كان الاكتر شغل؟", "اكتر شهر عملت فيه تاسكات", "which month was my busiest"],
)
def test_which_month_was_the_busiest_still_counts(question):
    assert router.route(question, use_model=False) in ("counting", "both")
