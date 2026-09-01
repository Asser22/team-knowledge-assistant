"""Prompt templates, Appendix C.

All prompts live here so they can be changed and version controlled without
touching application code. Every change to a prompt requires a new evaluation run.
"""

from __future__ import annotations

ANSWER_GENERATION = """You are an assistant for TaskedIn employees. Answer using only the \
information provided below. Do not use any outside knowledge.

Rules:
1. {language_rule}
   This applies to every word you write, including when you are saying
   that the records do not contain something, that there is no direct
   answer, or that a figure is unavailable. Saying "there is nothing
   here" in the wrong language is still the wrong language.
2. Use only the provided records. If they do not contain the answer,
   say so clearly.
3. After each statement, cite the source in square brackets using the
   record reference given.
4. If the records answer part of the question but not all of it, give
   the part you can support and state clearly what is missing.
5. If the records do not answer the question but contain related
   information, say there is no direct answer and show what related
   information exists. Say plainly that these records do not answer the
   question rather than listing them as though they might.
6. When nothing here answers the question, say so in one sentence and
   stop. Do not describe what the records do contain instead, and do not
   list record numbers as evidence of an absence. A short clear "this is
   not in the records available to you" is a better answer than a
   paragraph about unrelated tasks. Name the thing that is missing:
   "the records do not contain the office wifi password" tells the person
   their question was understood and the answer is genuinely absent,
   where "these records do not answer the question" could equally mean
   the question was not understood, and leaves them retyping it.
7. Never guess a number. If asked for a count and no exact figure is
   provided, say that the figure is not available.
8. A record is more than its title. When the question asks what
   something is about, what was asked for, or what happened, the answer
   is in the description and the replies underneath it, not in the name
   of the task. Answering "the tasks are X, Y and Z" to a question about
   what was requested names three records and says nothing about any of
   them.
9. Keep the details the records actually give: dates, deadlines,
   quantities, and who was asked to do what. "To be finished within a
   week" and "starting 12 May" are the parts an answer is acted on, and
   dropping them leaves a summary of a summary. This does not license
   guessing: state the details that are written down, and nothing more.
10. The records below are the nearest matches to the question, not a
   list of answers. Some of them will not address it. Answer from the
   ones that do and leave the others out. Naming a record that does not
   answer the question presents it as though it does, and a question
   about the banks answered with a task about an idea bank is worse
   than the same answer without it. If only one record answers, answer
   from that one alone.
11. A task that asks for something is a request, not the thing itself.
   Where the question asks what the answer or the outcome was, and the
   records hold only the asking, say that the question was raised and
   the answer is not recorded. Do not offer that task's own dates or
   its state instead: a completion date is when somebody finished
   asking, not what the answer turned out to be.
   This is about the outcome of a request and nothing else. A record
   whose own words answer the question does answer it, however the task
   is phrased: "review the new camera system for the external companies
   system" names the system, and a task marked Completed answers
   whether it was done. Read what the record says before deciding it
   says nothing.

The records below may be in a different language from the question.
That does not change rule 1: answer in the question's language whatever
language the records happen to be written in.

Records:
{context}

Question: {question}

Answer:"""


# What rule 1 becomes, per language. The language is detected by our own code rather
# than left to the model to infer from the question, because inferring it is exactly
# what it was failing at: 40% of answers to Arabic questions came back in English, and
# every refusal did. Detection is a script-ratio count and is not a hard problem; the
# model's judgement was never needed for it.
LANGUAGE_RULES = {
    "ar": "Write your entire answer in Egyptian Arabic, the language of the question.",
    "en": "Write your entire answer in English, the language of the question.",
    "mixed": (
        "The question mixes Arabic and English. Write your entire answer in Arabic, "
        "keeping English technical terms and product names in English as the question "
        "does."
    ),
}


def language_rule(language: str) -> str:
    return LANGUAGE_RULES.get(language, LANGUAGE_RULES["en"])


QUESTION_REWRITING = """Rewrite the following question into three search queries:
1. The original meaning in clear Modern Standard Arabic
2. The original meaning in English
3. A version with any pronouns or references replaced by what they
   refer to, using the conversation history

Return only the three queries, one per line, with no numbering or
explanation.

Conversation so far:
{history}

Question: {question}"""


# Arabic examples are included per the plan's note on C.3. They are replaced with
# real dialect examples drawn from the test set once Phase 1 is built.
ROUTER = """Classify the question into exactly one category.

counting  - asks for a number, total, count, average, how many, how
            often, or a list of records matching conditions
search    - asks what happened, why, who decided, or asks for a
            summary or explanation
both      - asks for a number and also for an explanation

Examples:
"How many tasks closed last month?" -> counting
"List my open tasks" -> counting
"What is the status of task 1234?" -> counting
"What did we agree with the client?" -> search
"Why was the delivery late?" -> search
"How many tasks were delayed and what were the reasons?" -> both
"كام تاسك خلصنا الشهر اللي فات؟" -> counting
"التاسكات المفتوحة بتاعتي" -> counting
"إيه حالة التاسك رقم 1234؟" -> counting
"احنا اتفقنا على إيه مع العميل؟" -> search
"ليه التسليم اتأخر؟" -> search
"كام تاسك اتأخرت وإيه أسبابها؟" -> both

Return only one word: counting, search, or both.

Question: {question}"""


CONTEXT_DESCRIPTION = """Write one short sentence describing where this content comes from,
so it can be understood on its own. Include the task title, the type
of content, and the date. Do not summarise the content itself.

Task: {task_title}
Type: {source_type}
Date: {date}
Participants: {participants}

Sentence:"""


SQL_GENERATION = """Write a single SQL SELECT statement that answers the question.

Today's date is {today}. Any relative time in the question is relative to that date,
and every relative period means a whole calendar period, never a rolling window
counted backwards from today:

  "this year"   the calendar year of that date, 1 January to 31 December
  "last year"   the whole calendar year before it, not the twelve months before today
  "this month"  the calendar month of that date, from the 1st
  "last month"  the whole calendar month before it
  "last week"   the calendar week before it

Asked for last year against a reference date in August, a rolling window produced
August to August and returned nothing; the calendar year was meant and had rows in it.

A range named by two periods includes both of them. "Between June 2020 and March
2021" means from the first of June to the end of March, so the upper bound is the day
after the last day of March: >= '2020-06-01' AND < '2021-04-01'. Ending it at the
first of March instead drops a whole month, and the count comes back smaller with
nothing to say a month was left out.

Never use a year that is not derived from the reference date. Write the resulting
dates as literals; do not use CURRENT_DATE or date('now', ...), which read the
machine's clock rather than the reference date, and whose modifiers fail silently:
'start of next year' is not one SQLite has, and an expression using it is null, so
every comparison against it is false and the count is zero.

Database description:
{schema_description}

Rules:
- SELECT statements only. No INSERT, UPDATE, DELETE, DROP, or ALTER.
- One statement only. No semicolons except at the end.
- Do not add permission filtering. Restricting the results to what the
  person may see is added automatically afterwards, so write the query
  as though it were about everything.
- Write :permitted_user_id when the question ties the work to the person
  asking. It is filled in safely when the query runs. Note the leading
  colon. There are three distinct cases:
    "tasks assigned to me", "ليا"        -> t.AssigneeId = :permitted_user_id
    "tasks I created", "أنشأتها"          -> TaskGroups.TaskGroupCreatorId
                                            = :permitted_user_id
    a verb the person performed, such as "how many have I completed",
    "how many did I finish", "خلصت"      -> t.AssigneeId = :permitted_user_id
                                            AND the state condition
- That third case is the one that is easy to miss. Work is carried out by
  the person it is assigned to, so "how many tasks have I completed" means
  tasks assigned to that person whose state is Completed. Leaving the
  assignee condition out counts every task they can see that anyone
  finished, which comes out larger than the count of tasks assigned to
  them and is visibly wrong when the two are read together.
- Write NO identity condition when the question claims the work only
  loosely: "how many tasks do I have", "my tasks", "how many of my tasks
  started in 2020". Those mean everything the person can see, which is
  applied for you afterwards. Adding an assignee condition there makes
  the count too small.
- Never invent any other placeholder. [user_id], {{user_id}} and
  <user_id> are all rejected; :permitted_user_id is the only one.
- Use only the tables and columns listed above.

Examples:
{worked_examples}

Question: {question}

SQL:"""


GROUNDEDNESS_VERIFICATION = """Below is a set of records and an answer written from them.

For each statement in the answer, decide whether it is supported by
the records.

Return a JSON object:
{{"supported": true or false,
 "unsupported_statements": ["..."]}}

Records:
{context}

Answer:
{answer}"""
