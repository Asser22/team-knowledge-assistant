# Setup

Covers section 4 of the implementation plan. For what you are installing and why,
read `how-it-works.md`. Run `python -m scripts.check_setup` at
the end; it verifies every item in the section 4.4 gate.

## What you need

| Component | Purpose | Notes |
| --- | --- | --- |
| Python 3.11 or later | Application code | 3.13 is what this was built against |
| Docker | Running Qdrant | See the note below if Docker Desktop is not installed |
| Ollama | Running the language model locally | |
| Qdrant, via Docker | Vector search database | `docker compose up -d` |
| PostgreSQL, or the existing task database | Structured task data for counting | SQLite stands in until the real connection exists |
| Git | Version control, excluding data | |

## Steps

### 1. Python environment

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Docker and Qdrant

```bash
docker compose up -d
curl http://localhost:6333/          # should return the version
```

**If Docker Desktop is not installed.** On macOS, [colima](https://github.com/abiosoft/colima)
runs a Docker daemon in a small VM and works with the ordinary `docker` CLI:

```bash
brew install colima docker-compose
mkdir -p ~/.docker/cli-plugins
ln -sfn /opt/homebrew/opt/docker-compose/bin/docker-compose ~/.docker/cli-plugins/docker-compose
colima start --cpu 2 --memory 3 --disk 15
```

If `docker compose` then fails with `docker-credential-desktop: executable file not
found`, a leftover Docker Desktop setting is pointing at a credential helper that is
no longer installed. Remove the `credsStore` line from `~/.docker/config.json`.

### 3. Ollama and the language model

```bash
ollama pull gemma3:12b
```

Pull the smaller model first and get the system working end to end before pulling
Gemma-3-27B, which needs 18 to 20 GB of memory. Section 11.4 of the design document
explains the model shortlist and why dialect scores decide it.

### 4. The search models

```bash
python -m scripts.download_models
```

Downloads BGE-M3 (embedding, about 2 GB) and BGE-reranker-v2-m3 (re-ranking, about
2 GB), then verifies both load and handle Arabic.

### 5. The sample data

Place it in `data/`. That folder is excluded from source control. Confirm:

```bash
git check-ignore -q data/anything.json && echo "data is ignored"
```

### 6. The read-only database account

The counting path runs SQL that a language model wrote. Our code checks every
statement before running it, but that is the second line of defence. The first is
an account that physically cannot modify anything:

Generate the exact statements rather than copying them, because the copy in this
document was wrong for months: it granted SELECT on `tasks` and `task_assignees`,
the schema assumed before Phase 0, tables that do not exist in the real database.
An account created from it would have had access to nothing the system reads, and
the symptom would have been empty answers rather than a permission error.

```bash
python -m scripts.print_grants                 # PostgreSQL
python -m scripts.print_grants --dialect mssql # SQL Server
```

It reads `sql.allowed_tables` from `config.yaml`, so the grants and the allow list
cannot drift apart again — a query that somehow gets past the allow list still
cannot read anything else, because the account has no rights to it.

Put the connection string in `.env` as `TASKEDIN_DB_URL`.

`check_setup` verifies this by attempting to create a table and expecting the
attempt to be refused.

### 7. Verify the gate

```bash
python -m scripts.check_setup
```

Every item in section 4.4 is checked. Warnings about the data folder and the
database connection are expected until the sample data and credentials arrive. Any
failure must be fixed before Phase 0.

## Disk and memory

Loading the models needs real headroom:

- BGE-M3 and the re-ranker: about 2 GB each on disk, roughly 2 GB of memory each
  when loaded
- Gemma-3-12B: 8.1 GB on disk, 8 to 10 GB of memory
- Gemma-3-27B: 18 to 20 GB of memory, which the recommended 48 GB card in section
  16.3 is sized for

On a machine with 8 GB of RAM the models load but are slow, and loading the
embedding model and the language model at the same time will swap. That is
acceptable for correctness work, since the proof of concept explicitly does not
measure speed, but the final measurement should be taken on the server described
in section 16.

## Configuration

`config.yaml` holds every tunable value, matching Appendix D. Anything that is a
credential or environment specific goes in `.env`; copy `.env.example` and fill it
in when the connection details arrive.

The service URLs can also be overridden by environment variables (`QDRANT_URL`,
`OLLAMA_HOST`) so the same config file works locally and on the TaskedIn server.
