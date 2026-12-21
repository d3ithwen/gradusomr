"""Run the training plan unattended: wait for running jobs, then train and
evaluate in order, resuming a training run that crashed.

    python -m gradusomr.chain --wait PID [PID ...]
    python -m gradusomr.chain --dry-run      # what is done, what would run

The plan (PLAN below): finish lector-v1, evaluate it on SEILS (held out, end
to end), train lector-v2 from v1's weights on v1 + v2 shards, evaluate it.
Then figured bass (2026-11-09): build the v3 shards (corpus + fresh synth
scores, 70 % with a figured bass), train lector-v3 from v2's weights (its
vocabulary grown by the figure tokens, its window 224 px) on v1 + v2 + v3,
evaluate it on SEILS as before and on SEILS with figures drawn on its basses.
Then piano (2026-11-10/11): build the piano shards (p1:
6000 procedural grand-staff scores; mozart: the 48 training movements of the
DCML sonatas, 8 engravings each), train lector-v4 from v3's weights (its
vocabulary grown by `lay`, `sp`, `o.8va`, `o.8vb`) on everything, 45 % of
the windows piano, 20 % Mozart, the rest the old sources so v3's reading is
not forgotten; evaluate it on SEILS (no worse than v3?) and end to end on the
five held-out Mozart movements (`--piano`).
Then figures inside a held note (2026-11-26, v5): the figured SEILS
evaluation with figures drawn inside held notes too, for v3 as the
baseline; v5 shards with them; lector-v5 from v4's weights (vocabulary grown
by `fb._`) on everything, 15000 steps; SEILS plain, figured, and Mozart.
Then songs (2026-12-21, v6; docs/lector-v6.md): lector-v5 on today's engraving
and on songs as the baselines (the held-out ones, and ten systems of real Tosti
prints read by hand, which stay out of the repo: scans/eval-songs); four shards -- v6 (corpus + fresh
synth scores with ties and slurs everywhere, words laid whole, a third of them
in the song languages), p2 (fresh piano scores), s1 (generated songs), lieder
(the OpenScore Lieder corpus, its own words) -- and lector-v6 from v5's weights,
its vocabulary grown by the letters and time signs they print. v1 and v2 are
left out: their words hang on wrong notes, and the index would not fit in memory
beside the workers.
A step already done (its shards built, its final EVAL in metrics.jsonl, its
summary written) is skipped, so the chain can be started again after an
interruption.

While it runs it asks Windows not to idle-sleep (SetThreadExecutionState,
released when the process ends; the display may still turn off).
Log: <data>/chain.log; results: <data>/evals/<run>/summary.json.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from gradusomr.paths import data_dir, runs_dir, shards_dir

REPO = Path(__file__).resolve().parents[1]
PLAN = [
    ("train", "lector-v1", ["--shards", "v1", "--workers", "5"], 40000),
    ("eval", "lector-v1", [], 0),
    ("train", "lector-v2", ["--shards", "v1", "v2", "--workers", "5", "--lr", "2e-4", "--warmup", "1000",
                            "--init", "{runs}/lector-v1/best.pt", "--vocab", "{runs}/lector-v1/vocab.json"], 40000),
    ("eval", "lector-v2", [], 0),
    ("build", "v3", ["--sources", "jrp", "crim", "palestrina", "synth", "--synth-count", "5000",
                     "--synth-offset", "6000", "--variant-offset", "3", "--figures", "0.7", "--workers", "12"], 0),
    ("train", "lector-v3", ["--shards", "v1", "v2", "v3", "--workers", "5", "--lr", "2e-4", "--warmup", "1000",
                            "--budget", str(224 * 28000),
                            "--init", "{runs}/lector-v2/best.pt", "--vocab", "{runs}/lector-v2/vocab.json"], 30000),
    ("eval", "lector-v3", [], 0),
    ("eval", "lector-v3+figures", ["--figures", "1"], 0),
    # v2 again on today's engraving (music fonts now loaded: an elision prints
    # as its glyph, not an empty box), so v3's SEILS figure has a fair baseline
    ("eval", "lector-v2+rerender", [], 0),
    # piano (v4)
    ("build", "p1", ["--sources", "piano", "--synth-count", "6000", "--workers", "12"], 0),
    ("build", "mozart", ["--sources", "mozart", "--variants", "8", "--workers", "12"], 0),
    ("train", "lector-v4", ["--shards", "v1", "v2", "v3", "p1", "mozart", "--workers", "5", "--lr", "2e-4",
                            "--warmup", "1000", "--budget", str(224 * 28000), "--mix", "piano=0.45", "mozart=0.2",
                            "--init", "{runs}/lector-v3/best.pt", "--vocab", "{runs}/lector-v3/vocab.json"], 30000),
    ("eval", "lector-v4", [], 0),
    ("eval", "lector-v4+mozart", ["--source", "mozart_test", "--piano", "--variants", "2"], 0),
    # figures inside a held note (v5, 2026-11-26): v3 on the figured engraving
    # that now draws them, as the baseline; shards with them (corpus + fresh
    # synth scores, 80 % figured); lector-v5 from v4's weights (its vocabulary
    # grown by `fb._`) on everything, piano kept in the mix
    ("eval", "lector-v3+figures-inner", ["--figures", "1"], 0),
    ("build", "v5", ["--sources", "jrp", "crim", "palestrina", "synth", "--synth-count", "5000",
                     "--synth-offset", "20000", "--variant-offset", "4", "--figures", "0.8", "--workers", "12"], 0),
    ("train", "lector-v5", ["--shards", "v1", "v2", "v3", "v5", "p1", "mozart", "--workers", "5", "--lr", "2e-4",
                            "--warmup", "1000", "--budget", str(224 * 28000), "--mix", "piano=0.25", "mozart=0.1",
                            "--init", "{runs}/lector-v4/best.pt", "--vocab", "{runs}/lector-v4/vocab.json"], 15000),
    ("eval", "lector-v5", [], 0),
    ("eval", "lector-v5+figures-inner", ["--figures", "1"], 0),
    ("eval", "lector-v5+mozart", ["--source", "mozart_test", "--piano", "--variants", "2"], 0),
    # songs (v6, 2026-12-21): v5 on today's engraving, and on songs, as the baselines
    ("eval", "lector-v5+rerender", [], 0),
    ("eval", "lector-v5+rerender-figures", ["--figures", "1"], 0),
    ("eval", "lector-v5+rerender-mozart", ["--source", "mozart_test", "--piano", "--variants", "2"], 0),
    ("eval", "lector-v5+lieder", ["--source", "lieder_test", "--song", "--variants", "2"], 0),
    ("eval", "lector-v5+prints", ["--prints", str(REPO / "scans" / "eval-songs")], 0),
    ("build", "lieder", ["--sources", "lieder", "--variants", "4", "--max-pages", "3", "--workers", "12"], 0),
    ("build", "s1", ["--sources", "song", "--synth-count", "6000", "--max-pages", "3", "--workers", "12"], 0),
    ("build", "p2", ["--sources", "piano", "--synth-count", "5000", "--synth-offset", "10000",
                     "--max-pages", "4", "--workers", "12"], 0),
    ("build", "v6", ["--sources", "jrp", "crim", "palestrina", "synth", "--synth-count", "5000",
                     "--synth-offset", "40000", "--variant-offset", "5", "--figures", "0.7", "--workers", "12"], 0),
    ("train", "lector-v6", ["--shards", "v3", "v5", "v6", "p1", "p2", "mozart", "s1", "lieder", "--workers", "5",
                            "--lr", "2e-4", "--warmup", "1000", "--budget", str(224 * 28000),
                            "--mix", "piano=0.18", "mozart=0.07", "song=0.12", "lieder=0.28",
                            "--init", "{runs}/lector-v5/best.pt", "--vocab", "{runs}/lector-v5/vocab.json"], 30000),
    ("eval", "lector-v6", [], 0),
    ("eval", "lector-v6+figures", ["--figures", "1"], 0),
    ("eval", "lector-v6+mozart", ["--source", "mozart_test", "--piano", "--variants", "2"], 0),
    ("eval", "lector-v6+lieder", ["--source", "lieder_test", "--song", "--variants", "2"], 0),
    ("eval", "lector-v6+prints", ["--prints", str(REPO / "scans" / "eval-songs")], 0),
    # (v5 and v6 once more on the corrected labels, decoder and staff finder)
    ("eval", "lector-v5+fixed-mozart", ["--source", "mozart_test", "--piano", "--variants", "2"], 0),
    ("eval", "lector-v5+fixed-lieder", ["--source", "lieder_test", "--song", "--variants", "2"], 0),
    ("eval", "lector-v6+fixed-mozart", ["--source", "mozart_test", "--piano", "--variants", "2"], 0),
    ("eval", "lector-v6+fixed-lieder", ["--source", "lieder_test", "--song", "--variants", "2"], 0),
    # v6 had learned triplets from labels that marked every one, printed or not (three
    # in four in a real score are not); trained on with labels that say what is printed.
    # The songs' shard was relabelled in place, the movements engraved anew (m2: the
    # old ones also lack the barline between the piano's staves)
    ("build", "m2", ["--sources", "mozart", "--variants", "8", "--variant-offset", "8", "--workers", "5"], 0),
    ("train", "lector-v6.1", ["--shards", "v3", "v5", "v6", "p1", "p2", "m2", "s1", "lieder", "--workers", "5",
                              "--lr", "1e-4", "--warmup", "300", "--budget", str(224 * 28000),
                              "--mix", "piano=0.15", "mozart=0.1", "song=0.1", "lieder=0.33",
                              "--init", "{runs}/lector-v6/best.pt", "--vocab", "{runs}/lector-v6/vocab.json"], 8000),
    ("eval", "lector-v6.1+mozart", ["--source", "mozart_test", "--piano", "--variants", "2"], 0),
    ("eval", "lector-v6.1+lieder", ["--source", "lieder_test", "--song", "--variants", "2"], 0),
    ("eval", "lector-v6.1+prints", ["--prints", str(REPO / "scans" / "eval-songs")], 0),
    ("eval", "lector-v6.1", [], 0),
    ("eval", "lector-v6.1+figures", ["--figures", "1"], 0),
]


def log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    with open(data_dir() / "chain.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def keep_awake() -> None:
    if os.name == "nt":
        es_continuous, es_system_required = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(es_continuous | es_system_required)  # type: ignore[attr-defined]


def ignore_clicks() -> None:
    """A click into the console selects text and holds the program at its next
    line until Escape is pressed (v6.1 stood still for 100 minutes): off."""
    if os.name == "nt":
        k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        k32.GetStdHandle.restype = ctypes.c_void_p
        console, mode = ctypes.c_void_p(k32.GetStdHandle(-10)), ctypes.c_ulong()    # STD_INPUT_HANDLE
        if k32.GetConsoleMode(console, ctypes.byref(mode)):
            k32.SetConsoleMode(console, mode.value & ~0x0040 | 0x0080)              # quick edit off, extended flags


def alive(pid: int) -> bool:
    if os.name == "nt":
        k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        h = k32.OpenProcess(0x1000, False, pid)            # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
        k32.CloseHandle(h)
        return bool(ok) and code.value == 259              # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def final_step(run: str) -> int:
    """The step of the last validation recorded for `run` (0 if none)."""
    p = runs_dir() / run / "metrics.jsonl"
    step = 0
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if "music_ser" in r:
                step = max(step, int(r.get("step", 0)))
    return step


def run_logged(args: list[str], name: str) -> int:
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    with open(data_dir() / f"{name}.out", "a", encoding="utf-8") as out, \
         open(data_dir() / f"{name}.err", "a", encoding="utf-8") as err:
        return subprocess.run([sys.executable, *args], cwd=REPO, stdout=out, stderr=err, env=env).returncode


def train(run: str, extra: list[str], steps: int) -> bool:
    extra = [x.replace("{runs}", str(runs_dir())) for x in extra]
    for attempt in range(4):
        done = final_step(run)
        if done >= steps:
            log(f"{run}: done at step {done}")
            return True
        resume = (runs_dir() / run / "last.pt").exists()
        log(f"{run}: training to {steps} (attempt {attempt + 1}, {'resume from ' + str(done) if resume else 'fresh'})")
        rc = run_logged(["-m", "gradusomr.train", "--run", run, "--steps", str(steps), *extra,
                         *(["--resume"] if resume else [])], f"train-{run}")
        log(f"{run}: trainer exited {rc}")
    return final_step(run) >= steps


def build(name: str, extra: list[str]) -> bool:
    out = shards_dir() / name
    if any(out.glob("build-*.json")):
        log(f"shards {name}: already built")
        return True
    log(f"shards {name}: building")
    rc = run_logged(["-m", "gradusomr.render.build", "--name", name, *extra], f"build-{name}")
    ok = any(out.glob("build-*.json"))
    log(f"shards {name}: {'built' if ok else f'build failed ({rc})'}")
    return ok


def evaluate(name: str, extra: list[str] | None = None) -> bool:
    """`name` is the run, or run+tag for an evaluation with other options."""
    run = name.split("+")[0]
    out = data_dir() / "evals" / name.replace("+", "-")
    if (out / "summary.json").exists():
        log(f"{name}: evaluation already there")
        return True
    extra, source = list(extra or []), "seils"
    if "--source" in extra:
        i = extra.index("--source")
        source = extra[i + 1]
        del extra[i:i + 2]
    log(f"{name}: evaluating on {source} {' '.join(extra)}".rstrip())
    rc = run_logged(["-m", "gradusomr.evaluate", "--ckpt", str(runs_dir() / run / "best.pt"), "--source", source,
                     "--out", str(out), *extra], f"eval-{name.replace('+', '-')}")
    if (out / "summary.json").exists():
        s = json.loads((out / "summary.json").read_text(encoding="utf-8"))["summary"]
        log(f"{name}: {source} {s}")
        return True
    log(f"{name}: evaluation failed ({rc})")
    return False


def is_done(kind: str, run: str, steps: int) -> bool:
    if kind == "train":
        return final_step(run) >= steps
    if kind == "build":
        return any((shards_dir() / run).glob("build-*.json"))
    return (data_dir() / "evals" / run.replace("+", "-") / "summary.json").exists()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--wait", type=int, nargs="*", default=[], help="process ids to wait for first")
    ap.add_argument("--dry-run", action="store_true", help="list the plan's steps, done or to do, and stop")
    a = ap.parse_args(argv)
    if a.dry_run:
        for kind, run, extra, steps in PLAN:
            mark = "done " if is_done(kind, run, steps) else "to do"
            print(f"{mark}  {kind:5} {run:22} {' '.join(extra)}{f'  ({steps} steps)' if steps else ''}")
        return 0
    keep_awake()
    ignore_clicks()
    log(f"chain start; waiting for {a.wait}")
    while any(alive(p) for p in a.wait):
        time.sleep(30)
    for kind, run, extra, steps in PLAN:
        ok = train(run, extra, steps) if kind == "train" else build(run, extra) if kind == "build" \
            else evaluate(run, extra)
        if not ok and kind in ("train", "build"):
            log(f"stopping: {run} did not finish")
            return 1
    log("chain done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
