"""Verovio SVG (+ its MEI) -> what each staff of each system prints, bar by bar.

Verovio writes every symbol it engraves as a `<g class=...>` carrying the
MEI element's xml:id, inside `system > measure > staff > layer`. That makes
the labels exact: the staff lines give the geometry, a notehead's y against
the bottom line gives its staff position, a non-empty `accid` group is a
printed accidental (its glyph says which), and the MEI element behind each
id gives value, dots, ties, fermatas and the syllable. A figured bass column
(`harm` > `fb`, drawn in the measure, not the staff) is read glyph by glyph
off its text and put after the note it stands at, by x. Nothing is inferred
from music theory -- the label is the print.

Coordinates are SVG user units (MEI units x 10) inside the page margin;
`Page.to_px` turns them into pixels of a raster rendered `width_px` wide.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from lxml import etree

from gradusomr.vocab import POS_MAX, POS_MIN, syllable_tokens

SVG = "{http://www.w3.org/2000/svg}"
XLINK = "{http://www.w3.org/1999/xlink}href"
MEI = "{http://www.music-encoding.org/ns/mei}"
XMLID = "{http://www.w3.org/XML/1998/namespace}id"

ACC_GLYPH = {"E260": "f", "E261": "n", "E262": "s", "E263": "x", "E264": "ff", "E265": "ss"}
CLEF_GLYPH = {"E050": ("G", ""), "E052": ("G", "v"), "E053": ("G", "^"), "E05C": ("C", ""),
              "E062": ("F", ""), "E064": ("F", "v"), "E065": ("F", "^")}
TIME_GLYPH = {f"E08{d}": str(d) for d in range(10)} | {"E08A": "C", "E08B": "C|"}
MENSUR_GLYPH = {"E910": "O.", "E911": "O", "E912": "O|", "E913": "O.|", "E914": "C.", "E915": "C",
                "E916": "C|", "E917": "C.|", "E918": "Cr", "E919": "Cr|", "E91A": "C2", "E91B": "O2"}
DUR = {"long": "L", "breve": "B", "1": "1", "2": "2", "4": "4", "8": "8", "16": "16", "32": "32", "64": "64"}
BAR_RIGHT = {None: "bar", "single": "bar", "dashed": "bar", "dotted": "bar", "dbl": "bar.dbl",
             "dbldashed": "bar.dbl", "dbldotted": "bar.dbl", "end": "bar.end", "rptend": "bar.rptend",
             "rptboth": "bar.rptboth", "heavy": "bar.end", "dblheavy": "bar.end", "invis": None}
# a figure's characters: the text face's digits and plus, or the music font's
# figure glyphs (Verovio writes U+266F/266D/266E as SMuFL figbassSharp/Flat/Natural)
FIG_CHAR = {str(d): [f"f.{d}"] for d in range(10)} | {
    "+": ["f.+"], "#": ["f.s"], "♯": ["f.s"], "♭": ["f.f"], "♮": ["f.n"],
    "": ["f.s"], "": ["f.f"], "": ["f.n"], "": ["f.+"],
    "": ["f.0"], "": ["f.1"], "": ["f.2"], "": ["f.3"], "": ["f.4"],
    "": ["f.5"], "": ["f.6"], "": ["f.7"], "": ["f.8"], "": ["f.9"],
    "": ["f.2", "f.+"], "": ["f.4", "f.+"], "": ["f.5", "f.+"], "": ["f.5", "f.+"],
    "": ["f.5", "f.+"], "": ["f.6", "f.+"], "": ["f.6", "f.+"], "": ["f.7", "f.+"],
    "": ["f.7", "f.+"], "": ["f.9", "f.+"]}
# where a figure may stand and still be in Lector's window (5 spaces above the
# top line, 9.7 below the bottom one, less the crop's jitter), in staff spaces
FIG_ABOVE, FIG_BELOW = 4.4, 9.0
FIG_TOL = 0.25         # Verovio centres a column on its note, 0.6-1 space right of the head's left edge:
                       # it belongs to the last event starting left of it (less this margin, in spaces)
MUSIC_FONTS = ("Leipzig", "Bravura", "Leland", "Gootville", "Petaluma")
TRANSLATE = re.compile(r"translate\(\s*(-?[\d.]+)[ ,]+(-?[\d.]+)\s*\)")
PATH_H = re.compile(r"M\s*(-?[\d.]+)\s+(-?[\d.]+)\s*L\s*(-?[\d.]+)\s+(-?[\d.]+)")


class Unsupported(Exception):
    """Something the vocabulary cannot say (the cell is masked, not mislabelled)."""


def _cls(el: Any) -> str:
    return el.get("class") or ""


def _cls0(el: Any) -> str:
    return _cls(el).split(" ", 1)[0]


def _glyph(use: Any) -> str:
    href = use.get(XLINK) or use.get("href") or ""
    return href[1:5] if href.startswith("#") else ""


def _use_xy(use: Any) -> tuple[float, float]:
    if use.get("x") is not None:
        return float(use.get("x")), float(use.get("y"))
    m = TRANSLATE.search(use.get("transform") or "")
    if not m:
        raise Unsupported("use without position")
    return float(m.group(1)), float(m.group(2))


def _uses(g: Any) -> list[Any]:
    return list(g.iter(f"{SVG}use"))


# --- the MEI side ---------------------------------------------------------------
@dataclass
class MeiIndex:
    by_id: dict[str, Any]
    tie_start: set[str]
    fermata: set[str]
    measure_right: dict[str, str | None]
    measure_left: dict[str, str | None]
    staff_n: dict[str, str]

    @classmethod
    def build(cls, mei_text: str) -> MeiIndex:
        root = etree.fromstring(mei_text.encode("utf-8"), etree.XMLParser(recover=True, huge_tree=True))
        by_id = {el.get(XMLID): el for el in root.iter() if el.get(XMLID)}
        tie_start: set[str] = set()
        fermata: set[str] = set()
        for el in root.iter(f"{MEI}tie"):
            s = (el.get("startid") or "").lstrip("#")
            if s:
                tie_start.add(s)
        for el in root.iter(f"{MEI}note", f"{MEI}chord"):
            if el.get("tie") in ("i", "m"):
                tie_start.add(el.get(XMLID))
            if el.get("fermata"):
                fermata.add(el.get(XMLID))
        for el in root.iter(f"{MEI}rest", f"{MEI}mRest"):
            if el.get("fermata"):
                fermata.add(el.get(XMLID))
        for el in root.iter(f"{MEI}fermata"):
            s = (el.get("startid") or "").lstrip("#")
            if s:
                fermata.add(s)
        right = {m.get(XMLID): m.get("right") for m in root.iter(f"{MEI}measure")}
        left = {m.get(XMLID): m.get("left") for m in root.iter(f"{MEI}measure")}
        staff_n = {s.get(XMLID): s.get("n") for s in root.iter(f"{MEI}staff") if s.get(XMLID)}
        return cls(by_id, tie_start, fermata, right, left, staff_n)


# --- the page ---------------------------------------------------------------------
@dataclass
class StaffGeom:
    n: str
    top: float          # y of the top line (SVG units)
    bottom: float       # y of the bottom line
    x0: float
    x1: float

    @property
    def space(self) -> float:
        return (self.bottom - self.top) / 4


@dataclass
class MeasureGeom:
    id: str
    x0: float
    x1: float
    bar: str | None     # the barline token closing it (None: invisible)


@dataclass
class SystemLabels:
    staves: list[StaffGeom]
    measures: list[MeasureGeom]
    tokens: list[list[list[str] | None]]      # [staff][measure] -> tokens, None = unsupported cell
    labels: list[str] = field(default_factory=list)   # the voice label printed before staff i ('' none)

    @property
    def top(self) -> float:
        return self.staves[0].top

    @property
    def bottom(self) -> float:
        return self.staves[-1].bottom


@dataclass
class Page:
    width_units: float
    height_units: float
    margin: tuple[float, float]
    systems: list[SystemLabels]

    def to_px(self, x: float, y: float, width_px: int) -> tuple[float, float]:
        k = width_px / self.width_units
        return (x + self.margin[0]) * k, (y + self.margin[1]) * k


def _staff_lines(staff_g: Any) -> tuple[list[float], float, float]:
    ys, xs0, xs1 = [], [], []
    for p in staff_g:
        if p.tag != f"{SVG}path":
            continue
        m = PATH_H.match(p.get("d") or "")
        if m and abs(float(m.group(2)) - float(m.group(4))) < 1e-6:
            ys.append(float(m.group(2)))
            xs0.append(float(m.group(1)))
            xs1.append(float(m.group(3)))
    if len(ys) != 5:
        raise Unsupported(f"staff with {len(ys)} lines")
    ys.sort()
    return ys, min(xs0), max(xs1)


def _pos(y: float, bottom: float, space: float) -> int:
    p = round((bottom - y) / (space / 2))
    if not POS_MIN <= p <= POS_MAX:
        raise Unsupported(f"staff position {p}")
    return p


def _clef_token(g: Any, bottom: float, space: float) -> str:
    us = _uses(g)
    if not us:
        raise Unsupported("empty clef")
    code = _glyph(us[0])
    if code not in CLEF_GLYPH:
        raise Unsupported(f"clef glyph {code}")
    shape, dis = CLEF_GLYPH[code]
    _, y = _use_xy(us[0])
    line = round((bottom - y) / space) + 1
    if not 1 <= line <= 5:
        raise Unsupported(f"clef line {line}")
    # an octave sign drawn as a separate glyph (E07D '8' below a G clef, etc.)
    for u in us[1:]:
        c = _glyph(u)
        if c in ("E07D", "E07E", "E07C"):
            _, uy = _use_xy(u)
            dis = "v" if uy > y else "^"
    return f"clef.{shape}{line}{dis}"


def _key_token(g: Any) -> str:
    codes = [_glyph(u) for u in _uses(g)]
    s, f = codes.count("E262"), codes.count("E260")
    if s and f:
        raise Unsupported("mixed key signature")
    if s > 7 or f > 7:
        raise Unsupported("key signature > 7")
    return f"key.{s}s" if s else f"key.{f}f" if f else "key.0"


def _time_token(g: Any) -> str:
    """Stacked digits read numerator over denominator; signs and mensural glyphs by name."""
    rows: dict[float, list[tuple[float, str]]] = {}
    for u in _uses(g):
        code = _glyph(u)
        name = TIME_GLYPH.get(code) or MENSUR_GLYPH.get(code)
        if name is None:
            if code.startswith("E9"):        # other mensural glyphs (dots, strokes): skip quietly
                continue
            raise Unsupported(f"time glyph {code}")
        x, y = _use_xy(u)
        rows.setdefault(round(y / 40), []).append((x, name))
    if not rows:
        raise Unsupported("empty time signature")
    parts = ["".join(n for _, n in sorted(r)) for _, r in sorted(rows.items())]
    return "time." + "/".join(parts)


@dataclass
class FigColumn:
    x: float
    tokens: list[str]              # fb f.6 f./ f.4
    top: float                     # ink extent, SVG units (estimated from the font size)
    bottom: float


def _font_px(el: Any) -> float:
    try:
        return float((el.get("font-size") or "0").rstrip("px") or 0)
    except ValueError:
        return 0.0


def figure_column(fb_g: Any) -> FigColumn:
    """One `fb` group -> its tokens, rows top to bottom."""
    rows = []
    for text in fb_g.iter(f"{SVG}text"):
        toks: list[str] = []
        size = 0.0
        for span in text.iter(f"{SVG}tspan"):
            own = span.text or ""
            if not own.strip():
                continue
            music = (span.get("font-family") or "") in MUSIC_FONTS
            size = max(size, _font_px(span) * (0.5625 if music else 1.0))   # a music glyph's em is a staff height
            for ch in own:
                if ch.isspace():
                    continue
                if ch not in FIG_CHAR:
                    raise Unsupported(f"figure character U+{ord(ch):04X}")
                toks += FIG_CHAR[ch]
        if toks:
            rows.append((float(text.get("y") or 0), float(text.get("x") or 0), toks, size))
    if not rows:
        raise Unsupported("empty figure")
    rows.sort(key=lambda r: r[0])
    out = ["fb"]
    for k, (_, _, toks, _) in enumerate(rows):
        out += (["f./"] if k else []) + toks
    return FigColumn(min(r[1] for r in rows), out, rows[0][0] - 0.75 * rows[0][3], rows[-1][0] + 0.2 * rows[-1][3])


def _measure_figures(mg: Any, mei: MeiIndex) -> dict[str, list[FigColumn] | None]:
    """The figure columns a measure draws, by staff n (None: one the vocabulary cannot say)."""
    out: dict[str, list[FigColumn] | None] = {}
    for g in mg:
        if g.tag != f"{SVG}g" or _cls0(g) != "harm":
            continue
        el = mei.by_id.get(g.get("id") or "")
        n = ((el.get("staff") if el is not None else None) or "").split(" ")[0]
        if not n:
            continue
        fbs = [s for s in g.iter(f"{SVG}g") if _cls0(s) == "fb"]
        try:
            if not fbs:
                raise Unsupported("harm that is not a figure")
            cols = [figure_column(fb) for fb in fbs]
        except Unsupported:
            out[n] = None
            continue
        if n in out and out[n] is None:
            continue
        out.setdefault(n, []).extend(cols)          # type: ignore[union-attr]
    return out


class _Reader:
    """Walks one staff of one measure in document (= visual) order."""

    def __init__(self, mei: MeiIndex, bottom: float, space: float):
        self.mei, self.bottom, self.space = mei, bottom, space
        self.out: list[str] = []
        self.anchors: list[tuple[float, int]] = []     # (x of an event, index in out after its tokens)

    def anchor(self, g: Any) -> None:
        heads = [s for s in g.iter(f"{SVG}g") if _cls0(s) == "notehead"]
        us = [u for h in heads for u in _uses(h)] or _uses(g)
        if us:
            self.anchors.append((min(_use_xy(u)[0] for u in us), len(self.out)))

    def place_figures(self, cols: list[FigColumn], top: float) -> None:
        """Each column after the last event at or left of it (within FIG_TOL).
        Inserted right to left, so an earlier insertion point stays valid and two
        columns after one note keep their order."""
        tol = FIG_TOL * self.space
        for col in sorted(cols, key=lambda c: c.x, reverse=True):
            if col.top < top - FIG_ABOVE * self.space or col.bottom > self.bottom + FIG_BELOW * self.space:
                raise Unsupported("figure outside the reading window")
            at = [i for x, i in self.anchors if x <= col.x + tol]
            if not at:
                raise Unsupported("figure before any note")
            self.out[at[-1]:at[-1]] = col.tokens

    def mei_el(self, g: Any) -> Any:
        el = self.mei.by_id.get(g.get("id") or "")
        if el is None:
            raise Unsupported(f"no MEI for {_cls(g)} {g.get('id')}")
        return el

    def walk(self, g: Any, tup: str | None = None, grace: bool = False) -> None:
        for ch in g:
            if ch.tag != f"{SVG}g":
                continue
            c = _cls0(ch)
            if c in ("layer", "beam", "beamSpan", "fTrem", "bTrem"):
                if c in ("fTrem", "bTrem"):
                    raise Unsupported("tremolo")
                self.walk(ch, tup, grace)
            elif c == "tuplet":
                el = self.mei_el(ch)
                n = el.get("num")
                self.walk(ch, "tup3" if n == "3" else "tup", grace)
            elif c == "graceGrp":
                self.walk(ch, tup, True)
            elif c == "note":
                self.note(ch, tup, grace)
            elif c == "chord":
                self.chord(ch, tup, grace)
            elif c == "rest":
                self.rest(ch)
            elif c == "mRest":
                self.out.append("r.bar")
                if ch.get("id") in self.mei.fermata:
                    self.out.append("ferm")
                self.anchor(ch)
            elif c == "clef":
                if _uses(ch):
                    self.out.append(_clef_token(ch, self.bottom, self.space))
            elif c == "keySig":
                self.out.append(_key_token(ch))
            elif c in ("meterSig", "mensur"):
                if _uses(ch):
                    self.out.append(_time_token(ch))
            elif c in ("meterSigGrp",):
                self.walk(ch, tup, grace)
            elif c in ("multiRest", "mRpt", "mRpt2", "beatRpt", "halfmRpt", "multiRpt", "ligature",
                       "neume", "syllable", "tabGrp", "mSpace"):
                if c == "mSpace":
                    continue
                raise Unsupported(c)
            elif c in ("space", "custos", "dot", "barLine", "artic", "verse", "dir", "label",
                       "ledgerLines", "accid", "stem", "flag", "dots", "notehead", "keyAccid"):
                continue
            else:
                # anything else engraved inside a layer we do not model (e.g. a bracket)
                continue

    # -- events
    def _head_pos(self, note_g: Any) -> int:
        for sub in note_g:
            if sub.tag == f"{SVG}g" and _cls0(sub) == "notehead":
                us = _uses(sub)
                if us:
                    return _pos(_use_xy(us[0])[1], self.bottom, self.space)
                ys = [float(v) for poly in sub.iter(f"{SVG}polygon")
                      for v in (poly.get("points") or "").replace(",", " ").split()[1::2]]
                if ys:                               # a longa/maxima drawn as polygons
                    return _pos((min(ys) + max(ys)) / 2, self.bottom, self.space)
        us = [u for u in note_g if u.tag == f"{SVG}use"]
        if us:
            return _pos(_use_xy(us[0])[1], self.bottom, self.space)
        raise Unsupported("note without head")

    def _accid(self, note_g: Any, note_el: Any) -> list[str]:
        out = []
        for sub in note_g:
            if sub.tag == f"{SVG}g" and _cls0(sub) == "accid":
                codes = [_glyph(u) for u in _uses(sub)]
                codes = [c for c in codes if c in ACC_GLYPH]
                if not codes:
                    continue
                acc = ACC_GLYPH[codes[0]]
                el = self.mei.by_id.get(sub.get("id") or "")
                edit = el is not None and (el.get("func") == "edit" or el.get("place") == "above")
                out.append(("fic." if edit else "acc.") + acc)
        return out[:1]

    def _dur(self, el: Any, parent: Any | None = None) -> list[str]:
        if parent is None and el.get("dur") is None:
            up = el.getparent()
            parent = up if up is not None and up.tag == f"{MEI}chord" else None
        d = el.get("dur") or (parent.get("dur") if parent is not None else None)
        if d not in DUR:
            raise Unsupported(f"duration {d}")
        dots = el.get("dots") or (parent.get("dots") if parent is not None else None) or "0"
        return [f"d.{DUR[d]}"] + ["dot"] * int(dots)

    def _lyric(self, el: Any) -> list[str]:
        for verse in el.iter(f"{MEI}verse"):
            if verse.get("n") not in (None, "1"):
                continue
            syls = list(verse.iter(f"{MEI}syl"))
            if not syls:
                return []
            text = "‿".join("".join(s.itertext()).strip() for s in syls)
            if not text:
                return []
            cont = syls[-1].get("wordpos") in ("i", "m")
            return syllable_tokens(text, cont)
        return []

    def _tail(self, el_id: str, tup: str | None, el: Any) -> list[str]:
        out = []
        if tup:
            out.append(tup)
        if el_id in self.mei.tie_start:
            out.append("tie")
        if el_id in self.mei.fermata:
            out.append("ferm")
        return out

    def note(self, g: Any, tup: str | None, grace: bool) -> None:
        el = self.mei_el(g)
        toks = ["grace"] if (grace or el.get("grace")) else []
        toks += self._accid(g, el) + [f"n.{self._head_pos(g)}"]
        toks += self._dur(el) + self._tail(g.get("id"), tup, el) + self._lyric(el)
        self.out += toks
        self.anchor(g)

    def chord(self, g: Any, tup: str | None, grace: bool) -> None:
        el = self.mei_el(g)
        notes = [n for n in g if n.tag == f"{SVG}g" and _cls0(n) == "note"]
        if not notes:
            raise Unsupported("empty chord")
        heads = []
        for n in notes:
            nel = self.mei_el(n)
            heads.append((self._head_pos(n), self._accid(n, nel), n.get("id"), nel))
        heads.sort(key=lambda h: h[0])
        toks = ["grace"] if (grace or el.get("grace")) else []
        for k, (p, acc, _, _) in enumerate(heads):
            if k:
                toks.append("ch")
            toks += acc + [f"n.{p}"]
        toks += self._dur(el)
        tied = any(h[2] in self.mei.tie_start for h in heads) or g.get("id") in self.mei.tie_start
        if tup:
            toks.append(tup)
        if tied:
            toks.append("tie")
        if g.get("id") in self.mei.fermata:
            toks.append("ferm")
        lyr = self._lyric(el)
        for h in heads:
            lyr = lyr or self._lyric(h[3])
        self.out += toks + lyr
        self.anchor(g)

    def rest(self, g: Any) -> None:
        el = self.mei_el(g)
        if el.get("visible") == "false":
            return
        self.out += ["r"] + self._dur(el)
        if g.get("id") in self.mei.fermata:
            self.out.append("ferm")
        self.anchor(g)


def _staff_tokens(staff_g: Any, mei: MeiIndex, bottom: float, space: float,
                  figures: list[FigColumn] | None = None, top: float | None = None) -> list[str]:
    layers = [ch for ch in staff_g if ch.tag == f"{SVG}g" and _cls0(ch) == "layer"]
    sounding = [ly for ly in layers if any(_cls0(e) in ("note", "rest", "chord") for e in ly.iter(f"{SVG}g"))]
    if len(sounding) > 1:
        raise Unsupported("two voices on one staff")
    r = _Reader(mei, bottom, space)
    for ch in staff_g:
        if ch.tag != f"{SVG}g":
            continue
        c = _cls0(ch)
        if c == "clef":
            if _uses(ch):
                r.out.append(_clef_token(ch, bottom, space))
        elif c == "keySig":
            r.out.append(_key_token(ch))
        elif c in ("meterSig", "mensur"):
            if _uses(ch):
                r.out.append(_time_token(ch))
        elif c == "meterSigGrp":
            for sub in ch:
                if sub.tag == f"{SVG}g" and _uses(sub):
                    r.out.append(_time_token(sub))
        elif c == "layer":
            if not sounding or ch is sounding[0]:
                r.walk(ch)
    if figures:
        r.place_figures(figures, bottom - 4 * space if top is None else top)
    return r.out


def _label_text(g: Any) -> str:
    return " ".join("".join(g.itertext()).split())


def parse_page(svg_text: str, mei: MeiIndex) -> Page:
    root = etree.fromstring(svg_text.encode("utf-8"))
    inner = next(el for el in root.iter(f"{SVG}svg") if "definition-scale" in _cls(el))
    vb = [float(v) for v in inner.get("viewBox").split()]
    margin_g = next(el for el in inner.iter(f"{SVG}g") if _cls(el) == "page-margin")
    m = TRANSLATE.search(margin_g.get("transform") or "")
    margin = (float(m.group(1)), float(m.group(2))) if m else (0.0, 0.0)
    systems: list[SystemLabels] = []
    for sys_g in inner.iter(f"{SVG}g"):
        if _cls0(sys_g) != "system":
            continue
        measures = [g for g in sys_g.iter(f"{SVG}g") if _cls0(g) == "measure"]
        if not measures:
            continue
        geoms: dict[str, StaffGeom] = {}
        order: list[str] = []
        cells: dict[str, list[list[str] | None]] = {}
        mgeoms: list[MeasureGeom] = []
        for mi, mg in enumerate(measures):
            mx0, mx1 = None, None
            figs = _measure_figures(mg, mei)
            for sg in mg:
                if sg.tag != f"{SVG}g" or _cls0(sg) != "staff":
                    continue
                n = mei.staff_n.get(sg.get("id") or "") or str(len(order) + 1)
                try:
                    ys, x0, x1 = _staff_lines(sg)
                except Unsupported:
                    continue
                if n not in geoms:
                    geoms[n] = StaffGeom(n, ys[0], ys[-1], x0, x1)
                    order.append(n)
                    cells[n] = [None] * mi          # staff appears late: earlier cells unknown
                else:
                    geoms[n].x0 = min(geoms[n].x0, x0)
                    geoms[n].x1 = max(geoms[n].x1, x1)
                mx0 = x0 if mx0 is None else min(mx0, x0)
                mx1 = x1 if mx1 is None else max(mx1, x1)
                try:
                    if n in figs and figs[n] is None:
                        raise Unsupported("figure the vocabulary cannot say")
                    toks: list[str] | None = _staff_tokens(sg, mei, ys[-1], (ys[-1] - ys[0]) / 4,
                                                           figs.get(n), ys[0])
                except Unsupported:
                    toks = None
                cells[n].append(toks)
            for n in order:                          # a staff missing from this measure
                if len(cells[n]) < mi + 1:
                    cells[n].append(None)
            mid = mg.get("id") or ""
            bar = BAR_RIGHT.get(mei.measure_right.get(mid), "bar")
            left = mei.measure_left.get(mid)
            if left in ("rptstart", "rptboth"):
                for n in order:
                    if cells[n][mi] is not None:
                        cells[n][mi] = ["bar.rptstart"] + cells[n][mi]   # type: ignore[operator]
            mgeoms.append(MeasureGeom(mid, mx0 or 0.0, mx1 or 0.0, bar))
        if not order:
            continue
        staves = sorted((geoms[n] for n in order), key=lambda s: s.top)
        # a bar is what the eye sees between two VISIBLE barlines: measures
        # joined by an invisible one (JRP does this) are one bar here, as
        # they are to layout detection on a real page
        groups: list[list[int]] = []
        for mi, mgeo in enumerate(mgeoms):
            if groups and mgeoms[groups[-1][-1]].bar is None:
                groups[-1].append(mi)
            else:
                groups.append([mi])
        tokens: list[list[list[str] | None]] = []
        for st in staves:
            row = cells[st.n]
            out_row: list[list[str] | None] = []
            for grp in groups:
                parts = [row[mi] for mi in grp]
                bar = mgeoms[grp[-1]].bar
                if any(p is None for p in parts):
                    out_row.append(None)
                else:
                    out_row.append([t for p in parts for t in p] + [bar or "bar"])   # type: ignore[union-attr]
            tokens.append(out_row)
        mgeoms = [MeasureGeom(mgeoms[g[0]].id, mgeoms[g[0]].x0, mgeoms[g[-1]].x1, mgeoms[g[-1]].bar or "bar")
                  for g in groups]
        labels = []
        lab_gs = [g for g in sys_g if g.tag == f"{SVG}g" and _cls0(g) in ("label", "labelAbbr")]
        for st in staves:
            best = ""
            for lg in lab_gs:
                for t in lg.iter(f"{SVG}text"):
                    y = float(t.get("y") or 0)
                    if st.top - st.space <= y <= st.bottom + st.space:
                        best = _label_text(lg)
            labels.append(best)
        systems.append(SystemLabels(staves, mgeoms, tokens, labels))
    return Page(vb[2], vb[3], margin, systems)
