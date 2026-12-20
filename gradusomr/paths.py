"""Where things live on this machine.

Code is in this repo; everything large is local, outside it, under
GRADUSOMR_HOME (default ~/gradusomr: the venv and data/). GRADUSOMR_DATA
(default $GRADUSOMR_HOME/data) holds the fetched corpora, the rendered
shards, runs and checkpoints. Not under AppData: the Claude desktop app is
an MSIX package, and what its processes write to %LOCALAPPDATA% lands in the
app's private copy, which nothing outside the app sees and an uninstall
deletes (gradusomr's first 18 GB went there). text2music and the OMR
toolkit are in this repo (tools/vendor_gradus.py). GRADUS_SERVER names a
Gradus checkout's `server/` folder, needed only to import a print into Gradus
and to fetch the Mozart corpus as Gradus keeps it.
"""
from __future__ import annotations

import os
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def home() -> Path:
    env = os.environ.get("GRADUSOMR_HOME")
    if env:
        return Path(env)
    return Path.home() / "gradusomr"


def data_dir() -> Path:
    env = os.environ.get("GRADUSOMR_DATA")
    return Path(env) if env else home() / "data"


def corpus_dir() -> Path:
    return data_dir() / "corpus"


def shards_dir() -> Path:
    return data_dir() / "shards"


def runs_dir() -> Path:
    return data_dir() / "runs"


def prints_dir() -> Path:
    """The prints the GUI reads, and its output (`out/`): GRADUSOMR_PRINTS, else
    `scans/` in a checkout of the repository, else `$GRADUSOMR_HOME/prints` (the
    Windows installer puts the code in a folder of programs, not of documents)."""
    env = os.environ.get("GRADUSOMR_PRINTS")
    if env:
        return Path(env)
    if (REPO / "pyproject.toml").is_file():
        return REPO / "scans"
    return home() / "prints"


def checkpoint(run: str = "lector-v5") -> Path:
    """A released reader's weights: fetched into `runs/` (`gradusomr.model.fetch`),
    else the copy the Windows installer puts beside the code (`models/<run>.pt`).
    The first when neither is there, so the error names where to fetch it."""
    fetched = runs_dir() / run / "best.pt"
    shipped = REPO / "models" / f"{run}.pt"
    return shipped if not fetched.exists() and shipped.exists() else fetched


def gradus_server() -> Path:
    env = os.environ.get("GRADUS_SERVER")
    if env:
        return Path(env)
    return REPO.parent / "gradus" / "server"

