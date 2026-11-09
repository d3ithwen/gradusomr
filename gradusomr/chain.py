"""Run the training plan unattended: wait for running jobs, then train and
evaluate in order, resuming a training run that crashed.

    python -m gradusomr.chain --wait PID [PID ...]

The plan (PLAN below): finish lector-v1, evaluate it on SEILS (held out, end
to end), train lector-v2 from v1's weights on v1 + v2 shards, evaluate it.
Then figured bass (2026-11-09): build the v3 shards (corpus + fresh synth
scores, 70 % with a figured bass), train lector-v3 from v2's weights (its
vocabulary grown by the figure tokens, its window 224 px) on v1 + v2 + v3,
evaluate it on SEILS as before and on SEILS with figures drawn on its basses.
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
]
REPO = Path(__file__).resolve().parents[1]


def log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    with open(data_dir() / "chain.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def keep_awake() -> None:
    if os.name == "nt":
        es_continuous, es_system_required = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(es_continuous | es_system_required)  # type: ignore[attr-defined]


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
    log(f"{name}: evaluating on seils {' '.join(extra or [])}".rstrip())
    rc = run_logged(["-m", "gradusomr.evaluate", "--ckpt", str(runs_dir() / run / "best.pt"), "--source", "seils",
                     "--out", str(out), *(extra or [])], f"eval-{name.replace('+', '-')}")
    if (out / "summary.json").exists():
        s = json.loads((out / "summary.json").read_text(encoding="utf-8"))["summary"]
        log(f"{name}: seils {s}")
        return True
    log(f"{name}: evaluation failed ({rc})")
    return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--wait", type=int, nargs="*", default=[], help="process ids to wait for first")
    a = ap.parse_args(argv)
    keep_awake()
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
