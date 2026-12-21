"""Ties over a barline, checked against the print.

Lector from v4 on misses ties on printed editions that it reads on Verovio's
pages: lector-v5 reads 50 of the 69 of Luzzaschi's *Se'l lauro* (Donemus), 279
of 350 in the proofread Rore and Le Jeune. Two things show such a tie, and neither
is enough alone:

- THE TEXT. A note sung again takes a new syllable. A sung bar that opens
  without one, on the staff position the bar before ended on, usually holds
  that note -- but some editions leave a repeated note without its syllable.
- THE STROKE. A tie is a thin arc through the barline, near the note's height:
  followed outward from the barline on both sides, it goes on (`STROKE`) and
  bends (`BEND`). The staff lines are measured where they are printed (a scan's
  tilt and bow) and hide what lies on them; lyrics are broken strokes, an
  extender line is straight. Over a system break only its first half is
  printed before the system's last barline (`HALF`).

Where both agree and Lector read no tie, it gets one; a tie Lector read into a
note with a syllable of its own, where no stroke is printed, is taken back (a
phrase slur over a repeated note: *Malìa*). Only sung staves: under a piano's
slurs a repeated note is common, and no text tells it from a held one. Between
the two notes: a plain barline, the same clef, one notehead each, no accidental
on the second.

The measurements behind the numbers: ARCHITECTURE.md, Ties over a barline.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from gradusomr.decode import TIMED, Event, parse_tokens

INK = 150            # a grey below this is ink (a tie's ends are thin)
REACH = 2.4          # spaces followed on each side of the barline
TALL = 2.6           # spaces above and below the note where its tie may run
THIN = 0.36          # spaces: a taller run of ink is a stem, a head, a beam
AT_BARLINE = 0.18    # spaces on each side of the barline that the barline itself hides
STROKE = 1.35        # spaces of stroke seen, both sides together, that make a tie (missed ones 1.49-4.6, else < 1.2)
HALF = 0.8           # ... before a system's last barline (the missed ones 0.86-2.3)
NO_STROKE = 1.0      # below this, under a note with its own syllable, no tie is printed (HALF / 2 for a half)
BEND = 0.15          # spaces a stroke rises and falls by: a missed tie 0.18 and more, an extender line < 0.1
NEAR = 2.0           # spaces: a tie comes at least this close to its note's height, lyrics above the staff do not
AROUND = 1           # systems before and after in which a staff's text shows it is sung


# --- the stroke --------------------------------------------------------------------
def _lines(ink: np.ndarray, staff: dict, x0: int, x1: int) -> list[tuple[int, int]]:
    """The staff lines between x0 and x1: (first row, last row) of each printed there."""
    sp = staff["space"]
    seg = ink[:, max(0, x0):max(1, x1)]
    if not seg.size:
        return []
    share = seg.mean(1)
    out = []
    for i in range(5):
        y = staff["top"] + i * sp
        a, b = max(0, int(round(y - 0.35 * sp))), min(len(share), int(round(y + 0.35 * sp)) + 1)
        if b <= a:
            continue
        p = share[a:b]
        k = int(p.argmax())
        if p[k] < 0.5:
            continue
        lo = hi = k
        while lo > 0 and p[lo - 1] >= 0.5 * p[k]:
            lo -= 1
        while hi < len(p) - 1 and p[hi + 1] >= 0.5 * p[k]:
            hi += 1
        out.append((a + lo, a + hi))
    return out


def _seen(ink: np.ndarray, staff: dict, x: float, y: float) -> tuple[np.ndarray, int]:
    """The place around the barline at x and the note's height y, cell by cell:
    1 a thin stroke, 0 hidden (a staff line, the barline), -1 paper or something
    thick. Returns it and the barline's column in it."""
    sp = staff["space"]
    h, w = ink.shape
    y0, y1 = int(round(y - TALL * sp)), int(round(y + TALL * sp)) + 1
    xs = range(int(round(x - REACH * sp)), int(round(x + REACH * sp)) + 1)
    seen = np.full((y1 - y0, len(xs)), -1.0)
    thin = max(2, int(round(THIN * sp)))
    left, right = _lines(ink, staff, int(x - 3 * sp), int(x)), _lines(ink, staff, int(x), int(x + 3 * sp))
    a, b = min(h, max(0, y0)), max(0, min(h, y1))
    for c, at in enumerate(xs):
        if not 0 <= at < w:
            continue
        if abs(at - x) <= AT_BARLINE * sp:
            seen[:, c] = 0.0
            continue
        col = np.zeros(y1 - y0 + 1, bool)                   # one row of paper below: every run ends
        if b > a:
            col[a - y0:b - y0] = ink[a:b, at]
        hidden = np.zeros(y1 - y0, bool)
        for lo, hi in left if at < x else right:
            hidden[max(0, lo - 1 - y0):max(0, hi + 2 - y0)] = True
        edge = np.flatnonzero(np.diff(np.r_[False, col].astype(int)))
        for i, j in zip(edge[::2], edge[1::2]):
            free = ~hidden[i:j]
            if j - i <= thin or (free.sum() <= thin and not free.all()):
                seen[i:j, c] = np.where(free, 1.0, 0.0)
        seen[hidden & (seen[:, c] < 0), c] = 0.0
    return seen, int(np.argmin([abs(at - x) for at in xs]))


def _follow(seen: np.ndarray, cols: list[int]) -> list[np.ndarray]:
    """For every row at each of `cols` in turn, the longest stroke that ends there:
    a step a column, at most a row up or down, paper counted against it."""
    s = np.zeros(seen.shape[0])
    out = []
    for c in cols:
        near = np.maximum(s, np.maximum(np.r_[s[1:], 0.0], np.r_[0.0, s[:-1]]))
        s = np.maximum(0.0, near + seen[:, c])
        out.append(s)
    return out


def _trace(seen: np.ndarray, cols: list[int], scores: list[np.ndarray], row: int) -> list[float]:
    """The heights of the stroke that ends in `row` at the last of `cols`, where it is seen."""
    out = []
    for i in range(len(cols) - 1, -1, -1):
        s = scores[i]
        if s[row] <= 0:
            break
        col = seen[:, cols[i]]
        if col[row] > 0:
            a = b = row
            while a > 0 and col[a - 1] > 0:
                a -= 1
            while b < len(col) - 1 and col[b + 1] > 0:
                b += 1
            out.append((a + b) / 2)
        if i:
            row = max((r for r in (row, row - 1, row + 1) if 0 <= r < len(s)), key=lambda r: scores[i - 1][r])
    return out


@dataclass
class Stroke:
    """A thin stroke through a barline, in spaces."""
    seen: float = 0.0               # how much of it
    bend: float = 0.0               # how far it rises and falls
    near: float = TALL              # how close it comes to the note's height
    half: bool = False              # only its half left of the barline is looked for

    @property
    def tie(self) -> bool:
        return self.seen >= (HALF if self.half else STROKE) and self.bend >= BEND and self.near <= NEAR

    @property
    def none(self) -> bool:
        return self.seen < (HALF / 2 if self.half else NO_STROKE)


def stroke(img: np.ndarray, staff: dict, x: float, pos: int, half: bool = False) -> Stroke:
    """The longest thin stroke through the barline at `x` near staff position
    `pos` (0 = the bottom line). `half`: only left of the barline (a system's
    last). Where the longest is no tie (the straight extender line of the voice
    above), the next."""
    ink = img < INK
    sp = staff["space"]
    seen, mid = _seen(ink, staff, x, staff["bottom"] - pos * sp / 2)
    note = seen.shape[0] // 2
    found = Stroke(half=half)
    for look in range(2):
        sides = [list(range(mid + 1))] + ([] if half else [list(range(seen.shape[1] - 1, mid - 1, -1))])
        scores = [_follow(seen, cols) for cols in sides]
        ends = sum(s[-1] for s in scores)
        row = int(np.argmax(ends))
        ys = [y for cols, s in zip(sides, scores) for y in _trace(seen, cols, s, row)]
        if not ys:
            break
        lo, hi = np.percentile(ys, [5, 95])
        now = Stroke(float(ends[row]) / sp, float(hi - lo) / sp, float(min(abs(y - note) for y in ys)) / sp, half)
        if look == 0 or now.tie:
            found = now
        if now.tie or now.seen < (HALF if half else STROKE):
            break
        band = seen[max(0, int(min(ys)) - 1):int(max(ys)) + 2]
        band[band > 0] = 0.0
    return found


# --- the text ----------------------------------------------------------------------
@dataclass
class _Bar:
    start: int                      # its first token
    end: int                        # its barline token (or the end of the reading)
    first: Event | None             # the note or rest it opens with
    last: Event | None              # ... and ends with
    clef_in: str                    # the clef of its first note
    clef_out: str
    barline: str
    plain: bool                     # one voice, no repeat opening


def _bars(tokens: list[str], clef: str = "") -> list[_Bar]:
    bars = parse_tokens(tokens)
    ends = [i for i, t in enumerate(tokens) if t.startswith("bar") and t != "bar.rptstart"]
    if len(bars) > len(ends):
        ends.append(len(tokens))
    out, start = [], 0
    for bar, end in zip(bars, ends):
        first = last = None
        clef_in = clef
        for e in bar.events:
            if e.kind == "clef":
                clef = e.value
            elif e.kind in TIMED or e.kind == "barrest":
                if first is None:
                    first, clef_in = e, clef
                last = e
        out.append(_Bar(start, end, first, last, clef_in, clef, bar.barline, not bar.more and not bar.opens))
        start = end + 1
    return out


def _held_pos(a: _Bar, b: _Bar) -> int | None:
    """The staff position `a` ends and `b` opens on, where a tie could join the two."""
    x, y = a.last, b.first
    if a.barline != "bar" or not a.plain or not b.plain or a.clef_out != b.clef_in or x is None or y is None:
        return None
    if x.kind != "note" or y.kind != "note" or x.grace or y.grace or len(x.heads) != 1 or len(y.heads) != 1:
        return None
    return x.heads[0].pos if x.heads[0].pos == y.heads[0].pos and y.heads[0].acc is None else None


def _with_tie(tokens: list[str], bar: _Bar, tie: bool) -> list[str]:
    """The reading with its bar's last note tied over the barline, or not."""
    at = max(i for i in range(bar.start, bar.end) if tokens[i].startswith(("n.", "d."))) + 1
    if tie:
        while at < bar.end and tokens[at] in ("dot", "tup3", "tup"):
            at += 1
        return [*tokens[:at], "tie", *tokens[at:]]
    return [t for i, t in enumerate(tokens) if not (at <= i < bar.end and t == "tie")]


def check(systems: list[dict], images: list[np.ndarray], staves: list[list[list[str]]], log: list[str],
          hands: int = 0) -> tuple[int, int]:
    """Check the ties of a reading (`staves`: per system, per staff its tokens,
    changed in place) against its systems' images. The lowest `hands` staves are
    a piano's and left as read. Returns (ties added, ties taken back)."""
    added, dropped = [], []
    sung = [[any(t.startswith("ly") for t in toks) for toks in s] for s in staves]
    clefs: dict[int, str] = {}
    before: list[list[_Bar]] = []                   # the system before, bar by bar
    for i, (s, img) in enumerate(zip(systems, images)):
        now = [_bars(toks, clefs.get(k, "")) for k, toks in enumerate(staves[i])]
        new = {}
        same = i > 0 and len(staves[i - 1]) == len(staves[i])
        for k in range(min(len(now), len(s["staves"])) - hands):
            near = range(max(0, i - AROUND), min(len(staves), i + AROUND + 1))
            if not now[k] or not any(k < len(sung[n]) and sung[n][k] for n in near):
                continue
            # over the system break: the half printed before the last barline
            if same and before[k] and systems[i - 1]["barlines"] and not systems[i - 1]["open_end"]:
                a, b = before[k][-1], now[k][0]
                was = _verdict(a, b, images[i - 1], systems[i - 1]["staves"][k], systems[i - 1]["barlines"][-1], True)
                if was is not None:
                    staves[i - 1][k] = _with_tie(staves[i - 1][k], a, was)
                    (added if was else dropped).append((systems[i - 1]["n"], k + 1, len(before[k])))
            # inside the system, where Lector read the bars the layout found
            if len(now[k]) != len(s["barlines"]) + bool(s["open_end"]):
                continue
            for j in range(len(now[k]) - 1, 0, -1):         # from the right: the tokens before keep their places
                a, b = now[k][j - 1], now[k][j]
                was = _verdict(a, b, img, s["staves"][k], s["barlines"][j - 1], False)
                if was is not None:
                    new[k] = _with_tie(new.get(k, staves[i][k]), a, was)
                    (added if was else dropped).append((s["n"], k + 1, j))
        for k, toks in new.items():
            staves[i][k] = toks
            now[k] = _bars(toks, clefs.get(k, ""))
        clefs = {k: b[-1].clef_out if b else "" for k, b in enumerate(now)}
        before = now
    for what, found in (("read where the print shows their arc", added),
                        ("taken back: the next note has its own syllable, no arc is printed", dropped)):
        if found:
            log.append(f"ties over a barline {what}: {len(found)} ("
                       + ", ".join(f"system {n} staff {k} after bar {j}" for n, k, j in sorted(found)) + ")")
    return len(added), len(dropped)


def _verdict(a: _Bar, b: _Bar, img: np.ndarray, staff: dict, x: float, half: bool) -> bool | None:
    """True: a tie Lector missed; False: one it read that is not printed; None: as read."""
    pos = _held_pos(a, b)
    if pos is None or a.last.tie == (b.first.syl is None):
        return None                             # the reading and the text agree
    found = stroke(img, staff, x, pos, half)
    if not a.last.tie:
        return True if found.tie else None
    return False if found.none else None
