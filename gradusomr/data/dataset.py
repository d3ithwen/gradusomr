"""Training windows: one staff, a run of bars, normalized like the reader sees it.

A WINDOW is staff `s` of a system, bars `a..b`: the crop runs from just
before bar a's opening barline (from the staff's start, clef and signature
included, when a = 0) to just after bar b's closing barline, and from 5
spaces above the top line to 9.7 below the bottom line (ficta above, lyrics
and figured bass below). It is scaled so a staff space is SPACE px, i.e.
HEIGHT px tall. The label is the cells of bars a..b, each closed by its
barline token.

Lector v1 and v2 read 192 px (7 spaces below); from v3 the window is 224
px, one encoder row more, so a stack of three figures under a low bass note
is in view. A checkpoint keeps its height (`LectorConfig.height`), and
inference cuts the windows it was trained on (`below_for`).

Inference crops the same way from `scripts.omr.layout`'s staves and
barlines, so training jitters every edge (and the scale) by about what that
detection gets wrong. Windows of 1-4 bars and whole staves are mixed, so the
reader works bar by bar and line by line.

`build_index` turns rendered shards into one compact pickle (token cells
pre-encoded) that every DataLoader worker loads for itself.
"""
from __future__ import annotations

import bisect
import itertools
import json
import math
import pickle
import random
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import torch
from torch.utils.data import Dataset, Sampler

from gradusomr.vocab import Vocab, build_vocab

SPACE = 12.0
ABOVE = 5.0
HEIGHT = 224                     # 7 encoder rows (the CNN strides 32 vertically); was 192 to v2


def below_for(height: int) -> float:
    """Spaces below the bottom line in a window `height` px tall."""
    return height / SPACE - ABOVE - 4


BELOW = below_for(HEIGHT)        # 9.67
MAX_WIDTH = 1600
MAX_TOKENS = 448
CTC_PREFIX = ("n.", "r", "bar", "clef.", "key.", "time.")


def ctc_keep(tokens: list[str]) -> list[bool]:
    """Which tokens the CTC head must find: one symbol per printed event, left
    to right as the picture has them. On a staff of several voices (`lay`)
    only the first voice's -- the others follow it in the tokens, not on the
    page --, and of a chord its first notehead (they stand at one x)."""
    out: list[bool] = []
    later_voice = chord = False
    for t in tokens:
        if t.startswith("bar"):
            later_voice = False
        elif t == "lay":
            later_voice = True
        if t == "ch":
            chord = True
        elif t.startswith("d.") or t in ("r", "r.bar", "sp"):
            chord = False
        out.append(t.startswith(CTC_PREFIX) and not later_voice and not (chord and t.startswith("n.")))
    return out


def ctc_target(tokens: list[str]) -> list[str]:
    """One symbol per printed event, in order: what the CTC head must find."""
    return [t for t, keep in zip(tokens, ctc_keep(tokens)) if keep]


def group_of(piece: str) -> str:
    """The source a piece comes from: its corpus folder (`jrp`, `synth`, `piano`, `mozart`)."""
    return piece.split("/", 1)[0]


def mix_weights(systems: list[SystemRec], mix: dict[str, float]) -> list[float] | None:
    """Per-system sampling weights that give each group named in `mix` its
    share of the windows; the groups not named share what is left, in
    proportion to their systems. None: no mix, every system alike."""
    if not mix:
        return None
    size: Counter[str] = Counter(group_of(r.piece) for r in systems)
    named = {g: w for g, w in mix.items() if size.get(g)}
    rest = [g for g in size if g not in named]
    left = max(0.0, 1.0 - sum(named.values()))
    n_rest = sum(size[g] for g in rest)
    share = {**named, **{g: left * size[g] / n_rest for g in rest}} if n_rest else named
    return [share.get(group_of(r.piece), 0.0) / size[group_of(r.piece)] for r in systems]


class _Pick:
    """Draw a system index, uniformly or by weights."""

    def __init__(self, n: int, weights: list[float] | None):
        self.n = n
        self.cum = list(itertools.accumulate(weights)) if weights else None

    def __call__(self, rng: random.Random) -> int:
        if self.cum is None:
            return rng.randrange(self.n)
        return min(self.n - 1, bisect.bisect_right(self.cum, rng.random() * self.cum[-1]))


# --- the index ------------------------------------------------------------------
@dataclass
class SystemRec:
    shard: int
    offset: int
    length: int
    shape: tuple[int, int]
    space: float
    staves: np.ndarray            # (S, 4) top, bottom, x0, x1
    bars: np.ndarray              # (B, 2) x0, x1
    cells: list[list[np.ndarray | None]]   # [staff][bar] -> token ids
    piece: str


def read_records(shard_dirs: list[Path], split: str) -> tuple[list[Path], list[dict[str, Any]]]:
    bins: list[Path] = []
    recs: list[dict[str, Any]] = []
    for d in shard_dirs:
        for jl in sorted(d.glob("w*.jsonl")):
            bins.append(jl.with_suffix(".bin"))
            k = len(bins) - 1
            with open(jl, encoding="utf-8") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except json.JSONDecodeError:          # a shard still being written
                        continue
                    if r["split"] == split:
                        r["_shard"] = k
                        recs.append(r)
    return bins, recs


def count_tokens(recs: list[dict[str, Any]]) -> Counter[str]:
    c: Counter[str] = Counter()
    for r in recs:
        for row in r["tokens"]:
            for cell in row:
                if cell:
                    c.update(cell)
    return c


def build_index(shard_dirs: list[Path], split: str, vocab: Vocab, out: Path) -> int:
    bins, recs = read_records(shard_dirs, split)
    systems = []
    for r in recs:
        cells = [[None if c is None else np.asarray(vocab.encode(c), dtype=np.int16) for c in row]
                 for row in r["tokens"]]
        st = np.asarray([[s["top"], s["bottom"], s["x0"], s["x1"]] for s in r["staves"]], dtype=np.float32)
        systems.append(SystemRec(r["_shard"], r["offset"], r["length"], tuple(r["shape"]), float(r["space"]),
                                 st, np.asarray(r["bars"], dtype=np.float32), cells, r["piece"]))
    with open(out, "wb") as f:
        pickle.dump({"bins": [str(b) for b in bins], "systems": systems, "vocab": vocab.tokens}, f,
                    protocol=pickle.HIGHEST_PROTOCOL)
    return len(systems)


def make_vocab(shard_dirs: list[Path]) -> Vocab:
    _, recs = read_records(shard_dirs, "train")
    return build_vocab(count_tokens(recs))


# --- windows ---------------------------------------------------------------------------
@dataclass
class Window:
    sys: int
    staff: int
    a: int
    b: int
    seed: int


def window_width(rec: SystemRec, w: Window) -> float:
    st = rec.staves[w.staff]
    x0 = st[2] - SPACE if w.a == 0 else rec.bars[w.a][0]
    x1 = rec.bars[w.b][1]
    return (x1 - x0 + 1.2 * rec.space) * SPACE / rec.space


def window_len(rec: SystemRec, w: Window) -> int:
    return sum(len(rec.cells[w.staff][k]) for k in range(w.a, w.b + 1)) + 2   # type: ignore[arg-type]


def sample_window(rec: SystemRec, si: int, rng: random.Random) -> Window | None:
    S, B = len(rec.cells), len(rec.bars)
    for _ in range(6):
        s = rng.randrange(S)
        row = rec.cells[s]
        r = rng.random()
        n = B if r < 0.22 else 1 if r < 0.42 else 2 if r < 0.64 else 3 if r < 0.82 else 4
        n = min(n, B)
        a = 0 if rng.random() < 0.25 else rng.randrange(0, B - n + 1)
        b = a + n - 1
        if any(row[k] is None for k in range(a, b + 1)):
            continue
        w = Window(si, s, a, b, rng.randrange(2**31))
        while (window_width(rec, w) > MAX_WIDTH or window_len(rec, w) > MAX_TOKENS) and w.b > w.a:
            w.b -= 1
        if window_width(rec, w) > MAX_WIDTH or window_len(rec, w) > MAX_TOKENS:
            continue
        return w
    return None


class WindowSampler(Sampler[list[Window]]):
    """Random windows, batched by width so a batch carries little padding:
    each batch holds at most `budget` pixels (HEIGHT x widest x count)."""

    def __init__(self, systems: list[SystemRec], budget: int, epoch_windows: int, seed: int = 0,
                 max_batch: int = 64, endless: bool = False, epoch: int = 0, weights: list[float] | None = None):
        self.systems, self.budget, self.n, self.seed, self.max_batch = systems, budget, epoch_windows, seed, max_batch
        self.endless, self.epoch = endless, epoch
        self.pick = _Pick(len(systems), weights)

    def set_epoch(self, e: int) -> None:
        self.epoch = e

    def __iter__(self):  # type: ignore[no-untyped-def]
        """One epoch, or -- with `endless` -- epoch after epoch from `self.epoch` on,
        so one DataLoader (and its worker processes) serves the whole run."""
        e = self.epoch
        while True:
            yield from self._epoch(e)
            if not self.endless:
                return
            e += 1

    def _epoch(self, epoch: int) -> list[list[Window]]:
        rng = random.Random(self.seed * 1000 + epoch)
        wins: list[tuple[float, Window]] = []
        while len(wins) < self.n:
            si = self.pick(rng)
            w = sample_window(self.systems[si], si, rng)
            if w:
                wins.append((window_width(self.systems[si], w), w))
        wins.sort(key=lambda t: t[0])
        batches: list[list[Window]] = []
        cur: list[Window] = []
        widest = 0.0
        for width, w in wins:
            wid = max(widest, width)
            if cur and (HEIGHT * wid * (len(cur) + 1) > self.budget or len(cur) >= self.max_batch):
                batches.append(cur)
                cur, wid = [], width
            cur.append(w)
            widest = wid
        if cur:
            batches.append(cur)
        rng.shuffle(batches)
        return batches

    def __len__(self) -> int:
        return max(1, self.n // 12)


def fixed_windows(systems: list[SystemRec], count: int, seed: int = 1,
                  weights: list[float] | None = None) -> list[Window]:
    rng = random.Random(seed)
    pick = _Pick(len(systems), weights)
    out: list[Window] = []
    tries = 0
    while len(out) < count and tries < count * 20:
        tries += 1
        si = pick(rng)
        w = sample_window(systems[si], si, rng)
        if w:
            out.append(w)
    return out


# --- images ----------------------------------------------------------------------------------
def crop_window(img: np.ndarray, rec: SystemRec, w: Window, rng: random.Random | None) -> np.ndarray:
    """Cut and normalize; with `rng`, jitter the edges and scale as layout errors would."""
    sp = rec.space
    top, bottom, sx0, _ = rec.staves[w.staff]
    j = (lambda s: rng.uniform(-s, s)) if rng else (lambda s: 0.0)
    if w.a == 0:
        x0 = sx0 - (1.0 + j(0.5)) * sp
    else:
        x0 = rec.bars[w.a][0] - (0.6 + j(0.4)) * sp
    x1 = rec.bars[w.b][1] + (0.6 + j(0.4)) * sp
    y0 = top - (ABOVE + j(0.35)) * sp
    y1 = bottom + (BELOW + j(0.35)) * sp
    sx = (SPACE / sp) * (1.0 + j(0.06))
    out_w = max(16, int(round((x1 - x0) * sx)))
    return cut(img, x0, y0, x1, y1, out_w, HEIGHT, rng.uniform(-0.7, 0.7) if rng and rng.random() < 0.3 else 0.0)


def cut(img: np.ndarray, x0: float, y0: float, x1: float, y1: float, out_w: int, out_h: int,
        degrees: float = 0.0) -> np.ndarray:
    """The source box (white beyond the image) resized to out_w x out_h, area-averaged."""
    H, W = img.shape
    ix0, iy0, ix1, iy1 = int(math.floor(x0)), int(math.floor(y0)), int(math.ceil(x1)), int(math.ceil(y1))
    canvas = np.full((iy1 - iy0, ix1 - ix0), 255, dtype=np.uint8)
    sx0, sy0, sx1, sy1 = max(0, ix0), max(0, iy0), min(W, ix1), min(H, iy1)
    if sx1 > sx0 and sy1 > sy0:
        canvas[sy0 - iy0: sy1 - iy0, sx0 - ix0: sx1 - ix0] = img[sy0:sy1, sx0:sx1]
    out = cv2.resize(canvas, (out_w, out_h), interpolation=cv2.INTER_AREA)
    if degrees:
        M = cv2.getRotationMatrix2D((out_w / 2, out_h / 2), degrees, 1.0)
        out = cv2.warpAffine(out, M, (out_w, out_h), flags=cv2.INTER_LINEAR,
                             borderMode=cv2.BORDER_CONSTANT, borderValue=255)
    return out


def augment(im: np.ndarray, rng: random.Random) -> np.ndarray:
    """Print and scan: ink weight, blur, paper, noise, thresholding, JPEG."""
    x = im.astype(np.float32)
    if rng.random() < 0.25:
        k = np.ones((2, 2), np.uint8)
        x = cv2.erode(x, k) if rng.random() < 0.6 else cv2.dilate(x, k)
    if rng.random() < 0.5:
        x = cv2.GaussianBlur(x, (0, 0), rng.uniform(0.3, 1.1))
    if rng.random() < 0.25:                               # uneven paper
        h, w = x.shape
        lo = cv2.resize(np.random.default_rng(rng.randrange(2**31)).normal(0, 1, (4, max(2, w // 64))).astype(np.float32),
                        (w, h), interpolation=cv2.INTER_CUBIC)
        x = x + lo * rng.uniform(4, 18)
    ink, paper = rng.uniform(0, 70), rng.uniform(185, 255)
    x = ink + (x / 255.0) * (paper - ink)
    if rng.random() < 0.5:
        x = x + np.random.default_rng(rng.randrange(2**31)).normal(0, rng.uniform(2, 14), x.shape).astype(np.float32)
    if rng.random() < 0.15:
        t = rng.uniform(110, 190)
        x = np.where(x < t, ink, paper).astype(np.float32)
    x = np.clip(x, 0, 255).astype(np.uint8)
    if rng.random() < 0.25:
        ok, enc = cv2.imencode(".jpg", x, [cv2.IMWRITE_JPEG_QUALITY, rng.randint(25, 85)])
        if ok:
            x = cv2.imdecode(enc, cv2.IMREAD_GRAYSCALE)
    return x


class WindowDataset(Dataset[dict[str, Any]]):
    def __init__(self, index_path: Path, train: bool):
        self.index_path = index_path
        with open(index_path, "rb") as f:
            data = pickle.load(f)
        self.bins: list[str] = data["bins"]
        self.systems: list[SystemRec] = data["systems"]
        self.vocab = Vocab(data["vocab"])
        self.train = train
        self._files: dict[int, Any] = {}

    def __len__(self) -> int:
        return len(self.systems)

    def image(self, rec: SystemRec) -> np.ndarray:
        f = self._files.get(rec.shard)
        if f is None:
            f = self._files[rec.shard] = open(self.bins[rec.shard], "rb")
        f.seek(rec.offset)
        buf = np.frombuffer(f.read(rec.length), dtype=np.uint8)
        return cv2.imdecode(buf, cv2.IMREAD_GRAYSCALE)

    def tokens(self, rec: SystemRec, w: Window) -> list[int]:
        out: list[int] = [self.vocab.bos]
        for k in range(w.a, w.b + 1):
            out += rec.cells[w.staff][k].tolist()            # type: ignore[union-attr]
        return out + [self.vocab.eos]

    def get(self, w: Window) -> dict[str, Any]:
        rec = self.systems[w.sys]
        rng = random.Random(w.seed) if self.train else None
        im = crop_window(self.image(rec), rec, w, rng)
        if rng:
            im = augment(im, rng)
        toks = self.tokens(rec, w)
        inner = toks[1:-1]
        ctc = [i for i, keep in zip(inner, ctc_keep([self.vocab.tokens[i] for i in inner])) if keep]
        return {"image": im, "tokens": toks, "ctc": ctc, "window": w}

    def __getitem__(self, ws: Any) -> Any:   # the batch sampler hands a list of windows
        return [self.get(w) for w in ws]


def collate(batch: list[list[dict[str, Any]]] | list[dict[str, Any]], pad: int) -> dict[str, Any]:
    items = batch[0] if batch and isinstance(batch[0], list) else batch   # type: ignore[index]
    W = max(it["image"].shape[1] for it in items)
    W = int(math.ceil(W / 8) * 8)
    imgs = np.zeros((len(items), 1, items[0]["image"].shape[0], W), dtype=np.float32)   # one height a batch
    widths = []
    for k, it in enumerate(items):
        im = it["image"]
        imgs[k, 0, :, : im.shape[1]] = 1.0 - im.astype(np.float32) / 255.0   # ink = 1, padding = 0
        widths.append(im.shape[1])
    T = max(len(it["tokens"]) for it in items)
    toks = np.full((len(items), T), pad, dtype=np.int64)
    for k, it in enumerate(items):
        toks[k, : len(it["tokens"])] = it["tokens"]
    ctc_lens = [len(it["ctc"]) for it in items]
    ctc = np.concatenate([np.asarray(it["ctc"], dtype=np.int64) for it in items]) if sum(ctc_lens) else np.zeros(0, np.int64)
    return {"images": torch.from_numpy(imgs), "widths": torch.tensor(widths), "tokens": torch.from_numpy(toks),
            "ctc": torch.from_numpy(ctc), "ctc_lens": torch.tensor(ctc_lens),
            "windows": [it["window"] for it in items]}
