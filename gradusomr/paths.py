"""Where things live on this machine.

Code is in this repo; everything large is local, outside it:
GRADUSOMR_DATA (default %LOCALAPPDATA%/gradusomr/data) holds the fetched
corpora, the rendered shards, runs and checkpoints. GRADUS_SERVER names the
Gradus checkout's `server/` folder, whose text2music and `scripts.omr`
toolkit the pipeline uses for assembly and checking.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def home() -> Path:
    env = os.environ.get("GRADUSOMR_HOME")
    if env:
        return Path(env)
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return Path(base) / "gradusomr"


def data_dir() -> Path:
    env = os.environ.get("GRADUSOMR_DATA")
    return Path(env) if env else home() / "data"


def corpus_dir() -> Path:
    return data_dir() / "corpus"


def shards_dir() -> Path:
    return data_dir() / "shards"


def runs_dir() -> Path:
    return data_dir() / "runs"


def gradus_server() -> Path:
    env = os.environ.get("GRADUS_SERVER")
    if env:
        return Path(env)
    return REPO.parent / "gradus" / "server"


def use_gradus() -> Path:
    """Put the Gradus server on sys.path (text2music, scripts.omr)."""
    server = gradus_server()
    if not (server / "app" / "music" / "text2music.py").exists():
        raise RuntimeError(f"Gradus server not found at {server}; set GRADUS_SERVER")
    if str(server) not in sys.path:
        sys.path.insert(0, str(server))
    return server
