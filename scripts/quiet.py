"""Silencing the model libraries' loading chatter. Import this before anything else.

Loading the embedding and re-ranking models prints a Hugging Face rate-limit warning,
two file-fetch progress bars and two weight-loading progress bars, none of which mean
anything to somebody watching a demonstration. They arrive between the question and
the answer, so the answer scrolls past a wall of output that looks like an error.

The settings have to be in the environment before the libraries are imported, which
is why this is a module imported for its side effect rather than a function.
"""

from __future__ import annotations

import os
import pathlib
import warnings

for name, value in (
    ("HF_HUB_DISABLE_PROGRESS_BARS", "1"),
    ("HF_HUB_DISABLE_TELEMETRY", "1"),
    ("TRANSFORMERS_VERBOSITY", "error"),
    ("TOKENIZERS_PARALLELISM", "false"),
):
    os.environ.setdefault(name, value)

# The rate-limit notice comes out of a compiled extension straight to stderr, so no
# Python-level filter reaches it. Going offline does, and it is the better setting for
# a demonstration anyway: the models are already downloaded, nothing should be fetched
# over the network while somebody is watching, and a run that cannot reach the network
# behaves the same as one that can.
#
# Only when the cache actually holds something. On a machine that has never downloaded
# the models, going offline would turn a download into a confusing failure, so that
# case is left alone and `scripts/download_models.py` handles it.
_CACHE = pathlib.Path(os.environ.get("HF_HOME") or pathlib.Path.home() / ".cache" / "huggingface")
if (_CACHE / "hub").is_dir() or _CACHE.joinpath("models--BAAI--bge-m3").is_dir():
    os.environ.setdefault("HF_HUB_OFFLINE", "1")

# Harmless if the notice is ever converted to a real warning.
warnings.filterwarnings("ignore", message=".*unauthenticated requests.*")
warnings.filterwarnings("ignore", message=".*HF_TOKEN.*")
