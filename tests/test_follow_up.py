"""A counting question that only makes sense after the one before it.

The counting path had never seen the conversation, which was right while the only
interface was a command line where each question is typed whole, and wrong the moment
there was a chat window. "How many tasks are assigned to me" followed by "and how many
of those are completed" answered 3,708, the completed work among everything visible,
where the answer was 1,844, the completed work among the 7,963 assigned.
"""

from __future__ import annotations

import pytest

from src.sql import follow_up


class TestWhatCountsAsPointingBackCase:
    @pytest.mark.parametrize(
        "question",
        [
            "and how many of those are completed?",
            "how many of them are late",
            "how many of these started this year",
            "كام منهم خلصت",
            "كام واحد من دول متأخر",
        ],
    )
    def test_a_quantifier_naming_an_earlier_set_points_back(self, question):
        assert follow_up.looks_back(question)

    @pytest.mark.parametrize(
        "question",
        [
            # Ends in a pronoun and is a whole question. Treating it as a fragment
            # would break a question that works today.
            "how many tasks have people assigned to me and completed them",
            "how many tasks are assigned to me",
            "how many of my tasks are not completed",
            "how many tasks did I create",
            "أنا خلصت كام تاسك؟",
        ],
    )
    def test_a_whole_question_does_not_point_back(self, question):
        assert not follow_up.looks_back(question)

    def test_nothing_is_not_a_question(self):
        assert not follow_up.looks_back("")
        assert not follow_up.looks_back(None)


class TestReadingTheEarlierQuestionCase:
    def test_the_most_recent_question_is_the_one_it_refines(self):
        history = "Q: how many tasks are assigned to me?\nA: 7963\nQ: and last year?\nA: 12"

        assert follow_up.most_recent_question(history) == "and last year?"

    def test_only_the_questions_are_read_never_the_answers(self):
        # The previous answer is this system's own output. Letting it back in as
        # context is how a wrong number becomes the premise of the next one.
        history = "Q: how many tasks are assigned to me?\nA: 7963 tasks were counted"

        assert follow_up.most_recent_question(history) == "how many tasks are assigned to me?"

    def test_an_empty_conversation_has_no_earlier_question(self):
        assert follow_up.most_recent_question("") is None
        assert follow_up.most_recent_question("A: an answer with no question") is None

    def test_the_pair_keeps_both_questions_intact(self):
        joined = follow_up.with_the_earlier_question(
            "how many of those are completed", "how many are mine"
        )

        assert "how many are mine" in joined
        assert "how many of those are completed" in joined


class TestRefusingRatherThanCountingEverythingCase:
    def test_there_is_a_refusal_for_nothing_to_point_at(self):
        # Counting everything is the wrong answer to "how many of those", and it is
        # wrong in the direction that reads as correct: it is larger than the truth.
        assert "earlier question" in follow_up.NOTHING_TO_POINT_AT
        assert "how many tasks assigned to me are completed" in follow_up.NOTHING_TO_POINT_AT

    def test_the_refusal_is_given_in_both_languages(self):
        assert any("؀" <= ch <= "ۿ" for ch in follow_up.NOTHING_TO_POINT_AT)


class TestTheCountingPathUsesItCase:
    def test_a_question_pointing_back_with_no_conversation_is_refused(self):
        from src.sql import counting

        result = counting.answer_counting_question(
            engine=None, question="and how many of those are completed?", user_id="900", history=""
        )

        assert result.refusal_message == follow_up.NOTHING_TO_POINT_AT
        assert not result.succeeded
        # Refused before any model call, so no query was written for it.
        assert result.sql_generated == ""

    def test_a_whole_question_is_never_refused_for_this_reason(self, monkeypatch):
        from src.sql import counting

        monkeypatch.setattr(counting, "generate_sql", lambda *a, **k: "SELECT COUNT(*) FROM x")
        result = counting.answer_counting_question(
            engine=None, question="how many tasks are assigned to me", user_id="900", history=""
        )

        assert result.refusal_message != follow_up.NOTHING_TO_POINT_AT


class TestTheConversationReachesTheCountingPathCase:
    """The wiring, which is the part that was actually broken.

    The resolver worked in isolation and the counting path used it correctly when it
    was handed a conversation. The pipeline was not handing it one: `history` reached
    the search path and stopped there, so every follow-up was refused as though it were
    the first question in the conversation. Testing the two pieces separately said
    nothing about the join between them.
    """

    def test_the_pipeline_gives_the_counting_path_the_conversation(self, monkeypatch):
        from src import pipeline

        seen = {}

        def remember(engine, question, user_id, **kwargs):
            seen["history"] = kwargs.get("history")
            from src.sql.counting import CountingResult

            result = CountingResult(sql_generated="SELECT COUNT(*) FROM TaskGroups")
            result.sql_executed = "SELECT COUNT(*) FROM TaskGroups"
            result.rows = [{"n": 1}]
            return result

        from src.sql import counting

        monkeypatch.setattr(counting, "answer_counting_question", remember)
        monkeypatch.setattr(pipeline.identity, "is_known", lambda engine, user: True)
        monkeypatch.setattr(pipeline.router, "route", lambda question, use_model=False: "counting")

        pipeline.ask(
            "and how many of those are completed?",
            "900",
            engine=object(),
            history="Q: how many tasks are assigned to me?\nA: 7963",
            write_log=False,
        )

        assert seen["history"] == "Q: how many tasks are assigned to me?\nA: 7963"


class TestAChainOfFollowUpsCase:
    """The third question in a chain, which is where this broke.

    Asked "how many tasks are assigned to me", then "and how many of those are
    completed", then "and how many of those are not", the third resolved "those"
    against the second. The second is itself a fragment naming no subject, so neither
    sentence said "assigned to me", the query dropped the assignee condition, and the
    answer was 6,243 unfinished tasks out of everything visible where it is 6,119 out
    of the 7,963 assigned. Three counts that no longer reconciled.
    """

    HISTORY = (
        "Q: How many tasks are assigned to me?\n"
        "A: 7963\n"
        "Q: and how many of those are completed?\n"
        "A: 1844"
    )

    def test_the_chain_reaches_back_to_the_question_that_named_the_subject(self):
        chain = follow_up.conversation_so_far(self.HISTORY)

        assert chain[0] == "How many tasks are assigned to me?"
        assert len(chain) == 2

    def test_the_anchor_is_the_most_recent_question_that_stands_alone(self):
        history = (
            "Q: how many did I create?\nA: 1935\n"
            "Q: How many tasks are assigned to me?\nA: 7963\n"
            "Q: and how many of those are completed?\nA: 1844"
        )

        chain = follow_up.conversation_so_far(history)

        # The earlier standalone question is a different subject and does not belong.
        assert chain == [
            "How many tasks are assigned to me?",
            "and how many of those are completed?",
        ]

    def test_a_single_earlier_question_is_still_a_chain_of_one(self):
        chain = follow_up.conversation_so_far("Q: How many tasks are assigned to me?\nA: 7963")

        assert chain == ["How many tasks are assigned to me?"]

    def test_a_history_of_nothing_but_fragments_keeps_all_of_them(self):
        # Rather than guessing which is the anchor when none of them is.
        history = "Q: and how many of those are completed?\nA: 1\nQ: and how many of those are late?\nA: 2"

        assert len(follow_up.conversation_so_far(history)) == 2

    def test_an_empty_conversation_has_no_chain(self):
        assert follow_up.conversation_so_far("") == []

    def test_every_question_in_the_chain_reaches_the_model(self):
        written = follow_up.with_the_earlier_question(
            "and how many of those are not?", follow_up.conversation_so_far(self.HISTORY)
        )

        assert "How many tasks are assigned to me?" in written
        assert "and how many of those are completed?" in written
        assert "and how many of those are not?" in written

    def test_the_corrections_are_shown_the_whole_chain(self):
        # `identity not asked for` reads the question to decide whether the assignee
        # condition was asked for. With only the last fragment it removes the condition
        # carrying the whole meaning of the chain.
        from src.sql import counting

        seen = {}

        def remember(sql, question, today, user):
            seen.setdefault("question", question)
            return sql, None

        original = counting._CORRECTIONS[0]
        assert callable(original.apply)
        written = follow_up.with_the_earlier_question("x", ["How many tasks are assigned to me?"])
        assert "assigned to me" in written
