"""Copy text2music and the OMR toolkit in from a Gradus checkout.

gradusomr stands on its own: the text2music compiler (with the four theory
modules it imports) and the OMR toolkit's layout (with its system fitting),
work-file, plausibility and compare modules are kept in this repo, copied from
Gradus, where they are written. (Its `scan`, behind `render --clean`, is not:
gradusomr cleans a scan its own way.)
This refreshes the copies after text2music or the toolkit changes there:

    python tools/vendor_gradus.py [GRADUS_SERVER]    # default ../gradus/server

and records the Gradus commit in text2music/VENDORED. The copies are not
edited by hand: a change belongs in Gradus first, then comes here by this.
Only the imports are rewritten (app.music.text2music -> text2music.core,
app.theory -> text2music.theory, the toolkit's own package -> gradusomr.omr)
and the toolkit functions that need Gradus's database are left out.
"""
from __future__ import annotations

import ast
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# Gradus path (under server/) -> path in this repo
MODULES = {
    "app/music/text2music.py": "text2music/core.py",
    "app/theory/label_line.py": "text2music/theory/label_line.py",
    "app/theory/spelling.py": "text2music/theory/spelling.py",
    "app/theory/tonnetz.py": "text2music/theory/tonnetz.py",
    "app/theory/harmonic_functions.py": "text2music/theory/harmonic_functions.py",
    "scripts/omr/layout.py": "gradusomr/omr/layout.py",
    "scripts/omr/systems.py": "gradusomr/omr/systems.py",
    "scripts/omr/work.py": "gradusomr/omr/work.py",
    "scripts/omr/compare.py": "gradusomr/omr/compare.py",
    "scripts/omr/plausibility.py": "gradusomr/omr/plausibility.py",
}
DATA = {
    "app/theory/tonnetz": "text2music/theory/tonnetz",
    "app/theory/functions": "text2music/theory/functions",
}
# what the corpus fetcher reads: the pinned sources Gradus ingests
MANIFESTS = ["jrp.json", "crim.json", "seils.json", "palestrina.json", "mozart_dcml.json", "crim/files.json"]
# top-level functions that need Gradus's database: left out of the copy
DROP = {"gradusomr/omr/compare.py": {"fetch"}}

REWRITES = [
    (re.compile(r"\bfrom app\.music\.text2music import\b"), "from text2music.core import"),
    (re.compile(r"\bfrom app\.music import text2music\b"), "from text2music import core as text2music"),
    (re.compile(r"\bfrom app\.theory import\b"), "from text2music.theory import"),
    (re.compile(r"\bfrom app\.theory\.(\w+) import\b"), r"from text2music.theory.\1 import"),
]


def drop_functions(text: str, names: set[str]) -> str:
    lines = text.splitlines(keepends=True)
    cut = []
    for node in ast.parse(text).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in names:
            start = min([node.lineno] + [d.lineno for d in node.decorator_list])
            cut.append((start - 1, node.end_lineno))
    for a, b in sorted(cut, reverse=True):
        while a > 0 and not lines[a - 1].strip():      # the blank lines before it go too
            a -= 1
        del lines[a:b]
    return "".join(lines)


def main(argv: list[str]) -> int:
    server = Path(argv[0]) if argv else REPO.parent / "gradus" / "server"
    if not (server / "app" / "music" / "text2music.py").exists():
        print(f"no Gradus server at {server}", file=sys.stderr)
        return 2
    header = "# Copied from Gradus ({src}) by tools/vendor_gradus.py -- change it there, then copy again.\n"
    for src, dst in MODULES.items():
        text = (server / src).read_text(encoding="utf-8")
        for pat, rep in REWRITES:
            text = pat.sub(rep, text)
        if dst in DROP:
            text = drop_functions(text, DROP[dst])
        left = re.findall(r"^\s*(?:from|import) (?:app|scripts)\b.*$", text, re.M)
        if left:
            print(f"{dst}: Gradus imports left: {left}", file=sys.stderr)
            return 1
        out = REPO / dst
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(header.format(src=f"server/{src}") + text, encoding="utf-8", newline="\n")
    for src, dst in DATA.items():
        shutil.rmtree(REPO / dst, ignore_errors=True)
        shutil.copytree(server / src, REPO / dst, ignore=shutil.ignore_patterns("__pycache__"))
    for name in MANIFESTS:
        out = REPO / "gradusomr" / "corpus" / "manifests" / name
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(server / "datasets" / name, out)
    commit = subprocess.run(["git", "-C", str(server), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", str(server), "status", "--porcelain", "--", "app", "scripts/omr", "datasets"],
                           capture_output=True, text=True).stdout.strip()
    (REPO / "text2music" / "VENDORED").write_text(
        f"gradus {commit or 'unknown'}{' (with uncommitted changes)' if dirty else ''}\ncopied {date.today()}\n",
        encoding="utf-8", newline="\n")
    print(f"copied {len(MODULES)} modules, {len(DATA)} data folders, {len(MANIFESTS)} manifests from {server}"
          f" at {commit[:7] or '?'}{' + uncommitted changes' if dirty else ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
