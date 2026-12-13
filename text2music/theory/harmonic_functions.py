# Copied from Gradus (server/app/theory/harmonic_functions.py) by tools/vendor_gradus.py -- change it there, then copy again.
"""Function symbols read off Roman numerals (de la Motte's Funktionstheorie).

A Roman numeral in its key, with the chord that follows and the tone in the
bass, maps to a function symbol: I -> T, ii -> Sp, viio7 -> struck-through D
with v, V7/ii -> (D7), V/V -> DD, N6 -> sN. The symbols and the readings are
DATA (`functions/vocabulary.json`, each with its meaning and the dialect's
citation); this module only parses the numeral, looks the reading up and
applies the three context rules the file names (cadential six-four, double
dominant, applied target).

It is a READING of a Roman numeral, not an analyser: the harmony layer
(`harmony_hmm`, or an expert dataset's labels) decides the chord, this module
says what that chord is called in functions. A numeral with no reading in the
file carries no function (it is never guessed).

Pure: no database, no music21. Pitch classes are integers 0-11 (C = 0).
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

_VOCABULARY_PATH = Path(__file__).resolve().parent / "functions" / "vocabulary.json"

# Scale steps above the tonic, in semitones; minor is the NATURAL minor, with
# the leading-tone degrees raised by the numeral's quality (below).
MAJOR_SCALE: tuple[int, ...] = (0, 2, 4, 5, 7, 9, 11)
MINOR_SCALE: tuple[int, ...] = (0, 2, 3, 5, 7, 8, 10)

_NUMERALS: dict[str, int] = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7}
_ROMAN = re.compile(
    r"^(?P<acc>[b#]?)(?P<num>VII|VI|V|IV|III|II|I|vii|vi|v|iv|iii|ii|i)"
    r"(?P<qual>o|ø|\+|M)?(?P<fig>7|65|43|42|2|64|6|9)?$"
)
_AUG6 = re.compile(r"^(It|Fr|Ger)\d*$")
_NEAPOLITAN = re.compile(r"^N6?$")
# figure -> (inversion, chord has a seventh, chord has a ninth)
_FIGURES: dict[str, tuple[int, bool, bool]] = {
    "": (0, False, False), "6": (1, False, False), "64": (2, False, False),
    "7": (0, True, False), "65": (1, True, False), "43": (2, True, False),
    "42": (3, True, False), "2": (3, True, False), "9": (0, True, True),
}
# Augmented sixths and the Neapolitan as pitch classes above the tonic.
_SPECIAL_PCS: dict[str, tuple[int, ...]] = {
    "It": (8, 0, 6), "Fr": (8, 0, 2, 6), "Ger": (8, 0, 3, 6), "bII": (1, 5, 8),
}
_SUPERSCRIPT = str.maketrans("0123456789v", "⁰¹²³⁴⁵⁶⁷⁸⁹ᵛ")
_SUBSCRIPT = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
STROKE = "̸"  # combining long solidus overlay: the struck-through D


# --- the vocabulary -------------------------------------------------------------

@dataclass(frozen=True)
class Reading:
    """One row of the vocabulary: what a numeral is called as a function."""
    roman: str
    function: str
    stroke: bool = False
    added: str = ""
    root: str | None = None          # the function's root as a scale degree, when not the chord's
    inversion: int | None = None     # the row applies to this inversion only
    alternative: str | None = None   # the other reading the dialect allows


def _reading(row: dict[str, Any], where: str) -> Reading:
    roman, function = row.get("roman"), row.get("function")
    if not isinstance(roman, str) or not roman or not isinstance(function, str) or not function:
        raise ValueError(f"function vocabulary: a {where} row needs `roman` and `function`")
    inversion = row.get("inversion")
    return Reading(
        roman=roman, function=function, stroke=bool(row.get("stroke", False)),
        added=str(row.get("added") or ""), root=row.get("root"),
        inversion=int(inversion) if inversion is not None else None,
        alternative=row.get("alternative"),
    )


@dataclass(frozen=True)
class Vocabulary:
    dialect: str
    readings: dict[str, tuple[Reading, ...]]   # mode -> rows
    applied: tuple[Reading, ...]
    context: frozenset[str]


def load_vocabulary(path: Path = _VOCABULARY_PATH) -> Vocabulary:
    with path.open(encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError("function vocabulary: expected a JSON object")
    readings: dict[str, tuple[Reading, ...]] = {}
    for mode in ("major", "minor"):
        rows = (data.get("readings") or {}).get(mode)
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"function vocabulary: `readings.{mode}` must be a non-empty list")
        readings[mode] = tuple(_reading(r, mode) for r in rows)
        keys = [(r.roman, r.inversion) for r in readings[mode]]
        if len(keys) != len(set(keys)):
            raise ValueError(f"function vocabulary: duplicate reading in `readings.{mode}`")
    applied = tuple(_reading(r, "applied") for r in data.get("applied") or [])
    context = frozenset(str(c.get("id")) for c in data.get("context") or [])
    return Vocabulary(
        dialect=str((data.get("dialect") or {}).get("id") or ""),
        readings=readings, applied=applied, context=context,
    )


_VOCABULARY = load_vocabulary()


# --- the numeral ----------------------------------------------------------------

@dataclass(frozen=True)
class Numeral:
    """A parsed Roman numeral: `base` is the lookup name (no inversion
    figure), `root_pc` and `pcs` are absolute pitch classes in the key."""
    base: str
    triad: str
    inversion: int
    seventh: bool
    ninth: bool
    root_pc: int
    pcs: frozenset[int]
    degree: int | None
    figure_bass: int    # the pitch class the numeral's own figure puts in the bass


def tonic_pc(name: str) -> int | None:
    """'E-' (music21) / 'Eb' / 'F#' -> pitch class; None when unreadable."""
    n = name.strip()
    if not n or n[0].upper() not in "CDEFGAB":
        return None
    pc = MAJOR_SCALE["CDEFGAB".index(n[0].upper())]
    for ch in n[1:]:
        if ch in "b-":
            pc -= 1
        elif ch == "#":
            pc += 1
        else:
            return None
    return pc % 12


def _scale(mode: str) -> tuple[int, ...]:
    return MINOR_SCALE if mode == "minor" else MAJOR_SCALE


def parse_numeral(roman: str, tonic: int, mode: str) -> Numeral | None:
    """Read a numeral (the analyser's vocabulary, music21's spelling, or a
    DCML label already stripped of its changes) in a key. None when it is not
    a single numeral this module reads (a double applied chord, a Swiss
    sixth, junk)."""
    r = roman.strip()
    if r == "Cad64":
        return Numeral("Cad64", "Cad64", 2, False, False, tonic,
                       frozenset({(tonic + 7) % 12, tonic, (tonic + (3 if mode == "minor" else 4)) % 12}), 1,
                       (tonic + 7) % 12)
    aug = _AUG6.match(r)
    if aug:
        # The augmented sixths stand over the lowered sixth degree (the first
        # tone of their set): their figure names no other position.
        name = aug.group(1)
        pcs = frozenset((tonic + i) % 12 for i in _SPECIAL_PCS[name])
        return Numeral(name, name, 0, name != "It", False, (tonic + 2) % 12, pcs, None,
                       (tonic + _SPECIAL_PCS[name][0]) % 12)
    if _NEAPOLITAN.match(r):
        r = "bII6" if r == "N6" else "bII"
    m = _ROMAN.match(r)
    if not m:
        return None
    acc, num, qual, fig = m.group("acc"), m.group("num"), m.group("qual") or "", m.group("fig") or ""
    inversion, seventh, ninth = _FIGURES[fig]
    degree = _NUMERALS[num.lower()]
    upper = num.isupper()
    step = _scale(mode)[degree - 1] + (-1 if acc == "b" else 1 if acc == "#" else 0)
    # A lower-case numeral on the sixth or seventh degree of a minor key is
    # built on the RAISED degree (the leading-tone chords), as music21 reads
    # it; DCML writes the same chords with a `#` (its minor numerals count
    # from the natural minor). Both are one chord, named without the `#`.
    if mode == "minor" and not upper and degree in (6, 7):
        if not acc:
            step += 1
        elif acc == "#":
            acc = ""
    root = (tonic + step) % 12
    third = 4 if upper or qual == "+" else 3
    fifth = 6 if qual in ("o", "ø") else 8 if qual == "+" else 7
    tones = [0, third, fifth]
    if seventh:
        if qual == "o":
            tones.append(9)
        elif qual == "ø":
            tones.append(10)
        elif qual == "M":
            tones.append(11)
        else:   # the diatonic seventh above the root
            scale = _scale(mode)
            tones.append((scale[(degree + 5) % 7] - scale[degree - 1]) % 12)
    if ninth:
        tones.append(2)
    marker = qual if qual in ("o", "ø", "+") else ""
    triad = f"{acc}{num}{marker}"
    base = triad + ("9" if ninth else "7" if seventh else "")
    return Numeral(base, triad, inversion, seventh, ninth, root,
                   frozenset((root + t) % 12 for t in tones), degree,
                   (root + tones[min(inversion, len(tones) - 1)]) % 12)


def dcml_roman(symbol: str) -> str:
    """A DCML chord label as a numeral this module reads: the cadential
    six-four `V(64)` (`V(b64)` in minor) becomes `Cad64`; every other
    parenthesised change is dropped; `%` (half-diminished) is `ø`; the
    major-seventh `M7` stays."""
    s = symbol.strip()
    if re.match(r"^V\([b#]?6[b#]?4\)$", s):   # V(64), and V(b64) in minor
        return "Cad64"
    return re.sub(r"\([^)]*\)", "", s).replace("%", "ø")


# --- the function ---------------------------------------------------------------

@dataclass(frozen=True)
class FunctionLabel:
    symbol: str                 # the letters: T, Sp, tG, DD, sN …
    stroke: bool                # struck-through (verkürzt): on the first D
    added: str                  # above the symbol: 7, v, 9, 6, 64
    bass: str                   # below: the chord tone in the bass (3, 5, 5>, 7, 9); "" = the root
    applied: bool               # in parentheses: belongs to the next chord
    target: str | None          # the applied chord's elided target, in brackets
    alternative: str | None     # the reading the dialect also allows (Tp | Sg)
    reading: str                # the rule that read it, e.g. "major:vi", "applied:V7"

    @property
    def head(self) -> str:
        """The symbol with its stroke (a combining overlay on the first letter)."""
        if self.stroke and self.symbol:
            return self.symbol[0] + STROKE + self.symbol[1:]
        return self.symbol

    @property
    def text(self) -> str:
        """One-line rendering: (D⁷)[Sp], D̸ᵛ, S⁶, T₃."""
        core = self.head + self.added.translate(_SUPERSCRIPT) + self.bass.translate(_SUBSCRIPT)
        if self.applied:
            core = f"({core})"
        return core + (f"[{self.target}]" if self.target else "")

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol, "stroke": self.stroke, "added": self.added,
            "bass": self.bass, "applied": self.applied, "target": self.target,
            "alternative": self.alternative, "reading": self.reading, "text": self.text,
        }


@dataclass(frozen=True)
class ChordContext:
    """One chord to read: its numeral, its key, and the pitch class sounding
    lowest at its onset (None when unknown). `trust_figure`: the numeral's
    own figure names the bass (an expert's label — a V65 means the third is
    the bass, whatever note happens to sound lowest at the label's onset);
    otherwise the sounding bass decides (the analyser names the position its
    beat's lowest note sounds since harmony_hmm 1.2.0 — root position for
    every position before — and the bass at the onset is what is heard)."""
    roman: str
    tonic: int
    mode: str
    bass_pc: int | None
    trust_figure: bool = False


def _lookup(rows: Sequence[Reading], n: Numeral) -> tuple[Reading, str] | None:
    """The row for a numeral: its exact base at its inversion, its base, then
    its triad with the seventh / ninth added above. Returns (row, added)."""
    for r in rows:
        if r.roman == n.base and r.inversion == n.inversion:
            return r, r.added
    for r in rows:
        if r.roman == n.base and r.inversion is None:
            return r, r.added
    if n.base != n.triad:
        for r in rows:
            if r.roman == n.triad and r.inversion is None:
                return r, r.added or ("9" if n.ninth else "7")
    # An augmented numeral with no row of its own (DCML's V+, V+7) is its
    # plain numeral with the raised fifth written above: D⁷⁵<.
    if "+" in n.triad:
        plain = replace(n, base=n.base.replace("+", ""), triad=n.triad.replace("+", ""))
        found = _lookup(rows, plain)
        if found is not None:
            return found[0], found[1] + "5<"
    return None


def _degree_pc(degree: str, tonic: int, mode: str) -> int:
    d = int(degree.lstrip("b#"))
    shift = -1 if degree.startswith("b") else 1 if degree.startswith("#") else 0
    return (tonic + _scale(mode)[d - 1] + shift) % 12


def bass_number(root: int, bass_pc: int | None, pcs: frozenset[int], sixth: bool) -> str:
    """The chord tone in the bass, counted from the function's root. "" for
    the root itself, for an unknown bass, or for a bass that is not a tone of
    the chord (a passing bass is not the chord's bass tone). `sixth`: the
    function carries a sixth (S6, sN), so 8 or 9 semitones up is that sixth,
    not an altered fifth or a diminished seventh."""
    if bass_pc is None or bass_pc not in pcs:
        return ""
    iv = (bass_pc - root) % 12
    if iv == 0:
        return ""
    if iv in (1, 2):
        return "9"
    if iv in (3, 4):
        return "3"
    if iv == 6:
        return "5>"
    if iv == 7:
        return "5"
    if iv == 8:
        return "6" if sixth else "5<"
    if iv == 9:
        return "6" if sixth else "7"
    return "7"


def _has_sixth(function: str, added: str) -> bool:
    """A sixth above the root: an added 6, or the Neapolitan (the minor
    subdominant with the minor sixth in place of its fifth)."""
    return "6" in added or function.endswith("N")


def _sounding_inversion(n: Numeral, bass_pc: int | None) -> Numeral:
    """The inversion the BASS sounds, where it sounds a tone of the chord:
    rows derived before harmony_hmm 1.2.0 name root-position numerals (V7) for
    chords heard in any position, so the label's own figure is only the
    fallback."""
    if bass_pc is None or bass_pc not in n.pcs or n.base in _SPECIAL_PCS or n.base == "Cad64":
        return n
    iv = (bass_pc - n.root_pc) % 12
    inversion = 0 if iv == 0 else 1 if iv in (3, 4) else 2 if iv in (6, 7, 8) else 3 if iv in (9, 10, 11) else n.inversion
    return replace(n, inversion=inversion)


def _split_applied(roman: str) -> tuple[str, str] | None:
    head, sep, target = roman.partition("/")
    if not sep:
        return None
    if "/" in target:
        return None
    return head, target


def _read_one(c: ChordContext, nxt: ChordContext | None, vocab: Vocabulary) -> FunctionLabel | None:
    rows = vocab.readings.get(c.mode)
    if rows is None:
        return None
    split = _split_applied(c.roman.strip())
    if split is not None:
        return _read_applied(c, split, nxt, vocab)
    parsed = parse_numeral(c.roman, c.tonic, c.mode)
    if parsed is None:
        return None
    n = _sounding_inversion(parsed, c.bass_pc)
    found = _lookup(rows, n)
    if found is None:
        return None
    row, added = found
    reading = f"{c.mode}:{row.roman}"
    dominant = (c.tonic + 7) % 12
    # Cadential six-four: the tonic over the dominant's bass, resolving to
    # the dominant on the same bass, is the dominant with 6-4 suspended.
    if (
        "cadential_six_four" in vocab.context and row.function in ("T", "t")
        and not n.seventh and c.bass_pc == dominant and nxt is not None
        and nxt.bass_pc == dominant and nxt.tonic == c.tonic and nxt.mode == c.mode
    ):
        nn = parse_numeral(nxt.roman, nxt.tonic, nxt.mode) if "/" not in nxt.roman else None
        nf = _lookup(rows, nn) if nn is not None else None
        cad = next((r for r in rows if r.roman == "Cad64"), None)
        if nf is not None and nf[0].function == "D" and not nf[0].stroke and cad is not None:
            return FunctionLabel(cad.function, cad.stroke, cad.added, "", False, None, None,
                                 f"{c.mode}:Cad64 (cadential_six_four)")
    root = _degree_pc(row.root, c.tonic, c.mode) if row.root else n.root_pc
    return FunctionLabel(
        symbol=row.function, stroke=row.stroke, added=added,
        bass=bass_number(root, c.bass_pc, n.pcs, _has_sixth(row.function, added)),
        applied=False, target=None, alternative=row.alternative, reading=reading,
    )


def _read_applied(
    c: ChordContext, split: tuple[str, str], nxt: ChordContext | None, vocab: Vocabulary,
) -> FunctionLabel | None:
    head, target = split
    t = parse_numeral(target, c.tonic, c.mode)
    if t is None or t.seventh:
        return None
    local_mode = "major" if t.triad.lstrip("b#")[:1].isupper() else "minor"
    parsed = parse_numeral(head, t.root_pc, local_mode)
    if parsed is None:
        return None
    x = _sounding_inversion(parsed, c.bass_pc)
    found = _lookup(vocab.applied, x)
    reading = f"applied:{found[0].roman}" if found else None
    if found is None:   # any other applied chord: its reading in the target's key
        found = _lookup(vocab.readings[local_mode], x)
        reading = f"applied:{local_mode}:{found[0].roman}" if found else None
    if found is None or reading is None:
        return None
    row, added = found
    root = (t.root_pc + 7) % 12 if row.function == "D" else x.root_pc
    bass = bass_number(root, c.bass_pc, x.pcs, _has_sixth(row.function, added))
    # The dominant of the dominant is a function of the key: DD, no brackets.
    if (
        "double_dominant" in vocab.context and row.function == "D"
        and t.triad == "V"
    ):
        return FunctionLabel("DD", row.stroke, added, bass, False, None, None, f"{reading} (double_dominant)")
    elided: str | None = None
    if "applied_target" in vocab.context:
        follows = False
        if nxt is not None and nxt.tonic == c.tonic and nxt.mode == c.mode:
            nn = parse_numeral(nxt.roman.split("/")[0], nxt.tonic, nxt.mode) if "/" not in nxt.roman else None
            follows = nn is not None and nn.root_pc == t.root_pc
        if not follows:
            tf = _lookup(vocab.readings[c.mode], t)
            elided = tf[0].function if tf else None
    return FunctionLabel(row.function, row.stroke, added, bass, True, elided, None, reading)


def _figure_bass(c: ChordContext) -> int | None:
    """The bass the numeral's figure names (an applied chord's in its
    target's key); None when the numeral does not parse."""
    split = _split_applied(c.roman.strip())
    if split is None:
        n = parse_numeral(c.roman, c.tonic, c.mode)
        return n.figure_bass if n is not None else None
    t = parse_numeral(split[1], c.tonic, c.mode)
    if t is None:
        return None
    local_mode = "major" if t.triad.lstrip("b#")[:1].isupper() else "minor"
    x = parse_numeral(split[0], t.root_pc, local_mode)
    return x.figure_bass if x is not None else None


def read_functions(chords: Sequence[ChordContext], vocab: Vocabulary | None = None) -> list[FunctionLabel | None]:
    """Each chord's function, in order (the next chord is context: the
    cadential six-four and an applied chord's target read it)."""
    v = vocab or _VOCABULARY
    chords = [replace(c, bass_pc=_figure_bass(c)) if c.trust_figure else c for c in chords]
    return [
        _read_one(c, chords[i + 1] if i + 1 < len(chords) else None, v)
        for i, c in enumerate(chords)
    ]


def bass_pcs_at(notes: Iterable[tuple[int, int, int]], onsets: Iterable[int]) -> dict[int, int]:
    """The pitch class sounding lowest at each onset, from (onset, duration,
    midi) notes: a note sounds from its onset until onset + duration (a note
    without a duration only at its onset). One sweep over notes sorted by
    onset; onsets with nothing sounding are absent."""
    ordered = sorted(notes)
    out: dict[int, int] = {}
    active: list[tuple[int, int, int]] = []
    i = 0
    for t in sorted(set(onsets)):
        while i < len(ordered) and ordered[i][0] <= t:
            active.append(ordered[i])
            i += 1
        active = [a for a in active if a[0] + a[1] > t or a[0] == t]
        if active:
            out[t] = min(a[2] for a in active) % 12
    return out
