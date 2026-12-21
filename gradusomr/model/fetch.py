"""Download the trained reader, lector-v6.1, where `infer` and `collection` look for it.

    python -m gradusomr.model.fetch            # -> <data>/runs/lector-v6.1/best.pt
    python -m gradusomr.model.fetch lector-v5  # the one before (no songs)

The weights (98 MB: the model only, no optimizer state) are a release asset
of this repository, under CC BY-NC-SA 4.0: they were trained on corpora
licensed CC BY-NC 4.0 (JRP, CRIM) and CC BY-NC-SA 4.0 (the DCML Mozart
sonatas), v6.1 on the OpenScore Lieder (CC0) too. A checkpoint already in place is kept.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

from gradusomr.paths import READERS, runs_dir

RELEASES = {
    "lector-v6.1": ("https://github.com/d3ithwen/gradusomr/releases/download/lector-v6.1/lector-v6.1.pt",
                    "19c6b700ad8041a3b8f0b306b80f78aed152d1615d8af5217950a4f689df709e"),
    "lector-v5": ("https://github.com/d3ithwen/gradusomr/releases/download/lector-v5/lector-v5.pt",
                  "dfa36b5def5b4f1fa868904aa9c0b3f0b62c67acea50d4d9d6d7bdb063e00e8c"),
}


def fetch(run: str = READERS[0], force: bool = False) -> Path:
    url, sha = RELEASES[run]
    dest = runs_dir() / run / "best.pt"
    if dest.exists() and not force:
        print(f"{dest} is there already (--force downloads it again)")
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(".part")
    h = hashlib.sha256()
    with urllib.request.urlopen(url, timeout=120) as r, part.open("wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while chunk := r.read(1 << 20):
            f.write(chunk)
            h.update(chunk)
            got += len(chunk)
            if total:
                print(f"\r{run}: {got >> 20} of {total >> 20} MB", end="", file=sys.stderr)
    print(file=sys.stderr)
    if h.hexdigest() != sha:
        part.unlink()
        raise SystemExit(f"{run}: the download's sha256 {h.hexdigest()[:12]} is not {sha[:12]}; nothing kept")
    part.replace(dest)
    print(f"{run} -> {dest}")
    return dest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", nargs="?", default=READERS[0], choices=sorted(RELEASES))
    ap.add_argument("--force", action="store_true", help="download even if a checkpoint is in place")
    a = ap.parse_args(argv)
    fetch(a.run, a.force)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
