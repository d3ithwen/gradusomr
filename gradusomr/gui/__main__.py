"""`python -m gradusomr.gui`: the local window (see the package docstring)."""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import threading
import time
import traceback
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlparse

from gradusomr import collection as col
from gradusomr import editor as ed
from gradusomr import review as rv
from gradusomr.paths import REPO, gradus_server, home, prints_dir

HERE = Path(__file__).resolve().parent
PRINTS = prints_dir()                   # the prints: scans/ in a checkout (git-ignored)
OUT = PRINTS / "out"                    # one folder per print read
SETTINGS = home() / "gui.json"          # the SSH target and Gradus account, kept between runs
SSH = Path(r"C:\Windows\System32\OpenSSH\ssh.exe")    # the one that reaches the Bitwarden agent
AGENT_PIPE = "openssh-ssh-agent"        # the pipe that agent answers on, while Bitwarden runs
NO_AGENT = ("no SSH agent is running, so the Gradus server cannot be reached: the key is in Bitwarden. "
            "Start Bitwarden and unlock it (its SSH agent must be on: Settings → SSH agent), then try again")
KEY_REFUSED = ("Permission denied (publickey)",
               "→ The server took no key. Unlock Bitwarden and allow the request if it asks; the key must also be "
               "in Render → Account Settings → SSH public keys.")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
SSH_TARGET = re.compile(r"^[A-Za-z0-9._-]+@[A-Za-z0-9.-]+$")
BUILD_ID = r"\d{4}-\d\d-\d\d_\d{6}(?:-\d+)?"
FILES = re.compile(r"^(pages/p\d{3}\.jpg|pagemap\.(png|md)|pieces/[\w.-]+/(work|warnings)\.txt|import/[\w.-]+\.(mei|json)"
                   rf"|builds/{BUILD_ID}/(text2music/[\w.-]+\.txt|mei/[\w.-]+\.mei|warnings/[\w.-]+\.txt|\w+\.json))$")


class Refused(Exception):
    """A request the GUI turns down, with the reason shown to the user."""


# --- jobs: the long steps, one at a time ---------------------------------------------
class Job:
    def __init__(self, label: str, project: str | None, cmd: list[str], cwd: Path,
                 env: dict[str, str] | None = None, stdin: bytes | None = None,
                 hint: tuple[str, str] | None = None) -> None:
        self.id = uuid.uuid4().hex[:8]
        self.label, self.project, self.cmd = label, project, cmd
        self.hint = hint                # (text in the output, a line added below it when the step fails)
        self.lines: list[str] = []
        self.code: int | None = None
        self.started, self.ended = time.time(), None
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self.proc = subprocess.Popen(
            cmd, cwd=cwd, env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1", **(env or {})},
            stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=flags)
        if stdin is not None:
            threading.Thread(target=self._feed, args=(stdin,), daemon=True).start()
        threading.Thread(target=self._pump, daemon=True).start()

    def _feed(self, data: bytes) -> None:
        assert self.proc.stdin is not None
        try:
            self.proc.stdin.write(data)
            self.proc.stdin.close()
        except OSError:
            pass

    def _pump(self) -> None:
        assert self.proc.stdout is not None
        for raw in self.proc.stdout:
            self.lines.append(raw.decode("utf-8", "replace").rstrip("\r\n"))
            if len(self.lines) > 3000:
                del self.lines[:1000]
        code = self.proc.wait()
        if code and self.hint and any(self.hint[0] in line for line in self.lines):
            self.lines.append(self.hint[1])
        self.ended = time.time()
        self.code = code                # last: the page sees the step end with its hint in place

    @property
    def running(self) -> bool:
        return self.code is None

    def view(self) -> dict[str, Any]:
        return {"id": self.id, "label": self.label, "project": self.project, "running": self.running,
                "code": self.code, "seconds": round((self.ended or time.time()) - self.started),
                "lines": self.lines[-400:]}


JOB: Job | None = None
LOCK = threading.Lock()


def start(label: str, project: str | None, cmd: list[str], cwd: Path = REPO, **kw: Any) -> dict[str, Any]:
    global JOB
    with LOCK:
        if JOB is not None and JOB.running:
            raise Refused(f"wait for “{JOB.label}” to finish (or stop it)")
        JOB = Job(label, project, cmd, cwd, **kw)
        return JOB.view()


def ours(*args: str) -> list[str]:
    """A gradusomr command in this venv: UTF-8, unbuffered and without the user's
    site-packages by flags, not only by the environment (Job): the installed app's
    Python runs isolated (python312._pth) and need not read PYTHON* variables."""
    return [sys.executable, "-X", "utf8", "-u", "-s", "-m", *args]


OUR_ENV = {"PYTHONPATH": str(REPO)}


def busy(name: str) -> None:
    if JOB is not None and JOB.running and JOB.project == name:
        raise Refused(f"“{JOB.label}” is still working on this print")


# --- the prints and their plans ------------------------------------------------------
def settings() -> dict[str, str]:
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def folder(name: str, must_exist: bool = True) -> Path:
    if not NAME.match(name or ""):
        raise Refused(f"not a folder name: {name!r} (letters, digits, . _ -)")
    d = OUT / name
    if must_exist and not (d / "plan.json").exists():
        raise Refused(f"no plan for {name}")
    return d


def load_plan(d: Path) -> dict[str, Any]:
    return json.loads((d / "plan.json").read_text(encoding="utf-8"))


def gradus_python() -> Path:
    return gradus_server() / ".venv" / "Scripts" / "python.exe"


def state() -> dict[str, Any]:
    projects = []
    if OUT.exists():
        for d in OUT.iterdir():
            f = d / "plan.json"
            if not (d.is_dir() and NAME.match(d.name) and f.exists()):
                continue
            try:
                plan = load_plan(d)
            except (OSError, ValueError):
                continue
            projects.append({"name": d.name, "title": plan.get("title"), "kind": plan.get("kind"),
                             "pieces": len(plan["pieces"]), "included": sum(1 for p in plan["pieces"] if p["include"]),
                             "built": (d / "import" / "collection.json").exists(), "mtime": f.stat().st_mtime})
    projects.sort(key=lambda p: -p["mtime"])
    s = settings()
    return {"prints": [{"name": p.name, "path": str(p)} for p in sorted(PRINTS.glob("*.pdf"))], "prints_dir": str(PRINTS),
            "projects": projects, "job": JOB.view() if JOB else None,
            "settings": {"ssh": s.get("ssh", ""), "owner": s.get("owner", "")},
            "gradus": str(gradus_server()), "gradus_ok": gradus_python().exists()}


def project(name: str) -> dict[str, Any]:
    d = folder(name)
    plan = load_plan(d)
    plan.pop("log", None)
    built = None
    spec = d / "import" / "collection.json"
    if spec.exists():
        built = json.loads(spec.read_text(encoding="utf-8"))
        built["stale"] = changed_since(d, spec.stat().st_mtime)
    dirs = {int(p.name[:2]): p.name for p in (d / "pieces").glob("[0-9][0-9]-*") if p.is_dir()}
    finished = rv.done(d, plan) if (d / "reads.json").exists() else set()
    for p in plan["pieces"]:
        p["done"] = p["n"] in finished
        p["dir"] = dirs.get(p["n"])
        w = d / "pieces" / p["dir"] / "warnings.txt" if p["dir"] else None
        p["warnings"] = sum(1 for x in w.read_text(encoding="utf-8").splitlines() if x.strip()) if w and w.exists() else None
        p["meters"] = col.meters_like(p["meter"])          # what it may be set to: bars as long as read
    pages = sorted(int(f.stem[1:]) for f in (d / "pages").glob("p*.jpg"))
    aspect = 0.75
    if pages:
        from PIL import Image  # noqa: PLC0415 -- reads the header only

        with Image.open(d / "pages" / f"p{pages[0]:03d}.jpg") as im:
            aspect = im.size[0] / im.size[1]
    return {"name": name, "plan": plan, "built": built, "pages": pages, "aspect": aspect, "builds": builds_of(d),
            "views": bool(pages) and all("box" in s for s in plan["systems"]),
            "colours": ["#%02x%02x%02x" % c for c in col.COLOURS],
            "version": (d / "plan.json").stat().st_mtime}


def changed_since(d: Path, when: float) -> bool:
    """The plan or its review changed after `when` (a build)."""
    marks = d / rv.REVIEW
    return (d / "plan.json").stat().st_mtime > when or (marks.exists() and marks.stat().st_mtime > when)


def builds_of(d: Path) -> list[dict[str, Any]]:
    """Every kept build of a print, newest first: its text2music and MEI per piece."""
    out = []
    for b in sorted((d / col.BUILDS).glob("*"), key=lambda p: p.name, reverse=True):
        if not (b.is_dir() and re.fullmatch(BUILD_ID, b.name)):
            continue
        try:
            j = json.loads((b / "build.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out.append({"id": b.name, "built": j.get("built"), "path": str(b), "visibility": j.get("visibility"),
                    "pieces": j.get("pieces", [])})
    return out


# --- requests --------------------------------------------------------------------------
def do_plan(a: dict[str, Any]) -> dict[str, Any]:
    src = Path(str(a.get("source") or ""))
    if src.suffix.lower() != ".pdf" or not src.is_file():
        raise Refused("choose a PDF")
    d = folder(str(a.get("name") or ""), must_exist=False)
    if (d / "plan.json").exists() and not a.get("replace"):
        raise Refused(f"{d.name} has a plan already")
    cmd = ours("gradusomr.collection", "plan", str(src), "--out", str(d))
    for key in ("title", "composer", "pages"):
        if str(a.get(key) or "").strip():
            cmd += [f"--{key}", str(a[key]).strip()]
    clean = a.get("clean", "auto")
    if clean in (True, "yes"):
        cmd.append("--clean")
    elif clean in (False, "no"):
        cmd.append("--no-clean")
    elif clean != "auto":
        raise Refused("scan cleaning is auto, yes or no")
    return start(f"Reading {src.name}", d.name, cmd, env=OUR_ENV)


def do_cut(a: dict[str, Any]) -> dict[str, Any]:
    name = str(a.get("name") or "")
    d = folder(name)
    busy(name)
    col.save_plan(d, col.recut(d, load_plan(d), [str(s) for s in a.get("starts", [])]))
    return project(name)


def do_staff_map(a: dict[str, Any]) -> dict[str, Any]:
    """A system printing fewer staves than its piece: which of the piece's
    staves (1 = top) it prints, set by hand (None: back to the guess)."""
    name = str(a.get("name") or "")
    d = folder(name)
    busy(name)
    staves = a.get("staves")
    if staves is not None and not (isinstance(staves, list) and all(isinstance(k, int) for k in staves)):
        raise Refused("the piece's staves the system prints, by number (1 = top)")
    col.save_plan(d, col.set_staff_map(d, load_plan(d), str(a.get("system") or ""), staves))
    return project(name)


def do_save(a: dict[str, Any]) -> dict[str, Any]:
    name = str(a.get("name") or "")
    d = folder(name)
    busy(name)
    col.save_plan(d, col.edit(load_plan(d), a))
    return project(name)


def do_build(a: dict[str, Any]) -> dict[str, Any]:
    d = folder(str(a.get("name") or ""))
    cmd = ours("gradusomr.collection", "build", str(d),
               "--visibility", "PUBLIC" if a.get("visibility") == "PUBLIC" else "PRIVATE")
    for key in ("epoch", "license"):
        if str(a.get(key) or "").strip():
            cmd += [f"--{key}", str(a[key]).strip()]
    return start(f"Building {d.name}", d.name, cmd, env=OUR_ENV)


def do_views(a: dict[str, Any]) -> dict[str, Any]:
    d = folder(str(a.get("name") or ""))
    return start(f"Page views for {d.name}", d.name, ours("gradusomr.collection", "views", str(d)), env=OUR_ENV)


def built_folder(name: str) -> Path:
    d = folder(name)
    spec = d / "import" / "collection.json"
    if not spec.exists():
        raise Refused("build it first")
    if not json.loads(spec.read_text(encoding="utf-8")).get("pieces"):
        raise Refused("no piece is marked done: mark the pieces you have proofread as done, then build again")
    return d / "import"


def do_dryrun(a: dict[str, Any]) -> dict[str, Any]:
    imp = built_folder(str(a.get("name") or ""))
    if not gradus_python().exists():
        raise Refused(f"no Gradus venv at {gradus_python()}")
    return start(f"Gradus dry run for {imp.parent.name}", imp.parent.name,
                 [str(gradus_python()), "-m", "scripts.omr", "import", str(imp), "--dry-run"], cwd=gradus_server())


def do_settings(a: dict[str, Any]) -> dict[str, Any]:
    ssh, owner = str(a.get("ssh") or "").strip(), str(a.get("owner") or "").strip()
    if ssh and not SSH_TARGET.match(ssh):
        raise Refused("the SSH target looks like srv-…@ssh.oregon.render.com")
    if owner:
        try:
            owner = str(uuid.UUID(owner))
        except ValueError:
            raise Refused("the account is a Gradus user id (a UUID)") from None
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps({"ssh": ssh, "owner": owner}), encoding="utf-8")
    return {"ssh": ssh, "owner": owner}


def ssh_cmd(remote: str) -> list[str]:
    target = settings().get("ssh", "")
    if not target:
        raise Refused("enter the SSH target of the Gradus server first")
    if not agent_running():
        raise Refused(NO_AGENT)
    exe = str(SSH) if SSH.exists() else "ssh"
    return [exe, "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", target, remote]


def agent_running() -> bool:
    """Whether Windows OpenSSH has an agent to ask for the key (elsewhere: assume so, ssh will say)."""
    if os.name != "nt":
        return True
    try:
        return AGENT_PIPE in os.listdir("//./pipe/")
    except OSError:
        return True


def do_accounts(a: dict[str, Any]) -> dict[str, Any]:
    return start("Gradus accounts", None, ssh_cmd("python -m scripts.ingest_dataset --list-users 2>&1"), hint=KEY_REFUSED)


def do_import(a: dict[str, Any]) -> dict[str, Any]:
    name = str(a.get("name") or "")
    imp = built_folder(name)
    spec = json.loads((imp / "collection.json").read_text(encoding="utf-8"))
    if changed_since(imp.parent, (imp / "collection.json").stat().st_mtime):
        raise Refused("the plan or its review changed after the build: build again first")
    owner = settings().get("owner", "")
    if not owner:
        raise Refused("enter your Gradus account id first (Find accounts lists them)")
    slug = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-") or "print"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for f in sorted(imp.iterdir()):
            if f.suffix in (".mei", ".json"):
                tar.add(f, arcname=f"import/{f.name}")
    remote = (f"rm -rf .cache/omr/{slug} && mkdir -p .cache/omr/{slug} && tar xzf - -C .cache/omr/{slug} && "
              f"python -m scripts.omr import .cache/omr/{slug}/import --owner-id {owner} 2>&1")
    return start(f"Importing “{spec['name']}” into Gradus", name, ssh_cmd(remote), stdin=buf.getvalue(), hint=KEY_REFUSED)


def do_open(a: dict[str, Any]) -> dict[str, Any]:
    d = folder(str(a.get("name") or ""))
    what = a.get("what")
    target = {"folder": d, "import": d / "import", "pagemap": d / "pagemap.png", "source": Path(load_plan(d)["source"])}.get(what)
    if what == "piece":
        sub = next((p for p in (d / "pieces").glob(f"{int(a.get('n', 0)):02d}-*")), None)
        target = sub / "work.txt" if sub else None
    elif what == "build":
        bid = str(a.get("id") or "")
        target = d / col.BUILDS / bid if re.fullmatch(BUILD_ID, bid) else None
    elif what == "builds":
        target = d / col.BUILDS
    if target is None or not target.exists():
        raise Refused("nothing to open there yet")
    os.startfile(target)  # type: ignore[attr-defined]  # Windows: the file's own application
    return {"opened": str(target)}


# --- the review: each flagged system beside its original ------------------------------
def review_args(a: dict[str, Any]) -> tuple[Path, dict[str, Any], str]:
    name = str(a.get("name") or "")
    d = folder(name)
    sid = str(a.get("system") or "")
    if sid and not re.fullmatch(r"\d+\.\d+", sid):
        raise Refused(f"not a system: {sid!r}")
    return d, load_plan(d), sid


def get_review(q: dict[str, str]) -> dict[str, Any]:
    d, plan, _ = review_args(q)
    piece = q.get("piece")
    return rv.queue(d, plan, int(piece) if piece and piece.isdigit() else None)


def get_notation(q: dict[str, str]) -> dict[str, Any]:
    d, plan, sid = review_args(q)
    return rv.notation(d, plan, sid)


def get_original(q: dict[str, str]) -> bytes:
    d, plan, sid = review_args(q)
    where = rv.originals(d, plan).get(sid)
    if where is None:
        raise Refused(f"no image of system {sid} is kept (read the print again)")
    return rv.original_png(d, where)


# --- the piece editor: the work file, its engraving and the print, linked note by note --
def piece_no(a: dict[str, Any]) -> int:
    try:
        return int(a.get("n"))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise Refused("which piece?") from None


def get_piece(q: dict[str, str]) -> dict[str, Any]:
    d, plan, _ = review_args(q)
    return ed.view(d, plan, piece_no(q))


def get_page(q: dict[str, str]) -> bytes:
    d, plan, _ = review_args(q)
    page = str(q.get("page") or "")
    if not page.isdigit():
        raise Refused("which page?")
    return ed.page_jpeg(d, plan, int(page))


def do_piece_check(a: dict[str, Any]) -> dict[str, Any]:
    d, plan, _ = review_args(a)
    return ed.view(d, plan, piece_no(a), str(a.get("text") or ""))


def do_piece_save(a: dict[str, Any]) -> dict[str, Any]:
    """The systems the edited text changes, kept as review corrections."""
    d, plan, _ = review_args(a)
    busy(d.name)
    n = piece_no(a)
    saved = ed.save(d, plan, n, str(a.get("text") or ""), force=bool(a.get("force")))
    if "confirm" in saved:           # nothing kept: the page asks, then sends it again with force
        return saved
    return {**saved, "piece": ed.view(d, load_plan(d), n), "project": project(d.name)}   # its meter may be new


def do_piece_lyrics(a: dict[str, Any]) -> dict[str, Any]:
    """The piece's text typed in, kept in the plan, put to the lyrics of the
    text being edited: that text with Lector's misread words respelled."""
    d, plan, _ = review_args(a)
    n = piece_no(a)
    typed = str(a.get("lyrics") or "")
    p = next((p for p in plan["pieces"] if p["n"] == n), None)
    if p is not None and (p.get("lyrics") or "") != typed.replace("\r\n", "\n").strip():
        busy(d.name)
        ed.set_lyrics(d, plan, n, typed)
        plan = load_plan(d)
    text = a.get("text")
    return ed.correct_lyrics(d, plan, n, typed, str(text) if text is not None else None, strict=bool(a.get("strict")))


def do_review(a: dict[str, Any]) -> dict[str, Any]:
    d, plan, sid = review_args(a)
    busy(d.name)
    action = str(a.get("action") or "")
    text = a.get("text")
    mark = rv.mark(d, plan, sid, action, str(a.get("read") or ""), str(text) if text is not None else None,
                   force=bool(a.get("force")))
    if "confirm" in mark:            # nothing kept: the page asks, then sends it again with force
        return {"system": sid, "confirm": mark["confirm"]}
    return {"system": sid, "mark": mark}


def do_review_check(a: dict[str, Any]) -> dict[str, Any]:
    d, plan, sid = review_args(a)
    return rv.notation(d, plan, sid, str(a.get("text") or ""))


def do_done(a: dict[str, Any]) -> dict[str, Any]:
    """Mark a piece done (proofread: out of the review, into Gradus) or open
    it again. A piece with flagged systems not reviewed is marked only once
    the user confirms (`force`): the answer then asks, and nothing is kept."""
    d, plan, _ = review_args(a)
    busy(d.name)
    try:
        n = int(a.get("n"))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise Refused("which piece?") from None
    is_done = bool(a.get("done"))
    if is_done and not a.get("force"):
        left = rv.unreviewed(d, plan, n)
        if left:
            shown = ", ".join(left[:6]) + (" …" if len(left) > 6 else "")
            return {"confirm": f"Piece {n} has {len(left)} flagged system{'s' if len(left) > 1 else ''} "
                               f"not reviewed yet ({shown}). Mark it done anyway?"}
    rv.mark_piece(d, plan, n, is_done)
    return {"n": n, "done": is_done, "project": project(d.name)}


def do_octave(a: dict[str, Any]) -> dict[str, Any]:
    """A voice sung an octave from where it was read (the treble clef an octave
    down) in the pieces given; their review marks move with it."""
    d, plan, _ = review_args(a)
    busy(d.name)
    try:
        octave, ns = int(a.get("octave")), [int(n) for n in a.get("pieces") or []]  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise Refused("which pieces, and which octave?") from None
    changed = rv.set_octave(d, plan, ns, str(a.get("voice") or ""), octave)
    return {"changed": changed, "project": project(d.name)}


def do_voices(a: dict[str, Any]) -> dict[str, Any]:
    """Piece n's voices named anew, and the same names in the pieces given;
    their review marks are renamed along."""
    d = folder(str(a.get("name") or ""))
    busy(d.name)
    try:
        n, also = int(a.get("n")), [int(k) for k in a.get("also") or []]  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise Refused("which piece?") from None
    names = a.get("voices")
    if not isinstance(names, list):
        raise Refused("the voices' names, top staff first")
    left = a.get("left_out")
    if left is not None and not (isinstance(left, list) and all(isinstance(k, int) for k in left)):
        raise Refused("the staves left out, by number (1 = top)")
    piano = a.get("piano")
    if piano is not None and not isinstance(piano, bool):
        raise Refused("whether the lowest two staves are a piano")
    changed = rv.name_voices(d, load_plan(d), n, [str(x) for x in names], also, left, piano)
    return {"changed": changed, "project": project(d.name)}


def do_meter(a: dict[str, Any]) -> dict[str, Any]:
    """The meter pieces open in, set by hand ("": as Lector read it)."""
    d = folder(str(a.get("name") or ""))
    busy(d.name)
    try:
        ns = [int(k) for k in a.get("pieces") or []]
    except (TypeError, ValueError):
        raise Refused("which pieces?") from None
    changed = rv.set_meter(d, load_plan(d), ns, str(a.get("meter") or ""))
    return {"changed": changed, "project": project(d.name)}


def do_stop(a: dict[str, Any]) -> dict[str, Any]:
    if JOB is not None and JOB.running:
        JOB.proc.kill()
    return {"job": JOB.view() if JOB else None}


def upload(filename: str, body: bytes) -> dict[str, Any]:
    base = re.sub(r"[^\w.-]+", "_", Path(filename).name).strip("._")
    if not base.lower().endswith(".pdf") or not body.startswith(b"%PDF"):
        raise Refused("that is not a PDF")
    PRINTS.mkdir(parents=True, exist_ok=True)
    dest, k = PRINTS / base, 1
    while dest.exists():
        if dest.read_bytes() == body:
            return {"path": str(dest)}
        k += 1
        dest = PRINTS / f"{Path(base).stem}-{k}.pdf"
    dest.write_bytes(body)
    return {"path": str(dest)}


POSTS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "/api/plan": do_plan, "/api/cut": do_cut, "/api/staffmap": do_staff_map, "/api/save": do_save, "/api/build": do_build,
    "/api/views": do_views, "/api/dryrun": do_dryrun, "/api/settings": do_settings,
    "/api/accounts": do_accounts, "/api/import": do_import, "/api/open": do_open, "/api/stop": do_stop,
    "/api/review": do_review, "/api/review/check": do_review_check, "/api/done": do_done, "/api/octave": do_octave,
    "/api/piece/check": do_piece_check, "/api/piece/save": do_piece_save, "/api/voices": do_voices,
    "/api/meter": do_meter, "/api/piece/lyrics": do_piece_lyrics,
}


class App(BaseHTTPRequestHandler):
    server_version = "gradusomr-gui"

    def log_message(self, fmt: str, *args: Any) -> None:
        pass

    def _local(self) -> bool:
        # a page from elsewhere may not drive this (DNS rebinding, cross-site posts)
        return (self.headers.get("Host") or "").rsplit(":", 1)[0] in ("127.0.0.1", "localhost")

    def _send(self, code: int, body: bytes, ctype: str, cache: str = "no-store") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data: Any, code: int = 200) -> None:
        self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802
        if not self._local():
            return self._json({"error": "local only"}, 403)
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path == "/":
                return self._send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
            if u.path == "/api/state":
                return self._json(state())
            if u.path == "/api/project":
                return self._json(project(q.get("name", "")))
            if u.path == "/api/review":
                return self._json(get_review(q))
            if u.path == "/api/notation":
                return self._json(get_notation(q))
            if u.path == "/api/original":
                return self._send(200, get_original(q), "image/png", "max-age=3600")   # ?v= the plan's version
            if u.path == "/api/piece":
                return self._json(get_piece(q))
            if u.path == "/api/syntax":
                return self._json(ed.syntax())
            if u.path == "/api/page":
                return self._send(200, get_page(q), "image/jpeg", "max-age=3600")
            if u.path.startswith("/files/"):
                name, _, rel = unquote(u.path[len("/files/"):]).partition("/")
                f = folder(name, must_exist=False) / rel
                if not FILES.match(rel) or not f.is_file():
                    return self._json({"error": "not found"}, 404)
                ctype = {".jpg": "image/jpeg", ".png": "image/png", ".json": "application/json; charset=utf-8",
                         ".mei": "application/xml; charset=utf-8"}.get(
                    f.suffix, "text/plain; charset=utf-8")
                return self._send(200, f.read_bytes(), ctype, "max-age=600" if rel.startswith("pages/") else "no-cache")
        except (Refused, ValueError) as e:
            return self._json({"error": str(e)}, 400)
        except SystemExit as e:
            return self._json({"error": str(e.code)}, 400)
        except Exception as e:  # noqa: BLE001
            return self._failed(e)
        return self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:  # noqa: N802
        if not self._local() or self.headers.get("X-Gradusomr") != "1":
            return self._json({"error": "local only"}, 403)
        u = urlparse(self.path)
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            if u.path == "/api/upload":
                return self._json(upload(parse_qs(u.query).get("name", [""])[0], body))
            handler = POSTS.get(u.path)
            if handler is None:
                return self._json({"error": "not found"}, 404)
            return self._json(handler(json.loads(body or b"{}")))
        except (Refused, ValueError) as e:
            return self._json({"error": str(e)}, 400)
        except SystemExit as e:       # collection's own refusals (a piece mixing staff counts, …)
            return self._json({"error": str(e.code)}, 400)
        except Exception as e:  # noqa: BLE001
            return self._failed(e)

    def _failed(self, e: Exception) -> None:
        """A request that broke: its traceback in this window, the reason on the
        page, never a connection closed without an answer."""
        traceback.print_exc()
        self._json({"error": f"{type(e).__name__}: {e}"}, 500)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m gradusomr.gui", description=__doc__)
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args(argv)
    url = f"http://127.0.0.1:{a.port}/"
    try:
        server = ThreadingHTTPServer(("127.0.0.1", a.port), App)
    except OSError:
        print(f"port {a.port} is taken -- is the GUI open already? {url}")
        if not a.no_browser:
            webbrowser.open(url)
        return 1
    print(f"gradusomr: {url}\n"
          f"Your prints and what is read from them: {PRINTS}\n"
          "Close this window (or Ctrl+C) to stop gradusomr.", flush=True)
    if not a.no_browser:
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
