"""Fetch the Gradus corpora as their sources publish them.

Gradus ingests its Renaissance corpora from pinned public sources, declared
in its `server/datasets/*.json`. This reads the same manifests, copied into
`manifests/` (tools/vendor_gradus.py), so the training data is the music
Gradus holds, and stores the raw files under `<data>/corpus/<id>/`:

- jrp        Josquin Research Project, **kern, GitHub at the pinned ref
- crim       CRIM, MEI from crimproject.org, sha256-pinned file list
- seils      SEILS (Il Lauro Secco), MEI from GitHub -- HELD OUT as the test set:
             it holds Marenzio's *Mentre l'aura spiro*, the omr skill's blind test
- palestrina the music21 corpus (John Miller / Bret Aarden), **kern, local
- mozart     the Annotated Mozart Sonatas (DCML), MusicXML as Gradus keeps them
             (`server/datasets/files/mozart_dcml` of a Gradus checkout, GRADUS_SERVER,
             or any folder of the movements as K279-1.mxl …, `--mozart DIR`):
             the piano corpus. Five
             movements are held out as `mozart_test` (MOZART_TEST), the piano
             reader's end-to-end test
- lieder     the OpenScore Lieder Corpus (CC0), 1462 songs with piano as MusicXML,
             GitHub at the pinned ref, each file held to its git blob hash; the
             songs of `held_out` go to `lieder_test`, the song reader's test

    python -m gradusomr.corpus.fetch [jrp crim seils palestrina mozart lieder]

Idempotent: a file already present (and matching its pin) is not fetched again.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import io
import json
import shutil
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from gradusomr.paths import corpus_dir, gradus_server

MANIFESTS = Path(__file__).resolve().parent / "manifests"

UA = "gradusomr-corpus-fetch/0.1 (research; Gradus OMR training)"


def _manifest(name: str) -> dict:
    path = MANIFESTS / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _get(url: str, tries: int = 4) -> bytes:
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001 - retried, then raised
            if k == tries - 1:
                raise
            print(f"  retry {url}: {e}", file=sys.stderr)
            time.sleep(2 * (k + 1))
    raise AssertionError


def _github_zip(repo: str, ref: str) -> zipfile.ZipFile:
    url = f"https://codeload.github.com/{repo}/zip/{ref}"
    print(f"  downloading {url}")
    return zipfile.ZipFile(io.BytesIO(_get(url)))


def _from_github(cid: str, out: Path) -> int:
    m = _manifest(cid)
    src = m["source"]
    zf = _github_zip(src["repo"], src["ref"])
    include, exclude = src.get("include", ["*"]), set(src.get("exclude", []))
    n = 0
    for info in zf.infolist():
        if info.is_dir():
            continue
        rel = info.filename.split("/", 1)[1]          # drop the "<repo>-<ref>/" folder
        if rel in exclude or not any(fnmatch.fnmatch(rel, pat) for pat in include):
            continue
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(zf.read(info))
        n += 1
    return n


def fetch_jrp(out: Path) -> int:
    return _from_github("jrp", out)


def fetch_seils(out: Path) -> int:
    return _from_github("seils", out)


def fetch_crim(out: Path) -> int:
    files = json.loads((MANIFESTS / "crim" / "files.json").read_text(encoding="utf-8"))
    n = 0
    for f in files:
        dest = out / f["path"]
        if dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest() == f["sha256"]:
            n += 1
            continue
        data = _get(f["url"])
        got = hashlib.sha256(data).hexdigest()
        if got != f["sha256"]:
            print(f"  {f['path']}: sha256 {got[:12]} != pin {f['sha256'][:12]} (kept anyway, noted)", file=sys.stderr)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        n += 1
        time.sleep(0.25)                                 # be polite to crimproject.org
    return n


def fetch_palestrina(out: Path) -> int:
    from music21 import corpus  # noqa: PLC0415

    m = _manifest("palestrina")
    exclude = set(m["source"].get("exclude", []))
    n = 0
    for p in corpus.getComposer("palestrina"):
        p = Path(str(p))
        if p.suffix != ".krn" or p.name in exclude:
            continue
        out.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, out / p.name)
        n += 1
    return n


# held out from training: slow and fast, ornate and plain, major and minor
MOZART_TEST = ("K282-1", "K331-3", "K457-1", "K545-1", "K570-2")


MOZART_ROOT: Path | None = None        # --mozart DIR


def fetch_mozart(out: Path) -> int:
    """Gradus's own copy (the dataset's local source), or the folder given by
    --mozart; the held-out movements go to a sibling folder, `mozart_test`."""
    m = _manifest("mozart_dcml")
    src = MOZART_ROOT or gradus_server() / m["source"]["root"]
    if not src.is_dir():
        raise SystemExit(f"no Mozart movements at {src}: give --mozart DIR (MusicXML, K279-1.mxl …) or set GRADUS_SERVER")
    test = out.parent / "mozart_test"
    test.mkdir(parents=True, exist_ok=True)
    n = 0
    for pat in m["source"].get("include", ["*"]):
        for p in sorted(src.glob(pat)):
            dest = (test if p.stem in MOZART_TEST else out) / p.name
            if not dest.exists() or dest.read_bytes() != p.read_bytes():
                shutil.copyfile(p, dest)
            n += 1
    return n


def git_blob(data: bytes) -> str:
    """The hash git names a file's content by."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def fetch_lieder(out: Path) -> int:
    """The songs one by one (their repository holds 700 MB of other formats),
    as <id>.mxl; the held-out ones in a sibling folder, `lieder_test`."""
    m = _manifest("lieder")
    src, held = m["source"], set(m["held_out"])
    test = out.parent / "lieder_test"
    test.mkdir(parents=True, exist_ok=True)
    files = json.loads((MANIFESTS / "lieder" / "files.json").read_text(encoding="utf-8"))

    def one(f: dict) -> None:
        dest = (test if f["id"] in held else out) / f"{f['id']}.mxl"
        if dest.exists() and git_blob(dest.read_bytes()) == f["blob"]:
            return
        data = _get(f"https://raw.githubusercontent.com/{src['repo']}/{src['ref']}/{urllib.parse.quote(f['path'])}")
        if git_blob(data) != f["blob"]:
            raise SystemExit(f"{f['path']}: not the pinned file")
        dest.write_bytes(data)

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(one, files))
    return len(files)


FETCHERS = {"jrp": fetch_jrp, "crim": fetch_crim, "seils": fetch_seils, "palestrina": fetch_palestrina,
            "mozart": fetch_mozart, "lieder": fetch_lieder}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("which", nargs="*", default=list(FETCHERS))
    ap.add_argument("--mozart", type=Path, help="a folder of the Mozart movements as MusicXML (default: Gradus's copy)")
    a = ap.parse_args(argv)
    global MOZART_ROOT
    MOZART_ROOT = a.mozart
    for cid in a.which:
        out = corpus_dir() / cid
        out.mkdir(parents=True, exist_ok=True)
        t = time.time()
        n = FETCHERS[cid](out)
        print(f"{cid}: {n} files in {out} ({time.time() - t:.0f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
