"""Is this machine ready to be left running for the night?

    python -m scripts.check_services

`scripts.check_setup` verifies the environment gate from section 4.4 and loads both
models to do it, which takes minutes and holds several gigabytes. That is the right
check before starting a phase and the wrong one before an unattended queue, where
what matters is narrower and must be answered in seconds: are the services up, are
the models on disk, is the data where the queue expects it, and is there room to
finish.

Everything here is a precondition of the queue in scripts/overnight.sh. A failure
means the night would be spent producing nothing, so it is reported as a failure
rather than a warning, and the queue's first step is this file.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import config
from src.config import PROJECT_ROOT

PASS, FAIL, WARN = "pass", "fail", "warn"

# The queue needs the working model and, at step 15, both comparison models. Named
# here rather than in the shell script so one place decides what the night requires.
REQUIRED_MODELS = ["gemma3:12b", "gemma3:4b"]
COMPARISON_MODELS_FILE = "logs/comparison-models.txt"

# Step 16 rebuilds the full index. The 6,668 group slice is about 100MB; all 165,838
# groups is roughly twenty-five times that, and Qdrant needs room for the segments it
# writes while merging as well as the result.
DISK_HEADROOM_GB = 25.0


def check_qdrant() -> tuple[str, str]:
    try:
        from src.search import collection

        client = collection.get_client()
        names = [c.name for c in client.get_collections().collections]
    except Exception as exc:
        return FAIL, (
            f"Qdrant did not respond at {config.get('qdrant', 'url')}: {exc}\n"
            "         start it with: make services"
        )
    return PASS, f"Qdrant responds, {len(names)} collection(s): {', '.join(names) or 'none yet'}"


def answers_a_prompt(model: str) -> str | None:
    """None if the model answers, otherwise why it did not.

    Being listed is not the same as being usable. On this machine `ollama list`
    reported gemma3:12b while `ollama show gemma3:12b` said "model not found" and
    every generate call returned "does not support generate": a manifest left stale
    by an older Ollama. Nothing about the listing gave that away, and the night would
    have failed one question at a time, in every run, for hours.

    So each required model is asked to answer something. It is the same distinction
    the project makes everywhere else — a number nobody checked is not a result, and a
    model nobody called is not a working model.
    """
    from src.generate import llm

    try:
        reply = llm.generate("Reply with the single word: ready", model=model, max_tokens=10)
    except Exception as exc:
        return f"{type(exc).__name__}: {str(exc)[:110]}"
    return None if reply.strip() else "returned an empty response"


def check_ollama() -> tuple[str, str]:
    from src.generate import llm

    available = llm.available_models()
    if not available:
        return FAIL, "Ollama is not running or has no models. Start it, then: ollama list"

    # Ollama reports names with an explicit tag; a bare name in the required list
    # should still match the tagged one it pulled.
    def present(wanted: str) -> bool:
        return any(m == wanted or m.startswith(wanted + ":") for m in available)

    missing = [m for m in REQUIRED_MODELS if not present(m)]
    if missing:
        return FAIL, (
            f"missing: {', '.join(missing)}\n"
            f"         available: {', '.join(available)}\n"
            f"         pull them first: ollama pull {missing[0]}"
        )

    broken = {m: reason for m in REQUIRED_MODELS if (reason := answers_a_prompt(m))}
    if broken:
        return FAIL, "\n         ".join(
            [f"listed but will not answer: {model} — {reason}" for model, reason in broken.items()]
            + [f"Re-pull it: ollama rm {next(iter(broken))} && ollama pull {next(iter(broken))}"]
        )

    return PASS, f"all {len(REQUIRED_MODELS)} required models answered a prompt"


def check_comparison_models() -> tuple[str, str]:
    """Step 15 compares two models and refuses to start if either is absent.

    It runs eight hours into the night, so an absent model is found at two in the
    morning and the step is lost. The names are read from the same file the queue
    passes to compare_models.py, so this cannot check something the queue will not run.
    """
    path = PROJECT_ROOT / COMPARISON_MODELS_FILE
    if not path.exists():
        return WARN, f"{COMPARISON_MODELS_FILE} does not exist; step 15 will use its defaults"

    from src.generate import llm

    wanted = path.read_text(encoding="utf-8").split()
    available = llm.available_models()
    missing = [m for m in wanted if m not in available]
    if missing:
        return FAIL, (
            f"step 15 would compare {' and '.join(wanted)}, but {', '.join(missing)} "
            "is not pulled.\n         Pull it now or step 15 is lost eight hours from here."
        )

    # Asked to answer, not merely to exist. Step 15 is eight hours in and takes two
    # more; a model that is listed and unusable costs both.
    broken = {m: reason for m in wanted if (reason := answers_a_prompt(m))}
    if broken:
        return FAIL, "\n         ".join(
            f"step 15 would compare {model}, which will not answer — {reason}"
            for model, reason in broken.items()
        )

    return PASS, f"step 15 can compare {' and '.join(wanted)}, and both answered"


def check_embedding_models_are_cached() -> tuple[str, str]:
    """The weights must already be on disk.

    Downloading them is not the problem; downloading them at step 6 with no attention
    on the machine is, because a failed download is indistinguishable in the log from
    a failed ingestion.
    """
    from huggingface_hub import scan_cache_dir

    try:
        cache = scan_cache_dir()
    except Exception as exc:
        return WARN, f"could not read the Hugging Face cache: {exc}"

    cached = {repo.repo_id for repo in cache.repos}
    wanted = [config.get("models", "embedding"), config.get("models", "reranker")]
    missing = [w for w in wanted if w not in cached]
    if missing:
        return FAIL, (
            f"not downloaded: {', '.join(missing)}\n         run: python -m scripts.download_models"
        )
    return PASS, f"both model repositories are cached ({', '.join(wanted)})"


def check_database() -> tuple[str, str]:
    database = PROJECT_ROOT / "data" / "taskedin.db"
    if not database.exists():
        return FAIL, (
            "data/taskedin.db is missing. Copy it across, or rebuild it from the dump:\n"
            "         python -m scripts.load_sqlserver_dump"
        )

    from sqlalchemy import create_engine, text

    try:
        engine = create_engine(f"sqlite:///{database}")
        with engine.connect() as connection:
            groups = connection.execute(text("SELECT count(*) FROM TaskGroups")).scalar_one()
            tasks = connection.execute(text("SELECT count(*) FROM Tasks")).scalar_one()
    except Exception as exc:
        return FAIL, f"data/taskedin.db did not answer a query: {exc}"

    if groups == 0:
        return FAIL, "data/taskedin.db has no task groups, so every run would score zero"
    size_gb = database.stat().st_size / 1e9
    return PASS, f"{groups:,} task groups and {tasks:,} tasks in {size_gb:.2f}GB"


def check_testset() -> tuple[str, str]:
    """Every evaluation step reads this. A malformed entry fails each of them
    identically, seven times over, which reads in the summary as seven problems."""
    try:
        sys.path.insert(0, str(PROJECT_ROOT))
        from eval.run_eval import load_testset

        entries = load_testset()
    except Exception as exc:
        return FAIL, f"the test set did not load: {exc}"

    if not entries:
        return FAIL, "the test set is empty"
    counting = sum(1 for e in entries if e.category.value == "counting")
    privacy = sum(1 for e in entries if e.category.value == "privacy")
    return PASS, f"{len(entries)} questions ({counting} counting, {privacy} privacy)"


def check_disk_space() -> tuple[str, str]:
    free_gb = shutil.disk_usage(PROJECT_ROOT).free / 1e9
    if free_gb < DISK_HEADROOM_GB:
        return FAIL, (
            f"{free_gb:.1f}GB free, and the full index at step 16 needs about "
            f"{DISK_HEADROOM_GB:.0f}GB of headroom"
        )
    return PASS, f"{free_gb:.1f}GB free"


def check_machine_will_stay_awake() -> tuple[str, str]:
    """A queue that runs for twelve hours on a machine that sleeps after one runs for
    one hour. Checked rather than assumed, because the symptom in the morning is a
    summary that simply stops mid-step with no error in any log."""
    try:
        settings = subprocess.run(
            ["pmset", "-g"], capture_output=True, text=True, timeout=15
        ).stdout
    except Exception as exc:
        return WARN, f"could not read the power settings: {exc}"

    for line in settings.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == "sleep":
            if parts[1] == "0":
                return PASS, "system sleep is disabled, so the queue will not be suspended"
            return FAIL, (
                f"the system sleeps after {parts[1]} minutes and would suspend the queue.\n"
                "         Run the queue under: caffeinate -dimsu bash scripts/overnight.sh"
            )
    return WARN, "no system sleep setting was reported by pmset"


def check_memory_headroom() -> tuple[str, str]:
    """Not a gate, a warning worth reading before committing to a night.

    On the 8GB laptop memory pressure made the re-ranker return silently wrong
    scores. Step 3 tests for that directly and is the real gate; this only says how
    much room there is before it is tested.
    """
    try:
        total_gb = (
            int(
                subprocess.run(
                    ["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=10
                ).stdout.strip()
            )
            / 1e9
        )
    except Exception as exc:
        return WARN, f"could not read the memory size: {exc}"

    heavy = []
    try:
        listing = subprocess.run(
            ["ps", "-Ao", "rss=,comm="], capture_output=True, text=True, timeout=20
        ).stdout
        for line in listing.splitlines():
            rss, _, command = line.strip().partition(" ")
            megabytes = int(rss) / 1024
            if megabytes > 400 and "ollama" not in command.lower():
                heavy.append(f"{Path(command.strip()).name} {megabytes:.0f}MB")
    except Exception:
        pass

    detail = f"{total_gb:.0f}GB of memory"
    if heavy:
        detail += f"; large processes running: {', '.join(sorted(heavy)[:4])}"
        detail += "\n         Closing them gives the re-ranker and the 12B model more room."
    return (WARN if heavy else PASS), detail


CHECKS = [
    ("Qdrant is up", check_qdrant),
    ("Ollama has the models the queue needs", check_ollama),
    ("The step 15 comparison models are pulled", check_comparison_models),
    ("BGE-M3 and the re-ranker are downloaded", check_embedding_models_are_cached),
    ("The database is present and populated", check_database),
    ("The test set loads", check_testset),
    ("There is disk space for the full index", check_disk_space),
    ("The machine will not sleep", check_machine_will_stay_awake),
    ("Memory headroom", check_memory_headroom),
]


def main() -> int:
    print("Preflight for the overnight queue\n")

    results = []
    for label, check in CHECKS:
        try:
            status, detail = check()
        except Exception as exc:
            status, detail = FAIL, f"the check raised {type(exc).__name__}: {exc}"
        results.append((label, status))
        symbol = {PASS: "ok  ", FAIL: "FAIL", WARN: "warn"}[status]
        print(f"[{symbol}] {label}")
        print(f"         {detail}")

    failures = [label for label, status in results if status == FAIL]
    warnings = [label for label, status in results if status == WARN]

    print(
        f"\n{len(results) - len(failures) - len(warnings)} passed, "
        f"{len(warnings)} warning(s), {len(failures)} failure(s)"
    )

    if failures:
        print("\nThe queue would waste the night. Fix these first:")
        for label in failures:
            print(f"  - {label}")
        return 1

    print("\nReady. Nothing below this point needs attention until the morning.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
