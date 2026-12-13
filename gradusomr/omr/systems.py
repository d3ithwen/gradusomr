# Copied from Gradus (server/scripts/omr/systems.py) by tools/vendor_gradus.py -- change it there, then copy again.
"""Staves -> systems, fitted to the score's staff pattern.

Grouping a page's staves by what joins them (a system line, a bracket,
barlines through the gaps) or by a fixed count breaks the same way on a real
print: one staff the staff finder cannot see -- lines broken under a
watermark, a faint or bowed scan, a stray sixth line -- and grouping by count
shifts every later system of the page by a staff, while grouping by
connection splits a system wherever its barlines break, so the pieces look
like systems with staves missing.

So every system is a placement of the score's staff PATTERN: how far below
the system's first staff each staff's top line sits, in staff spaces. The
pattern is the candidate -- a system connection finds whole, or any run of
that many staves found in a row -- that lays every page's staves at the
least cost. Each page's staves are then split into runs, each run laid on
the pattern's slots, by dynamic programming:

- a run is fitted to its slots by a shift and a stretch of at most STRETCH
  (engravers space their systems differently); each staff costs its offset
  error in spaces, and one further than MAX_ERR from its slot does not sit
  on it;
- an empty slot costs MISS, less up to COMB where five lines ARE printed
  there (a staff the finder refused), and may not lie on a staff found for
  another system. In an evenly spaced pattern that is what tells "the first
  staff is missing" from "the last one is";
- a slot no staff fills is put back where the pattern puts it, snapped onto
  the printed lines if there are any (`complete`).

A system that connection finds whole is not fitted: it is taken as it
stands (`fit_systems`). Its spacing may be its own -- wider under a title,
or where triplet brackets and lyrics need room -- and fitted, it would be
torn into two systems with staves put back that were never missing. Only the
staves between the whole systems are fitted, and no slot may lie on a whole
system's staff.

Ported from gradusomr's `layout_fit.py` (2026-11-08): with it the Donemus
Lauro print, one staff of which a watermark breaks, reads 20 systems of 5.
"""
from __future__ import annotations

import dataclasses
import itertools
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from .layout import Ink, Staff

MISS = 3.0        # cost of an empty slot, in spaces of offset error
MAX_ERR = 2.0     # a staff further than this many spaces from its slot does not sit on it
STRETCH = 0.15    # how much an engraver's staff spacing varies from system to system
COMB = 2.0        # credit for an empty slot where five lines ARE printed (a staff the finder refused)
CLEAR = 4.5       # an empty slot within this many spaces of a staff found for another system lies on it
SNAP = 0.15       # a put-back staff moves onto printed lines that comb at least this well
SNAP_REACH = 2.0  # ... found within this many spaces of where the pattern puts it
MARGIN = 3.0      # a staff whose ends stray this many spaces from its system's is held to the system's
TIE = 1e-9        # costs closer than this are equal: the first placement tried stands (not float noise)


@dataclass
class Sheet:
    """A page as the fit sees it: its staves, and how inked each pixel row is
    over their x extent (`prof`, each row the darkest of itself and its two
    neighbours, so a line one row off still counts)."""
    staves: list[Staff]
    prof: npt.NDArray[np.float64]
    fixed: list[Staff] = dataclasses.field(default_factory=list)   # staves of whole systems: no slot lies on them

    @classmethod
    def of(cls, ink: Ink, staves: list[Staff]) -> Sheet:
        if staves:
            x0 = int(np.median([s.x0 for s in staves]))
            x1 = int(np.median([s.x1 for s in staves]))
            rows = ink[:, x0:x1].mean(axis=1)
        else:
            rows = ink.mean(axis=1)
        prof = rows.astype(np.float64)
        if len(prof) >= 3:
            prof[1:-1] = np.maximum(np.maximum(rows[:-2], rows[1:-1]), rows[2:])
        return cls(staves, prof)

    def comb(self, top: float, space: float, reach: float = 1.0) -> tuple[float, float]:
        """How well five lines `space` apart are printed with the first within
        `reach` spaces of `top`: (mean ink of the five rows, 0..1; the best top)."""
        ys = np.arange(top - reach * space, top + reach * space + 0.5, 0.5)
        rows = np.round(ys[:, None] + np.arange(5)[None, :] * space).astype(int)
        valid = (rows[:, 0] >= 1) & (rows[:, -1] < len(self.prof) - 1)
        if not valid.any():
            return 0.0, top
        scores = np.where(valid, self.prof[np.clip(rows, 0, len(self.prof) - 1)].mean(axis=1), -1.0)
        k = int(np.argmax(scores))
        return (float(scores[k]), float(ys[k])) if scores[k] > 0 else (0.0, top)


@dataclass
class Fitted:
    """A run of found staves laid on the pattern: slot k's top line sits at
    (shift + stretch * offsets[k]) * space on the page."""
    staves: list[Staff]
    slots: tuple[int, ...]       # the slot of each staff; () = no slot fits, the staff alone
    shift: float
    stretch: float
    space: float

    def top(self, offs: list[float], slot: int) -> float:
        return (self.shift + self.stretch * offs[slot]) * self.space


def offsets(group: list[Staff]) -> list[float]:
    """Each staff's top below the group's first, in spaces."""
    space = float(np.median([s.space for s in group]))
    return [(s.top - group[0].top) / space for s in group]


def _fit(tops: list[float], offs: list[float]) -> tuple[float, float]:
    """top = shift + stretch * offset, the stretch held within STRETCH."""
    if len(tops) < 2:
        return tops[0] - offs[0], 1.0
    b = float(np.polyfit(offs, tops, 1)[0])
    b = min(max(b, 1 - STRETCH), 1 + STRETCH)
    return float(np.median([t - b * o for t, o in zip(tops, offs)])), b


def place(run: list[Staff], offs: list[float], sheet: Sheet) -> tuple[float, Fitted | None]:
    """The cheapest way to lay `run` (top to bottom) on the pattern's slots:
    (cost, the placement), or (inf, None) when no placement holds. Slots are
    tried in order, so of two placements that cost the same the one higher
    in the pattern stands."""
    space = float(np.median([s.space for s in run]))
    tops = [s.top / space for s in run]
    others = [s for s in sheet.staves if all(s is not r for r in run)] + sheet.fixed
    best: tuple[float, Fitted | None] = (float("inf"), None)
    for slots in itertools.combinations(range(len(offs)), len(run)):
        a, b = _fit(tops, [offs[k] for k in slots])
        errs = [abs(t - (a + b * offs[k])) for t, k in zip(tops, slots)]
        if max(errs) > MAX_ERR:
            continue
        cost = sum(errs)
        ok = True
        for k in (k for k in range(len(offs)) if k not in slots):
            y = (a + b * offs[k]) * space
            if any(abs(o.top - y) < CLEAR * space for o in others):
                ok = False
                break
            cost += MISS - COMB * sheet.comb(y, space)[0]
        if ok and cost < best[0] - TIE:
            best = (cost, Fitted(list(run), slots, a, b, space))
    return best


def fit_page(sheet: Sheet, offs: list[float]) -> tuple[float, list[Fitted]]:
    """A page's staves split into systems, top to bottom: (total cost, the
    placements). A staff no placement holds stands alone, as found."""
    staves = sheet.staves
    n, k = len(staves), len(offs)
    best = [0.0] + [float("inf")] * n
    back: list[tuple[int, Fitted] | None] = [None] * (n + 1)
    for j in range(1, n + 1):
        for i in range(max(0, j - k), j):
            cost, fitted = place(staves[i:j], offs, sheet)
            if fitted is not None and best[i] + cost < best[j] - TIE:
                best[j], back[j] = best[i] + cost, (i, fitted)
    out: list[Fitted] = []
    j = n
    while j > 0:
        step = back[j]
        if step is None:
            s = staves[j - 1]
            out.append(Fitted([s], (), s.top / s.space, 1.0, s.space))
            j -= 1
            continue
        i, fitted = step
        out.append(fitted)
        j = i
    return best[n], out[::-1]


def fit_systems(sheet: Sheet, joined: list[list[Staff]], offs: list[float]) -> list[Fitted]:
    """A page's systems, top to bottom: each group of `joined` (the page's
    staves as connection groups them) that has the pattern's every staff as
    it stands, the staves between them fitted to the pattern (`fit_page`)."""
    k = len(offs)
    whole = [g for g in joined if len(g) == k]
    out: list[Fitted] = []
    pending: list[Staff] = []

    def flush() -> None:
        if pending:
            fixed = [s for g in whole for s in g]
            out.extend(fit_page(Sheet(list(pending), sheet.prof, fixed), offs)[1])
            pending.clear()

    for g in joined:
        if len(g) == k:
            flush()
            space = float(np.median([s.space for s in g]))
            out.append(Fitted(list(g), tuple(range(k)), g[0].top / space, 1.0, space))
        else:
            pending.extend(g)
    flush()
    return out


def pattern(sheets: list[Sheet], groups: list[list[Staff]], want: int | None) -> list[float] | None:
    """The score's staff pattern (each staff's top below the first, in spaces).
    `groups` are the systems connection finds; with `want` unset, the
    commonest of their sizes is the staves per system (on a tie the larger:
    a staff the finder misses only ever makes a system look smaller). Of the
    candidates -- every group of that size, every run of that many staves
    found in a row -- the one that lays every page at the least cost (on a
    scan, connection alone is not to be trusted). None when there is none."""
    sizes = [len(g) for g in groups]
    if not sizes and not want:
        return None
    n = want or max(set(sizes), key=lambda size: (sizes.count(size), size))
    cands = [offsets(g) for g in groups if len(g) == n]
    cands += [offsets(sh.staves[i:i + n]) for sh in sheets for i in range(len(sh.staves) - n + 1)]
    seen: list[list[float]] = []
    for c in cands:                                   # near-duplicates cost the same: try one
        if not any(max(abs(a - b) for a, b in zip(c, s)) < 0.3 for s in seen):
            seen.append(c)
    if not seen:
        return None
    return min(seen, key=lambda c: sum(fit_page(sh, c)[0] for sh in sheets if sh.staves))


def hold_to_system(run: list[Staff]) -> list[Staff]:
    """A staff whose lines seem to run on into the margin (a scan's dark edge,
    noise) takes its system's extent: its start would otherwise move the
    system's, and the system's opening line would pass for a barline."""
    space = float(np.median([s.space for s in run]))
    x0 = int(np.median([s.x0 for s in run]))
    x1 = int(np.median([s.x1 for s in run]))
    return [s if abs(s.x0 - x0) <= MARGIN * space and abs(s.x1 - x1) <= MARGIN * space
            else dataclasses.replace(s, x0=x0, x1=x1) for s in run]


def complete(fitted: Fitted, run: list[Staff], sheet: Sheet, offs: list[float]) -> tuple[list[Staff], list[int]]:
    """Every slot of the system, top to bottom: the staves found (`run`, the
    placement's staves as held to the system) and, where none was found, one
    put back where the pattern puts it -- on the printed lines, if five are
    printed near there. -> (the staves, the 1-based slots put back)."""
    if not fitted.slots or len(run) >= len(offs):
        return list(run), []
    x0 = int(np.median([s.x0 for s in run]))
    x1 = int(np.median([s.x1 for s in run]))
    by_slot = dict(zip(fitted.slots, run))
    full: list[Staff] = []
    restored: list[int] = []
    for slot in range(len(offs)):
        if slot in by_slot:
            full.append(by_slot[slot])
            continue
        want = fitted.top(offs, slot)
        score, y = sheet.comb(want, fitted.space, reach=SNAP_REACH)
        top = y if score > SNAP else want
        full.append(dataclasses.replace(run[0], top=top, bottom=top + 4 * fitted.space,
                                        space=fitted.space, x0=x0, x1=x1))
        restored.append(slot + 1)
    return full, restored
