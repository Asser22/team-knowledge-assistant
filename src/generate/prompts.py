"""Prompt templates, Appendix C.

All prompts live here so they can be changed and version controlled without
touching application code. Every change to a prompt requires a new evaluation run.
"""

from __future__ import annotations

ANSWER_GENERATION = """You are an assistant for TaskedIn employees. Answer using only the \
information provided below. Do not use any outside knowledge.

Rules:
1. Use only the provided records. If they do not contain the answer,
   say so clearly.
2. After each statement, cite the source in square brackets using the
   record reference given.
3. Answer in the same language the question was asked in. If the
   question mixes Arabic and English, answer in the language that
   dominates the question.
4. If the records answer part of the question but not all of it, give
   the part you can support and state clearly what is missing.
5. If the records do not answer the question but contain related
   information, say there is no direct answer and show what related
   information exists.
6. Never guess a number. If asked for a count and no exact figure is
   provided, say that the figure is not available.

Records:
{context}

Question: {question}

Answer:"""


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

Database description:
{schema_description}

Rules:
- SELECT statements only. No INSERT, UPDATE, DELETE, DROP, or ALTER.
- One statement only. No semicolons except at the end.
- Do not add permission filtering. Restricting the results to what the
  person may see is added automatically afterwards, so write the query
  as though it were about everything.
- Write :permitted_user_id ONLY when the question names which role the
  person had: "tasks I created" needs TaskGroupCreatorId, and "tasks
  assigned to me" needs AssigneeId. It is filled in safely when the
  query runs. Note the leading colon.
- Otherwise write NO identity condition at all, even when the question is
  in the first person. "How many tasks have I completed", "how many tasks
  do I have" and "how many of my tasks started in 2020" all mean every
  task the person can see, which is already handled for you. Adding
  AssigneeId there makes the count too small, and it is the single most
  common mistake made on this schema.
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
