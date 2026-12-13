# Copied from Gradus (server/scripts/omr/layout.py) by tools/vendor_gradus.py -- change it there, then copy again.
"""Pages -> systems: render a PDF (or read page images), find the staves,
fit them into systems, find the barlines, and cut the images a reader
transcribes from.

Everything here is geometry on a binarized page; nothing reads music. What
matters downstream is `layout.json`: per system its image, its staves (y of
the top and bottom line, the line spacing, x extent) and its barlines (x), so
`zoom` can cut "bar 19, staves 2-3" and `check --layout` can hold the
transcription's bar count against the print's.

A staff is five pixel rows each inked over `LINE_FILL` of the page width,
ink being darker than `INK`. A digital print meets that; a grey or bowed scan
may not, so `render --clean` cleans each page first (`scan.py`). Systems are
the score's staff pattern fitted to each page's staves (`systems.py`), so a
staff the finder cannot see (lines broken under a watermark) is put back in
its place instead of shifting every later voice by one.

PDF rendering needs PyMuPDF and `--clean` needs OpenCV
(`requirements-omr.txt`); page images (PNG, JPG, a scan) need only Pillow.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
from PIL import Image

from . import systems as fit

DPI = 300
INK = 128            # grey level below which a pixel is ink
LINE_FILL = 0.4      # a staff line inks at least this share of its page row
STAFF_GAP = 1.5      # lines further apart than this many spacings start a new staff
BARLINE_FILL = 0.9   # a barline inks this share of a staff's height (or a gap's)
ALIGN_PX = 2         # barlines of one system line up within this many pixels
Ink = npt.NDArray[np.bool_]
OVERVIEW_SCALE = 0.4 # page overviews: 300 dpi -> 120 dpi
START_ZONE = 2.5     # spacings after a staff's start where a line is the system line, not a bar
CROP_ABOVE = 5.5     # spacings kept above the top staff (ficta, ledger lines)
CROP_BELOW = 7.0     # spacings kept below the bottom staff (its lyrics)


@dataclass
class Staff:
    top: float       # y of the top line, in the system image
    bottom: float    # y of the bottom line
    space: float     # line spacing
    x0: int          # where the lines begin
    x1: int          # where they end


@dataclass
class System:
    n: int                              # 1-based over the whole document
    page: int                           # 1-based page number of the source
    image: str                          # sysNN.png, relative to the layout
    halves: list[str]                   # sysNNa.png, sysNNb.png
    split_bar: int                      # bars 1..split_bar are in half a
    crop: tuple[int, int, int, int]     # x0, y0, x1, y1 on the page image
    staves: list[Staff]
    barlines: list[int] = field(default_factory=list)   # x of each bar's END
    first_bar: int = 1
    open_end: bool = False              # the system does not end at a barline
    restored: list[int] = field(default_factory=list)   # staves (1-based) put back by the staff pattern

    @property
    def bars(self) -> int:
        return len(self.barlines) + (1 if self.open_end else 0)


# --- loading -----------------------------------------------------------------
def parse_pages(text: str | None) -> list[int] | None:
    """'5-10,12' -> [5, 6, 7, 8, 9, 10, 12] (1-based); None = every page."""
    if not text:
        return None
    out: list[int] = []
    for part in text.split(","):
        a, _, b = part.strip().partition("-")
        out.extend(range(int(a), int(b or a) + 1))
    return out


def load_pages(sources: list[Path], pages: list[int] | None, dpi: int = DPI) -> list[tuple[int, Image.Image]]:
    """(page number, greyscale image) per page. A PDF is rendered at `dpi`;
    image files are taken as they are, numbered in the order given."""
    out: list[tuple[int, Image.Image]] = []
    for source in sources:
        if source.suffix.lower() == ".pdf":
            import pymupdf  # noqa: PLC0415 — optional, requirements-omr.txt

            doc = pymupdf.open(str(source))  # type: ignore[no-untyped-call]
            for no in pages or range(1, doc.page_count + 1):
                pix = doc[no - 1].get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
                img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
                out.append((no, img))
        else:
            out.append((len(out) + 1, Image.open(source).convert("L")))
    return out


# --- staves --------------------------------------------------------------------
def staff_line_rows(ink: Ink) -> list[float]:
    """Centres of the rows a staff line runs through (runs of inked rows merged)."""
    rows = ink.sum(axis=1)
    ys = np.flatnonzero(rows > LINE_FILL * ink.shape[1])
    centres: list[float] = []
    run: list[int] = []
    for y in ys.tolist():
        if run and y - run[-1] > 1:
            centres.append(sum(run) / len(run))
            run = []
        run.append(y)
    if run:
        centres.append(sum(run) / len(run))
    return centres


def _extent(ink: Ink, lines: list[float]) -> tuple[int, int]:
    """x range where all five lines are inked (each line +-1 row)."""
    h = ink.shape[0]
    mask = np.ones(ink.shape[1], dtype=bool)
    for y in lines:
        yi = int(round(y))
        mask &= ink[max(0, yi - 1):min(h, yi + 2), :].any(axis=0)
    xs = np.flatnonzero(mask)
    return (int(xs[0]), int(xs[-1])) if len(xs) else (0, ink.shape[1] - 1)


def find_staves(ink: Ink) -> tuple[list[Staff], list[str]]:
    """Five-line staves on a page, top to bottom (y on the page)."""
    lines = staff_line_rows(ink)
    if len(lines) < 5:
        return [], []
    space = float(np.median(np.diff(lines)))
    groups: list[list[float]] = [[lines[0]]]
    for a, b in zip(lines, lines[1:]):
        if b - a <= STAFF_GAP * space:
            groups[-1].append(b)
        else:
            groups.append([b])
    staves: list[Staff] = []
    notes: list[str] = []
    for g in groups:
        if len(g) != 5:
            notes.append(f"{len(g)} line(s) at y={g[0]:.0f} skipped: not a five-line staff")
            continue
        x0, x1 = _extent(ink, g)
        staves.append(Staff(g[0], g[-1], (g[-1] - g[0]) / 4, x0, x1))
    return staves, notes


def _connected(ink: Ink, a: Staff, b: Staff) -> bool:
    """Do the two staves share a system? A system line (or bracket) at their
    left edge runs through the gap between them."""
    y0, y1 = int(round(a.bottom)) + 2, int(round(b.top)) - 2
    if y1 <= y0:
        return True
    left = min(a.x0, b.x0)
    x_lo, x_hi = max(0, int(left - 3 * a.space)), int(left + a.space)
    region = ink[y0:y1, x_lo:x_hi]
    return bool((region.mean(axis=0) >= BARLINE_FILL).any()) if region.size else False


def group_systems(ink: Ink, staves: list[Staff], per_system: int | None = None) -> list[list[Staff]]:
    """The page's staves grouped by what joins them: the candidates the staff
    pattern is taken from (`systems.pattern`), and the systems themselves
    when there is no pattern to fit. `per_system` groups by count instead,
    for callers that ask (gradusomr's `layout_fit`); `render` never does, as
    one staff dropped shifts every later system of the page."""
    if per_system:
        return [staves[i:i + per_system] for i in range(0, len(staves), per_system)]
    systems: list[list[Staff]] = []
    for st in staves:
        if systems and _connected(ink, systems[-1][-1], st):
            systems[-1].append(st)
        else:
            systems.append([st])
    return systems


# --- barlines ----------------------------------------------------------------------
def _dilate(mask: Ink, px: int) -> Ink:
    out = mask.copy()
    for d in range(1, px + 1):
        out[d:] |= mask[:-d]
        out[:-d] |= mask[d:]
    return out


def _columns(mask: Ink) -> list[float]:
    """Centres of the runs of True columns."""
    xs = np.flatnonzero(mask).tolist()
    out: list[float] = []
    run: list[int] = []
    for x in xs:
        if run and x - run[-1] > 1:
            out.append(sum(run) / len(run))
            run = []
        run.append(x)
    if run:
        out.append(sum(run) / len(run))
    return out


def find_barlines(ink: Ink, staves: list[Staff]) -> tuple[list[int], bool]:
    """x of every barline of a system after its opening line, and whether the
    system ends without one. Barlines are columns inked over a staff's whole
    height in EVERY staff at the same x (stems never line up so); an edition
    barred between the staves only (Mensurstriche) is read from the gaps."""
    space = float(np.median([s.space for s in staves]))
    x0 = min(s.x0 for s in staves)
    x1 = max(s.x1 for s in staves)

    def spans(bands: list[tuple[int, int]]) -> list[float]:
        common = np.ones(ink.shape[1], dtype=bool)
        for y0, y1 in bands:
            common &= _dilate(ink[y0:y1 + 1, :].mean(axis=0) >= BARLINE_FILL, ALIGN_PX)
        return _columns(common)

    found = spans([(int(round(s.top)), int(round(s.bottom))) for s in staves])
    found = [x for x in found if x > x0 + START_ZONE * space]
    if not found and len(staves) > 1:
        found = spans([(int(round(a.bottom)) + 2, int(round(b.top)) - 2)
                       for a, b in zip(staves, staves[1:])])
        found = [x for x in found if x > x0 + START_ZONE * space]
    merged: list[float] = []
    for x in found:                       # a double or final barline is one
        if merged and x - merged[-1] < 0.8 * space:
            merged[-1] = x
        else:
            merged.append(x)
    open_end = not merged or x1 - merged[-1] > 1.5 * space
    return [int(round(x)) for x in merged], open_end


# --- the whole document ---------------------------------------------------------------
def _cut(out: Path, img: Image.Image, ink: Ink, n: int, page_no: int, found: list[Staff],
         staves: list[Staff], restored: list[int], first_bar: int) -> System:
    """Cut system `n` (all its `staves`, top to bottom) out of the page; its
    barlines are read from the staves `found` on the page only."""
    space = float(np.median([s.space for s in staves]))
    y0 = max(0, int(staves[0].top - CROP_ABOVE * space))
    y1 = min(img.height, int(staves[-1].bottom + CROP_BELOW * space))
    crop = img.crop((0, y0, img.width, y1))
    barlines, open_end = find_barlines(ink, found)
    local = [Staff(s.top - y0, s.bottom - y0, s.space, s.x0, s.x1) for s in staves]
    name = f"sys{n:02d}"
    crop.save(out / f"{name}.png")
    # two overlapping halves, cut at the barline nearest the middle
    mid = img.width // 2
    if barlines[:-1]:
        cut_i = min(range(len(barlines) - 1), key=lambda i: abs(barlines[i] - mid))
        cut, split_bar = barlines[cut_i], cut_i + 1
    else:
        cut, split_bar = mid, 0
    pad = int(2 * space)
    crop.crop((0, 0, min(img.width, cut + pad), crop.height)).save(out / f"{name}a.png")
    crop.crop((max(0, cut - pad), 0, img.width, crop.height)).save(out / f"{name}b.png")
    return System(n=n, page=page_no, image=f"{name}.png",
                  halves=[f"{name}a.png", f"{name}b.png"], split_bar=split_bar,
                  crop=(0, y0, img.width, y1), staves=local, barlines=barlines,
                  first_bar=first_bar, open_end=open_end, restored=restored)


def render(sources: list[Path], out: Path, pages: list[int] | None = None,
           per_system: int | None = None, dpi: int = DPI, first_bar: int = 1,
           clean: bool = False) -> dict[str, Any]:
    """Every page's systems, cut and described in `out/layout.json`.
    `per_system` = staves per system (default: the commonest number the
    system lines join); `clean` = clean each page as a scan first."""
    out.mkdir(parents=True, exist_ok=True)
    notes: list[str] = []
    overviews: list[str] = []
    pages_read: list[tuple[int, Image.Image, Ink, fit.Sheet]] = []
    for page_no, img in load_pages(sources, pages, dpi):
        if clean:
            from . import scan  # noqa: PLC0415 — OpenCV, requirements-omr.txt

            img, done = scan.clean(img)
            notes.append(f"page {page_no}: {done}")
        ov = img.resize((int(img.width * OVERVIEW_SCALE), int(img.height * OVERVIEW_SCALE)), Image.Resampling.LANCZOS)
        ov_name = f"page{page_no:02d}.png"
        ov.save(out / ov_name)
        overviews.append(ov_name)
        ink = np.asarray(img) < INK
        staves, page_notes = find_staves(ink)
        notes += [f"page {page_no}: {n}" for n in page_notes]
        if not staves:
            notes.append(f"page {page_no}: no staves")
        pages_read.append((page_no, img, ink, fit.Sheet.of(ink, staves)))
    joined = [group_systems(ink, sheet.staves) for _, _, ink, sheet in pages_read]
    offs = fit.pattern([sheet for *_, sheet in pages_read], [g for gs in joined for g in gs], per_system)
    if offs is None:
        notes.append("no system to take the staff pattern from: systems are the staves their system lines join")
    systems: list[System] = []
    bar = first_bar
    for (page_no, img, ink, sheet), page_joined in zip(pages_read, joined):
        placed: list[tuple[list[Staff], list[Staff], list[int]]] = []
        if offs is None:
            placed = [(g, g, []) for g in page_joined]
        else:
            for fitted in fit.fit_systems(sheet, page_joined, offs):
                found = fit.hold_to_system(fitted.staves)
                full, restored = fit.complete(fitted, found, sheet, offs)
                if not fitted.slots:
                    notes.append(f"page {page_no}: the staff at y={found[0].top:.0f} fits no system "
                                 f"of the staff pattern: a system of its own")
                if restored:
                    notes.append(f"page {page_no}: a system with {len(found)} of {len(offs)} staves found; "
                                 f"staff {', '.join(map(str, restored))} put back by the staff pattern")
                placed.append((found, full, restored))
        for found, full, restored in placed:
            system = _cut(out, img, ink, len(systems) + 1, page_no, found, full, restored, bar)
            bar += system.bars
            systems.append(system)
    layout = {
        "sources": [str(s) for s in sources],
        "dpi": dpi,
        "overviews": overviews,
        "systems": [dict(asdict(s), bars=s.bars) for s in systems],
        "notes": notes,
    }
    (out / "layout.json").write_text(json.dumps(layout, indent=1), encoding="utf-8")
    return layout


def load_layout(folder: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((folder / "layout.json").read_text(encoding="utf-8"))
    return data


def summary(layout: dict[str, Any]) -> str:
    lines = []
    for s in layout["systems"]:
        last = s["first_bar"] + s["bars"] - 1
        end = " (ends mid-bar)" if s["open_end"] else ""
        back = s.get("restored") or []
        put = f"  (staff {', '.join(map(str, back))} put back)" if back else ""
        lines.append(f"system {s['n']:2d}  page {s['page']:3d}  {len(s['staves'])} staves  "
                     f"bars {s['first_bar']}-{last} ({s['bars']}){end}  {s['image']}{put}")
    lines += [f"note: {n}" for n in layout["notes"]]
    total = sum(s["bars"] for s in layout["systems"])
    lines.append(f"{len(layout['systems'])} systems, {total} bars detected; "
                 f"overviews: {', '.join(layout['overviews'])}")
    return "\n".join(lines)


# --- zoom ------------------------------------------------------------------------------
def _bar_x(system: dict[str, Any], local_bar: int) -> tuple[int, int]:
    """x range of bar `local_bar` (1-based within the system); bar 1 starts
    at the staff's beginning, so the clef and signature stay in view."""
    staves = system["staves"]
    x0 = min(s["x0"] for s in staves)
    x1 = max(s["x1"] for s in staves)
    bl = system["barlines"]
    left = x0 if local_bar <= 1 else bl[min(local_bar - 2, len(bl) - 1)]
    right = bl[local_bar - 1] if local_bar - 1 < len(bl) else x1
    return left, right


def zoom(folder: Path, *, bars: tuple[int, int] | None = None, system_no: int | None = None,
         xfrac: tuple[float, float] | None = None, staves: tuple[int, int] | None = None,
         scale: float = 2.0) -> list[Path]:
    """Cut and magnify part of a system: whole bars (absolute numbers, as the
    layout counted them) or an x range in fractions of the width, over some
    staves (1-based, top first) or all. One image per system touched."""
    layout = load_layout(folder)
    systems = layout["systems"]
    jobs: list[tuple[dict[str, Any], int, int, str]] = []
    if bars:
        a, b = bars
        for s in systems:
            lo, hi = s["first_bar"], s["first_bar"] + s["bars"] - 1
            if hi < a or lo > b:
                continue
            la, lb = max(a, lo) - lo + 1, min(b, hi) - lo + 1
            left, _ = _bar_x(s, la)
            _, right = _bar_x(s, lb)
            jobs.append((s, left, right, f"m{max(a, lo)}-{min(b, hi)}"))
        if not jobs:
            raise SystemExit(f"bars {a}-{b}: not in the layout (it counts bars "
                             f"{systems[0]['first_bar']}-{systems[-1]['first_bar'] + systems[-1]['bars'] - 1})")
    else:
        if system_no is None:
            raise SystemExit("zoom needs --bars, or --system with --x")
        s = systems[system_no - 1]
        w = s["crop"][2] - s["crop"][0]
        fa, fb = xfrac or (0.0, 1.0)
        jobs.append((s, int(fa * w), int(fb * w), f"x{fa:g}-{fb:g}"))
    out_dir = folder / "zoom"
    out_dir.mkdir(exist_ok=True)
    paths: list[Path] = []
    for s, left, right, tag in jobs:
        st = s["staves"]
        ia, ib = (staves[0] - 1, staves[1] - 1) if staves else (0, len(st) - 1)
        space = st[ia]["space"]
        im = Image.open(folder / s["image"])
        y0 = max(0, int(st[ia]["top"] - 5 * space))
        y1 = min(im.height, int(st[ib]["bottom"] + 6.5 * space))
        x0 = max(0, int(left - 1.5 * space))
        x1 = min(im.width, int(right + 1.5 * space))
        part = im.crop((x0, y0, x1, y1))
        part = part.resize((int(part.width * scale), int(part.height * scale)), Image.Resampling.LANCZOS)
        name = f"s{s['n']:02d}_{tag}_st{ia + 1}-{ib + 1}.png"
        part.save(out_dir / name)
        paths.append(out_dir / name)
    return paths
