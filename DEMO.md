# Running the demonstration

Everything is already running on this machine. Qdrant is up, the model is loaded, and
all 290,903 pieces from the full seven years are indexed.

**It is a terminal, not a web interface.** There is a JSON API, but no screen was built
for the proof of concept.

---

## Before they arrive, run this once

It loads the models so the first question in front of them is not the slow one.

```bash
cd /Users/deathcode22/ChatBot/taskedin-chatbot
source .venv/bin/activate
python -m scripts.ask "ايه موضوع التأمين؟"
```

If that prints an answer with sources, everything works.

**Then pin the model in memory.** Ollama unloads it after about five minutes idle, and
reloading costs roughly 100 seconds. If he talks for five minutes between questions, the
next one is slow for a reason that has nothing to do with the system. This keeps it
resident for two hours:

```bash
curl -s http://localhost:11434/api/generate \
  -d '{"model":"gemma3:12b","prompt":"hi","keep_alive":"2h","stream":false}' -o /dev/null
```

Confirm with `ollama ps`. The right-hand column should say hours, not minutes.

---

## How long a question takes

**About 60 seconds cold, 25 to 40 seconds once the model is warm.** Counting questions
are quicker than search questions.

This is worth saying out loud before the first question rather than letting silence
happen. The honest framing:

> This is a desktop machine running the model locally, and every question re-reads the
> records from scratch. On the server it will be faster, and we have deliberately not
> measured speed yet because the proof of concept was about whether the answers are
> correct.

While it runs, that is the moment to say what is happening: it is searching 290,903
pieces, filtering out everything this person may not see, re-ranking what is left, and
only then writing an answer.

---

## The demonstration, in order

### 1. The scripted one, if you want structure

```bash
python -m scripts.demo_poc --collection taskedin_full --with-answers
```

Runs a dialect question, a mixed-language question, a counting question, a question the
data cannot answer, and the privacy comparison. Takes several minutes and prints its own
commentary.

### 2. Interactive, so he can ask his own

```bash
python -m scripts.ask
```

Then type questions. `user 4371` switches identity. `q` quits.

---

## Questions that are ready to ask

These are verified: the records exist and the answers are checked.

**Start here. Arabic, and it answers in Arabic.**
```
ايه موضوع التأمين؟
```
Answers that the insurance matter had to be finished in five working days with three
quotes, citing the task.

**A counting question. This is the one that impresses people.**
```
كام تاسك ليا بدأت في 2019؟
```
Returns **714**, and prints the exact database conditions it used. Say clearly: *this
number came from a database query, not from the model guessing.* It is verifiable, and
the model never estimates a number.

**Mixed Arabic and English, which is how people actually type.**
```
الـ business model بتاع الصيادلة اتعمل؟
```

**A question the data cannot answer.**
```
ايه باسورد الواي فاي بتاع المكتب؟
```
It says the records do not contain it, in Arabic, rather than inventing something. Worth
pausing on: refusing correctly is a feature, and most systems do not.

**The privacy demonstration. This is the most important thing you will show.**

Ask the same question as two different people:

```
ايه موضوع لمبات دبى؟
```
then
```
user 4371
```
then ask the identical question again.

The first person gets the answer. The second is told there is nothing available to them,
because the records were removed before the model saw anything. Say it plainly:

> The filter runs in our code before the model is involved. It is not an instruction the
> model could ignore. It has never failed in twenty-six evaluation runs.

---

## If something goes wrong

**A question errors.** The interactive tool catches it and keeps going. Move to the next
question.

**Everything is slow or nothing responds.**
```bash
curl -s localhost:6333/readyz && ollama ps
```
Qdrant should say ready and the model should be listed. If the model is not listed it
was unloaded for idleness and the next question reloads it, costing about 30 extra
seconds.

**You want to prove the number is real.** Open a second terminal:
```bash
sqlite3 data/taskedin.db "SELECT COUNT(*) FROM TaskGroups g WHERE (g.IsDeleted=0 OR g.IsDeleted IS NULL) AND g.StartDate>='2019-01-01' AND g.StartDate<'2020-01-01' AND (g.TaskGroupCreatorId=4352 OR g.Id IN (SELECT TaskGroupId FROM Tasks WHERE AssigneeId=4352 AND (IsDeleted=0 OR IsDeleted IS NULL)));"
```
It returns 714, the same number the chatbot gave.

---

## Three things to say while it runs

1. **Nothing leaves this machine.** The model, the index and the database are all local.
   No company data goes to any external service, and no model was trained on it.
2. **Every statement carries its source.** The `[task_db:2753]` after a sentence is the
   record it came from, and it can be opened.
3. **The numbers in the document are measured, not estimated.** Every one comes from a
   recorded run against all seven years, and there is a held-out set of questions the
   system was never tuned on.

---

## What to say if he asks about speed

Say it directly: it has not been measured and it was deliberately out of scope. The
proof of concept answered whether the answers are correct. Response time under real load
belongs on the production server, and section 16 of the document says exactly that.
