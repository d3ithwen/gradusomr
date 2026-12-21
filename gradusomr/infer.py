"""A printed score -> a work file, the way the omr skill does it, with Lector reading.

    python -m gradusomr.infer SCORE.pdf --out DIR [--pages 5-10] [--staves 5]
        [--voices Canto Alto Tenore Quinto Basso] [--title "..."] [--ckpt best.pt]
    python -m gradusomr.infer SONATA.pdf --out DIR --piano      # grand staves

1. LAYOUT -- Gradus's own staff and barline detection (the skill's `render`), systems
   fitted to the score's staff pattern (`layout_fit`; `--clean` first for a scan):
   pages -> systems -> staves -> barlines, `layout.json` + `sysNN.png`.
2. READ -- every staff of every system in windows of whole bars (as wide as
   the reader takes), batched on the GPU. A window whose barline count
   disagrees with the layout is read again bar by bar. Then the ties over the
   barlines are held against the print (`ties`): a sung voice's.
3. WRITE -- `decode.work_file`: positions through clefs, signature and
   carried accidentals into text2music, one `## n (bars a-b)` block per
   system: the skill's work file, ready for `scripts.omr check / assemble`.

`--piano` reads a grand staff (two staves a system, voices on each; a
reader from v4 on) and writes a `staves: piano` work file
(`decode.piano_work_file`); its windows are narrower, a piano bar holding
more to read than a part's.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import torch

from gradusomr import ties
from gradusomr.data.dataset import ABOVE, MAX_WIDTH, SPACE, below_for, collate, cut
from gradusomr.decode import Placed, SystemRead, piano_work_file, work_file
from gradusomr.model.lector import Lector, LectorConfig
from gradusomr.paths import checkpoint
from gradusomr.vocab import Vocab

READ_WIDTH = 1500          # px of normalized window the reader is given at most
COLUMN = 8                 # px of the window a column of the encoder covers
PIANO_READ_WIDTH = 1100    # a piano staff: denser, so fewer bars a window (training windows hold <= 448 tokens)


@dataclass
class Job:
    sys: int
    staff: int
    a: int
    b: int
    image: np.ndarray
    x0: float = 0.0              # the page's x (px) at the window's left edge
    space: float = SPACE         # the staff's space there, px
    unit: float = SPACE          # the system's: what places are given in
    tokens: list[str] | None = None


def load_model(ckpt: Path, device: torch.device) -> tuple[Lector, Vocab]:
    if not Path(ckpt).exists():
        raise SystemExit(f"no reader at {ckpt}: `python -m gradusomr.model.fetch` downloads lector-v5 there")
    ck = torch.load(ckpt, map_location=device, weights_only=False)
    vocab = Vocab(ck["vocab"])
    model = Lector(LectorConfig(**ck["config"]), len(ck["ctc_ids"])).to(device)
    model.load_state_dict(ck["model"])
    model.eval()
    return model, vocab


def bar_spans(system: dict) -> list[tuple[float, float]]:
    """x range of each bar: from the staff's start (or the previous barline) to its barline."""
    x0 = min(s["x0"] for s in system["staves"])
    x1 = max(s["x1"] for s in system["staves"])
    ends = list(system["barlines"]) + ([x1] if system["open_end"] else [])
    starts = [x0] + list(system["barlines"])[: len(ends) - 1]
    return list(zip(starts, ends))


def window_left(staff: dict, spans: list[tuple[float, float]], a: int) -> float:
    """The page's x at which a window from bar `a` begins."""
    return staff["x0"] - 1.0 * staff["space"] if a == 0 else spans[a][0] - 0.6 * staff["space"]


def window_image(img: np.ndarray, staff: dict, spans: list[tuple[float, float]], a: int, b: int,
                 height: int = 192) -> np.ndarray:
    """The window a model reads, `height` px tall (its `cfg.height`)."""
    sp = staff["space"]
    x0 = window_left(staff, spans, a)
    x1 = spans[b][1] + 0.6 * sp
    y0, y1 = staff["top"] - ABOVE * sp, staff["bottom"] + below_for(height) * sp
    out_w = max(16, int(round((x1 - x0) * SPACE / sp)))
    return cut(img, x0, y0, x1, y1, out_w, height)


def window_job(img: np.ndarray, system: dict, si: int, k: int, a: int, b: int, height: int) -> Job:
    """The window of bars a..b of staff `k` of system `si`, to be read."""
    st, spans = system["staves"][k], bar_spans(system)
    return Job(si, k, a, b, window_image(img, st, spans, a, b, height), window_left(st, spans, a), st["space"],
               system["staves"][0]["space"])


def plan_windows(img: np.ndarray, system: dict, si: int, read_width: int = READ_WIDTH,
                 height: int = 192) -> list[Job]:
    spans = bar_spans(system)
    jobs = []
    for k, st in enumerate(system["staves"]):
        scale = SPACE / st["space"]
        a = 0
        while a < len(spans):
            b = a
            while b + 1 < len(spans) and (spans[b + 1][1] - (st["x0"] if a == 0 else spans[a][0]) + 2 * st["space"]) * scale <= read_width:
                b += 1
            jobs.append(window_job(img, system, si, k, a, b, height))
            a = b + 1
    return jobs


def closing_bar_ids(vocab: Vocab) -> list[int]:
    return [i for i, t in enumerate(vocab.tokens) if t.startswith("bar") and t != "bar.rptstart"]


def read(model: Lector, vocab: Vocab, jobs: list[Job], device: torch.device, batch_px: int = 192 * 24000,
         constrain: bool = False, placed: bool = False) -> None:
    """Greedy-read each job's window. `constrain` holds every reading to the
    window's bar count (exactly b - a + 1 closing barlines); `placed` gives
    each token its place on the page (`decode.Placed`)."""
    bar_ids = torch.tensor(closing_bar_ids(vocab), device=device)
    order = sorted(range(len(jobs)), key=lambda i: jobs[i].image.shape[1])
    k = 0
    while k < len(order):
        batch = [order[k]]
        while k + len(batch) < len(order) and jobs[order[k + len(batch)]].image.size * (len(batch) + 1) <= batch_px:
            batch.append(order[k + len(batch)])
        items = [{"image": jobs[i].image, "tokens": [vocab.bos], "ctc": [], "window": None} for i in batch]
        b = collate(items, vocab.pad)
        amp = torch.autocast("cuda", dtype=torch.float16, enabled=device.type == "cuda")
        with torch.no_grad(), amp:
            bars = torch.tensor([jobs[i].b - jobs[i].a + 1 for i in batch], device=device) if constrain else None
            out = model.greedy(b["images"].to(device), b["widths"].to(device), vocab.bos, vocab.eos,
                               bars=bars, bar_ids=bar_ids)
        for i, row in zip(batch, out.tolist()):
            jobs[i].tokens = vocab.decode(row)
        k += len(batch)
    if placed:
        place(model, vocab, [jobs[i] for i in order], device)


PLACE_HEADS = 6       # attention heads whose looks are taken together
PLACE_AGREE = 3       # as many of them must look at one spot, or the place is not known
PLACE_NEAR = 1.0      # staff spaces two heads looking at one spot may be apart
PLACE_BATCH = 8


def agreed(xs: np.ndarray, near: float) -> float | None:
    """The spot most of `xs` lie at (within `near` of one of them), the closest
    together where two are looked at as often; None where too few agree."""
    groups = [xs[np.abs(xs - x) <= near] for x in xs]
    g = max(groups, key=lambda g: (len(g), -float(np.ptp(g))))
    return float(np.median(g)) if len(g) >= PLACE_AGREE else None


def place(model: Lector, vocab: Vocab, jobs: list[Job], device: torch.device) -> None:
    """Give each token of the jobs' readings its place: where Lector looked as
    it wrote it. Its decoder's later layers look at the note being written,
    closely enough that notes of a piano's two staves sounding together are
    found a quarter of a space apart (median; Mozart, engraved). Which heads do
    is found from the readings: those that go forward along the page from note
    to note, and of them the ones that look at one spot. A note a few of them
    miss (a held one, by its neighbours) stands where most of them look
    (`agreed`)."""
    looks: list[tuple[Job, np.ndarray]] = []
    fwd = steps = mass = None
    for k in range(0, len(jobs), PLACE_BATCH):
        batch = [j for j in jobs[k:k + PLACE_BATCH] if j.tokens]
        if not batch:
            continue
        rows = [[vocab.bos, *(vocab.index.get(t, vocab.unk) for t in j.tokens or []), vocab.eos] for j in batch]
        width = max(len(r) for r in rows)
        toks = torch.tensor([r + [vocab.pad] * (width - len(r)) for r in rows], device=device)
        b = collate([{"image": j.image, "tokens": [vocab.bos], "ctc": [], "window": None} for j in batch], vocab.pad)
        with torch.autocast("cuda", dtype=torch.float16, enabled=device.type == "cuda"):
            at, share = (t.float().cpu().numpy() for t in model.places(b["images"].to(device), b["widths"].to(device), toks))
        if fwd is None:
            fwd, steps, mass = np.zeros(at.shape[1]), 0, np.zeros(at.shape[1])
        for j, x, m in zip(batch, at, share):
            tokens = j.tokens or []
            looks.append((j, x[:, :len(tokens)]))
            i0, chord = None, False                    # the note or rest before, in the same voice
            for i, t in enumerate(tokens):
                if t == "lay":
                    i0 = None
                elif t == "r" or t.startswith("n.") and not chord:
                    if i0 is not None:
                        fwd, steps, mass = fwd + (x[:, i] > x[:, i0]), steps + 1, mass + m[:, i]
                    i0 = i
                chord = t == "ch" or chord and not t.startswith("d.")
    if not looks or not steps:
        return
    best = sorted(range(len(fwd)), key=lambda h: (fwd[h] >= 0.98 * max(fwd), mass[h]), reverse=True)[:PLACE_HEADS]
    for j, x in looks:
        cols = [agreed(x[best, i], PLACE_NEAR * SPACE / COLUMN) for i in range(x.shape[1])]
        j.tokens = [t if c is None else Placed(t, round((j.x0 + (c * COLUMN + COLUMN / 2) * j.space / SPACE) / j.unit, 2))
                    for t, c in zip(j.tokens or [], cols)]


def n_bars(tokens: list[str]) -> int:
    return sum(1 for t in tokens if t.startswith("bar") and t != "bar.rptstart")


def stopped_early(job: Job) -> bool:
    """The reading ended at a final barline before the window's last bar."""
    t = job.tokens or []
    return bool(t) and t[-1] == "bar.end" and n_bars(t) < job.b - job.a + 1


def piano_text(blocks: list[SystemRead], title: str, warn: list[str]) -> str:
    """The piano work file, made to compile. text2music lays each voice on the
    staff its register suggests, so after a misread clef two voices of one
    staff can name different clefs at one barline, and the whole piece is
    refused. Its pitches are absolute, a clef change only says how notes are
    drawn: such a file is written again without clef changes."""
    text = piano_work_file(blocks, title, warn)
    try:
        from text2music import Text2MusicError, compile_text  # noqa: PLC0415
        from gradusomr.omr import work as wk  # noqa: PLC0415
    except (ImportError, OSError):
        return text
    try:
        compile_text(wk.assemble(wk.parse_work(text)))
    except Text2MusicError as e:
        if "clef" not in str(e):
            return text
        warn.append(f"text2music refused a clef change ({str(e)[:160]}): written without clef changes, "
                    "the notes unchanged")
        return piano_work_file(blocks, title, [], clef_changes=False)
    except Exception:  # noqa: BLE001 - Gradus's own checks report the rest
        return text
    return text


def transcribe(layout_dir: Path, model: Lector, vocab: Vocab, device: torch.device,
               log: list[str], read_width: int = READ_WIDTH, hands: int = 0) -> list[SystemRead]:
    """Read a laid-out score. The lowest `hands` staves of its systems are a piano's."""
    layout = json.loads((layout_dir / "layout.json").read_text(encoding="utf-8"))
    systems = layout["systems"]
    images = [cv2.imread(str(layout_dir / s["image"]), cv2.IMREAD_GRAYSCALE) for s in systems]
    jobs: list[Job] = []
    for si, (s, img) in enumerate(zip(systems, images)):
        jobs += plan_windows(img, s, si, read_width, height=model.cfg.height)
    read(model, vocab, jobs, device, placed=hands > 0)
    # a system whose staves ALL read the same number of barlines, other than the
    # layout's: the layout found a barline that is not there (or missed one) --
    # trust the reading, and number the following bars by it
    # -- unless the readings stopped at a final barline inside their windows: Lector
    # only ever saw `bar.end` close a piece, and takes a section's double bar
    # mid-system (SEILS, Mosto) for the end of the music
    trusted: dict[int, int] = {}
    for si, s in enumerate(systems):
        per_staff = [sum(n_bars(j.tokens or []) for j in jobs if j.sys == si and j.staff == k)
                     for k in range(len(s["staves"]))]
        nb = len(bar_spans(s))
        stopped = any(stopped_early(j) for j in jobs if j.sys == si)
        if len(per_staff) >= 2 and len(set(per_staff)) == 1 and per_staff[0] not in (0, nb) and not stopped:
            trusted[si] = per_staff[0]
            log.append(f"system {s['n']}: layout {nb} bars, every staff reads {per_staff[0]}; reading kept")
    # a window whose bar count disagrees with the print: read it again, bar by bar,
    # each held to its one barline -- a window of one bar too, where it read more
    # than one and another staff read that bar as the layout has it (Tosti, La mia
    # canzone b. 26: the line taking the right hand's notes down to the left hand's,
    # read as a barline on both piano staves, which then outnumbered the voice and
    # put every later bar one out). Where no staff agrees with the layout there, the
    # layout missed a barline (Malìa b. 69-70, one span twice as wide as the
    # system's others): the readings stand. One that read none ends at the barline
    # its window ends at.
    one_bar = {(j.sys, j.staff, j.a) for j in jobs if j.a == j.b and n_bars(j.tokens or []) == 1}
    redo: list[Job] = []
    for j in jobs:
        if j.sys in trusted:
            continue
        read_bars, want = n_bars(j.tokens or []), j.b - j.a + 1
        if j.a == j.b and read_bars > want:
            redo_it = any(si == j.sys and a == j.a and k != j.staff for si, k, a in one_bar)
        else:
            redo_it = read_bars != want and j.b > j.a
        if redo_it:
            log.append(f"system {systems[j.sys]['n']} staff {j.staff + 1} bars {j.a + 1}-{j.b + 1}: "
                       f"{n_bars(j.tokens or [])} barlines read for {j.b - j.a + 1}; reading bar by bar")
            redo += [window_job(images[j.sys], systems[j.sys], j.sys, j.staff, a, a, model.cfg.height)
                     for a in range(j.a, j.b + 1)]
            j.tokens = None
    if redo:
        read(model, vocab, redo, device, constrain=True, placed=hands > 0)     # one bar each: exactly one barline
    jobs = [j for j in jobs if j.tokens is not None] + redo
    blocks = []
    first = systems[0]["first_bar"] if systems else 1
    for si, s in enumerate(systems):
        staves = []
        for k in range(len(s["staves"])):
            mine = sorted((j for j in jobs if j.sys == si and j.staff == k), key=lambda j: j.a)
            toks: list[str] = []
            for n, j in enumerate(mine):
                t = list(j.tokens or [])
                # a window ends at a barline -- unless the layout's barline there was false
                last = n == len(mine) - 1
                if t and not t[-1].startswith("bar") and (si not in trusted or last):
                    t.append("bar")
                toks += t
            staves.append(toks)
        blocks.append(SystemRead(first, staves))
        first += trusted.get(si, len(bar_spans(s)))
    ties.check(systems, images, [b.staves for b in blocks], log, hands)
    return blocks


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sources", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--pages")
    ap.add_argument("--staves", type=int)
    ap.add_argument("--first-bar", type=int, default=1)
    ap.add_argument("--voices", nargs="*")
    ap.add_argument("--title", default="untitled")
    ap.add_argument("--ckpt", type=Path, help="default the newest reader here (`paths.READERS`)")
    ap.add_argument("--skip-layout", action="store_true", help="reuse OUT/layout.json")
    ap.add_argument("--clean", action="store_true",
                    help="a scan: flatten, binarize, deskew and dewarp the pages before layout (gradusomr.scan)")
    ap.add_argument("--device", help="cuda or cpu (default: cuda when available)")
    ap.add_argument("--piano", action="store_true", help="a piano score: grand staves, a staves: piano work file")
    a = ap.parse_args(argv)
    if a.ckpt is None:
        a.ckpt = checkpoint()
    if a.piano and a.staves is None:
        a.staves = 2

    from gradusomr.omr import layout as lay  # noqa: PLC0415 - Gradus's own layout detection

    a.out.mkdir(parents=True, exist_ok=True)
    log: list[str] = []
    if not a.skip_layout:
        sources, pages = a.sources, lay.parse_pages(a.pages)
        if a.clean:
            from gradusomr.scan import clean  # noqa: PLC0415

            sources, pages = clean(a.sources, pages, a.out / "clean", log), None
        from gradusomr.layout_fit import render  # noqa: PLC0415

        render(lay, sources, a.out, pages, a.staves, a.first_bar, log)
    print(lay.summary(lay.load_layout(a.out)))
    device = torch.device(a.device or ("cuda" if torch.cuda.is_available() else "cpu"))
    model, vocab = load_model(a.ckpt, device)
    if a.piano and "lay" not in vocab.index:
        log.append(f"{a.ckpt} was not trained on piano staves (no `lay` in its vocabulary): expect one voice a staff")
    blocks = transcribe(a.out, model, vocab, device, log, PIANO_READ_WIDTH if a.piano else READ_WIDTH,
                        hands=2 if a.piano else 0)
    warn: list[str] = []
    text = piano_text(blocks, a.title, warn) if a.piano else work_file(blocks, a.voices, a.title, warn)
    (a.out / "work.txt").write_text(text, encoding="utf-8", newline="\n")
    (a.out / "lector.json").write_text(json.dumps({"blocks": [b.__dict__ for b in blocks], "log": log,
                                                   "warnings": warn}, ensure_ascii=False, indent=0), encoding="utf-8")
    for line in log + warn:
        print("note:", line)
    print(f"wrote {a.out / 'work.txt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
