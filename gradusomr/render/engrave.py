"""One piece -> many printed editions of it.

A source file (kern or MEI) is loaded by verovio and normalized to MEI. Each
VARIANT then makes the choices an editor and an engraver make -- and that a
reader has to cope with:

- clefs: modern (G2 / treble-8 / F4) or the original C clefs, chosen per
  staff to fit the voice's range, as editions do
- transposition (Donemus prints Marenzio a fourth low)
- Mensurstriche (barlines between the staves only), dashed barlines
- voice labels printed, abbreviated, renamed or absent; lyrics kept or dropped
- music font (Leipzig, Bravura, Leland, Gootville), lyric typeface and size,
  line/stem/barline weights, note spacing, staff and system distances,
  page width (bars per system)

The engraving is verovio's; the labels come from the SVG it writes
(`svglabels`), so whatever the variant does, the label is what is printed.
"""
from __future__ import annotations

import io
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from lxml import etree
from PIL import Image

from gradusomr.render.svglabels import MEI, XMLID, MeiIndex, Page, parse_page

FONTS = [("Leipzig", 0.35), ("Bravura", 0.25), ("Leland", 0.25), ("Gootville", 0.15)]
TEXT_FACES = [("Times New Roman", 0.40), ("Palatino Linotype", 0.15), ("Georgia", 0.12),
              ("Cambria", 0.10), ("Constantia", 0.08), ("Book Antiqua", 0.0), ("Arial", 0.07),
              ("Calibri", 0.08)]
FONT_FILES = ["times.ttf", "timesi.ttf", "georgia.ttf", "georgiai.ttf", "pala.ttf", "palai.ttf",
              "cambria.ttc", "constan.ttf", "arial.ttf", "calibri.ttf"]
TRANSPOSE = [("", 0.55), ("-P4", 0.10), ("P4", 0.05), ("-M2", 0.06), ("M2", 0.06), ("-m3", 0.04),
             ("m3", 0.04), ("P5", 0.03), ("-P5", 0.03), ("-m2", 0.02), ("M3", 0.02)]
TRANSPOSE_STEPS = {"": 0, "P4": 3, "-P4": -3, "M2": 1, "-M2": -1, "m3": 2, "-m3": -2, "P5": 4,
                   "-P5": -4, "-m2": -1, "M3": 2}
NAMES = [["Cantus", "Altus", "Tenor", "Bassus", "Quintus", "Sextus"],
         ["Canto", "Alto", "Tenore", "Basso", "Quinto", "Sesto"],
         ["Superius", "Contratenor", "Tenor", "Bassus", "Vagans", "Sextus"],
         ["Soprano", "Alto", "Tenor", "Bass", "Quintus", "Sextus"],
         ["S", "A", "T", "B", "Q", "6"]]
STEP = {c: i for i, c in enumerate("cdefgab")}

# clef -> diatonic number of its bottom line (sounding), c4 = 28
CLEFS = {"G2": 30, "G2v": 23, "G1": 32, "F4": 18, "F3": 20, "F5": 16,
         "C1": 28, "C2": 26, "C3": 24, "C4": 22, "C5": 20}
MODERN = ["G2", "G2v", "F4"]
ORIGINAL = ["G2", "C1", "C2", "C3", "C4", "F3", "F4"]


def _pick(rng: random.Random, table: list[tuple[str, float]]) -> str:
    vals, weights = zip(*table)
    return rng.choices(vals, weights=weights)[0]


@dataclass
class Variant:
    seed: int
    options: dict[str, Any]
    text_face: str
    transpose: str
    clef_mode: str
    space_px: float            # staff space in the raster, pixels


def _verovio():  # type: ignore[no-untyped-def]
    import verovio  # noqa: PLC0415

    verovio.enableLog(verovio.LOG_OFF)
    return verovio


def load_mei(path: Path) -> str:
    """Normalize any verovio input (kern, MEI, MusicXML) to MEI text."""
    tk = _verovio().toolkit()
    tk.setOptions({"xmlIdSeed": 1})
    if not tk.loadFile(str(path)):
        raise ValueError(f"verovio cannot load {path}")
    return tk.getMEI()


# --- MEI edits -----------------------------------------------------------------------
def _dia(note: Any) -> int | None:
    p, o = note.get("pname"), note.get("oct")
    if not p or o is None or p not in STEP:
        return None
    return int(o) * 7 + STEP[p]


def staff_ranges(root: Any) -> dict[str, list[int]]:
    out: dict[str, list[int]] = {}
    for staff in root.iter(f"{MEI}staff"):
        n = staff.get("n")
        for note in staff.iter(f"{MEI}note"):
            d = _dia(note)
            if d is not None:
                out.setdefault(n, []).append(d)
    return out


def choose_clef(dias: list[int], shift: int, cands: list[str], rng: random.Random) -> str:
    """The clef that keeps the voice on the staff, with a little randomness."""
    if not dias:
        return rng.choice(cands)
    lo, hi = np.percentile(dias, 3) + shift, np.percentile(dias, 97) + shift
    scores = []
    for c in cands:
        b = CLEFS[c]
        pos_lo, pos_hi = lo - b, hi - b
        cost = max(0.0, -2 - pos_lo) + max(0.0, pos_hi - 10)     # ledger lines beyond one
        cost += 0.3 * abs((pos_lo + pos_hi) / 2 - 4)
        scores.append(cost)
    w = np.exp(-np.array(scores) / 0.7)
    return rng.choices(cands, weights=w.tolist())[0]


def _set_clef(staff_def: Any, clef: str) -> None:
    shape, line, dis = clef[0], clef[1], "8" if clef.endswith("v") else None
    for k in ("clef.shape", "clef.line", "clef.dis", "clef.dis.place"):
        staff_def.attrib.pop(k, None)
    for old in staff_def.findall(f"{MEI}clef"):
        staff_def.remove(old)
    el = etree.Element(f"{MEI}clef")
    el.set("shape", shape)
    el.set("line", line)
    if dis:
        el.set("dis", dis)
        el.set("dis.place", "below")
    staff_def.insert(0, el)


def mutate(mei_text: str, rng: random.Random, transpose: str,
           barlines: str | None = None) -> tuple[str, str, dict[str, Any]]:
    """`barlines='single'` keeps plain barlines (no Mensurstriche, no dashes)."""
    root = etree.fromstring(mei_text.encode("utf-8"), etree.XMLParser(recover=True, huge_tree=True))
    meta: dict[str, Any] = {}
    # a textless piece gets an underlay most of the time (editions print text)
    if next(root.iter(f"{MEI}syl"), None) is None and rng.random() < 0.65:
        from gradusomr.corpus.lyrics import underlay  # noqa: PLC0415

        meta["underlay"] = underlay(root, rng)
    # lyrics: one verse, sometimes none
    drop_lyrics = rng.random() < 0.12
    for verse in list(root.iter(f"{MEI}verse")):
        if drop_lyrics or verse.get("n") not in (None, "1"):
            verse.getparent().remove(verse)
    meta["lyrics"] = not drop_lyrics
    # clefs, per staff, fitted to the range
    mode = "original" if rng.random() < 0.22 else "modern"
    meta["clef_mode"] = mode
    ranges = staff_ranges(root)
    shift = TRANSPOSE_STEPS.get(transpose, 0)
    if rng.random() < 0.85:                        # else keep the source's clefs
        # inline clef changes would fight the new staff clef: drop them
        for c in list(root.iter(f"{MEI}clef")):
            par = c.getparent()
            if par is not None and par.tag in (f"{MEI}layer", f"{MEI}beam", f"{MEI}tuplet"):
                par.remove(c)
        chosen = {}
        for sd in root.iter(f"{MEI}staffDef"):
            n = sd.get("n")
            if n in chosen:
                _set_clef(sd, chosen[n])
                continue
            cands = MODERN if mode == "modern" else ORIGINAL
            chosen[n] = choose_clef(ranges.get(n, []), shift, cands, rng)
            _set_clef(sd, chosen[n])
        meta["clefs"] = chosen
    # barlines
    r = rng.random()
    if barlines == "single":
        r = 1.0
        for m in root.iter(f"{MEI}measure"):          # the source's own dashed/dotted ones too
            if m.get("right") in ("dashed", "dotted", "dbldashed", "dbldotted"):
                m.set("right", "single")
    groups = list(root.iter(f"{MEI}staffGrp"))
    if r < 0.10 and groups:
        groups[0].set("bar.method", "mensur")
        groups[0].set("bar.thru", "false")
        for sd in root.iter(f"{MEI}staffDef"):
            sd.set("bar.method", "mensur")
        meta["barlines"] = "mensur"
    elif r < 0.18:
        for m in root.iter(f"{MEI}measure"):
            if m.get("right") in (None, "single"):
                m.set("right", "dashed")
        meta["barlines"] = "dashed"
    elif groups and rng.random() < 0.5:
        groups[0].set("bar.thru", "true" if rng.random() < 0.5 else "false")
    # voice labels
    r = rng.random()
    defs = [sd for sd in root.iter(f"{MEI}staffDef")]
    if r < 0.30:
        for sd in defs:
            sd.attrib.pop("label", None)
            sd.attrib.pop("label.abbr", None)
            for lab in sd.findall(f"{MEI}label") + sd.findall(f"{MEI}labelAbbr"):
                sd.remove(lab)
    elif r < 0.55:
        names = rng.choice(NAMES)
        for k, sd in enumerate(defs):
            for lab in sd.findall(f"{MEI}label") + sd.findall(f"{MEI}labelAbbr"):
                sd.remove(lab)
            name = names[k % len(names)]
            sd.set("label", name)
            if rng.random() < 0.5:
                sd.set("label.abbr", name[0])
    return etree.tostring(root, encoding="unicode"), mode, meta


# --- verovio + raster --------------------------------------------------------------------
def random_variant(rng: random.Random) -> Variant:
    font = _pick(rng, FONTS)
    opts: dict[str, Any] = {
        "font": font,
        "pageWidth": rng.randint(1800, 2700),
        "pageHeight": rng.randint(2600, 3300),
        "pageMarginLeft": rng.randint(40, 160),
        "pageMarginRight": rng.randint(40, 160),
        "pageMarginTop": rng.randint(40, 120),
        "pageMarginBottom": rng.randint(40, 120),
        "header": "none",
        "footer": "none",
        "breaks": "auto",
        "adjustPageHeight": False,
        "justifyVertically": rng.random() < 0.3,
        "lyricSize": rng.uniform(3.6, 5.4),
        "spacingLinear": rng.uniform(0.15, 0.38),
        "spacingNonLinear": rng.uniform(0.45, 0.72),
        "spacingStaff": rng.randint(7, 16),
        "spacingSystem": rng.randint(4, 16),
        "staffLineWidth": rng.uniform(0.10, 0.26),
        "stemWidth": rng.uniform(0.14, 0.32),
        "barLineWidth": rng.uniform(0.18, 0.5),
        "ledgerLineThickness": rng.uniform(0.15, 0.3),
        "measureMinWidth": rng.randint(8, 20),
        "mnumInterval": rng.choice([0, 0, 0, 1, 5, 10]),
        "lyricTopMinMargin": rng.uniform(1.5, 4.0),
        "xmlIdSeed": rng.randint(1, 10**6),
    }
    transpose = _pick(rng, TRANSPOSE)
    if transpose:
        opts["transpose"] = transpose
    return Variant(seed=rng.randint(0, 2**31), options=opts, text_face=_pick(rng, TEXT_FACES),
                   transpose=transpose, clef_mode="", space_px=rng.uniform(13.0, 21.0))


def render_pages(mei_text: str, variant: Variant, max_pages: int = 50,
                 rng: random.Random | None = None) -> tuple[list[str], MeiIndex]:
    """SVG of up to `max_pages` pages (a random subset when `rng` is given)."""
    tk = _verovio().toolkit()
    tk.setOptions(variant.options)
    if not tk.loadData(mei_text):
        raise ValueError("verovio rejected the mutated MEI")
    mei = MeiIndex.build(tk.getMEI())
    count = tk.getPageCount()
    nos = list(range(1, count + 1))
    if len(nos) > max_pages:
        nos = sorted(rng.sample(nos, max_pages)) if rng else nos[:max_pages]
    return [tk.renderToSVG(p) for p in nos], mei


def rasterize(svg_text: str, width_px: int, face: str) -> np.ndarray:
    import resvg_py  # noqa: PLC0415

    svg_text = svg_text.replace('font-family="Times, serif"', f'font-family="{face}"')
    fonts = [str(Path("C:/Windows/Fonts") / f) for f in FONT_FILES if (Path("C:/Windows/Fonts") / f).exists()]
    png = resvg_py.svg_to_bytes(svg_string=svg_text, width=width_px, background="#ffffff",
                                skip_system_fonts=bool(fonts), font_files=fonts or None)
    return np.asarray(Image.open(io.BytesIO(bytes(png))).convert("L"))


def engrave(path: Path, rng: random.Random, mei_text: str | None = None, max_pages: int = 50,
            transpose: str | None = None, barlines: str | None = None, space_px: float | None = None,
            ) -> tuple[list[tuple[np.ndarray, Page, float]], Variant, dict[str, Any]]:
    """Pages of one variant of one piece: (raster, labels, pixels per SVG unit).
    `transpose` overrides the random choice ('' = as written); `barlines='single'`
    forces plain barlines; `space_px` fixes the raster scale (about 20 = a 300-dpi scan)."""
    mei_text = mei_text or load_mei(path)
    variant = random_variant(rng)
    if space_px:
        # a scan: fixed scale, and the last system justified like the others
        # (Gradus's layout needs staff lines across 40 % of the page)
        variant.space_px = space_px
        variant.options["minLastJustification"] = 0.0
    if transpose is not None:
        variant.transpose = transpose
        variant.options.pop("transpose", None)
        if transpose:
            variant.options["transpose"] = transpose
    mutated, mode, meta = mutate(mei_text, rng, variant.transpose, barlines)
    variant.clef_mode = mode
    svgs, mei = render_pages(mutated, variant, max_pages, rng)
    out = []
    for svg in svgs:
        page = parse_page(svg, mei)
        if not page.systems:
            continue
        space_units = float(np.median([st.space for s in page.systems for st in s.staves]))
        k = variant.space_px / space_units                 # pixels per SVG unit
        width_px = int(round(page.width_units * k))
        img = rasterize(svg, width_px, variant.text_face)
        out.append((img, page, width_px / page.width_units))
    return out, variant, meta
