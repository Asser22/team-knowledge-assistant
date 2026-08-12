"""Verifies the environment gate in section 4.4, to be confirmed before Phase 0.

    python -m scripts.check_setup

Every item the plan lists is checked here rather than by hand, so the same check
can be repeated on the TaskedIn server later.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import config
from src.config import PROJECT_ROOT

PASS = "pass"
FAIL = "fail"
WARN = "warn"


def check_python() -> tuple[str, str]:
    version = sys.version_info
    if version >= (3, 11):
        return PASS, f"Python {version.major}.{version.minor}.{version.micro}"
    return FAIL, f"Python {version.major}.{version.minor} is below the required 3.11"


def check_packages() -> tuple[str, str]:
    # ragas is deliberately absent; see the note in requirements.txt.
    required = [
        "llama_index",
        "qdrant_client",
        "FlagEmbedding",
        "sentence_transformers",
        "pandas",
        "fastapi",
        "uvicorn",
        "sqlalchemy",
        "pytest",
        "ollama",
        "yaml",
    ]
    missing = []
    for name in required:
        try:
            __import__(name)
        except ImportError:
            missing.append(name)
    if missing:
        return FAIL, f"missing packages: {', '.join(missing)}"
    return PASS, f"all {len(required)} required packages import"


def check_docker() -> tuple[str, str]:
    try:
        result = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return FAIL, "docker is not available"

    if result.returncode != 0:
        return FAIL, "docker is installed but the daemon is not running"
    return PASS, f"docker daemon {result.stdout.strip()}"


def check_qdrant() -> tuple[str, str]:
    try:
        from src.search import collection

        client = collection.get_client()
        collections = [c.name for c in client.get_collections().collections]
    except Exception as exc:
        return FAIL, f"Qdrant did not respond at {config.get('qdrant', 'url')}: {exc}"

    return PASS, f"Qdrant responds, {len(collections)} collection(s): {collections or 'none yet'}"


def check_ollama() -> tuple[str, str]:
    from src.generate import llm

    models = llm.available_models()
    if not models:
        return FAIL, "Ollama is not running or has no models; run: ollama pull gemma3:12b"

    wanted = config.get("models", "generation")
    if not any(m.startswith(wanted.split(":")[0]) for m in models):
        return WARN, f"models present {models}, but the configured model {wanted} is not among them"
    return PASS, f"Ollama has {wanted} (available: {', '.join(models)})"


def check_ollama_responds() -> tuple[str, str]:
    """A small model must answer a test prompt, including in Arabic."""
    from src.generate import llm

    try:
        english = llm.generate("Reply with the single word: ready", max_tokens=10)
        arabic = llm.generate("رد بكلمة واحدة بس: تمام", max_tokens=10)
    except Exception as exc:
        return FAIL, f"the model did not answer a test prompt: {exc}"

    if not english.strip() or not arabic.strip():
        return FAIL, "the model returned an empty response"
    has_arabic = any("؀" <= c <= "ۿ" for c in arabic)
    detail = f"English: {english.strip()[:30]!r}, Arabic: {arabic.strip()[:30]!r}"
    if not has_arabic:
        return WARN, f"the model answered but produced no Arabic script. {detail}"
    return PASS, detail


def check_embedding_model() -> tuple[str, str]:
    """The embedding model must load and convert a test sentence, including an Arabic one."""
    try:
        from src.search import embedder

        english = embedder.embed_one("the client asked to delay delivery by one week")
        arabic = embedder.embed_one("العميل طلب تأجيل التسليم أسبوع")
    except Exception as exc:
        return FAIL, f"the embedding model did not load: {exc}"

    if len(arabic.dense) != 1024:
        return FAIL, f"unexpected dense dimension {len(arabic.dense)}, expected 1024"
    if not arabic.sparse or not english.sparse:
        return FAIL, "the model returned no sparse representation; keyword search needs it"
    return PASS, (
        f"BGE-M3 loaded, dense dimension {len(arabic.dense)}, "
        f"sparse terms Arabic {len(arabic.sparse)} / English {len(english.sparse)}"
    )


def check_reranker() -> tuple[str, str]:
    try:
        from src.search import embedder

        scores = embedder.rerank(
            "why was the delivery delayed?",
            ["العميل طلب تأجيل التسليم أسبوع", "the office coffee machine is broken"],
        )
    except Exception as exc:
        return FAIL, f"the reranker did not load: {exc}"

    if scores[0] <= scores[1]:
        return WARN, f"the reranker scored the irrelevant passage no lower: {scores}"
    return PASS, f"reranker loaded, relevant {scores[0]:.3f} vs irrelevant {scores[1]:.3f}"


def check_database_is_read_only() -> tuple[str, str]:
    """The database account must physically be unable to modify anything.

    Section 19.3 requires every connection to be read only, and Phase 6 Step 4
    requires an account that "physically cannot modify anything". The query
    checker in our code is the second line of defence, not the first, so this
    verifies the account itself by attempting a write and expecting it to fail.
    """
    url = os.environ.get("TASKEDIN_DB_URL")
    if not url:
        return WARN, "no TASKEDIN_DB_URL is set yet, so the counting path is unavailable"

    from sqlalchemy import create_engine, text

    engine = create_engine(url)
    probe_table = "taskedin_readonly_probe"

    try:
        with engine.connect() as connection:
            connection.execute(text(f"CREATE TABLE {probe_table} (x integer)"))
            connection.commit()
    except Exception:
        return PASS, "the database account rejected a write, as a read only account must"

    # The write succeeded, which means the account can modify data. Clean up the
    # probe table, then fail: this is a blocking problem, not a warning.
    try:
        with engine.connect() as connection:
            connection.execute(text(f"DROP TABLE {probe_table}"))
            connection.commit()
    except Exception:
        return FAIL, (
            f"the database account created the table {probe_table} and could not drop it. "
            "The account is not read only, and a stray table was left behind. Remove it by hand "
            "and use a read only account."
        )

    return FAIL, (
        "the database account was able to create and drop a table, so it is not read only. "
        "Create the chatbot_ro account with SELECT only, as section 10.3 requires."
    )


def check_data_folder() -> tuple[str, str]:
    data_dir = PROJECT_ROOT / "data"
    if not data_dir.exists():
        return FAIL, "the data folder does not exist"

    contents = [p for p in data_dir.iterdir() if p.name not in (".gitkeep", "logs")]
    if not contents:
        return WARN, "the data folder is empty; the sample data has not arrived yet"
    return PASS, f"data folder contains {len(contents)} item(s)"


def check_git_excludes_data() -> tuple[str, str]:
    gitignore = PROJECT_ROOT / ".gitignore"
    if not gitignore.exists():
        return FAIL, "there is no .gitignore, so data could be committed"

    text = gitignore.read_text(encoding="utf-8")
    if "data/" not in text:
        return FAIL, ".gitignore does not exclude data/"

    try:
        result = subprocess.run(
            ["git", "check-ignore", "-q", "data/anything.json"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            timeout=15,
        )
        if result.returncode != 0:
            return FAIL, "git does not actually ignore files under data/"
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return WARN, ".gitignore excludes data/, but git could not confirm it"

    return PASS, "git ignores everything under data/"


CHECKS = [
    ("Python 3.11 or later", check_python),
    ("Python packages installed", check_packages),
    ("Docker running", check_docker),
    ("Qdrant container responds", check_qdrant),
    ("Ollama installed with a model", check_ollama),
    ("Model answers a test prompt, English and Arabic", check_ollama_responds),
    ("Embedding model loads and converts Arabic", check_embedding_model),
    ("Re-ranking model loads", check_reranker),
    ("Database account is read only", check_database_is_read_only),
    ("Sample data present in the data folder", check_data_folder),
    ("Source control excludes the data folder", check_git_excludes_data),
]


def main() -> int:
    print("Checking the environment gate from section 4.4\n")

    results = []
    for label, check in CHECKS:
        try:
            status, detail = check()
        except Exception as exc:  # a check itself failing is a failure, not a crash
            status, detail = FAIL, f"the check raised {type(exc).__name__}: {exc}"
        results.append((label, status, detail))
        symbol = {PASS: "ok  ", FAIL: "FAIL", WARN: "warn"}[status]
        print(f"[{symbol}] {label}")
        print(f"         {detail}")

    failures = [r for r in results if r[1] == FAIL]
    warnings = [r for r in results if r[1] == WARN]

    print(
        f"\n{len(results) - len(failures) - len(warnings)} passed, "
        f"{len(warnings)} warning(s), {len(failures)} failure(s)"
    )

    if failures:
        print("\nDo not start Phase 0 until these are fixed:")
        for label, _, detail in failures:
            print(f"  - {label}: {detail}")
        return 1

    if warnings:
        print("\nWarnings are acceptable before the data arrives, but review them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
