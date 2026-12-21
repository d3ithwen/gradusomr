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

import math
import re
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

from lxml import etree

from gradusomr.vocab import FIG_GAP, POS_MAX, POS_MIN, POS_WINDOW_MAX, syllable_tokens

SVG = "{http://www.w3.org/2000/svg}"
XLINK = "{http://www.w3.org/1999/xlink}href"
MEI = "{http://www.music-encoding.org/ns/mei}"
XMLID = "{http://www.w3.org/XML/1998/namespace}id"

# E269 is the two-sharps sign Verovio draws for MEI `ss` (E265 is a triple sharp)
ACC_GLYPH = {"E260": "f", "E261": "n", "E262": "s", "E263": "x", "E264": "ff", "E269": "ss"}
# E07A-E07C: the smaller clefs Verovio draws for a change inside the staff
CLEF_GLYPH = {"E050": ("G", ""), "E052": ("G", "v"), "E053": ("G", "^"), "E05C": ("C", ""),
              "E062": ("F", ""), "E064": ("F", "v"), "E065": ("F", "^"),
              "E07A": ("G", ""), "E07B": ("C", ""), "E07C": ("F", "")}
CLEF_OCTAVE = ("E07D", "E07E")                      # an 8 / 15 drawn under or over a clef
OTTAVA = {("8", "above"): "o.8va", ("8", "below"): "o.8vb"}
QUARTERS = {"long": Fraction(16), "breve": Fraction(8), "1": Fraction(4), "2": Fraction(2), "4": Fraction(1),
            "8": Fraction(1, 2), "16": Fraction(1, 4), "32": Fraction(1, 8), "64": Fraction(1, 16)}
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
MAX_PLACES = 8         # a column at most this many places into its note (an eighth into a whole note)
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
    # (measure, staff n) of the staves a cross-staff note leaves or lands on
    cross: set[tuple[str, str]] = field(default_factory=set)
    # when each event sounds and where each figure stands (`timeline`); an index
    # made by hand knows no times, and its figures then stand by x alone
    onset: dict[str, Fraction] = field(default_factory=dict)
    length: dict[str, Fraction] = field(default_factory=dict)
    harm_at: dict[str, Fraction] = field(default_factory=dict)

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
        cross: set[tuple[str, str]] = set()
        for m in root.iter(f"{MEI}measure"):
            for st in m.findall(f"{MEI}staff"):
                n = st.get("n")
                on = {(el.get("staff") or n).split(" ")[0] for el in st.iter(f"{MEI}note", f"{MEI}chord", f"{MEI}rest")}
                if on - {n}:                         # the staff it is written in and the one it is drawn on
                    cross |= {(m.get(XMLID) or "", x) for x in on | {n} if x}
        tl = timeline(root)
        return cls(by_id, tie_start, fermata, right, left, staff_n, cross, tl.onset, tl.length, tl.harm_at)


@dataclass
class Timeline:
    """When each event of a score sounds, in quarters from its measure's start."""
    onset: dict[str, Fraction]           # note, chord, rest, space id -> onset
    length: dict[str, Fraction]          # its sounding length (a grace note 0)
    harm_at: dict[str, Fraction]         # harm id -> where it stands (its startid's onset, or its tstamp)
    beat: dict[str, Fraction]            # measure id -> quarters in the meter's unit


def _quarters_of(el: Any) -> Fraction | None:
    d = el.get("dur")
    if d not in QUARTERS:
        return None
    q = add = QUARTERS[d]
    for _ in range(int(el.get("dots") or 0)):
        add /= 2
        q += add
    return q


def timeline(root: Any) -> Timeline:
    """Every event's onset and length, layer by layer through beams, tuplets
    (their num/numbase) and grace groups; a layer whose values cannot be read
    stops there (its later events have no time). A figure stands at its
    `startid`'s onset or at its `tstamp` in the meter's unit."""
    onset: dict[str, Fraction] = {}
    length: dict[str, Fraction] = {}
    beat: dict[str, Fraction] = {}
    unit: Fraction | None = None

    def layer(el: Any) -> None:
        t = Fraction(0)

        def walk(g: Any, ratio: Fraction, grace: bool) -> bool:
            nonlocal t
            for ch in g:
                if not isinstance(ch.tag, str):
                    continue
                tag = ch.tag[len(MEI):] if ch.tag.startswith(MEI) else ch.tag
                if tag in ("beam", "ligature", "bTrem"):
                    if not walk(ch, ratio, grace):
                        return False
                elif tag == "tuplet":
                    num, base = ch.get("num") or "", ch.get("numbase") or ""
                    r = Fraction(int(base), int(num)) if num.isdigit() and base.isdigit() and int(num) else Fraction(1)
                    if not walk(ch, ratio * r, grace):
                        return False
                elif tag == "graceGrp":
                    if not walk(ch, ratio, True):
                        return False
                elif tag in ("note", "chord", "rest", "space"):
                    q = _quarters_of(ch)
                    if q is None:
                        return False
                    g_note = grace or bool(ch.get("grace"))
                    q = Fraction(0) if g_note else q * ratio
                    ids = [ch.get(XMLID)] + ([m.get(XMLID) for m in ch.iter(f"{MEI}note")] if tag == "chord" else [])
                    for i in ids:
                        if i:
                            onset[i], length[i] = t, q
                    t += q
                elif tag == "mRest":
                    if ch.get(XMLID):
                        onset[ch.get(XMLID)] = Fraction(0)
                elif tag == "fTrem" or next(ch.iter(f"{MEI}note", f"{MEI}rest", f"{MEI}chord"), None) is not None:
                    return False                 # values not read here (an editorial choice, a tremolo)
            return True

        walk(el, Fraction(1), False)

    harms: list[tuple[Any, str]] = []
    mid = ""
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        tag = el.tag[len(MEI):] if el.tag.startswith(MEI) else el.tag
        if tag in ("scoreDef", "staffDef") and (el.get("meter.unit") or "").isdigit():
            unit = Fraction(4, int(el.get("meter.unit")))
        elif tag == "meterSig" and (el.get("unit") or "").isdigit():
            unit = Fraction(4, int(el.get("unit")))
        elif tag == "measure":
            mid = el.get(XMLID) or ""
            if unit is not None:
                beat[mid] = unit
        elif tag == "layer":
            layer(el)
        elif tag == "harm" and el.get(XMLID):
            harms.append((el, mid))
    harm_at: dict[str, Fraction] = {}
    for el, m in harms:
        start = (el.get("startid") or "").lstrip("#")
        if start:
            if start in onset:
                harm_at[el.get(XMLID)] = onset[start]
            continue
        try:
            ts = Fraction(el.get("tstamp") or "").limit_denominator(96)
        except (ValueError, ZeroDivisionError):
            continue
        if m in beat and ts >= 1:
            harm_at[el.get(XMLID)] = (ts - 1) * beat[m]
    return Timeline(onset, length, harm_at, beat)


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
        if c in CLEF_OCTAVE:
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
    at: Fraction | None = None     # where it stands in its measure, quarters (None: not known)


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
            for col in cols:
                col.at = mei.harm_at.get(g.get("id") or "")
        except Unsupported:
            out[n] = None
            continue
        if n in out and out[n] is None:
            continue
        out.setdefault(n, []).extend(cols)          # type: ignore[union-attr]
    return out


@dataclass
class Ottava:
    """An 8va / 8vb line over (under) a staff, as drawn: its x extent in SVG units."""
    x0: float
    x1: float
    mark: str | None               # o.8va / o.8vb; None: one the vocabulary cannot say (15ma)


def _xs(g: Any) -> list[float]:
    """Every x an element draws at: its glyphs, paths and polylines."""
    xs: list[float] = []
    for u in _uses(g):
        try:
            xs.append(_use_xy(u)[0])
        except Unsupported:
            pass
    for p in g.iter(f"{SVG}path"):
        nums = [float(v) for v in re.findall(r"-?[\d.]+", p.get("d") or "")]
        xs += nums[0::2]
    for p in g.iter(f"{SVG}polyline"):
        nums = [float(v) for v in re.findall(r"-?[\d.]+", p.get("points") or "")]
        xs += nums[0::2]
    return xs


def gap_tokens(q: Fraction) -> list[str]:
    """An invisible stretch of `q` quarters as `sp` values: plain values,
    largest first (dotted where one fits), a triplet remainder first as
    triplet values -- the one way each length is read."""
    table = [(Fraction(8), ["d.B"]), (Fraction(6), ["d.1", "dot"]), (Fraction(4), ["d.1"]),
             (Fraction(3), ["d.2", "dot"]), (Fraction(2), ["d.2"]), (Fraction(3, 2), ["d.4", "dot"]),
             (Fraction(1), ["d.4"]), (Fraction(3, 4), ["d.8", "dot"]), (Fraction(1, 2), ["d.8"]),
             (Fraction(3, 8), ["d.16", "dot"]), (Fraction(1, 4), ["d.16"]), (Fraction(1, 8), ["d.32"]),
             (Fraction(1, 16), ["d.64"])]

    def plain(x: Fraction) -> bool:
        return x.denominator & (x.denominator - 1) == 0

    def values(x: Fraction, tail: list[str]) -> list[str]:
        out: list[str] = []
        while x > 0:
            for v, toks in table:
                if v <= x:
                    out += ["sp", *toks, *tail]
                    x -= v
                    break
            else:
                raise Unsupported(f"space of {x} quarters")
        return out

    if q <= 0:
        return []
    if plain(q):
        return values(q, [])
    for unit in (Fraction(1, 3), Fraction(1, 6), Fraction(1, 12)):
        c = unit
        while c <= q:
            if plain(q - c) and plain(c * Fraction(3, 2)):
                return values(c * Fraction(3, 2), ["tup3"]) + values(q - c, [])
            c += unit
    raise Unsupported(f"space of {q} quarters")


class _Reader:
    """Walks one voice (layer) of one staff of one measure in document (= visual)
    order. Its reading is a list of items -- an event, a clef, a gap -- each with
    the x it stands at (None: not drawn), flattened by `out`."""

    def __init__(self, mei: MeiIndex, bottom: float, space: float, staff_n: str | None = None,
                 ottavas: list[Ottava] | None = None):
        self.mei, self.bottom, self.space = mei, bottom, space
        self.staff_n = staff_n
        self.ottavas = ottavas or []
        self.items: list[tuple[float | None, str, list[str]]] = []    # (x, kind, tokens)
        self.event_ids: dict[int, str] = {}   # item index -> the MEI id of the event drawn there
        self.ys: list[float] = []          # heads and rests drawn: how high this voice lies
        self.stems = 0                     # stems drawn up (+1) and down (-1)
        self.gap = Fraction(0)             # an invisible stretch not yet written (dropped at the end)

    @property
    def out(self) -> list[str]:
        return [t for _, _, toks in self.items for t in toks]

    def _x(self, g: Any) -> float | None:
        heads = [s for s in g.iter(f"{SVG}g") if _cls0(s) == "notehead"]
        us = [u for h in heads for u in _uses(h)] or _uses(g)
        return min(_use_xy(u)[0] for u in us) if us else None

    def put(self, g: Any, kind: str, toks: list[str]) -> None:
        """An event: the gap before it first, then its tokens at its x."""
        if self.gap:
            self.items.append((None, "sp", gap_tokens(self.gap)))
            self.gap = Fraction(0)
        if g.get("id"):
            self.event_ids[len(self.items)] = g.get("id")
        self.items.append((self._x(g), kind, toks))

    def _span(self, k: int) -> tuple[Fraction, Fraction] | None:
        """(onset, length) of the event at item `k`, when the score's timeline knows it."""
        i = self.event_ids.get(k)
        if i is None or i not in self.mei.onset or i not in self.mei.length:
            return None
        return self.mei.onset[i], self.mei.length[i]

    def _event_at(self, t: Fraction) -> int | None:
        """The item of the event sounding at time `t` (None: none known)."""
        for k in range(len(self.items) - 1, -1, -1):
            if self.items[k][1] not in ("note", "rest"):
                continue
            span = self._span(k)
            if span is not None and span[0] <= t < span[0] + span[1]:
                return k
        return None

    def place_figures(self, cols: list[FigColumn], top: float) -> None:
        """Each column after the event it stands at: the one sounding at its
        time where the score says, else the last event at or left of it (within
        FIG_TOL). A note's columns then take their places in it (`places`)."""
        tol = FIG_TOL * self.space
        per: dict[int, list[FigColumn]] = {}
        for col in sorted(cols, key=lambda c: c.x):
            if col.top < top - FIG_ABOVE * self.space or col.bottom > self.bottom + FIG_BELOW * self.space:
                raise Unsupported("figure outside the reading window")
            at = [k for k, (x, kind, _) in enumerate(self.items)
                  if x is not None and kind in ("note", "rest") and x <= col.x + tol]
            k = self._event_at(col.at) if col.at is not None else None
            if k is None:
                if not at:
                    raise Unsupported("figure before any note")
                k = at[-1]
            per.setdefault(k, []).append(col)
        for k, cs in per.items():
            self.items[k][2].extend(self.places(k, cs))

    def places(self, k: int, cols: list[FigColumn]) -> list[str]:
        """The columns of one event in succession, as text2music spreads them:
        n places dividing the note evenly, each a column or `fb._` (a place
        where no new figure begins) -- the fewest places that put every column
        where it stands: a 6/4 two quarters into a dotted half after its 5/3 is
        `fb 5/3 fb._ fb 6/4`, a 5/3 there alone `fb._ fb._ fb 5/3`. Columns
        whose times are not known stand in succession as printed."""
        span = self._span(k)
        if span is None or span[1] <= 0 or any(c.at is None for c in cols):
            return [t for c in cols for t in c.tokens]
        onset, length = span
        rel = [(c.at - onset) / length for c in cols]          # type: ignore[operator]
        if any(r < 0 or r >= 1 for r in rel):
            return [t for c in cols for t in c.tokens]
        if len(set(rel)) < len(rel):
            raise Unsupported("two figure columns at one time")
        n = 1
        for r in rel:
            n = n * r.denominator // math.gcd(n, r.denominator)
        if n > MAX_PLACES:
            raise Unsupported(f"a figure {n} places into its note")
        slot = {int(r * n): c for r, c in zip(rel, cols)}
        out: list[str] = []
        for j in range(n):
            out += slot[j].tokens if j in slot else [FIG_GAP]
        return out

    def mei_el(self, g: Any) -> Any:
        el = self.mei.by_id.get(g.get("id") or "")
        if el is None:
            raise Unsupported(f"no MEI for {_cls(g)} {g.get('id')}")
        return el

    def walk(self, g: Any, tup: str | None = None, grace: bool = False, ratio: Fraction = Fraction(1)) -> None:
        for ch in g:
            if ch.tag != f"{SVG}g":
                continue
            c = _cls0(ch)
            if c in ("layer", "beam", "beamSpan", "fTrem", "bTrem"):
                if c in ("fTrem", "bTrem"):
                    raise Unsupported("tremolo")
                self.walk(ch, tup, grace, ratio)
            elif c == "tuplet":
                el = self.mei_el(ch)
                n, nb = el.get("num"), el.get("numbase")
                r = Fraction(int(nb), int(n)) if (n or "").isdigit() and (nb or "").isdigit() and int(n) else Fraction(1)
                # only a number that is printed is read: an accompaniment's triplets carry
                # their 3 for a bar or two and then no more (`decode.bare_triplets`)
                shown = any(_cls0(x) == "tupletNum" and _uses(x) for x in ch if x.tag == f"{SVG}g")
                self.walk(ch, ("tup3" if n == "3" else "tup") if shown else None, grace, ratio * r)
            elif c == "graceGrp":
                self.walk(ch, tup, True, ratio)
            elif c == "note":
                self.note(ch, tup, grace)
            elif c == "chord":
                self.chord(ch, tup, grace)
            elif c == "rest":
                self.rest(ch, ratio, tup)
            elif c == "space":
                self.gap += self._quarters(self.mei_el(ch)) * ratio
            elif c == "mRest":
                self._y(ch)
                self.put(ch, "rest", ["r.bar"] + (["ferm"] if ch.get("id") in self.mei.fermata else []))
            elif c == "clef":
                if _uses(ch):
                    self.items.append((self._x(ch), "clef", [_clef_token(ch, self.bottom, self.space)]))
            elif c == "keySig":
                self.items.append((self._x(ch), "sign", [_key_token(ch)]))
            elif c in ("meterSig", "mensur"):
                if _uses(ch):
                    self.items.append((self._x(ch), "sign", [_time_token(ch)]))
            elif c in ("meterSigGrp",):
                self.walk(ch, tup, grace, ratio)
            elif c in ("multiRest", "mRpt", "mRpt2", "beatRpt", "halfmRpt", "multiRpt", "ligature",
                       "neume", "syllable", "tabGrp", "mSpace"):
                if c == "mSpace":
                    continue
                raise Unsupported(c)
            else:
                # dots, stems, articulations, verses, ... and anything else engraved
                # inside a layer we do not model (e.g. a bracket)
                continue

    # -- events
    def _y(self, g: Any) -> None:
        us = _uses(g)
        if us:
            self.ys.append(_use_xy(us[0])[1])

    def _stem(self, g: Any) -> None:
        """Count the stem `g` draws (its own, not a chord member's), up or down
        from its heads."""
        stem = next((s for s in g if s.tag == f"{SVG}g" and _cls0(s) == "stem"), None)
        heads = [_use_xy(u)[1] for h in g.iter(f"{SVG}g") if _cls0(h) == "notehead" for u in _uses(h)]
        if stem is None or not heads:
            return
        ys = [float(v) for p in stem.iter(f"{SVG}path") for v in re.findall(r"-?[\d.]+", p.get("d") or "")[1::2]]
        if not ys:
            return
        if min(ys) < min(heads) - self.space:
            self.stems += 1
        elif max(ys) > max(heads) + self.space:
            self.stems -= 1

    def _quarters(self, el: Any) -> Fraction:
        d = el.get("dur")
        if d not in QUARTERS:
            raise Unsupported(f"duration {d}")
        q = add = QUARTERS[d]
        for _ in range(int(el.get("dots") or 0)):
            add /= 2
            q += add
        return q

    def _head_pos(self, note_g: Any) -> int:
        p = self._head_pos_any(note_g)
        if p > POS_WINDOW_MAX:
            raise Unsupported(f"notehead at {p}, above the reading window")
        return p

    def _head_pos_any(self, note_g: Any) -> int:
        for sub in note_g:
            if sub.tag == f"{SVG}g" and _cls0(sub) == "notehead":
                us = _uses(sub)
                if us:
                    y = _use_xy(us[0])[1]
                    self.ys.append(y)
                    return _pos(y, self.bottom, self.space)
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

    def _own_staff(self, el: Any) -> None:
        n = (el.get("staff") or "").split(" ")[0]
        if n and self.staff_n and n != self.staff_n:
            raise Unsupported("a note drawn on another staff")

    def _ottava(self, g: Any) -> list[str]:
        x = self._x(g)
        if x is None:
            return []
        for o in self.ottavas:
            if o.x0 - 0.5 * self.space <= x <= o.x1:
                if o.mark is None:
                    raise Unsupported("an octave line the vocabulary cannot say")
                return [o.mark]
        return []

    def note(self, g: Any, tup: str | None, grace: bool) -> None:
        el = self.mei_el(g)
        self._own_staff(el)
        toks = ["grace"] if (grace or el.get("grace")) else []
        toks += self._accid(g, el) + [f"n.{self._head_pos(g)}"]
        toks += self._dur(el) + self._tail(g.get("id"), tup, el) + self._ottava(g) + self._lyric(el)
        self._stem(g)
        self.put(g, "note", toks)

    def chord(self, g: Any, tup: str | None, grace: bool) -> None:
        el = self.mei_el(g)
        self._own_staff(el)
        notes = [n for n in g if n.tag == f"{SVG}g" and _cls0(n) == "note"]
        if not notes:
            raise Unsupported("empty chord")
        heads = []
        for n in notes:
            nel = self.mei_el(n)
            self._own_staff(nel)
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
        toks += self._ottava(g)
        lyr = self._lyric(el)
        for h in heads:
            lyr = lyr or self._lyric(h[3])
        self._stem(g)
        self.put(g, "note", toks + lyr)

    def rest(self, g: Any, ratio: Fraction = Fraction(1), tup: str | None = None) -> None:
        el = self.mei_el(g)
        if el.get("visible") == "false":             # time passes, nothing is printed
            self.gap += self._quarters(el) * ratio
            return
        toks = ["r"] + self._dur(el) + ([tup] if tup else [])     # a rest in a triplet is one too (v4)
        if g.get("id") in self.mei.fermata:
            toks.append("ferm")
        self._y(g)
        self.put(g, "rest", toks)


LAYER_EVENTS = ("note", "rest", "chord", "mRest")


def _voices(readers: list[_Reader], space: float) -> list[str]:
    """Several voices of one staff joined by `lay`: the voice with its stems up
    first, then one without stems (whole notes, rests), then stems down; voices
    alike the higher first. A clef change belongs to the staff: wherever MEI
    keeps it, it is read in the first voice, before that voice's first event
    right of it."""
    if len(readers) == 1:
        return readers[0].out

    def order(r: _Reader) -> tuple[int, float]:
        return (0 if r.stems > 0 else 1 if r.stems == 0 else 2,
                sum(r.ys) / len(r.ys) if r.ys else float("inf"))

    readers = sorted(readers, key=order)
    top = readers[0]
    moved = [it for r in readers[1:] for it in r.items if it[1] == "clef"]
    for r in readers[1:]:
        r.items = [it for it in r.items if it[1] != "clef"]
    for x, _, toks in sorted(moved, key=lambda it: it[0] or 0.0):
        if any(kind == "clef" and t == toks and xx is not None and x is not None and abs(xx - x) < space
               for xx, kind, t in top.items):
            continue                                  # drawn for both voices at one place: one clef
        at = next((k for k, (xx, kind, _) in enumerate(top.items)
                   if kind in ("note", "rest") and xx is not None and x is not None and xx > x), len(top.items))
        while at > 0 and top.items[at - 1][1] == "sp":   # before the gap that leads up to that event
            at -= 1
        top.items.insert(at, (x, "clef", toks))
    out: list[str] = []
    for k, r in enumerate(readers):
        out += (["lay"] if k else []) + r.out
    return out


def _staff_tokens(staff_g: Any, mei: MeiIndex, bottom: float, space: float,
                  figures: list[FigColumn] | None = None, top: float | None = None,
                  staff_n: str | None = None, ottavas: list[Ottava] | None = None) -> list[str]:
    layers = [ch for ch in staff_g if ch.tag == f"{SVG}g" and _cls0(ch) == "layer"]
    sounding = [ly for ly in layers if any(_cls0(e) in LAYER_EVENTS for e in ly.iter(f"{SVG}g"))]
    head = _Reader(mei, bottom, space, staff_n, ottavas)
    readers: list[_Reader] = []

    def at(g: Any) -> float | None:
        xs = _xs(g)
        return min(xs) if xs else None

    for ch in staff_g:
        if ch.tag != f"{SVG}g":
            continue
        c = _cls0(ch)
        if c == "clef":
            if _uses(ch):
                head.items.append((at(ch), "clef", [_clef_token(ch, bottom, space)]))
        elif c == "keySig":
            head.items.append((at(ch), "sign", [_key_token(ch)]))
        elif c in ("meterSig", "mensur"):
            if _uses(ch):
                head.items.append((at(ch), "sign", [_time_token(ch)]))
        elif c == "meterSigGrp":
            for sub in ch:
                if sub.tag == f"{SVG}g" and _uses(sub):
                    head.items.append((at(sub), "sign", [_time_token(sub)]))
        elif c == "layer" and (ch in sounding or not sounding):
            r = _Reader(mei, bottom, space, staff_n, ottavas)
            r.walk(ch)
            if r.items:
                readers.append(r)
    if figures:
        if len(readers) > 1:
            raise Unsupported("figures on a staff of several voices")
        (readers[0] if readers else head).place_figures(figures, bottom - 4 * space if top is None else top)
    # a staff's own clef, key or time right of all the bar's notes is a courtesy
    # sign at the end of a line, for the next bar: read where it stands, last
    ends = [x for r in readers for x, kind, _ in r.items if x is not None and kind in ("note", "rest")]
    last = max(ends) if ends else None
    trail = [it for it in head.items if last is not None and it[0] is not None and it[0] > last]
    lead = [t for it in head.items if it not in trail for t in it[2]]
    return lead + (_voices(readers, space) if readers else []) + [t for it in trail for t in it[2]]


def _system_ottavas(sys_g: Any, mei: MeiIndex) -> dict[str, list[Ottava]]:
    """The 8va / 8vb lines drawn in a system, by staff n, each from its sign to
    the end of its line (Verovio draws a line running on into the next system
    again there)."""
    out: dict[str, list[Ottava]] = {}
    for g in sys_g.iter(f"{SVG}g"):
        if _cls0(g) != "octave":
            continue
        el = mei.by_id.get(g.get("id") or "")
        xs = _xs(g)
        if el is None or not xs:
            continue
        n = (el.get("staff") or "").split(" ")[0]
        mark = OTTAVA.get((el.get("dis") or "", el.get("dis.place") or "above"))
        out.setdefault(n, []).append(Ottava(min(xs), max(xs), mark))
    return out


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
        ottavas = _system_ottavas(sys_g, mei)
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
                    if (mg.get("id") or "", n) in mei.cross:
                        # a note drawn on the other staff of a piano staff: in neither
                        # staff's reading as printed, so the bar is not trained on
                        # (a song's voice above them is)
                        raise Unsupported("cross-staff notes")
                    toks: list[str] | None = _staff_tokens(sg, mei, ys[-1], (ys[-1] - ys[0]) / 4,
                                                           figs.get(n), ys[0], n, ottavas.get(n))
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
