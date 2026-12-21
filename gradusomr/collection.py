"""A whole print -- a mass, a book of madrigals -- split into its pieces and
read, for import into Gradus as ONE collection.

    python -m gradusomr.collection plan PRINT.pdf --out DIR [--clean | --no-clean] [--pages 7-69]
        [--title "Missa Amour au cueur"] [--composer "Jean Guyot de Chatelet"]
    python -m gradusomr.collection build DIR      # after reviewing DIR/plan.json
    python -m gradusomr.collection views DIR      # page views for a plan made before they were stored
    python -m gradusomr.gui                       # the same in a window: propose, review, build, import

plan:
0. CLEAN -- a scan whose staff lines tilt or bow is cleaned first
   (`gradusomr.scan`); by default when sample pages show the layout clearly
   more staves cleaned (`auto_clean`).
1. SYSTEMS -- every system of every page: Gradus's staves (and those it
   refuses where a beam or a hairpin lies along a line, `layout_fit`),
   grouped by what connects them and joined again where only aligned
   barlines show two groups are one system (a double choir is bracketed
   choir by choir). A lone staff as wide as the page's systems gets the
   staves printed beside it (`missed_beside`); an incipit in the original
   notation (a lone staff above the systems) is left out and marks a start;
   a system short of staves gets them back where their lines are printed
   or its neighbours show it must have them. Staves barred together (a
   piano's) are noted (`barred`). A page without staves is front or back
   matter.
2. READ -- the print is cut where the number of staves changes (segments);
   each segment is laid out by `layout_fit` and read by Lector, a piano's
   in narrower windows (SONG).
3. PROPOSE -- a new piece starts below an incipit, where a system is deeply
   indented (a piece's first system carries the voice names in full) or
   where the number of staves changes. A start under a heading much smaller
   than the print's titles is a part ("Seconde partie"): a section of its
   piece, or a piece named after it when its voices differ. A section starts
   inside a piece where a system is indented less (short names), or where a
   final barline is followed by a new time signature. Every boundary says why.
4. NAME -- from the text: the first words the top voice sings; the movements
   of a mass by the incipits of the Ordinary. A piece whose lowest two staves
   are barred apart from the rest is a song: they are its piano (SONG).
5. WRITE -- `plan.json` (the proposal: edit titles, move or drop boundaries,
   exclude pieces), `pagemap.md` (the table) and `pagemap.png` (every page,
   each system outlined in its piece's colour), one work file per piece.

build: every piece of `plan.json` as reviewed -> text2music (the work file) ->
MEI (checked), kept in `builds/<date>_<time>/` (text2music/, mei/, warnings/,
build.json; no build overwrites another), plus `import/collection.json` with
the MEI of the included pieces marked done in the review (`review.done`),
which Gradus files as one collection:
`python -m scripts.omr import DIR/import` (cwd gradus/server). An import file
is named by its piece's number, so a print proofread piece by piece is
imported again as more pieces are done: Gradus knows each piece by its file
name and puts the done pieces in order. `plan` ends with a build, so every
read leaves its text2music and MEI.
"""
from __future__ import annotations

import argparse
import difflib
import itertools
import json
import re
import unicodedata
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any

import numpy as np

from gradusomr.decode import (DEFAULT_VOICES, SystemRead, bar_count, parse_tokens, places, song_work_file, with_places,
                              work_file)
from gradusomr.layout_fit import (barred, empty_slots, find_staves, join_fragments, lines_at, pattern, systems_of,
                                  trimmed)
from gradusomr.paths import checkpoint

MAX_VOICES = 8          # text2music's voice staves (`staves: voices`)
SECTION_INDENT = 3.0    # spaces: a system starting this far right of the others is indented
DEEP = 0.75             # of the deepest indent: a piece's first system (full voice names)
JUSTIFIED = 3.0         # spaces: a system ending this near its page's rightmost end reaches the margin
PAGE_SHORT = 0.04       # a page whose longest system is this much shorter than the print's has no full one
PREFATORY = 3           # a lone staff above the systems of a print of at least this many staves: an incipit
LINES_SEEN = 0.5        # `lines_at` score from which five lines are printed (a staff ~0.95, lyrics < 0.1)
PUT_REACH = 1.5         # spaces a staff put back may lie from where it is looked for (`_put_back`)
SMALL = 0.9             # a staff whose lines lie closer than this (of the system's usual) is printed small
CONTINUO = "Continuo"   # the name of a figured bass whose realization is left out (REALIZATION)
DISPLAY = 2.0           # spaces: a heading's text line this tall is display type (a number, a title)
TEXT_ROW = 0.002        # share of a row inked by text
LINE_ROW = 0.25         # ... and by a staff line,
LINE_RUN = 4.0          # spaces: which runs on unbroken this far (a title's letters, under 2)
HEAD_GAP = 3.0          # spaces above a staff that belong to it (notes above the lines), not to the heading
PART = 0.5              # a start under a heading below this share of the print's usual title: a part
TITLE = 0.75            # an indented system under display type this share of the usual title: a piece's first
CLEAN_GAIN = 1.1        # a scan is cleaned when its cleaned sample pages show this many times the staves
CLEAN_SAMPLE = 8        # pages sampled for that

# The Ordinary, by the words a movement or section opens with. A Gloria and a
# Credo usually open after the priest's intonation, so their first words are
# the choir's ("Et in terra", "Patrem").
ORDINARY: list[tuple[str, str, list[str]]] = [
    ("Kyrie", "Kyrie", ["kyrie"]),
    ("Kyrie", "Christe", ["christe"]),
    ("Gloria", "Gloria", ["gloria", "et in terra"]),
    ("Gloria", "Qui tollis", ["qui tollis"]),
    ("Gloria", "Domine Deus", ["domine deus"]),
    ("Gloria", "Qui sedes", ["qui sedes"]),
    ("Gloria", "Quoniam", ["quoniam"]),
    ("Gloria", "Cum Sancto Spiritu", ["cum sancto"]),
    ("Credo", "Credo", ["credo", "patrem"]),
    ("Credo", "Et incarnatus", ["et incarnatus"]),
    ("Credo", "Crucifixus", ["crucifixus"]),
    ("Credo", "Et resurrexit", ["et resurrexit"]),
    ("Credo", "Et in Spiritum Sanctum", ["et in spiritum"]),
    ("Credo", "Confiteor", ["confiteor"]),
    ("Sanctus", "Sanctus", ["sanctus"]),
    ("Sanctus", "Pleni sunt caeli", ["pleni"]),
    ("Sanctus", "Osanna", ["osanna", "hosanna"]),
    ("Sanctus", "Benedictus", ["benedictus"]),
    ("Agnus Dei", "Agnus Dei", ["agnus"]),
]


# --- 1. systems ------------------------------------------------------------------
@dataclass
class Sys:
    page: int
    k: int                      # its place on the page, 1 = top
    staves: list[Any]           # Gradus Staff, page coordinates
    groups: list[int]           # staves per group Gradus joins by its own test (a double choir: [4, 4])
    x0: float
    sp: float
    count: int = 0              # staves it has once a dropped one is put back
    incipit: bool = False       # below an incipit in the original notation (`find_systems`)
    heading: float = 0.0        # display type printed above it, in spaces (`heading`)
    extra: list[float] = field(default_factory=list)   # tops of the staves put back where their lines are seen
    small: list[int] = field(default_factory=list)     # its staves printed small (1 = top): see REALIZATION
    x1: float = 0.0             # where its staves end; 0: not known (a system from the plan)
    barred: list[int] = field(default_factory=list)    # gaps its barlines run through (1 = below staff 1): `barred`

    @property
    def id(self) -> str:
        return f"{self.page}.{self.k}"

    @property
    def top(self) -> float:
        return min([s.top for s in self.staves] + self.extra)

    @property
    def bottom(self) -> float:
        return max([s.bottom for s in self.staves] + [y + 4 * self.sp for y in self.extra])


@dataclass
class Print:
    """The pages as Gradus's layout loads them: the PDF itself, or (a scan,
    cleaned) one cleaned image per page. Pages are always the print's numbers."""
    pdf: Path
    pages: list[int]
    cleaned: dict[int, Path] | None = None
    drop: dict[int, list[float]] = field(default_factory=dict)   # page -> tops of incipit staves: never read

    def load_args(self, pages: list[int]) -> tuple[list[Path], list[int] | None, dict[int, int]]:
        """(sources, pages, loaded number -> print page) for `load_pages` / `render`."""
        if self.cleaned is None:
            return [self.pdf], pages, {p: p for p in pages}
        return [self.cleaned[p] for p in pages], None, {k + 1: p for k, p in enumerate(pages)}


def find_systems(lay: Any, pr: Print, log: list[str] | None = None
                 ) -> tuple[list[Sys], list[int], dict[int, Any]]:
    """(every system in print order, the pages without staves, page images).

    - A lone staff above a page's systems, in a print whose systems have
      several staves, is not a system: it is a modern edition's incipit in the
      original notation (Expert's "Notation originale": the voices' first
      notes, side by side). It is never read (`pr.drop`) and marks the system
      below it as the start of a piece or part.
    - A system short of its neighbours gets its lost staves back: where
      `lines_at` sees their five lines (`_put_back`), else where the systems
      around it show it must have them (`_fill_dips`).
    - Each system's heading is measured (`heading`): a piece opens under a
      title, a part under a smaller heading."""
    log = [] if log is None else log
    empty: list[int] = []
    images: dict[int, Any] = {}
    found: list[tuple[int, np.ndarray, list[list[Any]]]] = []
    raw: dict[int, dict[float, Any]] = {}     # page -> {top: Gradus's staff}, for the choirs (`Sys.groups`)
    sources, pages, to_print = pr.load_args(pr.pages)
    for loaded, img in lay.load_pages(sources, pages, lay.DPI):
        page_no = to_print[loaded]
        images[page_no] = img
        ink = np.asarray(img) < lay.INK
        # layout_fit's staves: Gradus's, and those it refuses where a beam, a
        # ledger line or a hairpin lies along the lines (Tosti, Malìa p. 3:
        # 8 of 12 staves found by Gradus, all 12 so)
        staves, _ = find_staves(lay, ink)
        if not staves:
            empty.append(page_no)
            continue
        raw[page_no] = {s.top: s for s in lay.find_staves(ink)[0]}
        groups = systems_of(lay, ink, staves)
        more = missed_beside(lay, ink, staves, groups)
        if more:
            log.append(f"page {page_no}: {len(more)} staves found beside a staff standing alone, where their "
                       "five lines are printed (the rest of its system)")
            groups = systems_of(lay, ink, sorted([*staves, *more], key=lambda t: t.top))
        found.append((page_no, ink, groups))
    sizes = [len(g) for _, _, gs in found for g in gs]
    usual = max(set(sizes), key=sizes.count) if sizes else 0
    offs: list[float] = []
    if usual > 1 and any(len(g) < usual for _, _, gs in found for g in gs):
        fit = pattern(lay, [(ink, [s for g in gs for s in g]) for _, ink, gs in found], usual)
        if fit:
            offs = fit[1]
            joined = [(page_no, ink, join_fragments(gs, usual, fit[1])) for page_no, ink, gs in found]
            pieces = sum(len(gs) for _, _, gs in found) - sum(len(gs) for _, _, gs in joined)
            if pieces:
                log.append(f"{pieces} systems split where their staves do not connect (a scan's broken system "
                           f"line) joined again by the {usual}-staff pattern")
            found = joined
            sizes = [len(g) for _, _, gs in found for g in gs]
            usual = max(set(sizes), key=sizes.count)
    systems: list[Sys] = []
    inks: dict[int, np.ndarray] = {}
    for page_no, ink, groups in found:
        inks[page_no] = ink
        k, above = 0, False
        for gi, g in enumerate(groups):
            if usual >= PREFATORY and len(g) == 1 and any(len(h) > 1 for h in groups[gi + 1:]):
                pr.drop.setdefault(page_no, []).append(g[0].top)
                above = True
                continue
            k += 1
            choirs = lay.group_systems(ink, [raw[page_no].get(t.top, t) for t in g], None)
            s = Sys(page_no, k, g, [len(x) for x in choirs],
                    float(np.median([t.x0 for t in g])), float(np.median([t.space for t in g])), len(g),
                    x1=float(np.median([t.x1 for t in g])), barred=barred(lay, ink, g))
            s.incipit, above = above, False
            systems.append(s)
    if pr.drop:
        log.append(f"incipits in the original notation (left out, each the start of a piece or part) on pages "
                   f"{', '.join(map(str, sorted(pr.drop)))}")
    _put_back(systems, inks, pr.drop, log, offs)
    for s in systems:
        if s.extra:              # a song's voice put back over its piano: barred as a song's system
            s.barred = staves_barred(lay, inks[s.page], s)
    _fill_dips(systems, {i for i, (s, d) in enumerate(zip(systems, _deep(systems))) if s.incipit or d}, log)
    for i, s in enumerate(systems):
        prev = systems[i - 1] if i and systems[i - 1].page == s.page else None
        y0 = prev.bottom + lay.CROP_BELOW * prev.sp if prev else 0.0
        y1 = min([s.top] + [t for t in pr.drop.get(s.page, []) if y0 <= t < s.top])
        s.heading = heading(inks[s.page], y0, y1 - HEAD_GAP * s.sp, s.sp)
        s.small = small_staves(s)
        if len(s.staves) != s.count:
            s.barred = staves_barred(lay, inks[s.page], s)
    return systems, empty, images


ALIGNED = 1.5           # spaces: a staff starting and ending this near a system's staves is as wide as they are


def missed_beside(lay: Any, ink: np.ndarray, staves: list[Any], groups: list[list[Any]]) -> list[Any]:
    """Staves the layout missed beside a staff standing alone on a page whose
    other systems have several: five lines printed one of the page's
    staff-distances above or below it, where no staff was found. Such a
    staff is one of a system whose others went unseen -- a hairpin or a beam
    along a line hides it from Gradus's line test -- not an incipit or a
    system of its own (Tosti, Malìa p. 3: the third system's left hand, its
    voice and right hand unseen, was dropped as an incipit and the system
    lost; p. 7: a postlude's left hand, its right hand unseen, was joined to
    the next system by the staff pattern). Only a staff that starts and ends
    where a system of the page does: an incipit is set apart from them
    (Expert's Le Jeune: its stacked incipit staves start 5 spaces right of
    every system, and two of them would make a system of their own)."""
    steps = sorted({round(b.top - a.top) for g in groups for a, b in itertools.pairwise(g)})
    if not steps:
        return []
    spans = [(float(np.median([t.x0 for t in g])), float(np.median([t.x1 for t in g]))) for g in groups if len(g) > 1]
    taken = [t.top for t in staves]
    out: list[Any] = []
    for g in groups:
        if len(g) != 1:
            continue
        st = g[0]
        if not any(abs(st.x0 - x0) <= ALIGNED * st.space and abs(st.x1 - x1) <= ALIGNED * st.space for x0, x1 in spans):
            continue
        best: tuple[float, float] | None = None
        for c in (st.top + sign * d for d in steps for sign in (-1, 1)):
            score, y = lines_at(ink, c, st.space, int(st.x0), int(st.x1), PUT_REACH)
            if score >= LINES_SEEN and all(abs(y - t) > 2.5 * st.space for t in [*taken, *(s.top for s in out)]):
                if best is None or score > best[0]:
                    best = (score, y)
        if best is not None:
            y = best[1]
            out += trimmed(lay, ink, [lay.Staff(y, y + 4 * st.space, st.space, st.x0, st.x1)])
    return out




def staves_barred(lay: Any, ink: np.ndarray, s: Sys) -> list[int]:
    """`barred` for a system that got staves back (`_put_back`): its staves,
    found and put back, in order. None while one is missing still: its
    numbers would not be the system's."""
    if len(s.staves) + len(s.extra) != s.count:
        return []
    back = [lay.Staff(y, y + 4 * s.sp, s.sp, int(s.x0), int(s.x1 or max(t.x1 for t in s.staves))) for y in s.extra]
    return barred(lay, ink, sorted([*s.staves, *back], key=lambda t: t.top))


def small_staves(s: Sys) -> list[int]:
    """The system's staves (1 = top) printed clearly smaller than its others
    -- by their line spacing, so only staves found, not put back. None where
    a staff is missing still: its numbers would not be the system's."""
    if len(s.staves) < 3 or len(s.staves) + len(s.extra) != s.count:
        return []
    usual = float(np.median([t.space for t in s.staves]))
    space = {t.top: t.space for t in s.staves}
    tops = sorted([t.top for t in s.staves] + s.extra)
    return [k for k, y in enumerate(tops, 1) if y in space and space[y] < SMALL * usual]


def _put_back(systems: list[Sys], inks: dict[int, np.ndarray], drop: dict[int, list[float]],
              log: list[str], offs: list[float] | None = None) -> None:
    """A system short of its neighbours (the commonest count of the four
    systems before and after it) gets back the staves whose five lines
    `lines_at` sees one staff-distance above it, below it, or in a gap a staff
    wide, or, short of the print's staff pattern (`offs`), where the pattern
    puts them (`empty_slots`) -- give or take `PUT_REACH`: a vocal score's
    staves lie further apart under longer lyrics, and a continuo's small
    staff closer, so one staff-distance can miss by a space or more (Schein,
    Diletti pastorali: 16 px). Never on a staff found for anything else. Where no lines are printed (a part for fewer voices)
    nothing is put back.

    One staff-distance is each of the distances between the system's own
    staves, not their median alone: a staff with rests and no lyrics lies
    closer to the next than the median of a system with lyrics and a wide
    gap (Schein p. 71: its top staff 2 px out of reach). A gap is searched
    from both its staves, as a continuo's small staff lies close to its bass
    and far from the voice above. In a print that sets small staves in a
    quarter of its systems or more, five lines are looked for at their
    spacing too: one staff-distance at the system's own spacing never sees
    them."""
    gaps = [b.top - a.top for s in systems for a, b in itertools.pairwise(s.staves)]
    if not gaps:
        return
    usual_gap = float(np.median(gaps))
    small = [[t.space / s.sp for t in s.staves if t.space < SMALL * s.sp] for s in systems]
    sizes = [1.0]
    if sum(map(bool, small)) >= len(systems) / 4:
        sizes.append(float(np.median([r for rs in small for r in rs])))
    for i, s in enumerate(systems):
        near = [t.count for t in systems[max(0, i - 4): i + 5]]
        want = max(set(near), key=lambda c: (near.count(c), c))
        if s.count >= want:
            continue
        own = [b.top - a.top for a, b in itertools.pairwise(s.staves)]
        step = float(np.median(own)) if own else usual_gap
        # and the distances of the whole systems around it: a voice's staff lies
        # further from the piano below it (its lyrics between) than the piano's
        # staves from each other (Tosti, Malìa 3.4: 250 px against 216)
        like = {round(b.top - a.top) for o in systems[max(0, i - 4): i + 5]
                if o.count == want and len(o.staves) == want for a, b in itertools.pairwise(o.staves)}
        steps = sorted({step, *(g for g in own if g < 1.6 * step), *like})
        x0, x1 = int(np.median([t.x0 for t in s.staves])), int(np.median([t.x1 for t in s.staves]))
        taken = [t.top for o in systems if o.page == s.page and o is not s for t in o.staves]
        taken += [y for o in systems if o.page == s.page and o is not s for y in o.extra] + drop.get(s.page, [])
        slots = empty_slots(s.staves, offs) if offs and len(offs) == want else []
        while len(s.staves) + len(s.extra) < want:
            tops = sorted([t.top for t in s.staves] + s.extra)
            cands = [c for a, b in itertools.pairwise(tops) if b - a > 1.6 * step for d in steps for c in (a + d, b - d)]
            cands += [tops[0] - d for d in steps] + [tops[-1] + d for d in steps] + slots
            best: tuple[float, float] | None = None
            for c, size in itertools.product(cands, sizes):
                score, y = lines_at(inks[s.page], c, s.sp * size, x0, x1, PUT_REACH)
                free = all(abs(y - t) > 2.5 * s.sp for t in [*taken, *tops])
                if score >= LINES_SEEN and free and (best is None or score > best[0]):
                    best = (score, y)
            if best is None:
                break
            s.extra.append(best[1])
        if s.extra:
            s.count = len(s.staves) + len(s.extra)
            log.append(f"system {s.id}: {len(s.staves)} of {want} staves found; {len(s.extra)} put back "
                       "where its five lines are printed")


def _fill_dips(systems: list[Sys], starts: set[int], log: list[str]) -> None:
    """A lone system still short of the systems beside it -- on both sides, or
    on the one side that is in its piece -- is a staff the layout cannot see,
    not a change of voices: a piece changes its voices for more than one
    system. `layout_fit` puts the staff back by the staff pattern.

    Not a song's piano playing alone beside the voice over it (SONG: its
    prelude, an interlude, its postlude -- Tosti, Lamento d'amore p. 15):
    where the voice's lines were printed, `_put_back` has seen them."""
    for i, s in enumerate(systems):
        beside = []
        if i > 0 and i not in starts:
            beside.append(systems[i - 1])
        if i + 1 < len(systems) and i + 1 not in starts:
            beside.append(systems[i + 1])
        sides = [o.count for o in beside]
        if sides and len(set(sides)) == 1 and s.count < sides[0] <= s.count + 2:
            if piano_alone(s) and all(piano_below(o) for o in beside):
                continue
            log.append(f"system {s.id}: {s.count} staves where the systems beside it have {sides[0]}; "
                       "taken as one of them (a staff the layout cannot see)")
            s.count = sides[0]


def heading(ink: np.ndarray, y0: float, y1: float, sp: float) -> float:
    """The display type printed between rows y0 and y1 (a piece's number and
    title), in staff spaces: the summed height of its text lines at least
    DISPLAY spaces tall. Running heads, page numbers, "Seconde partie" and
    lyrics are set smaller. Stops at the first row inked like a staff line
    (an incipit the layout did not take for a staff): a row that runs on
    unbroken. A long title's baseline inks as much of its row, letter by
    letter (Schein's "9. Mein Schifflein lief im wilden Meer")."""
    y0, y1 = int(max(0.0, y0)), int(min(float(ink.shape[0]), y1))
    if y1 - y0 < DISPLAY * sp:
        return 0.0
    w = ink.shape[1]
    band = ink[y0:y1, w // 10: w - w // 10]
    frac = band.mean(axis=1)
    line = np.zeros(len(frac), dtype=bool)
    for y in np.flatnonzero(frac > LINE_ROW):
        line[y] = _longest_run(band[y]) >= LINE_RUN * sp
    lines = np.flatnonzero(line | np.r_[line[1:], False] | np.r_[False, line[:-1]])
    if len(lines):
        frac = frac[:max(0, int(lines[0] - HEAD_GAP * sp))]
    text = np.flatnonzero(frac > TEXT_ROW)
    total, start, last = 0.0, None, None
    for y in [*text.tolist(), None]:
        if y is not None and last is not None and y - last <= 0.6 * sp:
            last = y
            continue
        if start is not None and last is not None and (last - start + 1) / sp >= DISPLAY:
            total += (last - start + 1) / sp
        start = last = y
    return total


def _longest_run(row: np.ndarray) -> int:
    edges = np.diff(np.r_[0, row.astype(np.int8), 0])
    return int((np.flatnonzero(edges == -1) - np.flatnonzero(edges == 1)).max(initial=0))


def _deep(systems: list[Sys]) -> list[bool]:
    """Indented as deeply as a piece's first system (the voice names in full)."""
    ind = indents(systems)
    deepest = max(ind, default=0.0)
    return [x >= SECTION_INDENT and x >= DEEP * deepest for x in ind]


def indents(systems: list[Sys]) -> list[float]:
    """How far each system starts right of a full system's start, in spaces.

    Measured back from the right margin, where a justified system ends: a
    scan's margins move from page to page (recto and verso, the book shifted
    on the glass: Schein's odd pages lie 1 to 10 spaces right), the length of
    a full system does not. A system ending short of its page's rightmost (a
    piece's last) is measured from that end. A page scanned a little smaller
    is measured against its own longest system. On a page with no full
    system (one system alone: a piece's first, or a last ending short) the
    right margin cannot tell an indent from a short end, so the print's usual
    start counts too, the smaller indent taken. Systems with no known end (from
    a plan) are measured from the usual start alone."""
    if not systems:
        return []
    usual_x0 = float(np.median([s.x0 for s in systems]))
    from_left = [max(0.0, (s.x0 - usual_x0) / s.sp) for s in systems]
    if any(s.x1 <= s.x0 for s in systems):
        return from_left
    margin: dict[int, float] = {}
    for s in systems:
        margin[s.page] = max(margin.get(s.page, 0.0), s.x1)
    span = [(s.x1 if s.x1 >= margin[s.page] - JUSTIFIED * s.sp else margin[s.page]) - s.x0 for s in systems]
    full = float(np.median(span))
    longest: dict[int, float] = {}
    for s, n in zip(systems, span):
        longest[s.page] = max(longest.get(s.page, 0.0), n)
    out = []
    for s, n, left in zip(systems, span, from_left):
        page = longest[s.page]
        if page >= (1 - PAGE_SHORT) * full:
            out.append(max(0.0, (min(full, page) - n) / s.sp))
        else:
            out.append(min(left, max(0.0, (full - n) / s.sp)))
    return out


# --- 2. read ---------------------------------------------------------------------
@dataclass
class Segment:
    count: int
    systems: list[Sys]


def segments_of(systems: list[Sys]) -> list[Segment]:
    out: list[Segment] = []
    for s in systems:
        if out and out[-1].count == s.count:
            out[-1].systems.append(s)
        else:
            out.append(Segment(s.count, [s]))
    return out


def read_segments(lay: Any, segs: list[Segment], pr: Print, out: Path, ckpt: Path,
                  device_name: str | None, log: list[str], laid_at: dict[str, str] | None = None
                  ) -> dict[str, list[list[str]]]:
    """Lay out and read every segment: {system id: tokens per staff}. `laid_at`
    gets each system's image as read ("segNN/sysNN.png", for the review)."""
    import torch  # noqa: PLC0415

    from gradusomr.infer import PIANO_READ_WIDTH, READ_WIDTH, load_model, transcribe  # noqa: PLC0415
    from gradusomr.layout_fit import render  # noqa: PLC0415

    device = torch.device(device_name or ("cuda" if torch.cuda.is_available() else "cpu"))
    model, vocab = load_model(ckpt, device)
    reads: dict[str, list[list[str]]] = {}
    for n, seg in enumerate(segs, 1):
        first, last = seg.systems[0], seg.systems[-1]
        lo = first.top - 2 * first.sp
        hi = last.staves[-1].top + 2 * last.sp

        pages = sorted({s.page for s in seg.systems})
        sources, load_pages, to_print = pr.load_args(pages)

        def keep(loaded: int, staff: Any, first: Sys = first, last: Sys = last, lo: float = lo, hi: float = hi,
                 to_print: dict[int, int] = to_print) -> bool:
            page = to_print[loaded]
            if any(abs(staff.top - t) < staff.space for t in pr.drop.get(page, [])):
                return False                                # an incipit: not a voice of the piece
            if page == first.page and staff.top < lo:
                return False
            return not (page == last.page and staff.top > hi)

        # lay out exactly the systems found here (their staves, and those whose lines were seen)
        loaded_of = {p: k for k, p in to_print.items()}
        plan: dict[int, list[list[float]]] = {}
        for s in seg.systems:
            plan.setdefault(loaded_of[s.page], []).append([t.top for t in s.staves] + s.extra)
        seg_dir = out / "segments" / f"seg{n:02d}"
        seg_log: list[str] = []
        layout = render(lay, sources, seg_dir, load_pages, seg.count, 1, seg_log, keep, plan)
        # a piano's bars are dense: its systems read in narrower windows (SONG)
        piano = 2 * sum(1 for s in seg.systems if piano_below(s)) > len(seg.systems)
        if piano:
            seg_log.append(f"its lowest two staves barred apart in most systems: a piano, read {PIANO_READ_WIDTH} px a window")
        blocks = transcribe(seg_dir, model, vocab, device, seg_log, PIANO_READ_WIDTH if piano else READ_WIDTH,
                            hands=2 if piano else 0)
        log += [f"segment {n}: {x}" for x in seg_log]
        laid = layout["systems"]
        if len(laid) != len(seg.systems):
            log.append(f"segment {n} (pages {pages[0]}-{pages[-1]}): {len(seg.systems)} systems found, "
                       f"{len(laid)} laid out -- matched by page and height")
        for sy, j in zip(seg.systems, _match(seg.systems, laid, to_print)):
            if j is None:
                log.append(f"system {sy.id}: not laid out -- nothing read")
            else:
                reads[sy.id] = blocks[j].staves
                if laid_at is not None:
                    laid_at[sy.id] = f"seg{n:02d}/{laid[j]['image']}"
        print(f"segment {n}/{len(segs)}: {len(laid)} systems of {seg.count} staves read", flush=True)
    return reads


def save_reads(out: Path, reads: dict[str, list[list[str]]]) -> None:
    """`reads.json`: the tokens of every system; beside it `places.json`, where on
    the page each was read (a piano's: `decode.lined_up`)."""
    (out / "reads.json").write_text(json.dumps(reads, ensure_ascii=False), encoding="utf-8")
    at = {k: places(staves) for k, staves in reads.items()}
    (out / "places.json").write_text(
        json.dumps({k: v for k, v in at.items() if any(x is not None for s in v for x in s)}), encoding="utf-8")


def load_reads(out: Path) -> dict[str, list[list[str]]]:
    reads = json.loads((out / "reads.json").read_text(encoding="utf-8"))
    at = json.loads((out / "places.json").read_text(encoding="utf-8")) if (out / "places.json").exists() else {}
    return {k: with_places(staves, at.get(k)) for k, staves in reads.items()}


def _match(systems: list[Sys], laid: list[dict[str, Any]], to_print: dict[int, int]) -> list[int | None]:
    """For each found system, the laid-out one it is (they agree but for a
    put-back staff): on its page, the one whose top staff is nearest."""
    tops = [(to_print[ls["page"]], ls["crop"][1] + ls["staves"][0]["top"]) for ls in laid]
    out: list[int | None] = []
    for s in systems:
        cand = [j for j, (page, _) in enumerate(tops) if page == s.page]
        out.append(min(cand, key=lambda j: abs(tops[j][1] - s.top)) if cand else None)
    return out


# --- 3. propose ------------------------------------------------------------------
def _share(flags: list[bool]) -> float:
    return sum(flags) / len(flags) if flags else 0.0


def signals(systems: list[Sys], reads: dict[str, list[list[str]]]) -> list[dict[str, Any]]:
    ind = indents(systems)
    deepest = max(ind, default=0.0)
    deep = _deep(systems)
    title = usual_title(systems, deep)
    out = []
    for i, s in enumerate(systems):
        staves = [parse_tokens(t) for t in reads.get(s.id, [])]
        time_at_start = _share([any(e.kind == "time" for e in b[0].events[:4]) for b in staves if b])
        prev = [parse_tokens(t) for t in reads.get(systems[i - 1].id, [])] if i else []
        final_before = _share([b[-1].barline == "bar.end" for b in prev if b])
        double_before = _share([b[-1].barline in ("bar.end", "bar.dbl") for b in prev if b])
        out.append({
            "indent": round(ind[i], 1),
            "deep": deep[i],
            "shallow": SECTION_INDENT <= ind[i] < DEEP * deepest,
            "count_change": i > 0 and s.count != systems[i - 1].count and not one_song(systems[i - 1], s),
            "titled": bool(title) and not deep[i] and ind[i] >= SECTION_INDENT and s.heading >= TITLE * title,
            "time_at_start": time_at_start >= 0.5,
            "final_before": final_before >= 0.5,
            "double_before": double_before >= 0.5,
            "incipit": s.incipit,
            "heading": round(s.heading, 1),
        })
    return out


def usual_title(systems: list[Sys], deep: list[bool]) -> float:
    """The display type over the print's piece starts (below an incipit or
    deeply indented), in spaces: their median where two or more carry any,
    else 0 (a print that does not title its pieces)."""
    heads = [s.heading for s, d in zip(systems, deep) if (s.incipit or d) and s.heading >= DISPLAY]
    return float(np.median(heads)) if len(heads) >= 2 else 0.0


PART_OF = "a part"      # how a boundary's `why` begins when it is a piece's second or third part


def _parts(sig: list[dict[str, Any]]) -> set[int]:
    """The starts (below an incipit, or deeply indented) under a heading much
    smaller than the print's usual title: a piece's second or third part
    ("Seconde partie", "Secunda pars"), not a piece of its own. Only in a print
    that titles its pieces: at least two starts after the first carry display
    type."""
    cand = [i for i, g in enumerate(sig) if i > 0 and (g.get("incipit") or g["deep"] or g.get("titled"))]
    titled = [sig[i].get("heading", 0.0) for i in cand if sig[i].get("heading", 0.0) >= DISPLAY]
    if len(titled) < 2:
        return set()
    usual = float(np.median(titled))
    return {i for i in cand if sig[i].get("heading", 0.0) < PART * usual}


def boundaries(systems: list[Sys], sig: list[dict[str, Any]]) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    """([(system index, why) where a piece starts], [... where a section starts]).

    A piece starts below an incipit or at a deep indent, or at a shallower
    indent under a title as tall as the print's usual one (Tosti's songs: the
    title, not the indent, tells a song's first system from a later one) --
    unless its heading shows it is a part of the piece before: then it is a
    section of that piece, or (for another number of voices: a piece keeps
    one) a piece of its own named after it. A change in the number of staves
    alone also starts a piece; a lone system short of staff is no change
    (`_fill_dips`), nor a song's piano playing alone (`one_song`)."""
    parts = _parts(sig)
    pieces: list[tuple[int, str]] = []
    sections: list[tuple[int, str]] = []
    for i, (s, g) in enumerate(zip(systems, sig)):
        start = g.get("incipit") or g["deep"] or g.get("titled")
        where = ("below an incipit in the original notation" if g.get("incipit")
                 else f"indented {g['indent']} spaces: a first system with the voice names" if g["deep"]
                 else f"indented {g['indent']} spaces under a title as tall as the print's")
        if i == 0:
            pieces.append((i, "the first system"))
        elif start and i in parts:
            if s.count == systems[pieces[-1][0]].count:
                sections.append((i, f"{PART_OF}, under a smaller heading: {where}"))
            else:
                pieces.append((i, f"{PART_OF} for {s.count} voices, under a smaller heading: {where}"))
        elif start:
            pieces.append((i, where))
        elif g["count_change"]:
            pieces.append((i, f"{systems[i - 1].count} staves before, {s.count} here"))
        elif g["shallow"]:
            sections.append((i, f"indented {g['indent']} spaces"))
        elif g["double_before"] and g["time_at_start"]:
            sections.append((i, "a double or final barline, then a new time signature"))
    return pieces, sections


# --- 4. name ---------------------------------------------------------------------
def _norm(text: str) -> str:
    text = text.replace("æ", "ae").replace("Æ", "Ae").replace("œ", "oe")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z ]+", "", text.lower()).strip()


HEADER_KEYS = ("title:", "meter:", "staves:", "clefs:", "signature:")


def incipit(work_text: str, words: int = 6) -> str:
    """The first words sung: the top voice that has text in the first system
    with any, followed on through the piece."""
    lines = work_text.splitlines()
    out: list[str] = []
    voice: str | None = None
    for k, line in enumerate(lines[:-1]):
        m = re.match(r"^([^:#>\s][^:]*):\s", line)
        if not m or line.startswith(HEADER_KEYS) or not lines[k + 1].startswith(">"):
            continue
        toks = [t for t in lines[k + 1][1:].split() if t not in ("_", "*")]
        if voice is None and toks:
            voice = m.group(1)
        if m.group(1) != voice:
            continue
        for tok in toks:
            tok = tok.replace("‿", " ").replace("_", " ")     # an elision: two words
            if out and out[-1].endswith("-"):
                out[-1] = out[-1][:-1] + tok
            else:
                out.append(tok)
        if sum(1 for w in out if not w.endswith("-")) >= words:
            break
    text = " ".join(w.rstrip("-") for w in out[:words])
    return text[:1].upper() + text[1:]


def ordinary(text: str) -> tuple[str, str] | None:
    """(movement, section) of the Ordinary a text opens, if it opens one."""
    t = _norm(text)
    best: tuple[float, tuple[str, str] | None] = (0.0, None)
    for movement, section, starts in ORDINARY:
        for st in starts:
            r = difflib.SequenceMatcher(None, t[:len(st) + 2], st).ratio()
            if t.startswith(st):
                r = 1.0
            if r > best[0]:
                best = (r, (movement, section))
    return best[1] if best[0] >= 0.75 else None


def voice_names(groups: list[int], count: int) -> list[str]:
    """Default voice names: by choir when the system is bracketed in choirs."""
    if len(groups) > 1 and sum(groups) == count and all(g in DEFAULT_VOICES for g in groups):
        roman = ["I", "II", "III", "IV"]
        return [f"{v} {roman[c]}" for c, g in enumerate(groups) for v in DEFAULT_VOICES[g]]
    return DEFAULT_VOICES.get(count, [f"V{k + 1}" for k in range(count)])


# --- pieces ----------------------------------------------------------------------
@dataclass
class Piece:
    n: int
    title: str
    first: str                          # system ids, "page.k"
    last: str
    staves: int
    voices: list[str]
    pages: str = ""
    include: bool = True
    why: str = ""
    sections: list[dict[str, str]] = field(default_factory=list)
    incipit: str = ""
    bars: int = 0
    meter: str = ""
    clefs: str = ""
    notes: list[str] = field(default_factory=list)
    octaves: dict[str, int] = field(default_factory=dict)   # a voice sung octaves from where it was read
    meter_set: str = ""                 # the meter it opens in, set by hand ("": as read, `meter`)
    work: str = ""                      # the work it is a part of, by its title ("": none) -- see WORKS
    file: str = ""                      # the name it was first filed in Gradus under ("": not yet) -- see FILES
    left_out: list[int] = field(default_factory=list)   # staves (1 = top) not transcribed -- see REALIZATION
    lyrics: str = ""                    # its text, typed in by hand to put the read lyrics right -- see lyrics.py
    staff_map: dict[str, list[int]] = field(default_factory=dict)   # system -> the staves it prints -- see FEWER STAVES
    piano: bool = False                 # its lowest two staves written are a piano (RH, LH) -- see SONG


# REALIZATION. A modern edition of continuo music prints the editor's realization on
# a small staff above the figured bass (Schein, Diletti pastorali, Bärenreiter 1969:
# a space of 12.5 px against the voices' 15). It is the editor's, not the composer's:
# Gradus keeps a continuo as its bass with the figures (the Schütz corpus has no
# realization), and the harmony analysis reads the figures. So a piece leaves such
# a staff out (`left_out`): Lector reads it with the rest, but it is not written,
# and `voices` names only the staves written. The plan proposes it for the staff
# printed small directly above the lowest one in most of a piece's systems; the
# GUI's voices dialog sets it by hand either way.
def realization(run: list[Sys]) -> list[int]:
    """[the staff to leave out] when the piece's systems print the one above
    their lowest staff small (a continuo's realization above its bass), else []."""
    n = run[0].count
    if n < 3:
        return []
    seen = [s for s in run if s.small or (len(s.staves) + len(s.extra) == s.count and len(s.staves) >= 3)]
    hits = [s for s in seen if n - 1 in s.small and n not in s.small]
    return [n - 1] if seen and 2 * len(hits) >= len(seen) else []


def piece_voices(groups: list[int], count: int, left_out: list[int]) -> list[str]:
    """Default names of the staves a piece writes: a realization left out
    above the lowest staff makes that staff the continuo."""
    if left_out == [count - 1] and count >= 3:
        return [*voice_names([count - 2], count - 2), CONTINUO]
    return [v for k, v in enumerate(voice_names(groups, count), 1) if k not in left_out]


# SONG. A song prints its voice over a piano (Tosti, Malìa, Ricordi): the piano's two
# staves barred together, the voice's barlines standing apart from them (its lyrics
# lie between). Lector reads the voices a piano staff prints at once (`lay`), and a
# piano's bars are dense: a segment of such systems is read in the piano's narrower
# windows (`infer.PIANO_READ_WIDTH`), the voice's staves with them. A piece is a
# song (`piano`) when most of its widest systems are barred so -- not where the
# pair is a continuo's realization over its bass (REALIZATION: printed small, left
# out). A piece of two staves barred so and without lyrics is a piano alone (a
# song's prelude cut apart). The piano's staves are named by its hands, RH and LH,
# the names text2music engraves a braced piano under the voices by (0.20.0), and
# the work file writes a voice for each one a hand plays at once (RH, RH2, RH3,
# LH, ...), as `decode.piano_work_file` does; a hand's octave stays as printed.
HANDS = ["RH", "LH"]
HAND = re.compile(r"^(RH|LH)(?![A-Za-z])", re.IGNORECASE)   # text2music's `_HAND_RE`: a voice a hand plays


def piano_below(s: Sys) -> bool:
    """Whether a system's lowest two staves are barred together and the staff
    above them not barred to them, nor the two printed small."""
    n = s.count
    return n >= 2 and n - 1 in s.barred and n - 2 not in s.barred and not {n - 1, n} & set(s.small)


def piano_alone(s: Sys) -> bool:
    """Whether a system is two staves barred together, neither small: a piano."""
    return s.count == 2 and piano_below(s)


def one_song(a: Sys, b: Sys) -> bool:
    """Whether two neighbouring systems of different staff counts are a song's
    piano alone and its voice over the piano: one piece (SONG), its prelude,
    interludes and postlude printed on the piano's two staves alone."""
    return (piano_alone(a) and b.count > 2 and piano_below(b)) or (piano_alone(b) and a.count > 2 and piano_below(a))


def is_song(run: list[Sys], left_out: list[int] | None = None,
            reads: dict[str, list[list[str]]] | None = None) -> bool:
    """Whether a piece's lowest two staves are a piano (SONG): in most of its
    widest systems (`piano_below`), neither left out; with no staff above
    them, only where they carry no lyrics."""
    n = max((s.count for s in run), default=0)
    if n < 2 or {n - 1, n} & set(left_out or []):
        return False
    wide = [s for s in run if s.count == n]
    if 2 * sum(1 for s in wide if piano_below(s)) <= len(wide):
        return False
    if n == 2:
        sung = sum(t == "ly" for s in run for staff in (reads or {}).get(s.id, []) for t in staff)
        return sung <= len(run)            # a stray syllable a system, misread
    return True


def song_voices(groups: list[int], count: int) -> list[str]:
    """Default names of a song's staves: its singers', then the piano's hands."""
    return [*voice_names([count - 2], count - 2), *HANDS] if count > 2 else list(HANDS)


def text_voices(text: str) -> list[str]:
    """The voices a work file writes, in order (text2music numbers them so)."""
    out: list[str] = []
    body = False
    for line in text.split("\n"):
        if line.startswith("## "):
            body = True
            continue
        if not body or not line.strip() or line[:1].isspace() or line.lstrip().startswith((">", "//", "#")):
            continue
        label = line.split(":", 1)[0].strip()
        if ":" in line and label and label not in out:
            out.append(label)
    return out


def work_voices(p: dict[str, Any] | Piece, text: str) -> list[str]:
    """The voices piece `p`'s work file writes: its staves' names, but in a
    song every voice of the piano's hands for its two (RH, RH2, ..., LH, ...)."""
    voices, piano = (p["voices"], p.get("piano")) if isinstance(p, dict) else (p.voices, p.piano)
    if not piano:
        return list(voices)
    sung = list(voices[:-2])
    return [*sung, *(v for v in text_voices(text) if v not in sung and HAND.match(v))]


def staff_clef_list(p: dict[str, Any] | Piece, text: str) -> list[str]:
    """Each written staff's clef as the work file's header says it (a song's
    piano staves: their hands' first voices')."""
    voices = p["voices"] if isinstance(p, dict) else p.voices
    clefs = _header(text, "clefs").split()
    of = dict(zip(text_voices(text), clefs))
    return [of.get(v, "") for v in voices] if of else clefs


def kept(staves: list[list[str]], left_out: list[int]) -> list[list[str]]:
    """A system's staves as read, without those left out."""
    return [t for k, t in enumerate(staves, 1) if k not in left_out] if left_out else staves


# FEWER STAVES. A modern edition leaves out the staves of the voices that rest
# through a system (Knüpfer, "Meer, Erd' und Sonne trinken", A-R 1999: the Sonata's
# first system prints all seven staves, the next two only Vn. 1, Vn. 2 and B.c.),
# and a print of parts separated by double bars may change its staves at each.
# That is still one piece: its voices are those of its widest system, and a
# system of fewer staves gives each of its staves to one of them (`staff_map`,
# its system id -> the piece's staves it prints, 1 = top, in order). A voice it
# does not print rests through it, its barlines those of the voices printed. The
# map is guessed from the clefs: the staves of the widest system nearest it,
# in order, matched clef for clef, its top staff on the top one and its lowest
# on the lowest where the clefs allow (the continuo is printed throughout). A
# map set by hand is kept in the plan (`staff_maps`) and wins over the guess.
def staff_clefs(staves: list[list[str]]) -> list[str]:
    """Each staff's first clef as read ("" where none)."""
    return [next((t for t in toks if t.startswith("clef.")), "") for toks in staves]


def guess_staff_map(short: list[str], full: list[str], short_barred: list[int] | None = None,
                    full_barred: list[int] | None = None) -> list[int]:
    """The staves (1 = top) of a system with clefs `full` that a system with
    clefs `short` prints: as many clefs alike as can be, then staves barred
    together (`barred`: a piano's) on staves barred together, then its top
    staff on the top one and its lowest on the lowest, then the highest
    staves. A song's piano prelude (Tosti, Malìa: G2 F4 under the voice's G2
    G2 F4) is the piano's, not the voice's and the left hand's."""
    from itertools import combinations  # noqa: PLC0415

    n, m = len(full), len(short)
    if m >= n:
        return list(range(1, n + 1))[:m]
    picks = combinations(range(n), m) if comb_count(n, m) <= 20000 else [tuple(range(m - 1)) + (n - 1,)]
    joined, joins = set(short_barred or []), set(full_barred or [])

    def score(pick: tuple[int, ...]) -> tuple[int, int, int, int, int]:
        alike = sum(1 for k, i in zip(short, pick) if k and k == full[i])
        # gap k of the short system lies on gap pick[k-1]+1 of the full one when its staves are neighbours there
        barred = sum(1 for k in joined if k < m and pick[k] == pick[k - 1] + 1 and pick[k] in joins)
        return alike, barred, int(pick[-1] == n - 1), int(pick[0] == 0), -sum(pick)

    return [i + 1 for i in max(picks, key=score)]


def comb_count(n: int, k: int) -> int:
    from math import comb  # noqa: PLC0415

    return comb(n, k)


def valid_staff_map(m: Any, printed: int, staves: int) -> bool:
    """Whether `m` gives a system's `printed` staves, in order, to staves of a piece of `staves`."""
    return (isinstance(m, list) and len(m) == printed and all(isinstance(k, int) and 1 <= k <= staves for k in m)
            and all(a < b for a, b in zip(m, m[1:])))


def staff_maps(run: list[Sys], reads: dict[str, list[list[str]]], staves: int,
               by_hand: dict[str, list[int]] | None = None) -> dict[str, list[int]]:
    """The map of each system of `run` printing fewer than `staves` staves: the
    one set by hand where it fits, else guessed from the clefs of the widest
    system nearest it (before it first)."""
    wide = [i for i, s in enumerate(run) if s.count == staves]
    out: dict[str, list[int]] = {}
    for i, s in enumerate(run):
        if s.count >= staves or not wide:
            continue
        hand = (by_hand or {}).get(s.id)
        if valid_staff_map(hand, s.count, staves):
            out[s.id] = list(hand)
            continue
        near = min(wide, key=lambda j: (abs(j - i), j > i))
        full = staff_clefs(reads.get(run[near].id, []))
        full += [""] * (staves - len(full))
        short = staff_clefs(reads.get(s.id, []))
        short += [""] * (s.count - len(short))
        out[s.id] = guess_staff_map(short, full, s.barred, run[near].barred)
    return out


def _resting(present: list[list[str]], clef: str, key: str) -> list[str]:
    """The tokens of a voice a system does not print: a whole-bar rest in each
    of its bars, ended by the barline the printed voices end it with (the first
    of them that has the system's number of bars), after its clef and key."""
    bars = system_bars(present)
    model = next((t for t in present if len(parse_tokens(t)) == bars), present[0] if present else [])
    lines = [t for t in model if t.startswith("bar")]
    out = [t for t in (clef, key) if t]
    for j in range(bars):
        out.append("r.bar")
        if j < len(lines):
            out.append(lines[j])
    return out


def system_staves(s: Sys, reads: dict[str, list[list[str]]], staves: int, staff_map: dict[str, list[int]],
                  run: list[Sys] | None = None) -> list[list[str]]:
    """A system's tokens per staff of its piece (1 = top, before any is left
    out): as read where it prints them all, else its staves at the map's
    places and a resting voice at the others (FEWER STAVES)."""
    read = reads.get(s.id, [[] for _ in range(s.count)])
    m = staff_map.get(s.id)
    if s.count >= staves or not m:
        return read
    key = next((t for toks in read for t in toks if t.startswith("key.")), "")
    out: list[list[str]] = []
    printed = dict(zip(m, read))
    for k in range(1, staves + 1):
        if k in printed:
            out.append(printed[k])
            continue
        out.append(_resting(read, _clef_near(s, k, staves, reads, run or []), key))
    return out


def _clef_near(s: Sys, k: int, staves: int, reads: dict[str, list[list[str]]], run: list[Sys]) -> str:
    """Staff k's clef where a system printing it last left it (the last clef
    it read), else the first it reads in the next system printing it."""
    ids = [x.id for x in run]
    i = ids.index(s.id) if s.id in ids else -1
    before = [x for x in run[:i][::-1] if x.count == staves] if i >= 0 else []
    for x in before:
        toks = reads.get(x.id, [])
        if k <= len(toks):
            clefs = [t for t in toks[k - 1] if t.startswith("clef.")]
            if clefs:
                return clefs[-1]
    for x in (run[i + 1:] if i >= 0 else []):
        toks = reads.get(x.id, [])
        if x.count == staves and k <= len(toks):
            first = next((t for t in toks[k - 1] if t.startswith("clef.")), "")
            if first:
                return first
    return ""


def _blocks(systems: list[Sys], reads: dict[str, list[list[str]]], left_out: list[int] | None = None,
            staves: int = 0, staff_map: dict[str, list[int]] | None = None) -> list[SystemRead]:
    """The systems' reads as the piece writes them: a staff per voice of its
    `staves` (FEWER STAVES: a system printing fewer by `staff_map`, its
    missing maps guessed), those `left_out` dropped."""
    staves = staves or max((s.count for s in systems), default=0)
    maps = staff_maps(systems, reads, staves, staff_map) if any(s.count < staves for s in systems) else {}
    blocks, bar = [], 1
    for s in systems:
        st = kept(system_staves(s, reads, staves, maps, systems), left_out or [])
        blocks.append(SystemRead(bar, st))
        bar += system_bars(st)
    return blocks


def system_bars(staves: list[list[str]]) -> int:
    """A system's bars as the decoder writes them (what most voices read)."""
    return bar_count([len(parse_tokens(t)) for t in staves])


def write_piece(p: Piece, systems: list[Sys], reads: dict[str, list[list[str]]], title: str) -> tuple[str, list[str]]:
    text, warn = _as_read(p, systems, reads, title)
    return set_meter(text, p.meter_set), warn


def _work(blocks: list[SystemRead], p: Piece, title: str, warn: list[str]) -> str:
    """A piece's systems as its work file: voices, or a song's voices over its piano (SONG)."""
    if p.piano:
        return song_work_file(blocks, p.voices[:-2], title, warn)
    return work_file(blocks, p.voices, title, warn)


def _as_read(p: Piece, systems: list[Sys], reads: dict[str, list[list[str]]], title: str) -> tuple[str, list[str]]:
    """The work file with the meter Lector read (its voices' octaves set)."""
    warn: list[str] = []
    text = _work(_blocks(systems, reads, p.left_out, p.staves, p.staff_map), p, title, warn)
    return apply_octaves(text, p.voices, {v: by for v, by in p.octaves.items() if not (p.piano and v in HANDS)}), warn


# --- the meter a piece opens in, set by hand -------------------------------------------
# Lector reads the first system's time sign, and the decoder lays the bars as long
# as most voices fill them (decode.meter_plan), writing the sign that says that
# length. A print's sign it has no number for (C| over bars of a breve) or misread
# is set by hand: a meter of the same length. Another length would move every
# barline after the first, so it is refused. text2music's mensuration signs rule
# bars of a breve or more (C = 2/1, O = 3/1); a modern common-time C is 4/4.
SIGNS = {"C": Fraction(8), "C|": Fraction(8), "O": Fraction(12), "O|": Fraction(12), "C.": Fraction(12),
         "O.": Fraction(18)}
METERS = ("2/4", "3/4", "6/8", "4/4", "2/2", "5/4", "3/2", "6/4", "12/8", "2/1", "4/2", "8/4", "C", "C|",
          "9/4", "3/1", "6/2", "12/4", "O", "O|", "C.", "4/1", "8/2", "9/2", "18/4", "O.")


def meter_quarters(meter: str) -> Fraction | None:
    """The quarters in a bar of `meter` (4/4, 3/2, C| …), None if text2music does not take it."""
    m = re.fullmatch(r"(\d+)/(\d+)", meter.strip())
    if m:
        num, den = int(m[1]), int(m[2])
        return Fraction(num * 4, den) if num >= 1 and den in (1, 2, 4, 8, 16, 32) else None
    return SIGNS.get(meter.strip().upper())


def meters_like(meter: str) -> list[str]:
    """The meters whose bars are as long as `meter`'s: what a piece read in it may be set to."""
    q = meter_quarters(meter)
    return [m for m in METERS if meter_quarters(m) == q] if q else []


def _quarters_said(q: Fraction) -> str:
    return f"{q} quarter{'s' if q != 1 else ''}"


def meter_name(meter: str, read: str) -> str:
    """`meter` as a piece read in `read` takes it (spaces out, c| -> C|), or
    ValueError with the reason."""
    m = "".join(str(meter).split())
    m = m.upper() if m.upper() in SIGNS else m
    q = meter_quarters(m)
    if q is None:
        raise ValueError(f"“{meter}”: a meter is a time signature such as 4/4 or 3/2, or a mensuration sign: "
                         "C, C|, O, O|, C. or O.")
    want = meter_quarters(read)
    if want is not None and q != want:
        fits = ", ".join(meters_like(read)) or read
        bar = {Fraction(8): "2/1", Fraction(12): "3/1"}.get(q, "9/2")
        sign = f" (in text2music {m} is a mensuration sign, a bar of {bar})" if m in SIGNS else ""
        raise ValueError(f"{m} has {_quarters_said(q)} to the bar{sign}, but this piece's bars hold "
                         f"{_quarters_said(want)}, as {read} does: another length would move every barline. "
                         f"These fit: {fits}")
    return m


def set_meter(text: str, meter: str) -> str:
    """A work file opening in `meter` ("": as it is). A meter whose bars are
    not as long as the ones read (the piece read again) leaves it as read."""
    read = _header(text, "meter")
    if not meter or meter == read or meter_quarters(meter) != meter_quarters(read):
        return text
    return re.sub(r"^meter:.*$", lambda _: f"meter: {meter}", text, count=1, flags=re.M)


# --- a voice sung an octave from where it is printed ---------------------------------
# A modern edition prints a high tenor (Le Jeune's "Contre") in the treble clef,
# to be sung an octave lower. Lector reads the clef as printed, so the voice comes
# out an octave too high: a piece's `octaves` ({"Altus": -1}) moves it, and its
# clef with it (G2 -> G2v, the treble clef an octave down).
NOTE = re.compile(r"^([(\[]*)([a-g])((?:##|#|bb|b|x|n)?)((?:\([^)]*\))?)(\d)(?![A-Za-z0-9])(.*)$")
OCTAVE_CLEF = {("G2", -1): "G2v", ("G2v", 1): "G2"}


def octave_clef(clef: str, by: int) -> str:
    """The clef of a voice moved `by` octaves. A clef text2music has no octave
    form of stays (its notes move onto ledger lines)."""
    for _ in range(abs(by)):
        clef = OCTAVE_CLEF.get((clef, 1 if by > 0 else -1), clef)
    return clef


def shift_tokens(line: str, by: int) -> str:
    """A voice line's notes `by` octaves up (or down), its clef changes with them."""
    out = []
    for tok in line.split(" "):
        m = NOTE.match(tok)
        if m:
            tok = f"{m[1]}{m[2]}{m[3]}{m[4]}{int(m[5]) + by}{m[6]}"
        elif tok.startswith("clef:"):
            tok = "clef:" + octave_clef(tok[5:], by)
        out.append(tok)
    return " ".join(out)


VOICE_LINE = re.compile(r"^([A-Za-z][\w .'-]{0,31}?)\s*:\s*")


def shift_voice(text: str, voices: list[str], voice: str, by: int) -> str:
    """A work file, or one system's block, with `voice` moved `by` octaves: its
    notes, its clef changes and the header's clef. Lyrics lines are untouched."""
    k = voices.index(voice)
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if line.startswith("clefs:"):
            clefs = line[len("clefs:"):].split()
            if k < len(clefs):
                clefs[k] = octave_clef(clefs[k], by)
                lines[i] = "clefs: " + " ".join(clefs)
            continue
        m = VOICE_LINE.match(line)
        if m and m.group(1).strip() == voice:
            lines[i] = line[:m.end()] + shift_tokens(line[m.end():], by)
    return "\n".join(lines)


STEP = {letter: k for k, letter in enumerate("cdefgab")}


def voice_middle(text: str, voice: str) -> int | None:
    """Where a voice lies: the diatonic number (octave * 7 + step) of its median note."""
    steps = sorted(int(m[5]) * 7 + STEP[m[2]]
                   for line in text.split("\n") if (v := VOICE_LINE.match(line)) and v.group(1).strip() == voice
                   for tok in line[v.end():].split() if (m := NOTE.match(tok)))
    return steps[len(steps) // 2] if steps else None


def apply_octaves(text: str, voices: list[str], octaves: dict[str, int]) -> str:
    for voice, by in sorted(octaves.items()):
        if by and voice in voices:
            text = shift_voice(text, voices, voice, by)
    return text


# --- the voices' names ----------------------------------------------------------------
VOICE_NAME = re.compile(r"^[A-Za-z][\w .'-]{0,31}$")
# text2music reads a line that begins with one of these as its header (the last word of
# a name too, as an inline meter/key/clef)
HEADER_WORDS = frozenset({"title", "key", "signature", "sig", "meter", "variant", "staves", "clefs", "clef",
                          "pickup", "to", "stages", "tempo", "target"})


def voice_name(name: str) -> str:
    """A voice's name as the work file and text2music can take it (spaces
    tidied), or ValueError with the reason."""
    name = " ".join(str(name).split())
    if not name:
        raise ValueError("every voice needs a name")
    if not VOICE_NAME.match(name):
        raise ValueError(f"“{name}”: a voice's name begins with a letter A-Z and holds letters, digits, "
                         "spaces, . ' and - (at most 32)")
    if name.lower() in HEADER_WORDS or name.split()[-1].lower() in HEADER_WORDS:
        raise ValueError(f"“{name}”: text2music would read it as a header word ({name.split()[-1]}:), "
                         "name the voice otherwise")
    return name


def rename_voices(text: str, names: dict[str, str]) -> str:
    """A work file, or one system's block, with its voice lines renamed
    (`names`: old name -> new; swapping two names is fine). Lyrics and the
    header are untouched."""
    lines = text.split("\n")
    for i, line in enumerate(lines):
        m = VOICE_LINE.match(line)
        if m and m.group(1).strip() in names:
            lines[i] = names[m.group(1).strip()] + line[m.end(1):]
    return "\n".join(lines)


def _voice_parts(body: str) -> list[tuple[str | None, list[str]]]:
    """One system's block as its voices' parts: (voice, its lines -- the
    voice line and the lyrics under it), what comes before the first voice
    under None."""
    parts: list[tuple[str | None, list[str]]] = [(None, [])]
    for line in body.split("\n"):
        m = VOICE_LINE.match(line)
        if m:
            parts.append((m.group(1).strip(), [line]))
        else:
            parts[-1][1].append(line)
    return parts


def voice_part(body: str, voice: str) -> list[str]:
    """`voice`'s lines in one system's block ([] if it has none)."""
    return next((lines for v, lines in _voice_parts(body) if v == voice), [])


def without_voices(body: str, voices: set[str]) -> str:
    """One system's block without these voices' lines."""
    return "\n".join(x for v, lines in _voice_parts(body) if v not in voices for x in lines)


def with_part(body: str, lines: list[str], after: str | None) -> str:
    """One system's block with a voice's `lines` put in after voice `after`'s
    (None: before the first voice)."""
    out: list[str] = []
    for v, part in _voice_parts(body):
        out += part
        if v == after:
            out += lines
    return "\n".join(out)


def _header(text: str, key: str) -> str:
    m = re.search(rf"^{key}:\s*(.*)$", text, re.M)
    return m.group(1).strip() if m else ""


def _pages(systems: list[Sys]) -> str:
    a, b = systems[0].page, systems[-1].page
    return str(a) if a == b else f"{a}-{b}"


def _count(p: Piece, run: list[Sys], reads: dict[str, list[list[str]]]) -> None:
    """What a piece's systems hold: pages, incipit, meter, clefs, bars, notes."""
    text, warn = _as_read(p, run, reads, p.title)
    p.notes = []
    p.pages = _pages(run)
    p.incipit = incipit(text)
    p.meter, p.clefs = _header(text, "meter"), " ".join(staff_clef_list(p, text))
    if p.meter_set and set_meter(text, p.meter_set) == text and p.meter_set != p.meter:
        p.notes.append(f"its meter was set to {p.meter_set}, which does not fit the bars read ({p.meter}): "
                       "written as read")
    p.bars = sum(system_bars(b.staves) for b in _blocks(run, reads, p.left_out, p.staves, p.staff_map))
    if p.piano:
        p.notes.append("a song: its lowest two staves are a piano, read as its hands' voices"
                       if p.staves > 2 else "a piano alone: its two staves read as its hands' voices")
    if p.left_out:
        p.notes.append(f"staff {', '.join(map(str, p.left_out))} left out: "
                       + ("the continuo's realization, printed small above its bass" if p.left_out == [p.staves - 1]
                          else "not transcribed"))
    if len(p.voices) > MAX_VOICES:
        p.notes.append(f"{len(p.voices)} voices: text2music takes at most {MAX_VOICES} -- not importable as it stands")
    if warn:
        p.notes.append(f"{len(warn)} decoder warnings (its warnings.txt)")


def _name(text: str, mass: bool) -> str | None:
    """A piece's title from its incipit: the Ordinary's name in a mass. A
    section printed apart (fewer voices) is filed as Gradus files the
    Palestrina masses' sections: "Sanctus (Pleni sunt caeli)"."""
    h = ordinary(text) if mass else None
    if h:
        return h[1] if h[0] == h[1] else f"{h[0]} ({h[1]})"
    return text or None


def propose(systems: list[Sys], reads: dict[str, list[list[str]]], collection_title: str
            ) -> tuple[list[Piece], str]:
    """The pieces, and the collection's kind: "mass" when its pieces open the Ordinary."""
    sig = signals(systems, reads)
    starts, secs = boundaries(systems, sig)
    cut = [i for i, _ in starts] + [len(systems)]
    pieces: list[Piece] = []
    for n, ((i, why), j) in enumerate(zip(starts, cut[1:]), 1):
        run = systems[i:j]
        # its voices are those of its widest system: a song's piano alone prints
        # fewer staves, mapped onto the piano's (FEWER STAVES)
        count = max(s.count for s in run)
        wide = [s for s in run if s.count == count]
        left = realization(wide)
        song = is_song(run, left, reads)
        p = Piece(n, f"Piece {n}", run[0].id, run[-1].id, count,
                  song_voices(wide[0].groups, count) if song else piece_voices(wide[0].groups, count, left),
                  _pages(run), why=why, left_out=left, piano=song)
        p.staff_map = staff_maps(run, reads, count)
        _count(p, run, reads)
        if len(p.voices) > MAX_VOICES:
            p.include = False
        for k, swhy in secs:
            if i <= k < j:
                p.sections.append({"at": systems[k].id, "why": swhy})
        pieces.append(p)
    # names: the Ordinary's when the pieces open it, else the incipit
    hits = [ordinary(p.incipit) for p in pieces]
    mass = sum(1 for h in hits if h and h[0] == h[1]) >= 2
    main: Piece | None = None             # the piece a part split off for its voices belongs to
    for p, h in zip(pieces, hits):
        own = _name(p.incipit, mass)
        if p.why.startswith(PART_OF) and main is not None and not (mass and h):
            p.title = f"{main.title} ({own or p.title})"
        else:
            p.title = own or p.title
            main = p
    for p in pieces:
        for sec in p.sections:
            part = sec["why"].startswith(PART_OF)
            if not (mass or part):
                continue
            text = incipit(reads_text(sec["at"], systems, reads, p))
            h = ordinary(text) if mass else None
            if h:
                sec["name"] = h[1]
            elif part and text:
                sec["name"] = text
    return pieces, ("mass" if mass else "collection")


def reads_text(at: str, systems: list[Sys], reads: dict[str, list[list[str]]], p: Piece) -> str:
    """The work file of a piece from system `at` on (for a section's incipit)."""
    ids = [s.id for s in systems]
    i, j = ids.index(at), ids.index(p.last) + 1
    return _work(_blocks(systems[i:j], reads, p.left_out, p.staves, p.staff_map), p, "x", [])


# --- 5. write --------------------------------------------------------------------
# a piece's colour on the page maps; no grey, which marks a piece left out
COLOURS = [(31, 119, 180), (255, 127, 14), (44, 160, 44), (214, 39, 40), (148, 103, 189),
           (140, 86, 75), (227, 119, 194), (0, 128, 128), (188, 189, 34), (23, 190, 207)]


VIEW_H = 1100      # px: the height of the stored page views (pages/pNNN.jpg)


def save_views(out: Path, images: dict[int, Any], systems: list[Sys]) -> dict[str, list[float]]:
    """Every page as a small image, `pages/pNNN.jpg`, and each system's box on
    its page as fractions of the page: {system id: [left, top, right, bottom]}.
    The page map and the GUI draw from these, so a plan edited later is drawn
    again without the print."""
    d = out / "pages"
    d.mkdir(parents=True, exist_ok=True)
    for no, img in images.items():
        w, h = img.size
        img.convert("L").resize((max(1, round(w * VIEW_H / h)), VIEW_H)).save(d / f"p{no:03d}.jpg", quality=85)
    boxes: dict[str, list[float]] = {}
    for s in systems:
        w, h = images[s.page].size
        top = max(0.0, s.top - 1.5 * s.sp)
        bot = min(float(h), s.bottom + 1.5 * s.sp)
        boxes[s.id] = [round(min(st.x0 for st in s.staves) / w, 4), round(top / h, 4),
                       round(max(st.x1 for st in s.staves) / w, 4), round(bot / h, 4)]
    return boxes


def owners(plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """{system id: the piece it belongs to}."""
    ids = [s["id"] for s in plan["systems"]]
    out: dict[str, dict[str, Any]] = {}
    for p in plan["pieces"]:
        for sid in ids[ids.index(p["first"]): ids.index(p["last"]) + 1]:
            out[sid] = p
    return out


def page_map(path: Path, views: dict[int, Any], plan: dict[str, Any], cols: int = 10) -> None:
    """Every page, each system outlined in its piece's colour (grey: left out)."""
    from PIL import Image, ImageDraw, ImageFont  # noqa: PLC0415

    owner = owners(plan)
    pages = sorted(views)
    w0, h0 = views[pages[0]].size
    tw, th = int(w0 * 200 / h0), 200
    rows = (len(pages) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (tw + 6), rows * (th + 22)), "white")
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("arial.ttf", 14)
        big = ImageFont.truetype("arialbd.ttf", 22)
    except OSError:
        font = big = ImageFont.load_default()
    for k, no in enumerate(pages):
        x, y = (k % cols) * (tw + 6) + 3, (k // cols) * (th + 22) + 3
        sheet.paste(views[no].convert("RGB").resize((tw, th)), (x, y))
        draw.text((x + 2, y + th + 2), f"p. {no}", fill=(60, 60, 60), font=font)
        for s in plan["systems"]:
            if int(s["id"].split(".")[0]) != no or "box" not in s:
                continue
            p = owner.get(s["id"])
            col = COLOURS[(p["n"] - 1) % len(COLOURS)] if p else (0, 0, 0)
            top, bot = s["box"][1] * th, s["box"][3] * th
            draw.rectangle((x + 2, y + top, x + tw - 2, y + bot), outline=col if p and p["include"] else (170, 170, 170),
                           width=3)
            if p and s["id"] == p["first"]:
                draw.text((x + 6, y + top - 2), str(p["n"]), fill=col, font=big)
    sheet.save(path)


def load_views(out: Path) -> dict[int, Any]:
    from PIL import Image  # noqa: PLC0415

    return {int(f.stem[1:]): Image.open(f) for f in sorted((out / "pages").glob("p*.jpg"))}


def save_plan(out: Path, plan: dict[str, Any]) -> None:
    """plan.json, pagemap.md and (with page views) pagemap.png, as the plan now stands."""
    (out / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "pagemap.md").write_text(pagemap_md(plan), encoding="utf-8")
    views = load_views(out)
    if views and all("box" in s for s in plan["systems"]):
        page_map(out / "pagemap.png", views, plan)


# --- re-cutting a plan by hand (the GUI) ----------------------------------------------
def recut(out: Path, plan: dict[str, Any], starts: list[str]) -> dict[str, Any]:
    """The plan with its pieces beginning at `starts` (system ids). A piece
    keeps what the user set (title, include, voices) where it still starts at
    the same system; a new one is named from its text. A piece start dropped
    becomes a section of the piece before. A piece whose systems print
    different numbers of staves takes the voices of its widest one, the
    others mapped onto them (FEWER STAVES)."""
    systems = _systems_from_plan(plan)
    ids = [s.id for s in systems]
    unknown = [s for s in starts if s not in ids]
    if unknown:
        raise ValueError(f"not systems of this print: {', '.join(unknown)}")
    starts = sorted(set(starts) | {ids[0]}, key=ids.index)
    reads = load_reads(out)
    by_first = {p["first"]: p for p in plan["pieces"]}
    sections = {sec["at"]: sec for p in plan["pieces"] for sec in p["sections"]}
    # the sections the plan found, kept so a section split off and joined again is itself again
    found = plan.get("found_sections") or dict(sections)
    for p in plan["pieces"]:
        if p["first"] not in starts:     # joined to the piece before: now a section of it
            sections[p["first"]] = found.get(p["first"]) or {
                "at": p["first"], "why": "joined to the piece before by hand", "name": p["title"], "title": p["title"]}
    mass = plan["kind"] == "mass"
    cut = [ids.index(s) for s in starts] + [len(ids)]
    pieces: list[dict[str, Any]] = []
    for n, (i, j) in enumerate(zip(cut, cut[1:]), 1):
        run = systems[i:j]
        # its voices are those of its widest system; one printing fewer staves gives
        # them to some of its voices (FEWER STAVES)
        count = max(s.count for s in run)
        wide = [s for s in run if s.count == count]
        old = by_first.get(run[0].id)
        # the voices set by hand: the first piece's, else a joined piece's of as many staves
        donor = old if old and old["staves"] == count else next(
            (by_first[s.id] for s in run if s.id in by_first and by_first[s.id]["staves"] == count), None)
        left = list(donor.get("left_out") or []) if donor else realization(wide)
        # a song: as set (by hand, or proposed) for its first piece of as many staves, else seen
        song = bool(donor.get("piano")) if donor and "piano" in donor else is_song(run, left, reads)
        voices = (donor["voices"] if donor and bool(donor.get("piano")) == song
                  else song_voices(wide[0].groups, count) if song else piece_voices(wide[0].groups, count, left))
        p = Piece(n, old["title"] if old else f"Piece {n}", run[0].id, run[-1].id, count, voices,
                  include=old["include"] if old else len(voices) <= MAX_VOICES,
                  why=old["why"] if old else "set by hand", left_out=left, piano=song)
        p.staff_map = staff_maps(run, reads, count, plan.get("staff_maps"))
        if donor and donor["voices"] == p.voices:
            p.octaves = {v: by for v, by in (donor.get("octaves") or {}).items() if v in p.voices}
        if old:
            p.meter_set = old.get("meter_set") or ""
            p.work, p.file = old.get("work") or "", old.get("file") or ""
            p.lyrics = old.get("lyrics") or ""
        _count(p, run, reads)
        if not old:
            sec = sections.get(p.first, {})
            p.title = sec.get("title") or _name(sec.get("name") or p.incipit, mass) or p.title
        p.sections = [sections[s.id] for s in run[1:] if s.id in sections]
        pieces.append(p.__dict__)
    return {**plan, "pieces": tidy_works(pieces), "found_sections": found}


def set_staff_map(out: Path, plan: dict[str, Any], sid: str, staves: list[int] | None) -> dict[str, Any]:
    """The plan with system `sid`'s staves given by hand to its piece's staves
    `staves` (1 = top, in order); None: back to the guess (FEWER STAVES)."""
    systems = _systems_from_plan(plan)
    ids = [s.id for s in systems]
    if sid not in ids:
        raise ValueError(f"not a system of this print: {sid}")
    at = ids.index(sid)
    p = next((q for q in plan["pieces"] if ids.index(q["first"]) <= at <= ids.index(q["last"])), None)
    s = systems[at]
    if p is None or s.count >= p["staves"]:
        raise ValueError(f"system {sid} prints all {s.count} staves of its piece: there is nothing to map")
    maps = dict(plan.get("staff_maps") or {})
    if staves is None:
        maps.pop(sid, None)
    else:
        want = [int(k) for k in staves]
        if not valid_staff_map(want, s.count, p["staves"]):
            raise ValueError(f"system {sid} prints {s.count} staves: give each one of the piece's {p['staves']} "
                             "staves, top to bottom, none twice")
        maps[sid] = want
    return recut(out, {**plan, "staff_maps": maps}, [q["first"] for q in plan["pieces"]])


# --- works: pieces filed together --------------------------------------------------------
# WORKS. A work in parts whose parts have different numbers of voices (Le Jeune's
# "Plessé d'une playe inhumaine": 4, 3 and 5 voices) cannot be one piece: a
# piece keeps one number of voices, and so does a text2music variant (its `---`
# parts too). Its parts stay pieces, each with its own work file, and name the
# work they are parts of (`work`, its title). Gradus files a work as a WORK
# collection of its own inside the book, its parts in the book's order
# (scripts.omr import, the pieces' `work`). Gradus finds that collection by its
# title, so a work retitled after its import is a new collection there, and
# the parts move to it.
def tidy_works(pieces: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The pieces with a work of one part left out of it (a work needs two)."""
    count: dict[str, int] = {}
    for p in pieces:
        if p.get("work"):
            count[p["work"]] = count.get(p["work"], 0) + 1
    for p in pieces:
        if p.get("work") and count[p["work"]] < 2:
            p["work"] = ""
    return pieces


def works_of(plan: dict[str, Any]) -> dict[str, list[int]]:
    """Each work of the plan and its parts (pieces' numbers), in the book's order."""
    out: dict[str, list[int]] = {}
    for p in plan["pieces"]:
        if p.get("work"):
            out.setdefault(p["work"], []).append(p["n"])
    return out


def edit(plan: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """The plan with the user's edits: the collection's title, composer and
    kind; each piece's title, include and work (by its number; "" leaves its
    work, and a work left with one part is none)."""
    plan = {**plan, "pieces": [dict(p) for p in plan["pieces"]]}
    for key in ("title", "composer", "kind"):
        if key in changes:
            plan[key] = changes[key]
    if plan["kind"] not in ("mass", "collection"):
        raise ValueError(f"kind must be mass or collection, not {plan['kind']!r}")
    by_n = {p["n"]: p for p in plan["pieces"]}
    for ch in changes.get("pieces", []):
        p = by_n.get(ch.get("n"))
        if p is None:
            raise ValueError(f"no piece {ch.get('n')}")
        if "title" in ch:
            if not str(ch["title"]).strip():
                raise ValueError(f"piece {p['n']} needs a title")
            p["title"] = str(ch["title"]).strip()
        if "include" in ch:
            p["include"] = bool(ch["include"])
        if "work" in ch:
            p["work"] = " ".join(str(ch["work"] or "").split())
    tidy_works(plan["pieces"])
    return plan


def pagemap_md(plan: dict[str, Any]) -> str:
    out = [f"# {plan['title']}", "",
           f"{plan['source']} -- proposed as a {plan['kind']} of {len(plan['pieces'])} pieces.", ""]
    if plan["front_matter"]:
        out.append(f"Pages without music: {', '.join(map(str, plan['front_matter']))}.")
        out.append("")
    out += ["| # | Title | Pages | From–to (page.system) | Voices | Bars | Meter | Import | Why it starts here |",
            "|---|---|---|---|---|---|---|---|---|"]
    for p in plan["pieces"]:
        out.append(f"| {p['n']} | {p['title']} | {p['pages']} | {p['first']}–{p['last']} | {p['staves']} | "
                   f"{p['bars']} | {p.get('meter_set') or p['meter']} | {'yes' if p['include'] else 'no'} | {p['why']} |")
    works = works_of(plan)
    if works:
        out += ["", "Works in parts, each filed as a collection of its own inside the book:", ""]
        out += [f"- {w}: pieces {', '.join(map(str, ns))}" for w, ns in works.items()]
    secs = [(p, s) for p in plan["pieces"] for s in p["sections"]]
    if secs:
        out += ["", "Sections kept inside their piece:", ""]
        out += [f"- {p['n']} {p['title']}: {s.get('name', 'section')} at {s['at']} ({s['why']})" for p, s in secs]
    notes = [(p, x) for p in plan["pieces"] for x in p["notes"]]
    if notes:
        out += ["", "Notes:", ""] + [f"- {p['n']} {p['title']}: {x}" for p, x in notes]
    return "\n".join(out) + "\n"


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", _norm(text)).strip("-")[:40] or "piece"


def plan_main(a: argparse.Namespace) -> int:
    from gradusomr.omr import layout as lay  # noqa: PLC0415

    import shutil  # noqa: PLC0415

    out: Path = a.out
    out.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(out / "segments", ignore_errors=True)    # a print read again: none of the old read's
    log: list[str] = []
    pdf: Path = a.source
    pr = Print(pdf, lay.parse_pages(a.pages) or _all_pages(pdf))
    clean = a.clean if a.clean is not None else auto_clean(lay, pdf, pr.pages, log)
    if clean:
        from gradusomr.scan import clean as clean_pages  # noqa: PLC0415

        print(f"cleaning {len(pr.pages)} pages", flush=True)
        pr.cleaned = dict(zip(pr.pages, clean_pages([pdf], pr.pages, out / "clean", log)))
    systems, empty, images = find_systems(lay, pr, log)
    segs = segments_of(systems)
    print(f"{len(systems)} systems on {len({s.page for s in systems})} pages, {len(segs)} segments "
          f"({', '.join(str(sg.count) for sg in segs)} staves)", flush=True)
    ckpt = a.ckpt or checkpoint()
    laid_at: dict[str, str] = {}
    reads = read_segments(lay, segs, pr, out, ckpt, a.device, log, laid_at)
    title = a.title or _pdf_title(pdf)
    pieces, kind = propose(systems, reads, title)
    boxes = save_views(out, images, systems)
    plan = {
        "source": str(pdf.resolve()), "clean": clean, "pages": a.pages,
        "title": title, "composer": a.composer, "kind": kind,
        "front_matter": empty,
        "incipits": sorted(pr.drop),
        "systems": [{"id": s.id, "staves": s.count, "found": len(s.staves),
                     "groups": s.groups, "small": s.small, "barred": s.barred,
                     "indent": g["indent"], "incipit": g["incipit"], "heading": g["heading"],
                     "box": boxes[s.id], "laid": laid_at.get(s.id)}
                    for s, g in zip(systems, signals(systems, reads))],
        "pieces": [p.__dict__ for p in pieces],
        "log": log,
    }
    save_reads(out, reads)
    save_plan(out, plan)
    print(pagemap_md(plan))
    print(f"wrote {out / 'plan.json'}, {out / 'pagemap.md'}, {out / 'pagemap.png'}")
    # every read leaves its text2music and MEI, as proposed; a reviewed plan is built again
    build(out)
    return 0


def auto_clean(lay: Any, pdf: Path, pages: list[int], log: list[str]) -> bool:
    """Clean the pages first? Never an engraved PDF. A scan only when cleaning
    shows the layout clearly more staves on sample pages: a clean, straight
    scan (Donemus's) reads as it is, a tilted or bowed one (Expert's Le Jeune,
    the DDT Hassler) loses whole pages unless cleaned."""
    from gradusomr import scan  # noqa: PLC0415

    if not scan.is_scan(pdf):
        note = f"{pdf.name}: an engraved PDF -- read as it is"
        clean = False
    else:
        n = len(pages)
        sample = [pages[i] for i in sorted({round(k * (n - 1) / max(1, CLEAN_SAMPLE - 1))
                                            for k in range(min(CLEAN_SAMPLE, n))})]
        raw = cleaned = 0
        for (_, img), (_, grey) in zip(lay.load_pages([pdf], sample, lay.DPI), scan.page_images(pdf, sample)):
            raw += len(lay.find_staves(np.asarray(img) < lay.INK)[0])
            cleaned += len(lay.find_staves(scan.clean_page(grey)[0] < lay.INK)[0])
        clean = cleaned >= CLEAN_GAIN * raw + 2
        note = (f"{pdf.name}: a scan; on {len(sample)} sample pages the layout finds {raw} staves as they are, "
                f"{cleaned} cleaned -- {'cleaning every page' if clean else 'read as it is'}")
    print(note, flush=True)
    log.append(note)
    return clean


def views_main(a: argparse.Namespace) -> int:
    """Page views and system boxes for a plan made before they were stored:
    the systems are found again (no reading) and must be the plan's."""
    from gradusomr.omr import layout as lay  # noqa: PLC0415

    out: Path = a.dir
    plan = json.loads((out / "plan.json").read_text(encoding="utf-8"))
    pdf = Path(plan["source"])
    pr = Print(pdf, lay.parse_pages(plan["pages"]) or _all_pages(pdf))
    if plan["clean"]:
        pr.cleaned = {p: out / "clean" / f"{pdf.stem}-p{p:02d}.png" for p in pr.pages}
    systems, _, images = find_systems(lay, pr)
    if [s.id for s in systems] != [s["id"] for s in plan["systems"]]:
        raise SystemExit("the systems found now are not the plan's -- make the plan again")
    boxes = save_views(out, images, systems)
    for s in plan["systems"]:
        s["box"] = boxes[s["id"]]
    save_plan(out, plan)
    print(f"wrote {len(images)} page views to {out / 'pages'} and {out / 'pagemap.png'}")
    return 0


def _all_pages(pdf: Path) -> list[int]:
    import pymupdf  # noqa: PLC0415

    return list(range(1, pymupdf.open(pdf).page_count + 1))


def _pdf_title(pdf: Path) -> str:
    try:
        import pymupdf  # noqa: PLC0415

        t = (pymupdf.open(pdf).metadata or {}).get("title") or ""
    except Exception:  # noqa: BLE001 -- a title is a convenience
        t = ""
    return t.split(" | ")[0].strip() or pdf.stem


# --- build -----------------------------------------------------------------------
def _systems_from_plan(plan: dict[str, Any]) -> list[Sys]:
    from types import SimpleNamespace  # noqa: PLC0415

    out = []
    for d in plan["systems"]:
        page, k = (int(x) for x in d["id"].split("."))
        out.append(Sys(page, k, [SimpleNamespace(top=0.0, bottom=0.0)] * d["staves"], d["groups"], 0.0, 1.0, d["staves"],
                       small=list(d.get("small") or []), barred=list(d.get("barred") or [])))
    return out


# FILES. Gradus knows an imported piece by the book's title and the piece's file
# name (scripts.omr import: `<book> — <file> (…)`), not by its notes: a file under
# a new name is a new score there, and the old one stays beside it. So a piece
# keeps the name it was first built for the import under (`file`), whatever its
# number or title since; Gradus takes the new title on the next import. One
# imported before names were kept takes the name of the latest build that
# imported it; one not imported yet is named by its number and title.
def import_names(out: Path, plan: dict[str, Any], imported: set[int]) -> tuple[dict[int, str], bool]:
    """Each piece's file name (without .mei), by its number, and whether a
    piece in `imported` that had none keeps one now (`file`, set in `plan`)."""
    before = _names_built(out)
    kept = {p["file"] for p in plan["pieces"] if p.get("file")}
    names: dict[int, str] = {}
    used: set[str] = set()
    named = False
    for p in plan["pieces"]:
        stem = p.get("file") or ""
        if not stem:
            old = before.get(p["first"], "")
            stem = base = old if old and old not in kept and old not in used else f"{p['n']:02d}-{_slug(p['title'])}"
            k = 2
            while stem in kept or stem in used:
                stem, k = f"{base}-{k}", k + 1
            if p["n"] in imported:
                p["file"], named = stem, True
        used.add(stem)
        names[p["n"]] = stem
    return names, named


def _names_built(out: Path) -> dict[str, str]:
    """first system -> the file name the latest build that imported a piece
    starting there gave it (without .mei)."""
    found: dict[str, str] = {}
    for run in sorted((out / "builds").glob("*"), reverse=True):
        try:
            rec = json.loads((run / "build.json").read_text(encoding="utf-8"))
            built = json.loads((run / "plan.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        files = {f[:-4] for f in rec.get("imported_files", []) if f.endswith(".mei")}
        for p in built.get("pieces", []):
            stem = p.get("file") or next((f for f in files if re.match(rf"0*{p['n']}-", f)), None)
            if stem in files and p["first"] not in found:
                found[p["first"]] = stem
    return found


def piece_works(out: Path, plan: dict[str, Any], systems: list[Sys] | None = None,
                reads: dict[str, list[list[str]]] | None = None
                ) -> list[tuple[dict[str, Any], list[str], str, list[str]]]:
    """Every piece of the plan as read: (piece, its system ids, work file,
    the decoder's warnings). Review marks are not applied here."""
    systems = systems or _systems_from_plan(plan)
    reads = reads if reads is not None else load_reads(out)
    ids = [s.id for s in systems]
    done = []
    for p in plan["pieces"]:
        if p["first"] not in ids or p["last"] not in ids:
            raise SystemExit(f"piece {p['n']}: {p['first']}-{p['last']} are not systems of this print")
        run = systems[ids.index(p["first"]): ids.index(p["last"]) + 1]
        if max(s.count for s in run) != p["staves"]:
            raise SystemExit(f"piece {p['n']} {p['title']!r}: its widest system has {max(s.count for s in run)} "
                             f"staves, the plan says {p['staves']} -- cut it again in the page map")
        piece = Piece(**{k: v for k, v in p.items() if k in Piece.__dataclass_fields__})
        full = f"{plan['title']} — {p['title']}" if plan["kind"] == "mass" else p["title"]
        text, warn = write_piece(piece, run, reads, full)
        done.append((p, [s.id for s in run], text, warn))
    return done


def write_works(out: Path, plan: dict[str, Any], systems: list[Sys] | None = None,
                reads: dict[str, list[list[str]]] | None = None
                ) -> list[tuple[dict[str, Any], Path, dict[str, Any]]]:
    """One work file per piece of the plan, its review corrections written in
    (`review.py`): pieces/NN-slug/work.txt and the warnings left. The folder is
    written afresh: a piece re-cut must not leave its old files. Returns
    (piece, work file, what its review did) per piece."""
    import shutil  # noqa: PLC0415

    from gradusomr import review  # noqa: PLC0415

    works = piece_works(out, plan, systems, reads)
    marks = review.load(out)
    shutil.rmtree(out / "pieces", ignore_errors=True)
    done = []
    for p, ids, text, warn in works:
        text, warn, info = review.apply(text, ids, warn, marks)
        d = out / "pieces" / f"{p['n']:02d}-{_slug(p['title'])}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "work.txt").write_text(text, encoding="utf-8", newline="\n")
        (d / "warnings.txt").write_text("\n".join(warn) + "\n", encoding="utf-8")
        done.append((p, d / "work.txt", info))
    return done


BUILDS = "builds"     # one folder per build, never overwritten: builds/<date>_<time>/
LICENSE = "Modern edition: rights with its publisher -- a private transcription for study"


def _new_build(out: Path) -> Path:
    from datetime import datetime  # noqa: PLC0415

    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    run, k = out / BUILDS / stamp, 1
    while run.exists():
        k += 1
        run = out / BUILDS / f"{stamp}-{k}"
    for sub in ("text2music", "mei", "warnings"):
        (run / sub).mkdir(parents=True)
    return run


def build(out: Path, epoch: str = "Renaissance", license: str = LICENSE, visibility: str = "PRIVATE") -> Path:  # noqa: A002
    """Every piece of the plan as it stands, as text2music and as MEI, kept in a
    build folder of its own that no later run touches:

        builds/<date>_<time>/text2music/NN-title.txt   the work file, as read
                             mei/NN-title.mei          compiled, its ficta marked (ficta.mark)
                             warnings/NN-title.txt     the decoder's, for proofreading
                             build.json                what was built, from what
                             plan.json, collection.json

    A piece left out of the import keeps its text2music and, if it compiles, its
    MEI. The MEI of the included pieces marked done also go to import/
    (replaced each build), named by the piece's number, which Gradus files.
    Returns the build folder."""
    import shutil  # noqa: PLC0415
    from datetime import datetime  # noqa: PLC0415

    from gradusomr import ficta, review  # noqa: PLC0415

    plan = json.loads((out / "plan.json").read_text(encoding="utf-8"))
    works = write_works(out, plan)
    finished = review.done(out, plan)
    stems, named = import_names(out, plan, {p["n"] for p in plan["pieces"] if p["include"] and p["n"] in finished})
    if named:        # before collection.json, so the build is not older than its plan
        (out / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    from gradusomr.evaluate import tolerate_tuplet_rests  # noqa: PLC0415
    from gradusomr.omr import compare as cmp  # noqa: PLC0415
    from gradusomr.omr import work as wk  # noqa: PLC0415

    tolerate_tuplet_rests()
    run = _new_build(out)
    imp = out / "import"
    imp.mkdir(exist_ok=True)
    for old in imp.glob("*.mei"):
        old.unlink()
    entries: list[dict[str, Any]] = []
    record: list[dict[str, Any]] = []
    by_n = {p["n"]: p for p in plan["pieces"]}
    for p, work, info in works:
        p = by_n[p["n"]]                # with the file name it keeps
        stem = stems[p["n"]]
        shutil.copyfile(work, run / "text2music" / f"{stem}.txt")
        warn = [x for x in work.with_name("warnings.txt").read_text(encoding="utf-8").splitlines() if x.strip()]
        if warn:
            (run / "warnings" / f"{stem}.txt").write_text("\n".join(warn) + "\n", encoding="utf-8")
        try:             # a text saved anyway may not even parse: built as text2music only, the rest goes on
            w = wk.read_work(work)
            struct, carry = wk.check_structure(w, []), wk.check_carry(w)
        except Exception as exc:  # noqa: BLE001
            struct, carry = [str(exc).splitlines()[0][:300] if str(exc) else type(exc).__name__], []
        row: dict[str, Any] = {"n": p["n"], "title": p["title"], "pages": p["pages"], "voices": len(p["voices"]),
                               "bars": p["bars"], "include": p["include"], "done": p["n"] in finished,
                               "imported": False, "text2music": f"text2music/{stem}.txt",
                               "mei": None, "warnings": len(warn), "structure": len(struct),
                               "carried_accidentals": len(carry), "systems": info["systems"],
                               "reviewed": info["accepted"] + info["corrected"], "corrected": info["corrected"]}
        record.append(row)
        try:
            mei = ficta.mark(work.read_text(encoding="utf-8"), cmp.mei_of(work, keep_ficta=False))
        except Exception as exc:  # noqa: BLE001 -- one piece must not stop the rest
            row["error"] = str(exc).splitlines()[0][:300] if str(exc) else type(exc).__name__
            print(f"{p['n']:2d} {p['title']}: text2music kept; does not compile -- {row['error'][:160]}")
            continue
        (run / "mei" / f"{stem}.mei").write_text(mei, encoding="utf-8")
        row["mei"] = f"mei/{stem}.mei"
        status = f"structure {len(struct)}, carried accidentals {len(carry)}"
        if not p["include"]:
            print(f"{p['n']:2d} {p['title']}: text2music and MEI kept, left out of the import "
                  f"({'; '.join(p['notes']) or 'excluded in the plan'})")
            continue
        if p["n"] not in finished:
            print(f"{p['n']:2d} {p['title']}: text2music and MEI kept, not imported until it is marked done ({status})")
            continue
        # named by the piece (FILES), not by its place among the done ones: Gradus knows a piece by its file name
        name = f"{stem}.mei"
        (imp / name).write_text(mei, encoding="utf-8")
        row["imported"] = True
        entry: dict[str, Any] = {"file": name, "title": (f"{plan['title']} — {p['title']}" if plan["kind"] == "mass"
                                                         else p["title"]),
                                 "pages": p["pages"], "voices": len(p["voices"]), "bars": p["bars"]}
        if p.get("work"):           # WORKS: a collection of its own inside the book
            entry["work"] = {"key": _slug(p["work"]), "title": p["work"]}
            row["work"] = p["work"]
        entries.append(entry)
        print(f"{p['n']:2d} {p['title']}: {name} ({status})")
    spec = {
        "name": plan["title"],
        "kind": "WORK" if plan["kind"] == "mass" else "DATASET",
        "composer": plan.get("composer"),
        "epoch": epoch,
        "genre": "mass" if plan["kind"] == "mass" else None,
        "description": _description(plan, [i for p, _, i in works if p["include"] and p["n"] in finished],
                                    sum(1 for p, _, _ in works if p["include"])),
        "source": Path(plan["source"]).name,
        "license": license,
        "visibility": visibility,
        "pieces": entries,
    }
    text = json.dumps(spec, ensure_ascii=False, indent=1)
    (imp / "collection.json").write_text(text, encoding="utf-8")
    (run / "collection.json").write_text(text, encoding="utf-8")
    (run / "plan.json").write_text(json.dumps({k: v for k, v in plan.items() if k != "log"}, ensure_ascii=False,
                                              indent=1), encoding="utf-8")
    (run / "build.json").write_text(json.dumps({
        "built": datetime.now().isoformat(timespec="seconds"), "print": plan["source"], "title": plan["title"],
        "kind": plan["kind"], "composer": plan.get("composer"), "epoch": epoch, "license": license,
        "visibility": visibility, "imported_files": [e["file"] for e in entries], "pieces": record,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    n_mei = sum(1 for r in record if r["mei"])
    print(f"kept this build: {run}  ({len(record)} text2music, {n_mei} MEI)")
    if entries:
        print(f"wrote {len(entries)} MEI files of the pieces marked done and {imp / 'collection.json'} for Gradus")
        print(f"import into Gradus: python -m scripts.omr import \"{imp}\"   (cwd gradus/server)")
    else:
        print("no piece is marked done, so nothing is ready for Gradus: mark the pieces you have proofread "
              "as done (the GUI's Pieces table or its review) and build again")
    return run


def _description(plan: dict[str, Any], infos: list[dict[str, Any]], included: int) -> str:
    """The collection in Gradus: the done pieces (`infos`, their review), of
    the `included` pieces of the print."""
    read = f"Read from {Path(plan['source']).name} by Lector (gradusomr OMR)"
    n = sum(i["systems"] for i in infos)
    fixed = sum(i["corrected"] for i in infos)
    so_far = f"; {len(infos)} of its {included} pieces so far" if len(infos) < included else ""
    return f"{read}, proofread against the print piece by piece ({fixed} of {n} systems corrected){so_far}."


def build_main(a: argparse.Namespace) -> int:
    build(a.dir, a.epoch, a.license, a.visibility)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m gradusomr.collection", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan", help="find the pieces of a print and read them -> plan.json + page map")
    p.add_argument("source", type=Path, help="the print, a PDF")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--pages", help="1-based, e.g. 7-69 (default: all; pages without staves are skipped)")
    p.add_argument("--title", help="the collection's name (default: the PDF's title)")
    p.add_argument("--composer")
    p.add_argument("--clean", action=argparse.BooleanOptionalAction, default=None,
                   help="clean the pages first (gradusomr.scan); default: a scan is cleaned when that shows "
                        "the layout clearly more staves")
    p.add_argument("--ckpt", type=Path)
    p.add_argument("--device")
    p = sub.add_parser("build", help="plan.json (as reviewed) -> work files, MEI and import/collection.json")
    p.add_argument("dir", type=Path)
    p.add_argument("--epoch", default="Renaissance")
    p.add_argument("--license", default=LICENSE)
    p.add_argument("--visibility", choices=("PRIVATE", "PUBLIC"), default="PRIVATE")
    p = sub.add_parser("views", help="page views + system boxes for a plan made before they were stored")
    p.add_argument("dir", type=Path)
    a = ap.parse_args(argv)
    return {"plan": plan_main, "build": build_main, "views": views_main}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
