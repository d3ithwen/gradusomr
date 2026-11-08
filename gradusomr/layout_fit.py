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
"""
from __future__ import annotations

import itertools
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

MISS = 3.0        # cost of an empty slot, in staff spaces of offset error
MAX_ERR = 2.0     # a staff further than this many spaces from its slot does not sit on it
STRETCH = 0.15    # how much an engraver's staff spacing varies from system to system
COMB = 2.0        # credit for an empty slot where five lines ARE printed (a staff the layout refused)


@dataclass
class Sheet:
    """A page as the fit sees it: its staves and how inked each pixel row is."""
    staves: list[Any]
    prof: np.ndarray

    @classmethod
    def of(cls, ink: np.ndarray, staves: list[Any]) -> Sheet:
        if not staves:
            return cls(staves, ink.mean(1))
        x0, x1 = int(np.median([s.x0 for s in staves])), int(np.median([s.x1 for s in staves]))
        return cls(staves, ink[:, x0:x1].mean(1))

    def comb(self, top: float, sp: float, reach: float = 1.0) -> tuple[float, float]:
        """(how well five lines one space apart are printed near `top`, 0..1; where)."""
        best, best_y = 0.0, top
        for y in np.arange(top - reach * sp, top + reach * sp + 0.5, 0.5):
            rows = [int(round(y + i * sp)) for i in range(5)]
            if rows[0] < 1 or rows[-1] >= len(self.prof) - 1:
                continue
            score = float(np.mean([self.prof[r - 1:r + 2].max() for r in rows]))
            if score > best:
                best, best_y = score, float(y)
        return best, best_y


def _offsets(g: list[Any]) -> list[float]:
    sp = float(np.median([x.space for x in g]))
    return [(s.top - g[0].top) / sp for s in g]


def page_cost(sheet: Sheet, offs: list[float]) -> float:
    return sum(_place(run, offs, sheet)[0] for run, _, _ in fit_systems(sheet, offs)) if sheet.staves else 0.0


def pattern(lay: Any, pages: list[tuple[np.ndarray, list[Any]]], want: int | None) -> tuple[int, list[float]] | None:
    """(staves per system, each staff's top below the first, in spaces): of the
    candidates -- every run of that many staves found in a row, and the systems
    connection finds whole -- the one that lays every page's staves with the
    fewest empty slots (on a scan, connection alone is not to be trusted)."""
    groups = [g for ink, staves in pages for g in lay.group_systems(ink, staves, None)]
    sizes = [len(g) for g in groups]
    if not sizes:
        return None
    n = want or max(set(sizes), key=sizes.count)
    cands = [_offsets(g) for g in groups if len(g) == n]
    cands += [_offsets(st[i:i + n]) for _, st in pages for i in range(len(st) - n + 1)]
    if not cands:
        return None
    seen: list[list[float]] = []
    for c in cands:                                   # near-duplicates cost the same: try one
        if not any(max(abs(a - b) for a, b in zip(c, s)) < 0.3 for s in seen):
            seen.append(c)
    sheets = [Sheet.of(ink, st) for ink, st in pages]
    best = min(seen, key=lambda c: sum(page_cost(s, c) for s in sheets))
    return n, best


def _fit(tops: list[float], offs: list[float]) -> tuple[float, float]:
    """top = a + b * offset: the shift, and a stretch the engraver's spacing allows."""
    if len(tops) < 2:
        return tops[0] - offs[0], 1.0
    b = float(np.polyfit(offs, tops, 1)[0])
    b = min(max(b, 1 - STRETCH), 1 + STRETCH)
    return float(np.median([t - b * o for t, o in zip(tops, offs)])), b


def _place(run: list[Any], offs: list[float], sheet: Sheet | None = None
           ) -> tuple[float, tuple[int, ...], tuple[float, float]]:
    """The cheapest way to lay `run` (top to bottom) on the pattern's slots:
    (cost, slot of each staff, (shift, stretch) in spaces). An empty slot costs
    MISS, less COMB for the five lines printed there; it may not lie on a staff
    found for another system. When the pattern is evenly spaced, that is what
    tells "the first staff is missing" from "the last one is"."""
    sp = float(np.median([s.space for s in run]))
    tops = [s.top / sp for s in run]
    others = [s for s in sheet.staves if all(s is not r for r in run)] if sheet else []
    best: tuple[float, tuple[int, ...], tuple[float, float]] = (float("inf"), (), (0.0, 1.0))
    for slots in itertools.combinations(range(len(offs)), len(run)):
        a, b = _fit(tops, [offs[k] for k in slots])
        errs = [abs(t - (a + b * offs[k])) for t, k in zip(tops, slots)]
        if max(errs) > MAX_ERR:
            continue
        cost = sum(errs)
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


def render(lay: Any, sources: list[Path], out: Path, pages: list[int] | None, want: int | None,
           first_bar: int, log: list[str]) -> dict[str, Any]:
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
        staves, page_notes = lay.find_staves(ink)
        notes += [f"page {page_no}: {x}" for x in page_notes]
        if not staves:
            notes.append(f"page {page_no}: no staves")
        loaded.append((page_no, img, ink, staves))
    pat = pattern(lay, [(ink, st) for _, _, ink, st in loaded], want)
    if pat is None:
        log.append("no complete system to take the staff pattern from: Gradus's layout as it groups")
        return lay.render(sources, out, pages, want, lay.DPI, first_bar)  # type: ignore[no-any-return]
    k, offs = pat
    systems = []
    bar = first_bar
    for page_no, img, ink, staves in loaded:
        sheet = Sheet.of(ink, staves)
        for run, slots, shift in fit_systems(sheet, offs) if staves else []:
            sp = float(np.median([s.space for s in run]))
            x0 = int(np.median([s.x0 for s in run]))
            x1 = int(np.median([s.x1 for s in run]))
            # a staff whose lines seem to run on into the margin (a scan's dark edge,
            # noise) would move the system's start: Gradus would then take the
            # system's opening line for a barline
            run = [s if abs(s.x0 - x0) <= 3 * sp and abs(s.x1 - x1) <= 3 * sp
                   else lay.Staff(s.top, s.bottom, s.space, x0, x1) for s in run]
            full = list(run)
            if len(run) < k and len(slots) == len(run) and len(run) > 0:
                by_slot = dict(zip(slots, run))
                full = []
                for slot in range(k):
                    if slot in by_slot:
                        full.append(by_slot[slot])
                    else:
                        a_, b_ = shift
                        score, y = sheet.comb((a_ + b_ * offs[slot]) * sp, sp, reach=2.0)
                        top = y if score > 0.15 else (a_ + b_ * offs[slot]) * sp      # onto the printed lines
                        full.append(lay.Staff(top, top + 4 * sp, sp, x0, x1))
                missing = [slot + 1 for slot in range(k) if slot not in by_slot]
                log.append(f"page {page_no}: a system with {len(run)} of {k} staves found; "
                           f"staff {', '.join(map(str, missing))} put back by the staff pattern")
            n = len(systems) + 1
            y0 = max(0, int(full[0].top - lay.CROP_ABOVE * sp))
            y1 = min(img.height, int(full[-1].bottom + lay.CROP_BELOW * sp))
            crop = img.crop((0, y0, img.width, y1))
            barlines, open_end = lay.find_barlines(ink, run)
            local = [lay.Staff(s.top - y0, s.bottom - y0, s.space, s.x0, s.x1) for s in full]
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
