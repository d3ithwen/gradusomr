# Copied from Gradus (server/app/theory/label_line.py) by tools/vendor_gradus.py -- change it there, then copy again.
"""The label line: a chord named under the bass, read as a chord (0.62.0).

text2music's `>>` line (app/music/text2music.py) names the chord over each
bass event, either as a FUNCTION SYMBOL after de la Motte or as a ROMAN
NUMERAL. This module reads such a label in a key as the chord it names (the
pitch classes it may sound, the ones it must sound, the tone in its bass) and
checks it against the notes it stands under. It is the inverse of
app.theory.harmonic_functions, which reads a chord's numeral AS a function;
the symbols are the vocabulary that module reads (`functions/vocabulary.json`,
de la Motte 1976).

Function symbols, typed in ASCII:

    T S D  t s d        the main functions; the case is the chord's quality
    Tp Sp Dp  tP sP dP  the Parallele: a minor third below a major chord,
                        above a minor one (the case of p is the chord's own)
    Tg Sg Dg  tG sG dG  the Gegenklang: a major third above a major chord,
                        below a minor one
    DD                  the dominant of the dominant
    sN                  the Neapolitan: s with the minor sixth for its fifth
    D/7  D/v  D/9       struck through (verkürzt): the root left out
    D7 D9 Dv S6 D64     tones above the symbol, counted from its root
                        (`^7` with a caret reads the same)
    D64-53  D4-3        a suspension and its resolution over one bass note
    s_3 D7_5 DD7_5>     the tone in the bass, counted from the root; < raises
                        and > lowers it (in the chord as well)
    (D7)  (D7)[Sp]      applied: the dominant of the chord that follows, or
                        of the one in brackets when that one does not follow

Neo-Riemannian labels (0.16.0 of text2music, the Tonnetz chapter): a triad
in Lewin's notation, `C+ eb- F#+ g#-` (upper case with + a major triad,
lower case with - a minor one) names the chord itself, whatever the key; a
WORD, `~R ~LP ~PLR ~(PL)^3 ~N`, names the chord its path leads to from the
chord labelled before it, read in the order of application (LP = L, then P;
app.theory.tonnetz). The `~` keeps a word apart from the function letters
(S is the subdominant, not the Slide). A neo-Riemannian chord may stand
over any of its tones: the Tonnetz names pitch classes, not an inversion.

Roman numerals are what app.theory.harmonic_functions.parse_numeral reads —
`I ii6 V65 viio7 bVI N6 It6 Ger65 Fr43 Cad64`, an applied chord `V7/V`, `%`
for ø — and a suspension over a root-position numeral (`V64-53`, `V4-3`).
Without a figure a numeral stands in root position, as without a bass number
a function has its root in the bass.

How the numbers are read (the tones the check asks for): the third and the
fifth are the chord's own (major or minor by the symbol's case, a perfect
fifth); the fifth may be left out unless it is named or altered, or the root
is struck. A 7, a 9 and a v name the dominant seventh, the major and the minor
ninth above a dominant (D, DD, an applied D) and bring the seventh with them;
above any other function the seventh and the ninth are the key's own (the
major scale above an upper-case T or S, the natural minor above a lower-case
t or s, the key's own scale above D or d). A 6 above S or s is the major
sixth (the sixte ajoutée, as the vocabulary reads ii6/5, iio and iiø7); above
any other function the key's own. A 4 is the perfect fourth and stands for
the third unless a 3 is named too; 6 with 4 stand for the fifth and the
third. A suspension `a-b` pairs each tone above the bass with the tone it
resolves to: the first chord holds the a-tones where the second holds the
b-tones.

Pure: no database, no music21. Pitch classes are integers 0-11 (C = 0).
"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import ClassVar
from xml.sax.saxutils import escape

from text2music.theory import tonnetz
from text2music.theory.harmonic_functions import MAJOR_SCALE, MINOR_SCALE, STROKE, parse_numeral
from text2music.theory.spelling import TONIC_LOF

KIND_FUNCTION = "function"
KIND_ROMAN = "roman"
#: A triad in Lewin's notation or a P, L, R word (the Tonnetz chapter).
KIND_NR = "nr"

#: What a tone of a chord is called, by its number above the root.
ROLES: dict[str, str] = {
    "1": "root", "3": "third", "5": "fifth", "7": "seventh", "9": "ninth", "6": "sixth", "4": "fourth",
}

_SUPERSCRIPT = str.maketrans("0123456789v-", "⁰¹²³⁴⁵⁶⁷⁸⁹ᵛ⁻")
_SUBSCRIPT = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")

_FUNCTION_RE = re.compile(
    r"^(?P<open>\()?"
    r"(?P<head>DD|sN|[TSDtsd][pPgG]?)"
    r"(?P<stroke>/)?"
    r"\^?(?P<above>(?:[2-9v][<>]?)*)"
    r"(?:-(?P<to>(?:[2-9][<>]?)+))?"
    r"(?:_(?P<below>[1-9][<>]?))?"
    r"(?P<close>\))?"
    r"(?:\[(?P<target>[^\[\]]+)\])?$"
)
_TONE_RE = re.compile(r"[2-9v][<>]?")
_ROMAN_START_RE = re.compile(r"^(?:[b#]?(?:VII|VI|V|IV|III|II|I|vii|vi|v|iv|iii|ii|i)|It|Fr|Ger|N|Cad64)")
_ROMAN_SUSPENSION_RE = re.compile(r"^(?P<left>.+?)-(?P<to>[2-9]+)$")
_KEY_TOKEN_RE = re.compile(r"^([A-Ga-g])(#|b)?:$")
_UPPER_NUMERAL_RE = re.compile(r"^[b#]?(?:VII|VI|V|IV|III|II|I)")
_FIGURE_SUFFIX_RE = re.compile(r"(65|43|42|64|2|6|7|9)$")
_NR_CHORD_RE = re.compile(r"^([A-Ga-g])(##|#|bb|b)?([+-])$")


class LabelError(ValueError):
    """A label that cannot be read, or one the notes under it do not sound —
    worded for the person typing (the caller adds where it stands)."""


# --- reading a token ---------------------------------------------------------------
@dataclass(frozen=True)
class FunctionSymbol:
    """A function symbol as typed: the head (T, Sp, tG, DD, sN …), struck or
    not, the tones above it in order (a suspension's held tones), the tones
    a suspension resolves to, the tone in the bass, applied (in parentheses)
    with an elided target in brackets."""
    text: str
    head: str
    stroke: bool = False
    above: tuple[str, ...] = ()
    resolution: tuple[str, ...] = ()
    below: str = ""
    applied: bool = False
    target: FunctionSymbol | None = None

    kind: ClassVar[str] = KIND_FUNCTION

    def written(self, below: str | None = None) -> str:
        """The symbol written out again (with another bass tone)."""
        b = self.below if below is None else below
        above = "".join(self.above) + (f"-{''.join(self.resolution)}" if self.resolution else "")
        core = f"{self.head}{'/' if self.stroke else ''}{above}{f'_{b}' if b else ''}"
        if self.applied:
            core = f"({core})"
        return core + (f"[{self.target.text}]" if self.target else "")


@dataclass(frozen=True)
class RomanLabel:
    """A Roman numeral as typed (`ø` for `%`), with a suspension over it."""
    text: str
    numeral: str
    suspension: tuple[str, ...] = ()
    resolution: tuple[str, ...] = ()

    kind: ClassVar[str] = KIND_ROMAN


@dataclass(frozen=True)
class TriadName:
    """A triad named in Lewin's notation (`C+`, `eb-`): the chord itself,
    whatever the key (app.theory.tonnetz), its root spelled on the line of
    fifths."""
    text: str
    root_pc: int
    major: bool
    lof: int

    kind: ClassVar[str] = KIND_NR


@dataclass(frozen=True)
class TransformWord:
    """A chord named by its path from the chord labelled before it (`~R`,
    `~LP`): the word's primitives in the order of application."""
    text: str
    word: tuple[str, ...]

    kind: ClassVar[str] = KIND_NR


Label = FunctionSymbol | RomanLabel | TriadName | TransformWord


def key_token(token: str) -> tuple[str, str] | None:
    """`G:` / `e:` / `Bb:` / `f#:` — the key the labels after it are read in
    (upper case major, lower case minor, the numeral convention); None for
    any other token. A tonic the platform cannot spell is refused."""
    m = _KEY_TOKEN_RE.match(token)
    if m is None:
        return None
    tonic = m.group(1).upper() + (m.group(2) or "")
    if tonic not in TONIC_LOF:
        raise LabelError(f"{token!r} — the key {tonic} has no signature here")
    return tonic, "major" if m.group(1).isupper() else "minor"


def read_label(token: str) -> Label:
    """A label token as a function symbol or a Roman numeral; LabelError when
    it is neither."""
    nr = _NR_CHORD_RE.match(token)
    if nr is not None:
        letter, sign = nr.group(1), nr.group(3)
        if letter.isupper() != (sign == "+"):
            right = (letter.upper() + (nr.group(2) or "") + "+") if sign == "+" else (letter.lower() + (nr.group(2) or "") + "-")
            raise LabelError(
                f"{token!r} — in Lewin's notation a major triad is upper case with +, a minor one "
                f"lower case with -: write {right}"
            )
        spelled = tonnetz.parse_triad(token)
        return TriadName(text=token, root_pc=spelled.triad.root, major=spelled.triad.major, lof=spelled.lof)
    if token.startswith("~"):
        try:
            word = tonnetz.parse_word(token)
        except ValueError:
            word = ()
        if not word:
            raise LabelError(
                f"cannot read the word {token!r} — after ~ the letters P, L, R (and N, S, H) or a "
                f"named transformation (MED, DOM, Quintschritt), read left to right: ~R, ~LP, "
                f"~(PL)^3, ~MED"
            )
        return TransformWord(text=token, word=word)
    text = token.replace("D" + STROKE, "D/").replace("%", "ø")
    if text[:1] in tuple("TSDtsd("):
        return _read_function(text, token)
    if _ROMAN_START_RE.match(text):
        return _read_roman(text)
    raise LabelError(
        f"cannot read {token!r} — a label is a function (T, Sp, D7, D/7_3, s_3, (D7)[Sp], D64-53), "
        f"a Roman numeral (I, ii6, V65, V7/V, Ger65), a triad in Lewin's notation (C+, eb-) "
        f"or a word from the chord before (~R, ~LP)"
    )


def _read_function(text: str, token: str) -> FunctionSymbol:
    m = _FUNCTION_RE.match(text)
    if m is None:
        raise LabelError(
            f"cannot read the function {token!r} — the symbol, a stroke / for the shortened "
            f"dominant, the tones above (7, 9, v, 6, 64), a suspension (64-53), the bass tone "
            f"after _ (_3), parentheses for an applied chord: D/7_3, (D7)[Sp]"
        )
    head = m.group("head")
    if len(head) == 2 and head not in ("DD", "sN"):
        main, rel = head[0], head[1]
        if main.isupper() != rel.islower():
            right = main + (rel.lower() if main.isupper() else rel.upper())
            raise LabelError(
                f"{token!r} — the relative or counter-chord of a {'major' if main.isupper() else 'minor'} "
                f"chord is {'minor' if main.isupper() else 'major'}: write {right}"
            )
    if bool(m.group("open")) != bool(m.group("close")):
        raise LabelError(f"{token!r} — an applied chord stands in parentheses on both sides: (D7)")
    stroke = bool(m.group("stroke"))
    if stroke and head not in ("D", "DD"):
        raise LabelError(f"{token!r} — only a dominant is struck through (D/7, DD/v)")
    above = tuple(_TONE_RE.findall(m.group("above") or ""))
    resolution = tuple(_TONE_RE.findall(m.group("to") or ""))
    if resolution and len(resolution) != len(above):
        raise LabelError(f"{token!r} — a suspension pairs each tone with the tone it resolves to: 64-53, 4-3")
    if stroke and not above:
        raise LabelError(f"{token!r} — a struck-through dominant names its seventh or ninth: D/7, D/v, D/9")
    target: FunctionSymbol | None = None
    if m.group("target"):
        if not m.group("open"):
            raise LabelError(f"{token!r} — a target in brackets follows an applied chord: (D7)[Sp]")
        target = _read_function(m.group("target"), m.group("target"))
        if target.applied:
            raise LabelError(f"{token!r} — the target in brackets is a function of the key, not applied")
    return FunctionSymbol(
        text=token, head=head, stroke=stroke, above=above, resolution=resolution,
        below=m.group("below") or "", applied=bool(m.group("open")), target=target,
    )


def _read_roman(text: str) -> RomanLabel:
    numeral = text
    suspension: tuple[str, ...] = ()
    resolution: tuple[str, ...] = ()
    sm = _ROMAN_SUSPENSION_RE.match(text)
    if sm is not None:
        left, to = sm.group("left"), sm.group("to")
        if len(left) <= len(to) or not left[-len(to):].isdigit():
            raise LabelError(f"{text!r} — a suspension pairs each tone with the tone it resolves to: V64-53, V4-3")
        numeral = left[: -len(to)]
        suspension, resolution = tuple(left[-len(to):]), tuple(to)
    head = numeral.split("/")[0]
    if parse_numeral(head, 0, "major") is None:
        raise LabelError(f"cannot read the numeral {text!r}")
    if suspension and (_FIGURE_SUFFIX_RE.search(head) or head.startswith(("It", "Fr", "Ger", "Cad", "N"))):
        raise LabelError(f"{text!r} — a suspension stands over a root-position numeral: V64-53")
    return RomanLabel(text=text, numeral=numeral, suspension=suspension, resolution=resolution)


# --- the chord a label names -----------------------------------------------------------
@dataclass(frozen=True)
class ChordSlice:
    """One chord a label names (a suspension names two): every pitch class it
    may sound, the ones it must sound, and what each is called."""
    pcs: frozenset[int]
    required: frozenset[int]
    roles: tuple[tuple[int, str], ...]

    def role(self, pc: int) -> str:
        return next((r for p, r in self.roles if p == pc), "")


@dataclass(frozen=True)
class LabelChord:
    """What a label names in a key: its chord(s) — two for a suspension, the
    held one first — the pitch class in its bass, the chord's root and
    quality (an applied chord before it points here), and the label as it
    would be written with each other chord tone in the bass."""
    label: Label
    tonic: int
    mode: str
    root_pc: int
    major: bool
    bass_pc: int
    slices: tuple[ChordSlice, ...]
    rewritten: tuple[tuple[int, str], ...] = ()


def scale_of(tonic: int, mode: str) -> tuple[int, ...]:
    """The key's scale as pitch classes (minor: the natural minor)."""
    return tuple((tonic + s) % 12 for s in (MINOR_SCALE if mode == "minor" else MAJOR_SCALE))


def _diatonic(root: int, number: int, scale: Sequence[int], fallback: int) -> int:
    """The tone `number` steps above `root` in `scale` (a ninth is the
    second); `fallback` semitones above when the root is no tone of it."""
    if root not in scale:
        return (root + fallback) % 12
    return scale[(list(scale).index(root) + (number - 1)) % 7]


@dataclass(frozen=True)
class _Frame:
    """How the numbers above a root are read for one chord."""
    root: int
    major: bool
    scale: tuple[int, ...]      # the scale its diatonic tones come from
    dominant: bool = False      # D, DD, an applied D: 7, 9 and v fixed
    sixte: bool = False         # S or s: the 6 is the major sixth
    neapolitan: bool = False    # sN: the 6 is the minor sixth
    own: tuple[tuple[str, int], ...] = ()   # a numeral's own 3 5 7, read first

    def tone(self, name: str) -> int:
        digit, alt = name[0], name[1:]
        shift = 1 if alt == "<" else -1 if alt == ">" else 0
        own = dict(self.own)
        if digit in own:
            return (own[digit] + shift) % 12
        if digit in "18":
            iv = 0
        elif digit == "3":
            iv = 4 if self.major else 3
        elif digit == "5":
            iv = 7
        elif digit == "4":
            iv = 5
        elif digit == "v":
            iv = 1
        elif digit in "92":
            iv = 2 if self.dominant else (_diatonic(self.root, 2, self.scale, 2) - self.root) % 12
        elif digit == "7":
            iv = 10 if self.dominant else (_diatonic(self.root, 7, self.scale, 10) - self.root) % 12
        elif self.neapolitan:
            iv = 8
        elif self.sixte:
            iv = 9
        else:   # a 6 above any other chord: the key's own
            iv = (_diatonic(self.root, 6, self.scale, 9) - self.root) % 12
        return (self.root + iv + shift) % 12


def _function_frame(head: str, tonic: int, mode: str) -> tuple[_Frame, int, bool]:
    """(frame, the chord's own root, major) of a function head in a key."""
    major_scale, minor_scale = scale_of(tonic, "major"), scale_of(tonic, "minor")
    if head == "DD":
        root = (tonic + 2) % 12
        return _Frame(root, True, major_scale, dominant=True), root, True
    if head == "sN":
        root = (tonic + 5) % 12
        return _Frame(root, False, minor_scale, neapolitan=True), (tonic + 1) % 12, True
    main = head[0]
    root = (tonic + {"T": 0, "S": 5, "D": 7}[main.upper()]) % 12
    major = main.isupper()
    if len(head) == 2:
        rel = head[1]
        root = (root + {"p": -3, "P": 3, "g": 4, "G": -4}[rel]) % 12
        major = rel.isupper()
    scale = major_scale if main in "TS" else minor_scale if main in "ts" else scale_of(tonic, mode)
    return _Frame(root, major, scale, dominant=head == "D", sixte=head in ("S", "s")), root, major


def _below_tone(frame: _Frame, tones: Mapping[str, int], below: str) -> int:
    """The tone a number below the symbol puts in the bass: a tone the
    numbers above already name when the number is theirs, unaltered (D̸ᵛ₉:
    the 9 in the bass is the v above, the minor ninth), else as `tone` reads it."""
    d = "9" if below[0] == "2" else below[0]
    if not below[1:] and d in tones:
        return tones[d]
    return frame.tone(below)


def _numbered(frame: _Frame, above: Sequence[str], below: str, stroke: bool) -> tuple[dict[str, int], set[str]]:
    """The chord as tones numbered from the root, and the numbers it must sound."""
    if frame.neapolitan:
        tones = {"1": frame.root, "3": frame.tone("3"), "6": frame.tone("6")}
        required = {"1", "3", "6"}
    else:
        tones = {"1": frame.root, "3": frame.tone("3"), "5": frame.tone("5")}
        required = {"1", "3"}
    named = {a[0] for a in above}
    for a in above:
        d = a[0]
        if d in "18":
            continue
        if d in "v92":
            tones["7"] = frame.tone("7")
            tones["9"] = frame.tone(a)
            required |= {"7", "9"}
            continue
        tones[d] = frame.tone(a)
        required.add(d)
        if d == "4" and "3" not in named:
            tones.pop("3", None)
            required.discard("3")
        if d == "6" and "4" in named and "5" not in named:
            tones.pop("5", None)
            required.discard("5")
    if below and below[0] not in "18":
        d = "9" if below[0] == "2" else below[0]
        tones[d] = _below_tone(frame, tones, below)
        required.add(d)
        if below[1:] and d == "5":
            required.add("5")
    if stroke:
        tones.pop("1", None)
        required.discard("1")
        if "5" in tones:
            required.add("5")
    return tones, required


def _slice(tones: dict[str, int], required: set[str]) -> ChordSlice:
    roles: dict[int, str] = {}
    for name, pc in tones.items():
        roles.setdefault(pc, ROLES.get(name.lstrip("s"), ""))
    return ChordSlice(
        pcs=frozenset(tones.values()),
        required=frozenset(tones[n] for n in required if n in tones),
        roles=tuple(sorted(roles.items())),
    )


def _slices(
    frame: _Frame, tones: dict[str, int], required: set[str], bass: int,
    suspension: Sequence[str], resolution: Sequence[str],
) -> tuple[ChordSlice, ...]:
    """The chord, and before it — when it is a suspension's resolution — the
    chord that holds the suspended tones: each resolution tone taken out
    (the bass stays) and the tone held over it put in."""
    main = _slice(tones, required)
    if not resolution:
        return (main,)
    held = dict(tones)
    need = set(required)
    for b in resolution:
        name = "1" if b[0] == "8" else b[0]
        if name in held and held[name] != bass:
            held.pop(name)
            need.discard(name)
    for a in suspension:
        key = "s" + ("9" if a[0] == "2" else a[0])
        held[key] = frame.tone(a)
        need.add(key)
    return _slice(held, need), main


def chord_of(
    label: Label, tonic: int, mode: str, following: LabelChord | None = None,
    preceding: LabelChord | None = None,
) -> LabelChord:
    """The chord a label names in the key `tonic`/`mode`; an applied
    function points at `following` (the next label's chord) unless it names
    its target in brackets; a word walks from `preceding` (the chord
    labelled before it). LabelError when the label names no chord there."""
    if isinstance(label, TriadName):
        return _triad_chord(label, label.root_pc, label.major, tonic, mode)
    if isinstance(label, TransformWord):
        if preceding is None:
            raise LabelError(
                f"{label.text} names a chord by its path from the chord before, and none is named "
                f"before it — begin with a chord: C+ {label.text}"
            )
        start = tonnetz.Triad(preceding.root_pc, preceding.major)
        if not set(start.pcs) <= set(preceding.slices[-1].pcs):
            raise LabelError(f"{label.text} — the chord before is no major or minor triad; the transformations act on triads")
        end = tonnetz.apply_word(label.word, start)[-1]
        return _triad_chord(label, end.root, end.major, tonic, mode)
    if isinstance(label, RomanLabel):
        return _roman_chord(label, tonic, mode)
    if not label.applied:
        return _function_chord(label, tonic, mode)
    if label.target is not None:
        aim = _function_chord(label.target, tonic, mode)
    elif following is not None:
        aim = following
    else:
        raise LabelError(
            f"{label.text!r} belongs to the chord after it, and none follows — name its target "
            f"in brackets: {label.written()}[Sp]"
        )
    inner = _function_chord(replace(label, applied=False, target=None), aim.root_pc, "major" if aim.major else "minor")
    rewritten = tuple((pc, f"({text}){f'[{label.target.text}]' if label.target else ''}") for pc, text in inner.rewritten)
    return replace(inner, label=label, tonic=tonic, mode=mode, rewritten=rewritten)


def _function_chord(sym: FunctionSymbol, tonic: int, mode: str) -> LabelChord:
    frame, root, major = _function_frame(sym.head, tonic, mode)
    if sym.stroke and not sym.below:
        raise LabelError(
            f"{sym.text!r} — a struck-through dominant has no root to stand in the bass: "
            f"name the tone that does ({sym.written('3')} for its third)"
        )
    tones, required = _numbered(frame, sym.resolution or sym.above, sym.below, sym.stroke)
    bass = _below_tone(frame, tones, sym.below) if sym.below else frame.root
    if bass not in tones.values():
        raise LabelError(f"{sym.text!r} — the bass tone {sym.below} is no tone of the chord")
    # How the symbol would be written with each other tone of its chord in
    # the bass (the check's hint when the bass is another chord tone).
    rewritten: list[tuple[int, str]] = []
    for name, pc in tones.items():
        if not name.isdigit() or any(p == pc for p, _ in rewritten):
            continue
        plain = frame.tone(name)
        alt = "" if plain == pc else "<" if (pc - plain) % 12 == 1 else ">"
        if name == "1":
            rewritten.append((pc, sym.written("")))
        elif not (sym.stroke and name == "1"):
            rewritten.append((pc, sym.written(f"{name}{alt}")))
    slices = _slices(frame, tones, required, bass, sym.above if sym.resolution else (), sym.resolution)
    return LabelChord(sym, tonic, mode, root, major, bass, slices, tuple(rewritten))


_INTERVAL_NAMES = {0: "1", 3: "3", 4: "3", 6: "5", 7: "5", 8: "5", 9: "7", 10: "7", 11: "7", 1: "9", 2: "9"}


def _roman_chord(label: RomanLabel, tonic: int, mode: str) -> LabelChord:
    head, sep, target = label.numeral.partition("/")
    key_tonic, key_mode = tonic, mode
    if sep:
        if "/" in target:
            raise LabelError(f"{label.text!r} — one applied chord at a time (V7/V, not V/V/V)")
        t = parse_numeral(target, tonic, mode)
        if t is None or t.seventh:
            raise LabelError(f"{label.text!r} — the chord after / is a triad of the key: V7/V, viio7/ii")
        key_tonic = t.root_pc
        key_mode = "major" if _UPPER_NUMERAL_RE.match(t.triad) and "o" not in t.triad else "minor"
    n = parse_numeral(head, key_tonic, key_mode)
    if n is None:
        raise LabelError(f"cannot read the numeral {label.text!r}")
    special = n.base in ("It", "Fr", "Ger", "Cad64")
    major = n.base == "Cad64" or (bool(_UPPER_NUMERAL_RE.match(n.triad)) and "o" not in n.triad)
    if special:
        tones = {f"t{pc}": pc for pc in n.pcs}
        required = set(tones)
        # the augmented sixths are named by their sound alone; a cadential
        # six-four by its tones over the dominant
        rewritten: tuple[tuple[int, str], ...] = ()
    else:
        tones = {_INTERVAL_NAMES[(pc - n.root_pc) % 12]: pc for pc in n.pcs}
        required = set(tones)
        if (tones["5"] - n.root_pc) % 12 == 7 and not n.triad.endswith(("o", "ø", "+")):
            required.discard("5")
        plain = _FIGURE_SUFFIX_RE.sub("", head) if not head.startswith("N") else "bII"
        figures = ("7", "65", "43", "42") if n.seventh and not n.ninth else ("", "6", "64")
        rewritten = tuple(
            (bass, f"{plain}{fig}{sep}{target}")
            for fig, bass in zip(figures, _positions(n.root_pc, tones), strict=False)
        )
    own = tuple((d, pc) for d, pc in tones.items() if d in ("3", "5", "7"))
    frame = _Frame(n.root_pc, major, scale_of(key_tonic, key_mode), own=own)
    slices = _slices(frame, tones, required, n.figure_bass, label.suspension, label.resolution)
    if label.resolution:
        # the resolution's named tones are the numeral's own and must sound
        for b in label.resolution:
            if b[0] in tones:
                required.add(b[0])
        slices = (slices[0], _slice(tones, required))
    return LabelChord(label, tonic, mode, n.root_pc, major, n.figure_bass, slices, rewritten)


def _triad_chord(label: Label, root: int, major: bool, tonic: int, mode: str) -> LabelChord:
    """A major or minor triad as a label's chord: root and third required,
    the fifth optional as everywhere; the root stands in for the bass (the
    check takes any of its tones there)."""
    third = (root + (4 if major else 3)) % 12
    fifth = (root + 7) % 12
    slice_ = ChordSlice(
        pcs=frozenset({root, third, fifth}), required=frozenset({root, third}),
        roles=((root, "root"), (third, "third"), (fifth, "fifth")),
    )
    return LabelChord(label, tonic, mode, root, major, root, (slice_,), ())


def transpose_text(token: str, fifths: int) -> str:
    """A label as it reads when the music moves `fifths` along the line of
    fifths: a triad in Lewin's notation moves with it (C+ is G+ a fifth
    up); a function, a numeral or a word names its chord from the key or
    from the chord before and stays as it is."""
    if _NR_CHORD_RE.match(token) is None:
        return token
    spelled = tonnetz.parse_triad(token)
    moved = tonnetz.Triad((spelled.triad.root + 7 * fifths) % 12, spelled.triad.major)
    return moved.name(spelled.lof + fifths)


def _positions(root: int, tones: dict[str, int]) -> list[int]:
    """The chord's tones from the root up by third: root, third, fifth, seventh."""
    return [tones[d] for d in ("1", "3", "5", "7") if d in tones]


# --- engraving ---------------------------------------------------------------------
def label_parts(label: Label) -> tuple[str, str, str, str]:
    """(lead, above, below, tail) of a label for engraving: a function's
    letters (the stroke an overlay on the first) after its parenthesis, the
    tones above, the bass tone, the closing parenthesis and the target; a
    numeral is all lead."""
    if isinstance(label, (RomanLabel, TriadName, TransformWord)):
        return label.text, "", "", ""
    head = label.head[0] + STROKE + label.head[1:] if label.stroke else label.head
    above = "".join(label.above)
    if label.resolution:
        above = f"{above}-{''.join(label.resolution)}"
    tail = (")" if label.applied else "") + (f"[{label_text(label.target)}]" if label.target else "")
    return ("(" if label.applied else "") + head, above, label.below, tail


def label_text(label: Label) -> str:
    """The label in one line, as engraved: D̸⁷₃, (D⁷)[Sp], D⁶⁴⁻⁵³, V65."""
    lead, sup, sub, tail = label_parts(label)
    return lead + sup.translate(_SUPERSCRIPT) + sub.translate(_SUBSCRIPT) + tail


def key_prefix(key: tuple[str, str]) -> str:
    """A key as the label line writes it: `G:` major, `e:` minor."""
    tonic, mode = key
    return (tonic if mode == "major" else tonic[0].lower() + tonic[1:]) + ":"


def harm_xml(label: Label, attrs: str, key: tuple[str, str] | None = None) -> str:
    """A label as an MEI <harm> of the label line: the tones above as a
    superscript and the bass tone as a subscript <rend> (Verovio engraves
    both, as the viewer's function layer does), a key before it as `G:`.
    `attrs` are the element's own (staff, tstamp, place …)."""
    lead, sup, sub, tail = label_parts(label)
    prefix = f"{key_prefix(key)} " if key is not None else ""
    kind = {KIND_FUNCTION: "fn", KIND_ROMAN: "rn"}.get(label.kind, "nr")
    body = escape(prefix + lead)
    if sup:
        body += f'<rend rend="sup">{escape(sup)}</rend>'
    if sub:
        body += f'<rend rend="sub">{escape(sub)}</rend>'
    body += escape(tail)
    return f'<harm {attrs} type="{kind} label">{body}</harm>'


# --- checking a label against the notes it stands under ------------------------------------
@dataclass(frozen=True)
class Sounding:
    """A note under a label: from `onset` to `end` (quarters), its MIDI
    number and its spelled name (`F#4`)."""
    onset: Fraction
    end: Fraction
    midi: int
    name: str


def _letter_name(name: str) -> str:
    return name.rstrip("-0123456789")


def spell_pc(pc: int, tonic: int, mode: str) -> str:
    """A pitch class spelled near the key (for messages): the line-of-fifths
    position closest to the middle of the key's diatonic set, flats on a tie."""
    tonic_lof = (7 * tonic) % 12
    if tonic_lof > 6:
        tonic_lof -= 12
    centre = tonic_lof + 2 - (3 if mode == "minor" else 0)
    base = (7 * pc) % 12
    best = min((base + 12 * k for k in range(-2, 3)), key=lambda p: (abs(p - centre), p))
    accidentals = (best + 1) // 7
    return "FCGDAEB"[(best + 1) % 7] + ("#" * accidentals if accidentals > 0 else "b" * -accidentals)


def _tone_list(slice_: ChordSlice, tonic: int, mode: str) -> str:
    return " ".join(spell_pc(pc, tonic, mode) for pc in sorted(slice_.pcs, key=lambda p: (p - tonic) % 12))


def check(
    chord: LabelChord, *, onset: Fraction, end: Fraction, bass: Sounding, notes: Sequence[Sounding],
) -> tuple[Fraction, ...]:
    """Check a label against the notes under its bass event (`onset`..`end`,
    every voice's notes that sound in it, the bass's own among them):

    - the bass sounds the tone the label puts there;
    - at the bass event's onset every tone sounding belongs to the label's
      (first) chord — a suspension names its held tone, so it may sound there;
    - later on, a moment whose tones all belong to the chord counts for it,
      and one whose tones all belong to a suspension's resolution moves on to
      the resolution; a moment that belongs to neither is a passing one and
      counts for nothing;
    - every chord the label names is reached and sounds every tone it must
      (the fifth may be left out unless named, altered, or the root struck).

    Returns where each chord the label names begins, in quarters after the
    onset (one offset; two for a suspension). LabelError with the reason."""
    tonic, mode = chord.tonic, chord.mode
    text = label_text(chord.label)
    first = chord.slices[0]
    bass_pc = bass.midi % 12
    # a Tonnetz name is a set of pitch classes: any of its tones may stand in the bass
    if bass_pc != chord.bass_pc and not (chord.label.kind == KIND_NR and bass_pc in first.pcs):
        role = chord.slices[-1].role(bass_pc) or first.role(bass_pc)
        what = f"{_letter_name(bass.name)}, its {role}" if role else f"{_letter_name(bass.name)}, no tone of {text}"
        hint = next((t for pc, t in chord.rewritten if pc == bass_pc), "")
        raise LabelError(
            f"{text} puts {spell_pc(chord.bass_pc, tonic, mode)} in the bass, and the bass is {what}"
            + (f" — write {hint}" if hint else "")
        )
    cuts = sorted({onset} | {n.onset for n in notes if onset < n.onset < end})
    reached: list[Fraction | None] = [None] * len(chord.slices)
    sounded: list[set[int]] = [set() for _ in chord.slices]
    k = 0
    for t in cuts:
        here = [n for n in notes if n.onset <= t < n.end]
        pcs = {n.midi % 12 for n in here}
        if pcs <= chord.slices[k].pcs:
            pass
        elif k + 1 < len(chord.slices) and pcs <= chord.slices[k + 1].pcs:
            k += 1
        elif t == onset:
            strange = sorted({_letter_name(n.name) for n in here if n.midi % 12 not in first.pcs})
            one = len(strange) == 1
            raise LabelError(
                f"{', '.join(strange)} {'sounds' if one else 'sound'} with the bass and "
                f"{'is' if one else 'are'} no tone of {text} ({_tone_list(first, tonic, mode)})"
                + (" — a held tone is written as a suspension: D4-3, D64-53" if len(chord.slices) == 1 else "")
            )
        else:
            continue
        if reached[k] is None:
            reached[k] = t
        sounded[k] |= pcs
    offsets: list[Fraction] = []
    for i, (start, slice_) in enumerate(zip(reached, chord.slices, strict=True)):
        if start is None:
            raise LabelError(f"{text}: the resolution ({_tone_list(slice_, tonic, mode)}) never sounds over its bass")
        missing = sorted(slice_.required - sounded[i], key=lambda p: (p - tonic) % 12)
        if missing:
            names = ", ".join(f"{spell_pc(p, tonic, mode)} ({'its ' + slice_.role(p) if slice_.role(p) else 'a tone of it'})" for p in missing)
            heard = " ".join(spell_pc(p, tonic, mode) for p in sorted(sounded[i], key=lambda p: (p - tonic) % 12))
            stage = "" if len(chord.slices) == 1 else (" before it resolves" if i == 0 else " where it resolves")
            raise LabelError(f"{text} needs {names}{stage}; the notes under it sound {heard or 'nothing'}")
        offsets.append(start - onset)
    return tuple(offsets)
