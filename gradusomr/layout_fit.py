"""Gradus's layout, with the systems FITTED instead of grouped.

`scripts.omr.layout.render` groups the staves it finds into systems either by
what connects them (barlines, a brace) or by a fixed count. On a real print
both break the same way: one staff it cannot see -- lines broken under a
watermark, a faint or bowed scan, a stray sixth line -- and grouping by count
shifts every later system of the page by a staff; grouping by connection
splits a system wherever its barlines are broken, so the pieces look like
systems with staves missing.

Here every system is a placement of the score's staff pattern: the vertical
offsets of the staves in the systems connection finds complete. A page's
staves are split into runs, each run laid on the pattern's slots (dynamic
programming: the fewest missing slots, then the smallest offset error), and a
slot no staff fills is put back at its place in the pattern -- its voice is
read there like any other; Lector reads staff lines broken by a watermark
well. Everything else is Gradus's own code: staff lines, barlines (from the
staves found, not the put-back ones), crops and the layout.json it writes.

One exception, for piano scores (`find_staves`): Gradus's layout refuses a
group of more than five line-like rows, and on a piano page the long flat
beams of an Alberti bass or a row of ledger lines run close enough to the
staff to join it. The five evenly spaced rows that ink the page widest are
taken from such a group.
"""
from __future__ import annotations

import itertools
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

MISS = 3.0        # cost of an empty slot, in staff spaces of offset error
MAX_ERR = 2.0     # a staff further than this many spaces from its slot does not sit on it
STRETCH = 0.15    # how much an engraver's staff spacing varies from system to system
COMB = 2.0        # credit for an empty slot where five lines ARE printed (a staff the layout refused)
SAMPLE = 8        # pages a staff pattern is judged on
READ_BELOW = 10.0  # spaces kept below a system's lowest staff: Lector's window reaches 9.7 (figured bass)


def _row_fill(ink: np.ndarray, y: float) -> float:
    yi = int(round(y))
    return float(ink[max(0, yi - 1):yi + 2].any(axis=0).mean())


MARK = 0.6        # spaces: a stretch of inked rows narrower than this is a mark across the staff, not its lines
LINE_STRIP = 64   # px: columns a staff line is followed in at one row (`staff_extent`)
LINE_DRIFT = 0.4  # spaces: how far from where its space puts it a line may lie
BRACKET = 2.0     # spaces: a start this far left of the lines is a bracket or brace (`reading_start`)


def _runs(xs: np.ndarray, gap: float) -> tuple[np.ndarray, np.ndarray]:
    """(starts, ends) of the runs of sorted columns `xs`, split where they are more than `gap` apart."""
    cut = np.flatnonzero(np.diff(xs) > gap)
    return np.r_[xs[0], xs[cut + 1]], np.r_[xs[cut], xs[-1]]


def staff_extent(ink: np.ndarray, top: float, space: float) -> tuple[int, int] | None:
    """Where a staff's lines run: from the first to the last stretch at least
    two spaces long where four of its five lines are inked, its pieces at most
    a space apart; a piece narrower than `MARK` stands for nothing. Gradus
    takes the first and last column where all five are inked, so a mark a
    few pixels wide crossing the staff's rows apart from it -- a scan's dotted
    line, a speck, the brace of a continuo's two staves -- moved the staff's
    start there, and with it where its system line is looked for (and missed).
    None: no such stretch. Each line is followed strip by strip across the
    page (`LINE_STRIP` columns), at the row near where its space puts it
    that is inked widest there: a small staff's space is measured a little
    wide or narrow, and a tilted page's line lies rows away at the staff's
    start from where it lies across the page (Eugénie, Sorgmarsch: 5 px)."""
    h, w = ink.shape
    count = np.zeros(w, dtype=np.int16)
    drift = max(2, int(LINE_DRIFT * space))
    for k in range(5):
        y = int(round(top + k * space))
        lo, hi = max(0, y - drift - 1), min(h, y + drift + 2)
        if hi - lo < 3:
            continue
        band = ink[lo:hi]
        near = band[:-2] | band[1:-1] | band[2:]         # near[r] = rows r..r+2 of the band, any inked
        for a in range(0, w, LINE_STRIP):
            b = min(w, a + LINE_STRIP)
            r = int(np.argmax(band[1:-1, a:b].sum(axis=1)))
            count[a:b] += near[r, a:b]
    xs = np.flatnonzero(count >= 4)
    if not len(xs):
        return None
    starts, ends = _runs(xs, 1)
    keep = ends - starts + 1 >= MARK * space
    if not keep.any():
        return None
    xs = np.concatenate([np.arange(a, b + 1) for a, b in zip(starts[keep], ends[keep])])
    starts, ends = _runs(xs, space)
    long = np.flatnonzero(ends - starts >= 2 * space)
    return (int(starts[long[0]]), int(ends[long[-1]])) if len(long) else None


def reading_start(lay: Any, ink: np.ndarray, s: Any) -> int:
    """Where Lector's crop of a staff and the barline search start: Gradus's
    own start (the first column where all five lines are inked) when it lies
    at most `BRACKET` spaces left of where the lines run -- a bracket or a
    brace, which Lector was read with -- else where they run (a stray mark
    further out). Only the systems are found by the lines' start alone."""
    gx0 = lay._extent(ink, [s.top + k * s.space for k in range(5)])[0]
    return int(gx0) if s.x0 - BRACKET * s.space <= gx0 < s.x0 else int(s.x0)


def trimmed(lay: Any, ink: np.ndarray, staves: list[Any]) -> list[Any]:
    """Gradus's staves, each from where its lines run (`staff_extent`)."""
    out = []
    for s in staves:
        x = staff_extent(ink, s.top, s.space)
        out.append(lay.Staff(s.top, s.bottom, s.space, *x) if x else s)
    return out


def empty_slots(run: list[Any], offs: list[float]) -> list[float]:
    """Where the staff pattern puts the staves `run` lacks: the tops (px) of
    the slots none of its staves fills, as it lies best on the pattern."""
    if not run or len(run) >= len(offs):
        return []
    _, slots, (a, b) = _place(run, offs)
    if not slots:
        return []
    sp = float(np.median([s.space for s in run]))
    return [(a + b * offs[k]) * sp for k in range(len(offs)) if k not in slots]


def join_fragments(groups: list[list[Any]], usual: int, offs: list[float]) -> list[list[Any]]:
    """A page's groups of staves, where those that are pieces of one system
    are joined again: consecutive groups that together have the print's
    usual number of staves and lie on its staff pattern. On a scan the thin
    line that joins a system's choir to its continuo staves at the left (and
    the brace between them) is broken often enough that connection splits the
    system (Schein, Diletti pastorali: [5, 2], [5, 1, 1]); a choir of fewer
    voices than the usual system does not fill the pattern and stays itself."""
    out: list[list[Any]] = []
    i = 0
    while i < len(groups):
        run, j = list(groups[i]), i + 1
        while len(run) < usual and j < len(groups) and len(run) + len(groups[j]) <= usual:
            run, j = run + list(groups[j]), j + 1
        if j > i + 1 and len(run) == usual and _place(run, offs)[1] == tuple(range(usual)):
            out.append(run)
            i = j
        else:
            out.append(list(groups[i]))
            i += 1
    return out


def find_staves(lay: Any, ink: np.ndarray) -> tuple[list[Any], list[str]]:
    """Gradus's five-line staves, and a staff recovered from each group of
    more than five rows: the five evenly spaced rows (at the page's line
    spacing) that ink the page widest -- a staff line runs the system's
    width, a beam or a ledger line does not. Each from where its lines run
    (`staff_extent`)."""
    staves, notes = lay.find_staves(ink)
    lines = lay.staff_line_rows(ink)
    if len(lines) < 6:
        return trimmed(lay, ink, staves), notes
    space = float(np.median([s.space for s in staves])) if staves else float(np.median(np.diff(lines)))
    groups: list[list[float]] = [[lines[0]]]
    for a, b in zip(lines, lines[1:]):
        if b - a <= lay.STAFF_GAP * float(np.median(np.diff(lines))):
            groups[-1].append(b)
        else:
            groups.append([b])
    for g in groups:
        if len(g) <= 5 or len(g) > 12:
            continue
        best: tuple[float, tuple[float, ...]] | None = None
        for five in itertools.combinations(g, 5):
            gaps = np.diff(five)
            if np.abs(gaps - gaps.mean()).max() > 0.15 * gaps.mean() or abs(gaps.mean() - space) > 0.15 * space:
                continue
            fill = min(_row_fill(ink, y) for y in five)
            if best is None or fill > best[0]:
                best = (fill, five)
        if best is None:
            continue
        five = list(best[1])
        x0, x1 = lay._extent(ink, five)
        staves.append(lay.Staff(five[0], five[-1], (five[-1] - five[0]) / 4, x0, x1))
        notes = [n for n in notes if not n.startswith(f"{len(g)} line(s) at y={g[0]:.0f} skipped")]
        notes.append(f"{len(g)} line(s) at y={g[0]:.0f}: the staff in them taken, the rest beams or ledger lines")
    staves.sort(key=lambda s: s.top)
    return trimmed(lay, ink, staves), notes


@dataclass
class Sheet:
    """A page as the fit sees it: its staves and how inked each pixel row is."""
    staves: list[Any]
    prof: np.ndarray
    seen: dict[tuple[int, int, float], tuple[float, float]] = field(default_factory=dict)
    fixed: list[Any] = field(default_factory=list)      # staves of the page's whole systems: no slot lies on them

    @classmethod
    def of(cls, ink: np.ndarray, staves: list[Any]) -> Sheet:
        if not staves:
            return cls(staves, ink.mean(1))
        x0, x1 = int(np.median([s.x0 for s in staves])), int(np.median([s.x1 for s in staves]))
        return cls(staves, ink[:, x0:x1].mean(1))

    def comb(self, top: float, sp: float, reach: float = 1.0) -> tuple[float, float]:
        """(how well five lines one space apart are printed near `top`, 0..1; where)."""
        key = (round(top * 2), round(sp * 10), reach)
        if key not in self.seen:
            self.seen[key] = self._comb(top, sp, reach)
        return self.seen[key]

    def _comb(self, top: float, sp: float, reach: float) -> tuple[float, float]:
        p = self.prof
        near = np.maximum(np.maximum(p[:-2], p[1:-1]), p[2:])        # near[r - 1] = max of rows r-1..r+1
        ys = np.arange(top - reach * sp, top + reach * sp + 0.5, 0.5)
        rows = np.rint(ys[:, None] + np.arange(5) * sp).astype(int)
        ok = (rows[:, 0] >= 1) & (rows[:, -1] < len(p) - 1)
        if not ok.any():
            return 0.0, top
        scores = near[rows[ok] - 1].mean(axis=1)
        k = int(np.argmax(scores))                                     # the first of equal best, as before
        return (float(scores[k]), float(ys[ok][k])) if scores[k] > 0 else (0.0, top)


PALE = 200        # grey below which a pixel may belong to a thin staff line (`lay.INK` is stricter)
SURE_LINES = 0.6  # `lines_at` from which five lines are surely printed there
STRIPS = 8        # strips across a staff that `lines_at` judges one by one


def lines_at(ink: np.ndarray, top: float, sp: float, x0: int, x1: int, reach: float = 0.6
             ) -> tuple[float, float]:
    """(how surely five lines one space apart are printed near `top`, 0..1; where).

    Strip by strip across the staff, each strip free to sit a little higher or
    lower: on a scan the lines tilt and bow, so no single pixel row runs the
    width of the page (Gradus's test, and `Sheet.comb`'s) although every line
    is printed. A strip scores its least inked line of the five; the staff
    scores its median strip, so a title or the lyrics -- inked in some strips,
    never as five even lines -- score near 0, a staff near 1."""
    lo = int(max(0, np.floor(top - reach * sp) - 2))
    hi = int(min(ink.shape[0], np.ceil(top + (4 + reach) * sp) + 3))
    ys = np.arange(top - reach * sp, top + reach * sp + 0.5, 0.5)
    rows = np.rint(ys[:, None] + np.arange(5) * sp).astype(int) - lo
    ok = (rows[:, 0] >= 1) & (rows[:, -1] < hi - lo - 1)
    if not ok.any():
        return 0.0, top
    rows, ys = rows[ok], ys[ok]
    scores, where = [], []
    for a, b in itertools.pairwise(np.linspace(x0, x1, STRIPS + 1).astype(int)):
        if b <= a:
            continue
        prof = ink[lo:hi, a:b].mean(1)
        near = np.maximum(np.maximum(prof[:-2], prof[1:-1]), prof[2:])    # near[r - 1] = max of rows r-1..r+1
        s = near[rows - 1].min(axis=1)
        k = int(np.argmax(s))
        scores.append(float(s[k]))
        where.append(float(ys[k]))
    if not scores:
        return 0.0, top
    return float(np.median(scores)), float(np.median(where))


def _offsets(g: list[Any]) -> list[float]:
    sp = float(np.median([x.space for x in g]))
    return [(s.top - g[0].top) / sp for s in g]


ALIGN = 4         # px: two groups' barlines this close are the same barline


def _one_system(lay: Any, ink: np.ndarray, a: list[Any], b: list[Any]) -> bool:
    """Two connected groups that are one system: same start and end, and every
    barline of the shorter list has its twin in the other (a double choir is
    bracketed and barred choir by choir, so nothing in the gap joins them --
    but its bars line up; two systems' bars almost never do)."""
    sp = float(np.median([s.space for s in a + b]))
    for edge in ("x0", "x1"):
        if abs(float(np.median([getattr(s, edge) for s in a])) - float(np.median([getattr(s, edge) for s in b]))) > 1.5 * sp:
            return False
    end = min(float(np.median([s.x1 for s in g])) for g in (a, b)) - 2 * sp   # a justified system's closing line always agrees
    ba = [x for x in lay.find_barlines(ink, a)[0] if x < end]
    bb = [x for x in lay.find_barlines(ink, b)[0] if x < end]
    short, other = (ba, bb) if len(ba) <= len(bb) else (bb, ba)
    # a barline under a note, or the thin stroke of a final double bar, can go
    # unseen in one group: allow a few missing, never a misplaced one
    if len(short) < 2 or len(other) - len(short) > max(1, len(short) // 2):
        return False
    return all(any(abs(x - y) <= ALIGN for y in other) for x in short)


def connected(lay: Any, ink: np.ndarray, a: Any, b: Any) -> bool:
    """Gradus's test (a system line or bracket at their left edge runs through
    the gap between two staves), on three columns side by side: on a scan the
    thin system line joining a choir to its continuo leans a pixel, or breaks
    for a few rows, so no one column is inked through the gap (Schein,
    Diletti pastorali: 0.89 of the gap, where Gradus wants 0.9; between two
    systems at most 0.21) -- or as one stroke from the one staff to the
    other, however it leans (a scan not quite deskewed at the page's edge
    moves it 5 px over a gap of 300). Looked for up to the later of the two
    staves' starts, not the earlier: a staff the choir's bracket ends at
    starts at the bracket, the continuo's below it at the system line, a
    space right."""
    y0, y1 = int(round(a.bottom)) + 2, int(round(b.top)) - 2
    if y1 <= y0:
        return True
    left = min(a.x0, b.x0)
    right = max(a.x0, b.x0) if abs(a.x0 - b.x0) <= 3 * a.space else left
    region = ink[y0:y1, max(0, int(left - 3 * a.space)):int(right + a.space)]
    if region.shape[1] < 3:
        return bool(lay._connected(ink, a, b))
    wide = region[:, :-2] | region[:, 1:-1] | region[:, 2:]
    if (wide.mean(axis=0) >= lay.BARLINE_FILL).any():
        return True
    import cv2  # noqa: PLC0415

    _, lab = cv2.connectedComponents(wide.astype(np.uint8), connectivity=8)
    return bool(len(np.intersect1d(lab[0][lab[0] > 0], lab[-1][lab[-1] > 0])))


THROUGH = 0.8           # of a gap: a barline inked this far through it bars the two staves together
STEM_GAP = 0.5          # of such a gap: a line inked less far through it is no barline (a worn one still is);
CLEAN_GAP = 0.25        # nor one this much less than the system's own barlines are (the two hands' stems meeting)


def barred(lay: Any, ink: np.ndarray, staves: list[Any]) -> list[int]:
    """The gaps (k: below the system's staff k) most of its barlines run
    through: the staves of a piano (or organ, harp) are barred together, a
    voice's staff above them is not -- its barlines stop at its own lines.
    A system's closing line does not count (some prints draw it through)."""
    return [k for k, (through, lines) in _through(lay, ink, staves).items() if 2 * through > lines]


def _through(lay: Any, ink: np.ndarray, staves: list[Any]) -> dict[int, tuple[int, int]]:
    """Per gap: how many of the lines through both its staves go on between them,
    and of how many; the closing line left out."""
    out = {}
    for k, (a, b) in enumerate(itertools.pairwise(staves), 1):
        y0, y1 = int(round(a.bottom)) + 2, int(round(b.top)) - 2
        if y1 - y0 < 4:
            continue
        end = min(a.x1, b.x1) - 2 * a.space
        xs = [x for x in lay.find_barlines(ink, [a, b])[0] if x < end]
        if xs:
            out[k] = (sum(_inked(ink[y0:y1], x) >= THROUGH for x in xs), len(xs))
    return out


def barred_gaps(lay: Any, systems: list[tuple[np.ndarray, list[Any]]]) -> list[int]:
    """The gaps a document's systems are barred through, judged on all of them
    together: in one bar of octaves a piano has more stems in line than barlines,
    over a whole piece it has not. A choir's staves, barred through at the end
    of a section only, stay apart."""
    total: dict[int, list[int]] = {}
    for ink, staves in systems:
        for k, (through, lines) in _through(lay, ink, staves).items():
            t = total.setdefault(k, [0, 0])
            t[0] += through
            t[1] += lines
    return sorted(k for k, (through, lines) in total.items() if 3 * through > lines)


def _inked(gap: np.ndarray, x: int, lean: int = 3) -> float:
    """How far a line at `x` runs through a gap (a scan's barline leans a pixel or two)."""
    cols = gap[:, max(0, x - lean):max(0, x + lean + 1)]
    return float(cols.any(axis=1).mean()) if cols.size else 0.0


def system_barlines(lay: Any, ink: np.ndarray, staves: list[Any],
                    gaps: list[int] | None = None) -> tuple[list[int], bool]:
    """Gradus's `find_barlines`, less the stems (and time signatures) that happen
    to line up in every staff, as they do in a piano's chords. Between two
    staves barred together (`gaps`, of the whole document: `barred_gaps`) a
    barline goes on and a stem does not. In a choir barred through, one gap is
    enough: words are printed over the line in another (Le Jeune, Expert's
    edition). The closing line stays."""
    xs, open_end = lay.find_barlines(ink, staves)
    close = max(s.x1 for s in staves) - 1.5 * staves[0].space
    keep = {x for x in xs if x > close}
    use = barred(lay, ink, staves) if gaps is None else gaps
    for k in use:
        a, b = staves[k - 1], staves[k]
        gap = ink[int(round(a.bottom)) + 2:int(round(b.top)) - 2]
        # `find_barlines` gives a stem and a barline within 0.8 of a space as one, at the right one
        side = range(-int(0.8 * a.space), int(0.3 * a.space) + 1, 2)
        deep = {x: max(_inked(gap, x + d, 2) for d in side) for x in xs}
        through = [d for d in deep.values() if d >= THROUGH]
        least = max(STEM_GAP, max(through) - CLEAN_GAP) if through else STEM_GAP
        keep |= {x for x in xs if deep[x] >= least}
    return ([x for x in xs if x in keep] if use else xs), open_end

def closes_on_piano(lay: Any, ink: np.ndarray, g: list[Any]) -> bool:
    """Whether a group of three staves or more ends on a piano under a voice:
    its lowest two staves barred together, the staff above them not. A piano
    closes its system, so the group is a song's whole system, and the group
    below it another system however its barlines line up (Tosti, La mia
    canzone, Ricordi: two and three systems a page whose bars agree to the
    pixel, and no system standing alone on the page to tell them apart by,
    `_apart`). A double choir's choirs are barred through, or staff by staff."""
    n = len(g)
    if n < 3:
        return False
    joined = barred(lay, ink, g)
    return n - 1 in joined and n - 2 not in joined


def group_staves(lay: Any, ink: np.ndarray, staves: list[Any]) -> list[list[Any]]:
    """Gradus's `group_systems` by connection, with `connected`."""
    groups: list[list[Any]] = []
    for st in staves:
        if groups and connected(lay, ink, groups[-1][-1], st):
            groups[-1].append(st)
        else:
            groups.append([st])
    return groups


def systems_of(lay: Any, ink: np.ndarray, staves: list[Any]) -> list[list[Any]]:
    """Gradus's systems by connection, with the groups of one system joined
    again where only their aligned barlines show they belong together --
    unless the page shows them to be systems of their own (`_apart`), or the
    upper one ends on a piano under a voice (`closes_on_piano`)."""
    groups = group_staves(lay, ink, staves)
    out: list[list[list[Any]]] = []
    for g in groups:
        if out and _one_system(lay, ink, [s for part in out[-1] for s in part], g) \
                and not closes_on_piano(lay, ink, out[-1][-1]):
            out[-1].append(list(g))
        else:
            out.append([list(g)])
    alone = [parts[0] for parts in out if len(parts) == 1]
    done: list[list[Any]] = []
    for parts in out:
        if len(parts) > 1 and _apart(parts, alone):
            done += parts
        else:
            done.append([s for p in parts for s in p])
    return done


def _apart(parts: list[list[Any]], alone: list[list[Any]]) -> bool:
    """Groups joined by their aligned barlines that are systems of their own
    after all: each has the staves of a system standing alone on the page,
    and they lie as far apart as the page's systems do. Two systems whose
    bars happen to line up (Tosti, Malìa p. 4: four bars each, barlines
    within 4 px) are not a double choir, whose choirs make every system of
    its pages, or stand closer than its systems."""
    sizes = {len(a) for a in alone}
    if len(alone) < 2 or not all(len(p) in sizes for p in parts):
        return False
    between = [b[0].top - a[-1].top for a, b in itertools.pairwise(alone)]
    inside = [b[0].top - a[-1].top for a, b in itertools.pairwise(parts)]
    return min(inside) >= 0.9 * min(between)


def page_cost(sheet: Sheet, offs: list[float]) -> float:
    return sum(_place(run, offs, sheet)[0] for run, _, _ in fit_systems(sheet, offs)) if sheet.staves else 0.0


def pattern(lay: Any, pages: list[tuple[np.ndarray, list[Any]]], want: int | None) -> tuple[int, list[float]] | None:
    """(staves per system, each staff's top below the first, in spaces): of the
    candidates -- every run of that many staves found in a row, and the systems
    connection finds whole -- the one that lays every page's staves with the
    fewest empty slots (on a scan, connection alone is not to be trusted)."""
    groups = [g for ink, staves in pages for g in systems_of(lay, ink, staves)]
    sizes = [len(g) for g in groups]
    if not sizes:
        return None
    n = want or max(set(sizes), key=sizes.count)
    step = max(1, len(pages) // SAMPLE)                # a long print: judge on pages spread through it
    sample = pages[::step]
    cands = [_offsets(g) for g in groups if len(g) == n]
    cands += [_offsets(st[i:i + n]) for _, st in sample for i in range(len(st) - n + 1)]
    if not cands:
        return None
    seen: list[list[float]] = []
    for c in cands:                                   # near-duplicates cost the same: try one
        if not any(max(abs(a - b) for a, b in zip(c, s)) < 0.3 for s in seen):
            seen.append(c)
    if len(seen) == 1:
        return n, seen[0]
    sheets = [Sheet.of(ink, st) for ink, st in sample]
    best = min(seen, key=lambda c: sum(page_cost(s, c) for s in sheets))
    return n, best


def _fit(tops: list[float], offs: list[float]) -> tuple[float, float]:
    """top = a + b * offset: the shift, and a stretch the engraver's spacing allows."""
    if len(tops) < 2:
        return tops[0] - offs[0], 1.0
    mo, mt = sum(offs) / len(offs), sum(tops) / len(tops)                # least squares, closed form
    var = sum((o - mo) ** 2 for o in offs)
    b = sum((o - mo) * (t - mt) for o, t in zip(offs, tops)) / var if var else 1.0
    b = min(max(b, 1 - STRETCH), 1 + STRETCH)
    rest = sorted(t - b * o for t, o in zip(tops, offs))
    h = len(rest) // 2
    return (rest[h] if len(rest) % 2 else (rest[h - 1] + rest[h]) / 2), b


def _place(run: list[Any], offs: list[float], sheet: Sheet | None = None
           ) -> tuple[float, tuple[int, ...], tuple[float, float]]:
    """The cheapest way to lay `run` (top to bottom) on the pattern's slots:
    (cost, slot of each staff, (shift, stretch) in spaces). An empty slot costs
    MISS, less COMB for the five lines printed there; it may not lie on a staff
    found for another system. When the pattern is evenly spaced, that is what
    tells "the first staff is missing" from "the last one is"."""
    sp = float(np.median([s.space for s in run]))
    tops = [s.top / sp for s in run]
    others = [s for s in [*sheet.staves, *sheet.fixed] if all(s is not r for r in run)] if sheet else []
    best: tuple[float, tuple[int, ...], tuple[float, float]] = (float("inf"), (), (0.0, 1.0))
    for slots in itertools.combinations(range(len(offs)), len(run)):
        a, b = _fit(tops, [offs[k] for k in slots])
        errs = [abs(t - (a + b * offs[k])) for t, k in zip(tops, slots)]
        if max(errs) > MAX_ERR:
            continue
        cost = sum(errs)
        if cost + (len(offs) - len(run)) * (MISS - COMB) >= best[0]:
            continue                        # cannot beat the best even if every empty slot is printed
        ok = True
        for k in (k for k in range(len(offs)) if k not in slots):
            y = (a + b * offs[k]) * sp
            if any(abs(o.top - y) < 4.5 * sp for o in others):
                ok = False
                break
            cost += MISS - (COMB * sheet.comb(y, sp)[0] if sheet else 0.0)
        if ok and cost < best[0]:
            best = (cost, slots, (a, b))
    return best


def fit_systems(sheet: Sheet, offs: list[float]) -> list[tuple[list[Any], tuple[int, ...], tuple[float, float]]]:
    """A page's staves split into systems: [(staves, their slots, shift)], top to bottom."""
    staves = sheet.staves
    n, k = len(staves), len(offs)
    best = [0.0] + [float("inf")] * n
    back: list[tuple[int, tuple[int, ...], tuple[float, float]] | None] = [None] * (n + 1)
    for j in range(1, n + 1):
        for i in range(max(0, j - k), j):
            cost, slots, shift = _place(staves[i:j], offs, sheet)
            if best[i] + cost < best[j]:
                best[j], back[j] = best[i] + cost, (i, slots, shift)
    out = []
    j = n
    while j > 0:
        step = back[j]
        if step is None:            # nothing fits: the staff alone (Gradus's own staff, as found)
            out.append(([staves[j - 1]], (0,), (staves[j - 1].top / staves[j - 1].space, 1.0)))
            j -= 1
            continue
        i, slots, shift = step
        out.append((staves[i:j], slots, shift))
        j = i
    return out[::-1]


def page_systems(lay: Any, ink: np.ndarray, sheet: Sheet, offs: list[float]
                 ) -> list[tuple[list[Any], tuple[int, ...], tuple[float, float]]]:
    """A page's systems: a group connection (or aligned barlines) finds whole
    is taken as it stands -- its spacing may be its own (the first system of
    a piece, with a title above, is often spaced wider) -- and only the
    groups that are short of the pattern are fitted to it."""
    k = len(offs)
    out: list[tuple[list[Any], tuple[int, ...], tuple[float, float]]] = []
    pending: list[Any] = []

    def flush() -> None:
        if pending:
            rest = Sheet(list(pending), sheet.prof, sheet.seen,
                         fixed=[s for s in sheet.staves if all(s is not p for p in pending)])
            out.extend(fit_systems(rest, offs))
            pending.clear()

    for g in systems_of(lay, ink, sheet.staves):
        if len(g) == k:
            flush()
            sp = float(np.median([s.space for s in g]))
            out.append((g, tuple(range(k)), _fit([s.top / sp for s in g], offs)))
        else:
            pending.extend(g)
    flush()
    return out


def _planned(lay: Any, sheet: Sheet, every: list[Any], tops: list[float], offs: list[float]
             ) -> tuple[list[Any], tuple[int, ...], tuple[float, float]]:
    """A system as the caller found it, by its staves' tops: a staff found on
    the page, or one whose five lines the caller saw (made here). Laid on the
    pattern's slots only among themselves: no staff of another system, and no
    incipit, can join it."""
    near = [s for s in every if any(abs(s.top - t) < s.space for t in tops)] or every
    sp = float(np.median([s.space for s in near]))
    x0, x1 = int(np.median([s.x0 for s in near])), int(np.median([s.x1 for s in near]))
    run = []
    for t in sorted(tops):
        st = min(every, key=lambda s: abs(s.top - t), default=None)
        run.append(st if st is not None and abs(st.top - t) < st.space else lay.Staff(t, t + 4 * sp, sp, x0, x1))
    rest = Sheet(run, sheet.prof, sheet.seen, fixed=[s for s in every if all(s is not r for r in run)])
    _, slots, shift = _place(run, offs, rest)
    return run, slots, shift


def _own_spacing(run: list[Any], k: int, offs: list[float], others: list[Any]) -> list[float]:
    """Tops for the staves a system lacks where the pattern does not fit it
    (a first system spaced tighter than the rest): by its own spacing -- in a
    gap as wide as two, then below its last staff (else above its first)."""
    sp = float(np.median([s.space for s in run]))
    tops = sorted(s.top for s in run)
    gaps = [b - a for a, b in itertools.pairwise(tops)]
    step = min(gaps) if gaps else (offs[1] - offs[0]) * sp if len(offs) > 1 else 10 * sp
    new: list[float] = []
    for a, b in itertools.pairwise(tops):
        m = round((b - a) / step) - 1
        new += [a + (j + 1) * (b - a) / (m + 1) for j in range(max(0, m))]
    new = new[:k - len(tops)]
    while len(tops) + len(new) < k:
        below, above = max(tops + new) + step, min(tops + new) - step
        new.append(below if all(abs(o.top - below) > 2.5 * sp for o in others) else above)
    return new


def render(lay: Any, sources: list[Path], out: Path, pages: list[int] | None, want: int | None,
           first_bar: int, log: list[str],
           keep: Callable[[int, Any], bool] | None = None,
           plan: dict[int, list[list[float]]] | None = None) -> dict[str, Any]:
    """`keep(page, staff)` limits a page to some of its staves (one piece of a
    print whose page it shares with another). `plan` (page -> its systems, each
    the tops of its staves) lays out exactly the systems the caller found,
    instead of fitting each page's staves afresh: the collection decides
    systems, incipits and lost staves on the whole print."""
    from PIL import Image  # noqa: PLC0415

    out.mkdir(parents=True, exist_ok=True)
    notes: list[str] = []
    overviews: list[str] = []
    loaded = []
    for page_no, img in lay.load_pages(sources, pages, lay.DPI):
        ov = img.resize((int(img.width * lay.OVERVIEW_SCALE), int(img.height * lay.OVERVIEW_SCALE)),
                        Image.Resampling.LANCZOS)
        ov_name = f"page{page_no:02d}.png"
        ov.save(out / ov_name)
        overviews.append(ov_name)
        ink = np.asarray(img) < lay.INK
        every, page_notes = find_staves(lay, ink)
        staves = [s for s in every if keep(page_no, s)] if keep is not None else every
        notes += [f"page {page_no}: {x}" for x in page_notes]
        if not staves:
            notes.append(f"page {page_no}: no staves")
        loaded.append((page_no, img, ink, staves, every))
    pat = pattern(lay, [(ink, st) for _, _, ink, st, _ in loaded], want)
    if pat is None:
        log.append("no complete system to take the staff pattern from: Gradus's layout as it groups")
        return lay.render(sources, out, pages, want, lay.DPI, first_bar)  # type: ignore[no-any-return]
    k, offs = pat
    systems = []
    bar = first_bar
    sheets = [Sheet.of(ink, staves) for _, _, ink, staves, _ in loaded]
    placed = [[_planned(lay, sheet, every, tops, offs) for tops in plan.get(page_no, []) if tops] if plan is not None
              else page_systems(lay, ink, sheet, offs) if staves else []
              for (page_no, _, ink, staves, every), sheet in zip(loaded, sheets)]
    gaps = barred_gaps(lay, [(ink, run) for (_, _, ink, _, _), runs in zip(loaded, placed)
                             for run, _, _ in runs if len(run) == k])
    for (page_no, img, ink, _staves, every), sheet, runs in zip(loaded, sheets, placed):
        for run, slots, shift in runs:
            sp = float(np.median([s.space for s in run]))
            x0 = int(np.median([s.x0 for s in run]))
            x1 = int(np.median([s.x1 for s in run]))
            # a staff whose lines seem to run on into the margin (a scan's dark edge,
            # noise) would move the system's start: Gradus would then take the
            # system's opening line for a barline
            run = [s if abs(s.x0 - x0) <= 3 * sp and abs(s.x1 - x1) <= 3 * sp
                   else lay.Staff(s.top, s.bottom, s.space, x0, x1) for s in run]
            full = list(run)
            sure_all = len(run) == k      # every staff is one whose lines are surely printed there
            if len(run) < k and len(slots) == len(run) and len(run) > 0:
                by_slot = dict(zip(slots, run))
                full = []
                sure_all = True
                for slot in range(k):
                    if slot in by_slot:
                        full.append(by_slot[slot])
                    else:
                        a_, b_ = shift
                        score, y = sheet.comb((a_ + b_ * offs[slot]) * sp, sp, reach=2.0)
                        top = y if score > 0.15 else (a_ + b_ * offs[slot]) * sp      # onto the printed lines
                        # its lines are often why it was not found: too pale to count as ink, so a beam
                        # beside the staff was taken for one of them (K. 282: a whole space too low)
                        sure, at = lines_at(np.asarray(img) < PALE, top, sp, x0, x1, reach=1.4)
                        top = at if sure >= SURE_LINES else top
                        sure_all = sure_all and sure >= SURE_LINES
                        full.append(lay.Staff(top, top + 4 * sp, sp, x0, x1))
                missing = [slot + 1 for slot in range(k) if slot not in by_slot]
                log.append(f"page {page_no}: a system with {len(run)} of {k} staves found; "
                           f"staff {', '.join(map(str, missing))} put back by the staff pattern")
            elif 0 < len(run) < k:
                others = [s for s in every if all(s is not r for r in run)]
                full = sorted([*run, *(lay.Staff(t, t + 4 * sp, sp, x0, x1) for t in _own_spacing(run, k, offs, others))],
                              key=lambda s: s.top)
                log.append(f"page {page_no}: a system with {len(run)} of {k} staves found, spaced unlike the "
                           f"pattern; {k - len(run)} put back by its own spacing")
            n = len(systems) + 1
            y0 = max(0, int(full[0].top - lay.CROP_ABOVE * sp))
            y1 = min(img.height, int(full[-1].bottom + max(lay.CROP_BELOW, READ_BELOW) * sp))
            crop = img.crop((0, y0, img.width, y1))
            start = {id(s): reading_start(lay, ink, s) for s in full}
            # one staff alone cannot tell a barline from a stem: a staff put back onto lines surely printed counts
            barlines, open_end = system_barlines(
                lay, ink, [lay.Staff(s.top, s.bottom, s.space, start[id(s)], s.x1) for s in (full if sure_all else run)],
                gaps if sure_all else None)
            local = [lay.Staff(s.top - y0, s.bottom - y0, s.space, start[id(s)], s.x1) for s in full]
            name = f"sys{n:02d}"
            crop.save(out / f"{name}.png")
            mid = img.width // 2
            if barlines[:-1]:
                cut_i = min(range(len(barlines) - 1), key=lambda i: abs(barlines[i] - mid))
                cut, split_bar = barlines[cut_i], cut_i + 1
            else:
                cut, split_bar = mid, 0
            pad = int(2 * sp)
            crop.crop((0, 0, min(img.width, cut + pad), crop.height)).save(out / f"{name}a.png")
            crop.crop((max(0, cut - pad), 0, img.width, crop.height)).save(out / f"{name}b.png")
            system = lay.System(n=n, page=page_no, image=f"{name}.png", halves=[f"{name}a.png", f"{name}b.png"],
                                split_bar=split_bar, crop=(0, y0, img.width, y1), staves=local,
                                barlines=barlines, first_bar=bar, open_end=open_end)
            bar += system.bars
            systems.append(system)
    layout = {
        "sources": [str(s) for s in sources],
        "dpi": lay.DPI,
        "overviews": overviews,
        "systems": [dict(asdict(s), bars=s.bars) for s in systems],
        "notes": notes,
    }
    (out / "layout.json").write_text(json.dumps(layout, indent=1), encoding="utf-8")
    return layout
