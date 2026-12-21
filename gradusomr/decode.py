"""Printed tokens -> the omr skill's work file (text2music, one block per system).

This is where music theory lives -- deterministic, so the network never has
to learn it:

- a note's pitch is its staff position read through the current clef;
- the key signature alters its letters; a printed accidental holds for that
  line or space to the barline (and across a tie), as modern editions do,
  and is written on EVERY note it affects (text2music never carries one);
- editorial ficta stay ficta: `f(#)4`, never folded into the note -- except on
  a continuo part, where an accidental over a note is a figure (`a2{#}`);
- a tie makes the next note a hold (`-`), which takes no syllable;
- a whole-bar rest gets the bar's length, measured from the other voices;
- a system has the bars most of its voices read: a voice with a barline too
  many (a stroke across its staff, a watermark) has it dropped where the two
  bars it parts best make one, and never gives the others an empty bar; each
  bar ends with the barline most voices read, and a key change one voice reads
  for a single system is taken back;
- figured bass goes in braces after the note's value, as text2music writes
  it: `c3/2{6/4 5/3}` (columns in succession, rows top to bottom), `-{6}` on a
  hold; a column inside a held note keeps its place with `_` (`fb._`), on the
  fewest places that say it: `f3/2.{5/3 _ 6/4}`, `f3/2.{_ _ 5/3}`; a figure
  under a rest has no note to stand on and is dropped, with a warning.

    blocks = [SystemRead(first_bar, [[tokens of staff 1], [tokens of staff 2], ...]), ...]
    text = work_file(blocks, voices=["Canto", ...], title="...")
"""
from __future__ import annotations

import itertools
from collections import Counter
from dataclasses import dataclass, field, replace
from fractions import Fraction
from math import gcd

from gradusomr.vocab import FIG_GAP

LETTERS = "cdefgab"
SHARPS = "fcgdaeb"
FLATS = "beadgcf"
CLEF_REF = {"G": 32, "F": 24, "C": 28}           # diatonic number of the clef's own line (c4 = 28)
DUR_Q = {"L": Fraction(16), "B": Fraction(8), "1": Fraction(4), "2": Fraction(2), "4": Fraction(1),
         "8": Fraction(1, 2), "16": Fraction(1, 4), "32": Fraction(1, 8), "64": Fraction(1, 16)}
DUR_T2M = {"L": "00", "B": "0", "1": "1", "2": "2", "4": "4", "8": "8", "16": "16", "32": "32", "64": "32"}
ACC_T2M = {"s": "#", "f": "b", "n": "n", "x": "##", "ss": "##", "ff": "bb"}
ACC_ALTER = {"s": 1, "f": -1, "n": 0, "x": 2, "ss": 2, "ff": -2}
ALTER_T2M = {1: "#", -1: "b", 0: "n", 2: "##", -2: "bb"}
FIG_ACC = {"s": "#", "f": "b", "n": "n"}
BAR_T2M = {"bar": "|", "bar.dbl": "||", "bar.end": "||", "bar.rptend": ":|", "bar.rptboth": ":|", "bar.rptstart": "|"}
DEFAULT_VOICES = {1: ["Cantus"], 2: ["Cantus", "Tenor"], 3: ["Cantus", "Tenor", "Bassus"],
                  4: ["Cantus", "Altus", "Tenor", "Bassus"], 5: ["Cantus", "Altus", "Quintus", "Tenor", "Bassus"],
                  6: ["Cantus", "Altus", "Quintus", "Sextus", "Tenor", "Bassus"]}


# --- tokens -> events ------------------------------------------------------------
class Placed(str):
    """A token with its place: the page's x, in staff spaces, where Lector
    looked as it wrote it (`infer.place`). Otherwise the string it is."""
    x: float

    def __new__(cls, token: str, x: float) -> Placed:
        t = super().__new__(cls, token)
        t.x = x
        return t

    def __getnewargs__(self) -> tuple[str, float]:          # type: ignore[override]
        return str(self), self.x


def places(staves: list[list[str]]) -> list[list[float | None]]:
    """The tokens' places, to be saved beside them (JSON keeps a token's text only)."""
    return [[getattr(t, "x", None) for t in staff] for staff in staves]


def with_places(staves: list[list[str]], at: list[list[float | None]] | None) -> list[list[str]]:
    """Tokens as saved, given their places again (where they are still the ones placed)."""
    if at is None or [len(s) for s in staves] != [len(s) for s in at]:
        return staves
    return [[t if x is None else Placed(t, x) for t, x in zip(s, xs)] for s, xs in zip(staves, at)]


@dataclass
class Head:
    pos: int
    acc: str | None = None
    fic: str | None = None


@dataclass
class Event:
    kind: str                       # note | rest | space | barrest | clef | key | time
    heads: list[Head] = field(default_factory=list)
    dur: str = "4"
    dots: int = 0
    tup: bool = False
    tie: bool = False
    ferm: bool = False
    grace: bool = False
    syl: str | None = None
    cont: bool = False
    value: str = ""                 # clef/key/time token
    dur_set: bool = False
    figs: list[str] = field(default_factory=list)   # figure columns, text2music: '6/4', '#'
    ottava: int = 0                 # +1 under an 8va line, -1 under 8vb
    x: float | None = None          # its place on the page, staff spaces (`Placed`)
    length: Fraction | None = None  # a silent stretch of any length (a voice padded where bars are joined)

    @property
    def quarters(self) -> Fraction:
        if self.length is not None:
            return self.length
        q = DUR_Q.get(self.dur, Fraction(1))
        add = q
        for _ in range(self.dots):
            add /= 2
            q += add
        return q * Fraction(2, 3) if self.tup else q


TIMED = ("note", "rest", "space")


def layer_quarters(events: list[Event]) -> Fraction:
    return sum((e.quarters for e in events if e.kind in TIMED and not e.grace), Fraction(0))


@dataclass
class Bar:
    events: list[Event]             # the (first) voice
    barline: str = "bar"
    more: list[list[Event]] = field(default_factory=list)   # a piano staff's other voices, `lay` apart
    opens: bool = False             # a repeat begins with it (`|:`)

    @property
    def layers(self) -> list[list[Event]]:
        return [self.events, *self.more]

    @property
    def quarters(self) -> Fraction:
        """How far the bar's longest voice reaches."""
        return max(layer_quarters(ly) for ly in self.layers)

    @property
    def whole_rest(self) -> bool:
        return any(e.kind == "barrest" for e in self.events)


def join_bars(a: Bar, b: Bar) -> Bar:
    """Two bars read as one (a barline that is not there), voice by voice: a
    voice that stops early in the first is held silent to its end."""
    la, lb = a.layers, b.layers
    qa = a.quarters
    out: list[list[Event]] = []
    for k in range(max(len(la), len(lb))):
        x = list(la[k]) if k < len(la) else []
        if k < len(lb) and lb[k]:
            gap = qa - layer_quarters(x)
            if gap > 0:
                x.append(Event("space", length=gap))
            x += lb[k]
        out.append(x)
    return Bar(out[0], b.barline, out[1:], a.opens)


def figure_text(rows: list[list[str]]) -> str | None:
    """One printed figure column (rows of `f.*` suffixes, top to bottom) as
    text2music writes it: [['s', '6'], ['4']] -> '#6/4'. A row's accidental goes
    before its number wherever it was printed; a plus or stroke raises the
    number (`6+`), and on its own is a raised third (`#`)."""
    out = []
    for row in rows:
        acc = next((FIG_ACC[x] for x in row if x in FIG_ACC), "")
        digits = "".join(x for x in row if x.isdigit())
        if digits and len(digits) <= 2:
            out.append(f"{acc}{digits}{'+' if '+' in row else ''}")
        elif not digits and (acc or "+" in row):
            out.append(acc or "#")
    return "/".join(out) or None


FIG_GAP_T2M = "_"                    # text2music's place where no new figure begins (0.19.0)


def figure_places(figs: list[str]) -> list[tuple[Fraction, str]]:
    """A note's columns in succession -> (where in the note, as a share of it, column):
    ['5/3', '_', '6/4'] -> [(0, '5/3'), (2/3, '6/4')]."""
    return [(Fraction(k, len(figs)), f) for k, f in enumerate(figs) if f != FIG_GAP_T2M]


def figure_grid(placed: list[tuple[Fraction, str]]) -> list[str]:
    """The fewest places that put each column where it stands: the inverse of
    `figure_places`; ['7', '_'] is just ['7'], ['_', '_'] nothing."""
    n = 1
    for r, _ in placed:
        n = n * r.denominator // gcd(n, r.denominator)
    out = [FIG_GAP_T2M] * n if placed else []
    for r, f in placed:
        out[int(r * n)] = f
    return out


def parse_tokens(tokens: list[str]) -> list[Bar]:
    """One staff's tokens -> its bars (a trailing bar without barline is kept, open)."""
    bars: list[Bar] = []
    cur: list[Event] = []
    done: list[list[Event]] = []                 # the bar's voices read so far (`lay`)
    opens = False                                # the bar being read begins a repeat
    at: float | None = None                      # where the note being read stands
    pend_acc: str | None = None
    pend_fic: str | None = None
    pend_grace = False
    heads: list[Head] = []
    ev: Event | None = None
    in_syl: list[str] | None = None
    fig_rows: list[list[str]] | None = None      # the figure column being read
    fig_ev: Event | None = None                  # the event it stands at

    def close_figure() -> None:
        # a column with nothing readable keeps its place (`_`): the columns
        # after it stay where they stand, and alone it writes nothing
        nonlocal fig_rows
        if fig_rows is not None and fig_ev is not None:
            fig_ev.figs.append(figure_text(fig_rows) or FIG_GAP_T2M)
        fig_rows = None

    def flush_note() -> None:
        nonlocal heads, ev
        if heads:
            e = Event("note", heads=heads, grace=pend_grace, x=at)
            cur.append(e)
            ev = e
            heads = []

    i = 0
    while i < len(tokens):
        t = tokens[i]
        i += 1
        if in_syl is not None:
            if t.startswith("c."):
                in_syl.append(t[2:])
                continue
            if t in ("ly.-", "ly.|") and ev is not None:
                ev.syl, ev.cont = "".join(in_syl), t == "ly.-"
            in_syl = None
            if t in ("ly.-", "ly.|"):
                continue
        if t == "fb":
            close_figure()
            flush_note()
            fig_rows, fig_ev = [[]], ev
            continue
        if t == FIG_GAP:
            close_figure()
            flush_note()
            if ev is not None:
                ev.figs.append(FIG_GAP_T2M)
            continue
        if t.startswith("f."):
            if fig_rows is not None:
                if t == "f./":
                    fig_rows.append([])
                else:
                    fig_rows[-1].append(t[2:])
            continue
        close_figure()
        if t.startswith("acc."):
            pend_acc = t[4:]
        elif t.startswith("fic."):
            pend_fic = t[4:]
        elif t == "grace":
            pend_grace = True
        elif t.startswith("n."):
            try:
                pos = int(t[2:])
            except ValueError:
                continue
            if not heads:
                at = getattr(t, "x", None)
            heads.append(Head(pos, pend_acc, pend_fic))
            pend_acc = pend_fic = None
        elif t == "ch":
            continue
        elif t.startswith("d."):
            flush_note()
            if ev is not None and ev.kind in TIMED and not ev.dur_set:
                ev.dur, ev.dur_set = t[2:], True
            pend_grace = False
        elif t == "dot" and ev is not None:
            ev.dots += 1
        elif t in ("tup3", "tup") and ev is not None:
            ev.tup = t == "tup3"
        elif t == "tie" and ev is not None:
            ev.tie = True
        elif t == "ferm" and ev is not None:
            ev.ferm = True
        elif t in ("o.8va", "o.8vb"):
            flush_note()
            if ev is not None and ev.kind == "note":
                ev.ottava = 1 if t == "o.8va" else -1
        elif t == "sp":
            flush_note()
            ev = Event("space", x=getattr(t, "x", None))
            cur.append(ev)
        elif t == "lay":
            flush_note()
            done.append(cur)
            cur, ev = [], None
        elif t == "r":
            flush_note()
            ev = Event("rest", x=getattr(t, "x", None))
            cur.append(ev)
        elif t == "r.bar":
            flush_note()
            ev = Event("barrest")
            cur.append(ev)
        elif t == "ly":
            flush_note()
            in_syl = []
        elif t.startswith(("clef.", "key.", "time.")):
            flush_note()
            cur.append(Event(t.split(".", 1)[0], value=t))
        elif t.startswith("bar"):
            flush_note()
            if t == "bar.rptstart":
                opens = True
                continue
            voices = [*done, cur]
            bars.append(Bar(voices[0], t, voices[1:], opens))
            cur, done, ev = [], [], None
            opens = t == "bar.rptboth"
    close_figure()
    flush_note()
    if cur or done:
        voices = [*done, cur]
        bars.append(Bar(voices[0], "", voices[1:], opens))
    for b in bars:
        for e in (e for ly in b.layers for e in ly):
            if e.figs:
                e.figs = figure_grid(figure_places(e.figs))
    return bars


# --- events -> text2music ------------------------------------------------------------
def clef_bottom(clef: str) -> int:
    """'clef.G2v' -> the diatonic number of the bottom line, sounding."""
    body = clef.split(".", 1)[1]
    shape, line = body[0], int(body[1])
    d = CLEF_REF[shape] - 2 * (line - 1)
    if body.endswith("v"):
        d -= 7
    elif body.endswith("^"):
        d += 7
    return d


def clef_t2m(clef: str) -> str:
    body = clef.split(".", 1)[1]
    return body.replace("^", "")


def key_alters(key: str) -> dict[str, int]:
    body = key.split(".", 1)[1]
    if body == "0":
        return {}
    n, kind = int(body[:-1]), body[-1]
    return {ch: (1 if kind == "s" else -1) for ch in (SHARPS if kind == "s" else FLATS)[:n]}


def key_t2m(key: str) -> str:
    body = key.split(".", 1)[1]
    return body if body != "0" else "0"


@dataclass
class VoiceState:
    clef: str = "clef.G2"
    key: str = "key.0"
    dur: str | None = None          # the sticky text2music duration
    tied_from: tuple[int, int] | None = None   # (dia, alter) of a note tied into the next
    any_syl: bool = False
    pending: list[str] = field(default_factory=list)   # clef/signature read mid-bar: for the next barline


def dur_text(e: Event) -> str:
    return "/" + DUR_T2M.get(e.dur, "4") + "." * e.dots + ("t" if e.tup else "")


def rest_values(q: Fraction) -> list[str]:
    """A whole-bar rest of `q` quarters as text2music rest durations."""
    table = [(Fraction(8), "/0"), (Fraction(6), "/1."), (Fraction(4), "/1"), (Fraction(3), "/2."),
             (Fraction(2), "/2"), (Fraction(3, 2), "/4."), (Fraction(1), "/4"), (Fraction(1, 2), "/8"),
             (Fraction(1, 4), "/16"), (Fraction(1, 8), "/32")]
    out = []
    while q > 0:
        for v, txt in table:
            if v <= q:
                out.append(txt)
                q -= v
                break
        else:
            break
    return out


def _plain(q: Fraction) -> bool:
    return q.denominator & (q.denominator - 1) == 0


SHORTEST = Fraction(1, 8)            # text2music's shortest value: a 32nd
TRIPLET_UNITS = (Fraction(1, 3), Fraction(1, 6), Fraction(1, 12))   # triplet 8th, 16th, 32nd


def _sayable_plain(q: Fraction) -> bool:
    return _plain(q) and (q == 0 or q.denominator <= SHORTEST.denominator)


def _triplet_split(q: Fraction) -> Fraction | None:
    """How much of `q` triplet rests take so plain ones can say the rest
    (0: none needed; None: no rests say `q`)."""
    if _sayable_plain(q):
        return Fraction(0)
    for unit in TRIPLET_UNITS:
        c = unit
        while c <= q:
            if _sayable_plain(q - c) and _sayable_plain(c * Fraction(3, 2)):
                return c
            c += unit
    return None


def fillable(q: Fraction) -> bool:
    """Can rests fill exactly `q` quarters in text2music (nothing under a 32nd)?"""
    return q <= 0 or _triplet_split(q) is not None


def fill_rests(q: Fraction) -> list[str]:
    """Rests filling exactly `q` quarters. When `q` carries a triplet remainder (a
    triplet group read short), triplet rests take it first, plain ones the rest."""
    if q <= 0:
        return []
    c = _triplet_split(q)
    if c:
        return [r + "t" for r in rest_values(c * Fraction(3, 2))] + rest_values(q - c)
    return rest_values(q)


def bar_t2m(bar: Bar, st: VoiceState, bar_len: Fraction, warn: list[str], where: str) -> tuple[list[str], list[str]]:
    """One bar -> (note tokens, lyric tokens). Updates the voice state."""
    notes: list[str] = list(st.pending)          # changes held over from the last bar
    st.pending.clear()
    lyr: list[str] = []
    carry: dict[int, int] = {}                   # dia -> alter, printed in this bar
    sounded: dict[int, int] = {}                 # dia -> alter of the last note written there in this bar
    sig = key_alters(st.key)

    def put_change(token: str) -> None:
        # text2music sets a clef or signature change on a barline only: one read
        # after a note of this bar is written at the next barline (the pitches
        # here are already read through it). One change of each kind a barline:
        # a key change printed as naturals cancelling the old key, then the new
        # one's sharps or flats, reads as two signatures, and the later stands
        # (Tosti, L'ultima canzone: 4 sharps -> naturals -> 2 sharps)
        to = st.pending if any(not t.startswith(("clef:", "signature:")) for t in notes) else notes
        kind = token.split(":", 1)[0] + ":"
        to[:] = [t for t in to if not t.startswith(kind)]
        to.append(token)

    for e in bar.events:
        if e.kind == "clef":
            if e.value != st.clef:
                put_change(f"clef:{clef_t2m(e.value)}")
            st.clef = e.value
            continue
        if e.kind == "key":
            if e.value != st.key:
                put_change(f"signature:{key_t2m(e.value)}")
            st.key = e.value
            sig = key_alters(st.key)
            continue
        if e.kind == "time":
            continue
        if e.figs and (e.kind != "note" or e.grace):
            what = "a grace note" if e.grace else "a rest"
            shown = " ".join(f for f in e.figs if f != FIG_GAP_T2M)
            warn.append(f"{where}: figures {shown} under {what}, dropped")
        if e.grace:
            continue
        if e.kind == "barrest":
            for d in rest_values(bar_len):
                notes.append("r" + d)
            st.dur = None
            st.tied_from = None
            continue
        if e.kind in ("rest", "space"):
            if e.length is not None:
                notes += ["r" + d for d in fill_rests(e.length)]
                st.dur = None
            else:
                d = dur_text(e)
                notes.append("r" + (d if d != st.dur else "") + ("^" if e.ferm else ""))
                st.dur = d
            st.tied_from = None
            continue
        bottom = clef_bottom(st.clef)
        pitched = []
        for h in e.heads:
            dia = bottom + h.pos + 7 * e.ottava
            letter, octave = LETTERS[dia % 7], dia // 7
            if h.acc is not None:
                alter = ACC_ALTER[h.acc]
                carry[dia] = alter
            elif dia in carry:
                alter = carry[dia]
            elif st.tied_from and st.tied_from[0] == dia:
                alter = st.tied_from[1]
            else:
                alter = sig.get(letter, 0)
            default = sig.get(letter, 0)
            if alter != default:
                acc = ALTER_T2M[alter]
            elif sounded.get(dia, alter) != alter or h.acc == "n":
                # back to the key's own after another alteration in this bar (a printed
                # natural cancelling a sharp; a flat after a natural in a flat key):
                # say so (Gradus's check asks for it) -- the key's accidental, not `n`
                acc = ALTER_T2M[alter]
            else:
                acc = ""
            fic =f"({ACC_T2M[h.fic]})" if h.fic else ""
            if all(p[0] != dia for p in pitched):        # a head read twice is one (text2music refuses [c5 c5])
                pitched.append((dia, alter, f"{letter}{acc}{fic}{octave}"))
        d = dur_text(e)
        dtext = d if d != st.dur else ""
        st.dur = d
        mark = "^" if e.ferm else ""
        figs = "{" + " ".join(e.figs) + "}" if e.figs else ""
        is_hold = (st.tied_from is not None and len(pitched) == 1 and pitched[0][0] == st.tied_from[0])
        if not is_hold:                                  # a hold is written `-`, without its pitch
            sounded.update((p[0], p[1]) for p in pitched)
        if is_hold:
            notes.append("-" + dtext + figs + mark)
        elif len(pitched) == 1:
            notes.append(pitched[0][2] + dtext + figs + mark)
            lyr.append(_lyric(e, st))
        else:
            notes.append("[" + " ".join(p[2] for p in pitched) + "]" + dtext + figs + mark)
            lyr.append(_lyric(e, st))
        st.tied_from = (pitched[-1][0], pitched[-1][1]) if e.tie else None
    notes.append(BAR_T2M.get(bar.barline, "|") if bar.barline else "|")
    return notes, lyr


def _lyric(e: Event, st: VoiceState) -> str:
    if e.syl:
        st.any_syl = True
        # two syllables printed under one note (Kyri-e e-leison) are one
        # token joined by `_`, the elision text2music and Gradus read; never
        # by `‿`, which Lector may read and which sets twice as wide
        text = "_".join(e.syl.replace("‿", " ").split())
        return text + ("-" if e.cont else "")
    return "_" if st.any_syl else "*"


# --- systems -> work file --------------------------------------------------------------------
@dataclass
class SystemRead:
    first_bar: int
    staves: list[list[str]]         # tokens per staff, top to bottom


def value_of(q: Fraction) -> tuple[str, int] | None:
    """(value, dots) lasting exactly `q` quarters, if one does."""
    for dur, base in DUR_Q.items():
        for dots in (0, 1, 2):
            if base * (2 - Fraction(1, 2 ** dots)) == q:
                return dur, dots
    return None


def short_rest(events: list[Event], over: Fraction) -> bool:
    """A bar `over` quarters too long that a rest of it can lose them from: the
    first such rest is shortened (in place). The off-beat figure of a song's
    accompaniment -- an eighth rest, then chords on the beat and off it -- is
    read with its rest a quarter (Tosti, Malìa), and the notes after it are
    right: cutting the bar's last events lost its closing chord. A rest is
    never dropped whole for it: on Mozart's piano sonatas (`evaluate --piano`)
    a quarter rest dropped so was as often right as the note cut instead. Only
    a piano's voices: a sung line read too long has its last note read too
    long as often (Malìa b. 70, r4 B4 A4 read with a dot on the A)."""
    if over <= 0:
        return False
    for i, e in enumerate(events):
        if e.kind not in ("rest", "space") or e.tup or e.length is not None or e.grace or e.quarters <= over:
            continue
        fits = value_of(e.quarters - over)
        if fits:
            events[i] = replace(e, dur=fits[0], dots=fits[1], dur_set=True)
            return True
    return False


MANY_WAYS = 40      # ways to make triplets of a bar past which none is looked for
MANY_STEPS = 20000  # and steps of that search: a long bar of 32nds that fits no way


def bare_triplets(events: list[Event], over: Fraction) -> bool:
    """A bar `over` quarters too long whose triplets are printed without their
    3, as an accompaniment's are after its first bar or from the start (Tosti,
    Ideale: twelve eighths in 4/4): three equal values in a row, on a beat of
    two of them, become a triplet (in place) where that gives the bar its
    length in exactly one way. Of several ways (nine eighths in 4/4: which beat
    has three?) the one is taken whose triplets each repeat one note or chord,
    if it is the only one; else nothing is changed. A value of the three may be
    marked already (the silence a voice begins with is measured, not read).
    Where no three equal values do it, a value and its double are tried too,
    two triplets at least: one alone is as likely a rest or note read too long."""
    timed = [i for i, e in enumerate(events) if e.kind in TIMED and not e.grace]
    if over <= 0:
        return False
    found: list[tuple[tuple[int, ...], ...]] = []         # per way its triplets, each the events it takes

    def group(k: int, n: int, at: Fraction) -> Fraction | None:
        """The beat (quarters) that events k..k+n-1 fill as a triplet, or None."""
        es = [events[i] for i in timed[k:k + n]]
        if len(es) < n or all(e.tup for e in es) or not any(e.kind == "note" for e in es) \
                or any(e.dots or e.length is not None or e.dur not in ("2", "4", "8", "16", "32") for e in es):
            return None
        vals = [DUR_Q[e.dur] for e in es]
        unit = min(vals)
        if sum(vals) != 3 * unit or unit > 1 or at % (2 * unit):
            return None
        return 2 * unit

    def walk(k: int, at: Fraction, left: Fraction, taken: tuple[tuple[int, ...], ...], sizes: tuple[int, ...]) -> None:
        steps[0] += 1
        if len(found) >= MANY_WAYS or left < 0 or steps[0] > MANY_STEPS:
            return
        if left == 0:
            found.append(taken)
            return
        if k >= len(timed):
            return
        for n in sizes:
            beat = group(k, n, at)
            if beat is not None:
                was = sum((events[i].quarters for i in timed[k:k + n]), Fraction(0))
                walk(k + n, at + beat, left - (was - beat), (*taken, tuple(timed[k:k + n])), sizes)
        walk(k + 1, at + events[timed[k]].quarters, left, taken, sizes)

    steps = [0]
    walk(0, Fraction(0), over, (), (3,))
    if not found:
        steps = [0]
        walk(0, Fraction(0), over, (), (3, 2))
        found = [way for way in found if len(way) > 1]
    if steps[0] > MANY_STEPS:
        return False
    if 1 < len(found) < MANY_WAYS:
        heads = [[h.pos for h in e.heads] for e in events]
        found = [way for way in found if all(heads[i] == heads[g[0]] for g in way for i in g)]
    if len(found) != 1:
        return False
    for i in itertools.chain(*found[0]):
        events[i] = replace(events[i], tup=True, dur_set=True)
    return True


def false_triplets(events: list[Event], short: Fraction) -> bool:
    """A bar `short` quarters too short whose notes were read as triplets
    though no 3 is printed: the marks come off (in place) where the bar then
    has its length exactly. Only where they cannot all be right or are many:
    one triplet and a note missed beside it are short by as much (an eighth),
    so three marked notes and no more are left as they were read."""
    marked = [i for i, e in enumerate(events) if e.kind in TIMED and not e.grace and e.tup]
    if short <= 0 or len(marked) <= 3:
        return False
    plain = [replace(events[i], tup=False) for i in marked]
    if sum((e.quarters for e in plain), Fraction(0)) - sum((events[i].quarters for i in marked), Fraction(0)) != short:
        return False
    for i, e in zip(marked, plain):
        events[i] = replace(e, dur_set=True)
    return True


# --- notes that sound together stand together ------------------------------------------
# A bar whose notes are too many for it holds triplets the print leaves unmarked, or
# marks once and then no more (Stenhammar, Sonata Op. 12: eleven eighths in 4/4 against
# the other hand's eight). Which three they are, the other hand shows: a note stands
# under the one it sounds with, and left of every later one.
SAME = 0.5           # staff spaces two notes sounding together may stand apart unpunished
APART = 0.6          # and one after the other must stand apart at least
CLASH = 3.0          # the most one pair of notes counts
UNMARKED = 1.0       # what it costs to take a printed 3 for none
PAIR = 1.5           # an unmarked triplet of a value and its double: much rarer than three alike
EARLY = 1.5          # this much better triplets must fit a voice that ends early, to be taken for them
TWICE = 0.75         # spaces within which the same note again is one note read twice
UNEVEN = 0.15        # per space a shorter value takes more room than a longer one beside it
LINED_UP = 0.5       # the most a way may cost, per note, to be believed
SURE = 0.5           # and this much less than the next best, else said to be unsure
BEST_WAYS = 30       # ways kept per voice where both hands have triplets to find

Places = list[float | None]
Way = tuple[float, tuple[bool, ...], tuple[Fraction, ...]]      # its cost; per note: in a triplet? its onset


def _timed(events: list[Event]) -> list[Event]:
    return [e for e in events if e.kind in TIMED and not e.grace]


def triplet_ways(events: list[Event], q: Fraction) -> list[Way]:
    """Every way to give a voice's bar triplets so that it fills `q` quarters
    (none where they are too many to tell). The marks read are not binding,
    only cheaper to keep."""
    notes = _timed(events)
    plain = [e.quarters if e.length is not None else replace(e, tup=False).quarters for e in notes]
    whole = [e.length is None and not e.dots and e.dur in ("2", "4", "8", "16", "32") for e in notes]
    left = [Fraction(0)] * (len(notes) + 1)
    for i in reversed(range(len(notes))):
        left[i] = left[i + 1] + plain[i]
    out: list[Way] = []
    steps = [0]

    def walk(k: int, at: Fraction, cost: float, tups: tuple[bool, ...], onsets: tuple[Fraction, ...]) -> None:
        steps[0] += 1
        if steps[0] > MANY_STEPS or not at + left[k] * Fraction(2, 3) <= q <= at + left[k]:
            return
        if k == len(notes):
            out.append((cost, tups, onsets))
            return
        for n in (3, 2):
            vals = plain[k:k + n]
            unit = min(vals)
            if len(vals) == n and all(whole[k:k + n]) and sum(vals) == 3 * unit and unit <= 1 \
                    and at % (2 * unit) == 0 and any(e.kind == "note" for e in notes[k:k + n]):
                starts = [at + sum(vals[:i], Fraction(0)) * Fraction(2, 3) for i in range(n)]
                walk(k + n, at + 2 * unit, cost + (PAIR if n == 2 and not any(e.tup for e in notes[k:k + n]) else 0), tups + (True,) * n, (*onsets, *starts))
        walk(k + 1, at + plain[k], cost + (UNMARKED if notes[k].tup else 0), (*tups, False), (*onsets, at))

    walk(0, Fraction(0), 0.0, (), ())
    return out if steps[0] <= MANY_STEPS else []


def _clash(a: tuple[Fraction, ...], ax: Places, b: tuple[Fraction, ...], bx: Places) -> float:
    """How far two voices' notes stand from where their onsets would have them
    (those whose places are known)."""
    cost = 0.0
    for t, x in zip(a, ax):
        for u, y in zip(b, bx):
            if x is None or y is None:
                continue
            off = abs(x - y) - SAME if t == u else APART - (y - x if t < u else x - y)
            cost += min(CLASH, max(0.0, off))
    return cost


def _uneven(onsets: tuple[Fraction, ...], xs: Places) -> float:
    """How much more room a voice's shorter values take than longer ones near them."""
    steps = [(u - t, y - x) for t, u, x, y in zip(onsets, onsets[1:], xs, xs[1:]) if x is not None and y is not None]
    return sum(min(1.0, max(0.0, g - h - 0.3)) for i, (d, g) in enumerate(steps)
               for e, h in steps[max(0, i - 3):i + 4] if d < e)


def _in_time(layer: list[Event], xs: Places, onsets: tuple[Fraction, ...]) -> tuple[tuple[Fraction, ...], Places]:
    """A voice's notes and printed rests: their onsets and places."""
    seen = [i for i, e in enumerate(_timed(layer)) if e.kind != "space"]
    return tuple(onsets[i] for i in seen), [xs[i] for i in seen]


def lined_up(layers: list[list[Event]], q: Fraction) -> tuple[dict[int, list[Event]], bool] | None:
    """The voices of one bar of a piano (both staves') that are too long for its
    `q` quarters, or marked with triplets that do not fill it, given the
    triplets that bring their notes into line with the voices that fill it
    (and, where both hands have too many, with each other): {layer: its
    events}, and whether no other way comes near. A voice that ends early, a
    run the other hand takes over with no rest printed, is held against them
    in turn: plain, or all of it triplets. None where every voice fits,
    nothing is known of the notes' places, no voice is there to compare, or no
    way agrees with it well enough."""
    fits: list[tuple[tuple[Fraction, ...], Places]] = []
    open_: list[tuple[int, Places, list[Way]]] = []
    early: list[tuple[int, Places]] = []
    for k, layer in enumerate(layers):
        notes = _timed(layer)
        if not notes or any(e.kind == "barrest" for e in layer):
            continue
        xs = [e.x for e in notes]
        if 2 * sum(x is not None for x in xs) < len(xs):
            return None                      # a reading saved without places, or one that says too little
        have = layer_quarters(layer)
        if have == q:
            fits.append(_in_time(layer, xs, tuple(layer_quarters(notes[:i]) for i in range(len(notes)))))
        elif have > q or any(e.tup for e in notes) and not all(e.tup for e in notes):
            open_.append((k, xs, triplet_ways(layer, q)))
        elif not len(notes) % 3 and len({(e.dur, e.dots, e.length, e.tup) for e in notes}) == 1 \
                and notes[0].dur in ("4", "8", "16", "32") and not (notes[0].dots or notes[0].length or notes[0].tup):
            early.append((k, xs))
        # else a voice that ends early, or marked throughout and a note short: it tells nothing
    out: dict[int, list[Event]] = {}
    sure = True
    if open_:
        if len(open_) > 2 or not all(ways for _, _, ways in open_):
            return None
        alone = len(open_) + len(fits) < 2
        if alone and not (early and len(open_[0][2]) == 1):
            return None
        tried: list[list[Way]] = []
        for _, xs, ways in open_:
            cost = [(c + UNEVEN * _uneven(on, xs) + sum(_clash(on, xs, *f) for f in fits), tups, on) for c, tups, on in ways]
            tried.append(sorted(cost, key=lambda w: w[0]))
        if len(open_) == 1:
            found = [(w[0], (w,)) for w in tried[0]]
        else:
            found = [(v[0] + w[0] + _clash(v[2], open_[0][1], w[2], open_[1][1]), (v, w))
                     for v in tried[0][:BEST_WAYS] for w in tried[1][:BEST_WAYS]]
            found.sort(key=lambda w: w[0])
        cost_, best = found[0]
        if cost_ > LINED_UP * sum(len(xs) for _, xs, _ in open_):
            return None
        sure = len(found) == 1 or found[1][0] - cost_ >= SURE
        for (k, xs, _), (_, tups, onsets) in zip(open_, best):
            out[k] = with_triplets(layers[k], tups)
            fits.append(_in_time(layers[k], xs, onsets))
    for k, xs in early if fits else []:
        each = _timed(layers[k])[0].quarters
        plain, trip = (tuple(i * v for i in range(len(xs))) for v in (each, each * Fraction(2, 3)))
        was, now = (sum(_clash(*_in_time(layers[k], xs, on), *f) for f in fits) for on in (plain, trip))
        if now <= LINED_UP * len(xs) and was - now >= EARLY:
            out[k] = with_triplets(layers[k], (True,) * len(xs))
    return (out, sure) if out else None


def with_triplets(events: list[Event], tups: tuple[bool, ...]) -> list[Event]:
    flags = iter(tups)
    return [replace(e, tup=next(flags), dur_set=True) if e.kind in TIMED and not e.grace else e for e in events]


def read_twice(events: list[Event], q: Fraction) -> list[Event]:
    """A voice too long for its `q` quarters whatever its triplets, without the
    notes that are the one before them once more: alike, and at its very place
    (repeated chords)."""
    over = layer_quarters(events) - q
    if over <= 0 or triplet_ways(events, q):
        return events
    out: list[Event] = []
    for e in events:
        p = out[-1] if out else None
        if over > 0 and p is not None and p.kind == e.kind == "note" and not (p.grace or e.grace) \
                and p.x is not None and e.x is not None and abs(e.x - p.x) < TWICE \
                and (p.dur, p.dots) == (e.dur, e.dots) and [h.pos for h in p.heads] == [h.pos for h in e.heads]:
            over -= e.quarters
            continue
        out.append(e)
    return out


def one_off(events: list[Event], q: Fraction) -> str:
    """A long run of one value, too long by about half: triplets without their
    3, of which one was read too often or not at all (thirteen eighths in 4/4,
    or eleven that no other voice says how to split). Marks them, in place, and
    says which of the two."""
    at = [i for i, e in enumerate(events) if e.kind in TIMED and not e.grace]
    alike = {(events[i].dur, events[i].dots, events[i].length) for i in at}
    if len(at) < 7 or len(alike) != 1 or events[at[0]].dots or events[at[0]].length is not None:
        return ""
    each = replace(events[at[0]], tup=False).quarters * Fraction(2, 3)
    off = next((len(at) - n for n in (len(at) - 1, len(at) + 1) if each * n == q and not n % 3), 0)
    if each > Fraction(2, 3) or not off:
        return ""
    for i in at:
        events[i] = replace(events[i], tup=True, dur_set=True)
    return "triplets without their 3, one note too " + ("many" if off > 0 else "few")


def fit_bar(bar: Bar, q: Fraction, said: list[str] | None = None,
            rests_first: bool = False) -> tuple[Bar, Fraction]:
    """Hold one voice's bar to the length the voices agree on: with
    `rests_first` (a piano's voices) triplets without a 3 are found first
    (`bare_triplets`), marks nobody printed come off (`false_triplets`), or a
    rest read too long is shortened (`short_rest`), then events past it are
    dropped; -> (bar, quarters still missing, to be filled with rest). What
    was done other than dropping goes into `said`."""
    if bar.whole_rest and any(e.kind == "note" for e in bar.events):
        # a whole-bar rest among the voice's notes is none of its own (the rest of
        # a voice beside it, or a misread: Tosti, Lamento d'amore b. 78, a dotted
        # quarter chord, then "r.bar", then the bar's last chord): left out
        bar = Bar([e for e in bar.events if e.kind != "barrest"], bar.barline)
        if said is not None:
            said.append("a whole-bar rest among its notes left out")
    if bar.whole_rest or q <= 0:
        return bar, Fraction(0)
    events = list(bar.events)
    if rests_first:
        over = Bar(events).quarters - q
        if bare_triplets(events, over):
            done = "triplets without their 3"
        elif over > 0 and (slip := one_off(events, q)):
            done = slip
        elif false_triplets(events, -over):
            done = "triplets nobody printed taken off"
        else:
            done = "a rest read too long shortened" if short_rest(events, over) else ""
        if done and said is not None:
            said.append(done)
    timed = [i for i, e in enumerate(events) if e.kind in TIMED and not e.grace]
    while timed and Bar(events).quarters > q:
        i = timed.pop()
        start = Bar(events[:i]).quarters
        fits = value_of(q - start) if start < q and not events[i].tup and events[i].length is None else None
        if fits:
            # it begins inside the bar: held to the barline (a final long note in
            # a breve bar, a half read as a whole) rather than lost
            events[i] = replace(events[i], dur=fits[0], dots=fits[1], dur_set=True)
        else:
            events.pop(i)
    # what is left must be a length rests can say: a triplet group read short
    # by a note that is no triplet (two triplet 16ths and a 32nd) leaves 1/24 of
    # a quarter, which text2music cannot write, and the bar would end early
    while timed and not fillable(q - Bar(events).quarters):
        events.pop(timed.pop())
    timed = [i for i, e in enumerate(events) if e.kind in TIMED and not e.grace]
    if q == 8 and len(timed) == 1 and events[timed[0]].kind == "note" \
            and events[timed[0]].dur == "1" and not events[timed[0]].dots and not events[timed[0]].tup:
        # a breve bar of ONE whole note: an edition's |o| breve (at a cadence,
        # tied over) read as a whole -- not a whole and a rest nobody printed
        events[timed[0]] = replace(events[timed[0]], dur="B", dots=0, dur_set=True)
    out = Bar(events, bar.barline)
    return out, max(Fraction(0), q - out.quarters)


def bar_count(counts: list[int]) -> int:
    """The bars of a system whose voices read `counts` bars: what most of them
    read, a tie the longer. Whoever numbers bars counts them so (`even_bars`)."""
    tally = Counter(counts)
    if not tally:
        return 0
    most = max(tally.values())
    return max(n for n, k in tally.items() if k == most)


def even_bars(staves: list[list[Bar]], where: str, first_bar: int, voices: list[str],
              warn: list[str]) -> list[list[Bar]]:
    """A system's voices held to the bar count most of them read (a tie keeps
    the longer). Barlines run through a system, so a voice with more bars read
    a barline that is not there: the two bars it parts are read as one, where
    they make the bar the other voices fill best -- not an empty bar given to
    every other voice, which puts the whole system (and every later system's
    bar numbers) a bar out. A voice with fewer bars is filled at the end, as
    before (`work_file`)."""
    if len({len(s) for s in staves}) < 2:
        return staves
    nbars = bar_count([len(s) for s in staves])
    out: list[list[Bar]] = []
    for k, s in enumerate(staves):
        if len(s) <= nbars:
            out.append(s)
            continue
        others = Counter(b.quarters for i, t in enumerate(staves) if i != k
                         for b in t if not b.whole_rest and b.quarters > 0)
        q = others.most_common(1)[0][0] if others else None
        s = list(s)
        name = voices[k] if k < len(voices) else f"staff {k + 1}"
        while len(s) > nbars:
            j = min(range(len(s) - 1), key=lambda j: _join_cost(s[j], s[j + 1], q))
            warn.append(f"{where}: {name} has {len(s)} bars, others {nbars}: a barline too many, "
                        f"bar {first_bar + j} read on into the next")
            s[j:j + 2] = [join_bars(s[j], s[j + 1])]
        out.append(s)
    return out


def stray_keys(parsed: list[list[list[Bar]]], voices: list[str], warn: list[str]) -> None:
    """A key signature one voice reads at a system's start, where no other
    voice changes key and the voice is back to its old one in the next system,
    is a misread (a tie's arc by the clef read as a flat, Knüpfer, A-R): it is
    dropped. Voices may keep different signatures throughout (partial
    signatures); this only takes back a change that does not last."""
    def start_key(staves: list[list[Bar]], k: int) -> Event | None:
        if k >= len(staves) or not staves[k]:
            return None
        return next((e for e in staves[k][0].events if e.kind == "key"), None)

    nst = max((len(s) for s in parsed), default=0)
    cur: list[str | None] = [None] * nst
    for n, staves in enumerate(parsed):
        starts = [start_key(staves, k) for k in range(nst)]
        changed = [k for k in range(nst) if starts[k] and cur[k] and starts[k].value != cur[k]]
        if len(changed) == 1 and n + 1 < len(parsed):
            k = changed[0]
            nxt = start_key(parsed[n + 1], k)
            if nxt is not None and nxt.value == cur[k]:
                name = voices[k] if k < len(voices) else f"voice {k + 1}"
                warn.append(f"system {n + 1}: {name} read {starts[k].value} for one system only, "
                            f"others kept theirs: {cur[k]} kept")
                starts[k].value = cur[k]
        for k in range(nst):
            for bar in staves[k] if k < len(staves) else []:
                for e in bar.events:
                    if e.kind == "key":
                        cur[k] = e.value


def one_key(parsed: list[list[list[Bar]]], warn: list[str]) -> None:
    """The staves of a song or of a piano share their key signature (a
    madrigal's voices need not: `stray_keys`). Where they read different ones
    in a bar, most staves' reading is taken for all; with no majority the one
    every staff begins the next system with, or else the key kept so far.
    Three staves reading a change to five flats as 7f, 7s and none (Lieder
    lc5084888) made a file text2music refuses."""
    def last_key(st: list[Bar], j: int) -> Event | None:
        return next((e for e in reversed(st[j].events) if e.kind == "key"), None) if j < len(st) else None

    cur: str | None = None
    for n, staves in enumerate(parsed):
        nbars = max((len(st) for st in staves), default=0)
        for j in range(nbars):
            keys = [last_key(st, j) for st in staves]
            if not any(keys):
                continue
            read = [e.value if e else cur for e in keys]
            votes = Counter(v for v in read if v)
            best, count = votes.most_common(1)[0]
            if count < len(staves):
                if 2 * count <= len(staves):
                    # a staff that begins without one says no sharps or flats, as key.0 does
                    nxt = [last_key(st, 0) for st in parsed[n + 1]] if n + 1 < len(parsed) else []
                    after = {e.value if e else "key.0" for e in nxt} if any(nxt) else set()
                    later = any(last_key(st, i) for st in staves for i in range(j + 1, nbars))
                    best = next(iter(after)) if len(after) == 1 and not later else cur or best
                warn.append(f"system {n + 1}, bar {j + 1} of it: its staves read {', '.join(v or 'no key' for v in read)}: {best} taken")
                for st, e in zip(staves, keys):
                    if e:
                        e.value = best
                    elif best != cur and j < len(st):
                        at = next((i for i, x in enumerate(st[j].events) if x.kind != "clef"), len(st[j].events))
                        st[j].events.insert(at, Event("key", value=best))
            cur = best


BAR_RANK = {":|": 2, "||": 1, "|": 0}


def even_barlines(staves: list[list[Bar]], where: str, first_bar: int, warn: list[str]) -> list[list[Bar]]:
    """Every voice ends a bar with the barline most of them read (a tie: the
    stronger, a repeat over a double bar over a plain one). The barline runs
    through the system, and text2music refuses voices that differ on one: a
    `:||:` read as a repeat by three voices and as `||` by two (Knüpfer, A-R)."""
    for j in range(max((len(s) for s in staves), default=0)):
        marks = [BAR_T2M.get(s[j].barline, "|") for s in staves if j < len(s)]
        if len(set(marks)) < 2:
            continue
        tally = Counter(marks)
        mark = max(tally, key=lambda m: (tally[m], BAR_RANK.get(m, 0)))
        line = next(s[j].barline for s in staves if j < len(s) and BAR_T2M.get(s[j].barline, "|") == mark)
        warn.append(f"{where}: bar {first_bar + j} ends with {mark} in {tally[mark]} voices, "
                    + ", ".join(f"{m} in {n}" for m, n in tally.items() if m != mark) + f": all {mark}")
        for s in staves:
            if j < len(s):
                s[j] = replace(s[j], barline=line)
    return staves


def _join_cost(a: Bar, b: Bar, q: Fraction | None) -> tuple[int, Fraction, bool, Fraction]:
    """How badly two neighbouring bars make one: (a whole-bar rest or a double
    or repeat barline between them, how far they miss the bar together, whether
    the first is already full -- a barline after a full bar is a real one --,
    minus how far each misses it alone)."""
    hard = int(a.whole_rest or b.whole_rest) + int(a.barline not in ("bar", ""))
    if q is None:
        return hard, a.quarters + b.quarters, False, Fraction(0)
    return (hard, abs(a.quarters + b.quarters - q), a.quarters >= q,
            -(abs(a.quarters - q) + abs(b.quarters - q)))


IMPLICIT_RUN = 3   # bars in a row that every voice fills alike with a new length: a time sign not read


COMMON = {"time.C", "time.C|"}


def _sign_len(tok: str | None) -> Fraction | None:
    """'time.3/2' -> 6 quarters; a sign without plain numbers -> None."""
    if not tok:
        return None
    num, _, den = tok.split(".", 1)[1].partition("/")
    return Fraction(int(num) * 4, int(den)) if num.isdigit() and den.isdigit() and int(den) else None


def _bar_value(q: Fraction | None) -> bool:
    """A length a meter can say (no triplet remainder)."""
    return q is not None and q > 0 and q.denominator in (1, 2, 4, 8)


def _triplet_length(bar: Bar, others: list[Fraction]) -> Fraction:
    """How long a piano staff's bar is: as its longest voice counts, unless
    triplets printed without their 3 make it one of `others` (the printed
    meter first, then what the bar's other voices count)."""
    long = bar.quarters
    for c in others:
        if 0 < c < long and _bar_value(c) and all(
                bare_triplets(list(ly), layer_quarters(ly) - c) for ly in bar.layers if layer_quarters(ly) > c):
            return c
    return long


def meter_plan(parsed: list[list[list[Bar]]], piano: int = 0) -> list[list[tuple[Fraction, str | None]]]:
    """Per system, per bar: (its length, the meter change written before it or None).

    text2music lays its barlines by the meter, so every bar must fill it: a bar of
    another length moves every later barline of its voice, and a `||` off its
    barline does not compile -- also when all voices misread one bar alike, as a
    homophonic triplet bar easily is. So the length changes only at a time sign
    Lector reads (to what most voice-bars fill up to the next sign, else the
    sign's numbers) or where IMPLICIT_RUN bars in a row agree on a new length in
    every voice with notes (a sign it missed). Whole-bar rests do not vote.
    The lowest `piano` staves are a piano's: its triplets are seldom marked
    past the first bar, so twelve eighths under a C vote for four quarters
    (`_triplet_length`), and C and its cut mean four."""
    nst = max((len(st) for st in parsed), default=1)
    flat: list[tuple[int, int, Counter[Fraction]]] = []
    columns: list[tuple[list[Bar], list[Bar]]] = []       # per bar: the sung staves', the piano's
    signs: dict[int, str] = {}
    for n, staves in enumerate(parsed):
        for j in range(max((len(s) for s in staves), default=0)):
            bars = [s[j] for s in staves if j < len(s)]
            for b in bars:
                sounded = False
                for e in b.events:
                    if e.kind in TIMED and not e.grace:
                        sounded = True
                    elif e.kind == "time":
                        # a sign after the notes is a courtesy one: it heads the next bar
                        signs.setdefault(len(flat) + (1 if sounded else 0), e.value)
            flat.append((n, j, Counter(b.quarters for b in bars if not b.whole_rest and b.quarters > 0)))
            if piano:
                k = max(0, len(staves) - piano)
                columns.append(([s[j] for s in staves[:k] if j < len(s)], [s[j] for s in staves[k:] if j < len(s)]))
    said: Fraction | None = None
    for i, (sung, hands) in enumerate(columns):
        said = _sign_len(signs[i]) or (Fraction(4) if signs[i] in COMMON else None) if i in signs else said
        sound = [b for b in (*sung, *hands) if not b.whole_rest and b.quarters > 0]
        others = [*([said] if said else []), *sorted({layer_quarters(ly) for b in sound for ly in b.layers})]
        flat[i] = (*flat[i][:2], Counter(_triplet_length(b, others) if any(b is h for h in hands) and b.quarters != said
                                         else b.quarters for b in sound))

    def agreed(i: int) -> Fraction | None:
        v = flat[i][2]
        return next(iter(v)) if len(v) == 1 and sum(v.values()) >= min(2, nst) else None

    starts = sorted({0} | {i for i in signs if 0 < i < len(flat)})
    section: dict[int, Fraction] = {}
    prev = Fraction(4)
    for lo, hi in zip(starts, [*starts[1:], len(flat)]):
        votes: Counter[Fraction] = Counter()
        for i in range(lo, hi):
            votes.update(flat[i][2])
        top = votes.most_common()
        tied = [v for v, c in top if c == top[0][1]] if top else []
        sign_len = _sign_len(signs.get(lo))
        mode = sign_len if sign_len in tied else tied[0] if tied else None    # a tie: the sign says
        prev = section[lo] = mode if _bar_value(mode) else _sign_len(signs.get(lo)) or prev  # type: ignore[assignment]
    plan: list[list[tuple[Fraction, str | None]]] = [[] for _ in parsed]
    cur: Fraction | None = None
    for i, (n, _, _) in enumerate(flat):
        new = section.get(i, cur) or Fraction(4)
        run = [agreed(k) for k in range(i, min(i + IMPLICIT_RUN, len(flat)))]
        if len(run) == IMPLICIT_RUN and _bar_value(run[0]) and run[0] != new and all(r == run[0] for r in run):
            new = run[0]  # type: ignore[assignment]
        change = meter_text(signs.get(i), new) if cur is not None and new != cur else None
        cur = new
        plan[n].append((cur, change))
    return plan


def meter_text(time_tok: str | None, bar_len: Fraction) -> str:
    if time_tok:
        body = time_tok.split(".", 1)[1]
        if "/" in body:
            num, den = body.split("/", 1)
            if num.isdigit() and den.isdigit() and Fraction(int(num) * 4, int(den)) == bar_len:
                return f"{num}/{den}"
    table = {Fraction(4): "4/4", Fraction(8): "2/1", Fraction(2): "2/4", Fraction(3): "3/4", Fraction(6): "3/2",
             Fraction(12): "3/1", Fraction(16): "4/1"}
    if bar_len in table:
        return table[bar_len]
    return f"{bar_len.numerator}/{4 * bar_len.denominator}" if bar_len.denominator in (1, 2, 4, 8) else "4/4"


def continuo_voices(parsed: list[list[list[Bar]]]) -> set[int]:
    """The voices figured in enough of their bars (a fifth, at least 3) to be a continuo part."""
    out = set()
    for k in range(max((len(s) for s in parsed), default=0)):
        bars = [b for staves in parsed if k < len(staves) for b in staves[k]]
        figured = sum(1 for b in bars if any(e.figs for e in b.events))
        if figured >= max(3, len(bars) / 5):
            out.add(k)
    return out


def ficta_to_figures(parsed: list[list[list[Bar]]], voices: list[str], warn: list[str]) -> None:
    """On a continuo part an accidental over a note is a figure (a raised or
    lowered third), not ficta: printed over the staff, the two look alike and
    Lector reads it as either, or both. It becomes the note's first figure
    column, or goes if that figure was read as well. On a note whose figures
    keep places (`{_ _ 6}`) it takes the empty first place, and goes beside a
    figure there. Continuo parts carry no
    ficta in the editions read so far (Knüpfer, A-R 1999: 26 such marks, none
    ficta)."""
    for k in sorted(continuo_voices(parsed)):
        moved = 0
        for staves in parsed:
            for bar in staves[k] if k < len(staves) else []:
                for e in bar.events:
                    fic = next((h.fic for h in e.heads if h.fic in FIG_ACC), None)
                    if e.kind != "note" or fic is None:
                        continue
                    for h in e.heads:
                        h.fic = None
                    acc = FIG_ACC[fic]
                    if e.figs[:1] == [FIG_GAP_T2M]:
                        e.figs[0] = acc                 # nothing stood on the note: the accidental does
                    elif acc not in e.figs and FIG_GAP_T2M not in e.figs:
                        e.figs.insert(0, acc)           # (with places, put first it would move the others)
                    moved += 1
        if moved:
            name = voices[k] if k < len(voices) else f"voice {k + 1}"
            warn.append(f"{name}: a continuo part, {moved} accidental(s) over notes read as figures, not ficta")


def _even(blocks: list[SystemRead], names: list[str], warn: list[str]) -> list[list[list[Bar]]]:
    """Each system's staves parsed, held to one bar count and one barline per bar."""
    return [even_barlines(even_bars([parse_tokens(t) for t in b.staves], f"system {n}", b.first_bar, names, warn),
                          f"system {n}", b.first_bar, warn) for n, b in enumerate(blocks, 1)]


def _sung_head(parsed: list[list[list[Bar]]], nst: int) -> tuple[list[VoiceState], list[str], str, str | None]:
    """The sung voices' states as the first system sets them: clef per voice,
    the signature and time sign (the first voice to read one)."""
    states = [VoiceState() for _ in range(nst)]
    clefs, key, time_tok = [], "key.0", None
    for k in range(nst):
        first = parsed[0][k] if parsed and k < len(parsed[0]) else []
        c = next((e.value for b in first for e in b.events if e.kind == "clef"), "clef.G2")
        clefs.append(c)
        states[k].clef = c
        kk = next((e.value for b in first[:1] for e in b.events if e.kind == "key"), None)
        if kk:
            key = kk
        t = next((e.value for b in first[:1] for e in b.events if e.kind == "time"), None)
        time_tok = time_tok or t
    for st in states:
        st.key = key
    return states, clefs, key, time_tok


def _sung_lines(n: int, b: SystemRead, staves: list[list[Bar]], nbars: int, plan: list[tuple[Fraction, str | None]],
                bar_len0: Fraction, states: list[VoiceState], voices: list[str], warn: list[str],
                say_meter: bool = True) -> list[str]:
    """One system's sung voices: a line each, and its lyrics under it."""
    lens = [q for q, _ in plan]
    changes = [c for _, c in plan]
    lines: list[str] = []
    for k in range(len(states)):
        st = states[k]
        st.dur = None                                     # restate durations per block
        notes: list[str] = []
        lyr: list[str] = []
        bars = staves[k] if k < len(staves) else []
        for j in range(nbars):
            q = lens[j] if j < len(lens) else bar_len0
            said: list[str] = []
            bar, short = fit_bar(bars[j] if j < len(bars) else Bar([], "bar"), q, said)
            where = f"system {n}: {voices[k]} bar {b.first_bar + j}"
            if j >= len(bars) or not bars[j].events:
                warn.append(f"{where} read empty, filled with a rest")
            elif said:
                warn.append(f"{where} read {bars[j].quarters} quarters for {q}: {'; '.join(said)}")
            elif len(bar.events) < len(bars[j].events):
                warn.append(f"{where} read {bars[j].quarters} quarters for {q}: last events dropped")
            elif bar.quarters < bars[j].quarters:
                warn.append(f"{where} read {bars[j].quarters} quarters for {q}: last note held to the barline")
            elif bar.quarters > bars[j].quarters:
                warn.append(f"{where} read {bars[j].quarters} quarters for {q}: one note, read as a breve")
            elif short:
                warn.append(f"{where} read {bars[j].quarters} quarters for {q}: rest added")
            nt, ly = bar_t2m(bar, st, q, warn, f"{n}/{k}")
            if short > 0:
                # keep the voice on the barlines (a misread value must not shift the
                # rest of the piece, and `||`/repeats must fall on a barline)
                nt = nt[:-1] + ["r" + d for d in fill_rests(short)] + nt[-1:]
                st.dur = None
                st.tied_from = None
            if say_meter and k == 0 and j < len(changes) and changes[j]:
                nt = [f"meter:{changes[j]}", *nt]            # one voice says it for all
            notes += nt
            lyr += ly
        lines.append(f"{voices[k]}: " + " ".join(notes))
        if any(x not in ("*",) for x in lyr) and any(x not in ("_", "*") for x in lyr):
            lines.append("> " + " ".join(lyr))
    return lines


def _short_voices(staves: list[list[Bar]], nbars: int, names: list[str], n: int, warn: list[str]) -> None:
    for k, s in enumerate(staves):
        if len(s) != nbars:
            warn.append(f"system {n}: {names[k] if k < len(names) else f'staff {k + 1}'} has {len(s)} bars, "
                        f"others {nbars}")


def work_file(blocks: list[SystemRead], voices: list[str] | None = None, title: str = "untitled",
              warnings: list[str] | None = None) -> str:
    warn = warnings if warnings is not None else []
    nst = max((len(b.staves) for b in blocks), default=0)
    voices = voices or DEFAULT_VOICES.get(nst, [f"V{k + 1}" for k in range(nst)])
    parsed = _even(blocks, voices, warn)
    stray_keys(parsed, voices, warn)
    ficta_to_figures(parsed, voices, warn)
    # header from the first system: clefs, signature, meter
    states, clefs, key, time_tok = _sung_head(parsed, nst)
    plan = meter_plan(parsed)
    bar_len0 = next((p[0][0] for p in plan if p), Fraction(4))
    lines = [f"title: {title}", f"meter: {meter_text(time_tok, bar_len0)}", "staves: voices",
             "clefs: " + " ".join(clef_t2m(c) for c in clefs)]
    if key != "key.0":
        lines.append(f"signature: {key_t2m(key)}")
    lines.append("")
    for n, (b, staves) in enumerate(zip(blocks, parsed), 1):
        nbars = max((len(s) for s in staves), default=0)
        _short_voices(staves, nbars, voices, n, warn)
        lines.append(f"## {n} (bars {b.first_bar}-{b.first_bar + nbars - 1})")
        lines += _sung_lines(n, b, staves, nbars, plan[n - 1], bar_len0, states, voices, warn)
        lines.append("")
    return "\n".join(lines)


# --- piano: a grand staff, voices on each staff ---------------------------------------
PIANO_VOICES = (("RH", "RH2", "RH3"), ("LH", "LH2", "LH3"))
# a barline before a bar that opens a repeat: Gradus's work file ends the bar
# with `|` and writes `|:` after it, or `:|:` where one repeat closes as the next opens
OPEN_REPEAT = {"|": "| |:", ":|": ":|:", "||": "| |:"}
MAX_LAYERS = 3                      # voices a staff may hold (text2music's limit)


@dataclass
class StaffState:
    """One staff of the grand staff through the piece: its clef and signature
    as printed (read in its first voice), what text2music has been told of
    them (it changes either only at a barline), and per voice the sticky
    duration and the notes tied on."""
    clef: str
    key: str = "key.0"
    t2m_clef: str = ""
    t2m_key: str = "key.0"
    durs: list[str | None] = field(default_factory=lambda: [None] * MAX_LAYERS)
    ties: list[dict[int, int] | None] = field(default_factory=lambda: [None] * MAX_LAYERS)
    barline: str = "bar"            # the barline before the bar being written


def _spell(h: Head, dia: int, sig: dict[str, int], carry: dict[int, int], sounded: dict[int, int],
           tied: dict[int, int] | None, shown: dict[str, int] | None = None) -> tuple[int, str]:
    """A notehead's alteration and its text2music pitch, the bar's carry applied.
    `sig` is the key it is read in, `shown` the one text2music reads it in (they
    differ after a key change in mid-bar, which text2music sets at the next barline)."""
    letter, octave = LETTERS[dia % 7], dia // 7
    if h.acc is not None:
        alter = ACC_ALTER[h.acc]
        carry[dia] = alter
    elif dia in carry:
        alter = carry[dia]
    elif tied and dia in tied:
        alter = tied[dia]
    else:
        alter = sig.get(letter, 0)
    default = (sig if shown is None else shown).get(letter, 0)
    if alter != default:
        acc = ALTER_T2M[alter]
    elif sounded.get(dia, alter) != alter or h.acc == "n":
        acc = ALTER_T2M[alter]          # back to the key's own: said, as in `bar_t2m`
    else:
        acc = ""
    fic = f"({ACC_T2M[h.fic]})" if h.fic else ""
    return alter, f"{letter}{acc}{fic}{octave}"


def _t2m_quarters(e: Event) -> Fraction:
    """An event's length as text2music writes it: it has no 64th, one is a 32nd."""
    return replace(e, dur="32").quarters if e.dur == "64" and e.length is None else e.quarters


def sayable(events: list[Event], warn: list[str], where: str) -> list[Event]:
    """A voice's bar with its 64ths written as 32nds and the time that adds
    taken from the nearest note that can give it (a dotted 32nd before a 64th
    becomes a 32nd), so the bar still fills its length."""
    timed = [i for i, e in enumerate(events) if e.kind in TIMED and not e.grace]
    excess = sum((_t2m_quarters(events[i]) - events[i].quarters for i in timed), Fraction(0))
    if not excess:
        return events
    first = next(i for i in timed if events[i].dur == "64")
    out = list(events)
    values = [(d, dots, base * (2 - Fraction(1, 2 ** dots))) for d, base in DUR_Q.items() if d != "64"
              for dots in (0, 1, 2)]
    for i in sorted(timed, key=lambda i: (abs(i - first), -events[i].quarters)):
        e = out[i]
        if excess <= 0:
            break
        if e.dur == "64" or e.tup or e.length is not None:
            continue
        # the shortest value it can be cut to without giving more than is needed
        fits = [v for v in values if v[2] < e.quarters and e.quarters - v[2] <= excess]
        if fits:
            d, dots, v = min(fits, key=lambda v: v[2])
            excess -= e.quarters - v
            out[i] = replace(e, dur=d, dots=dots, dur_set=True)
    merged = 0
    while excess >= Fraction(1, 8):
        # a cadenza of 64ths no note can make room for: two of them become one 32nd
        # (the second note is lost; text2music has no 64th -- Gradus could learn it)
        j = next((i for i in range(len(out) - 1) if out[i].dur == "64" and out[i + 1].dur == "64"
                  and out[i].kind in TIMED and out[i + 1].kind in TIMED
                  and not out[i].grace and not out[i + 1].grace), None)
        if j is None:
            break
        out[j:j + 2] = [replace(out[j], dur="32", dur_set=True, tie=out[j + 1].tie)]
        excess -= Fraction(1, 8)
        merged += 1
    if merged:
        warn.append(f"{where}: {merged} pair(s) of 64th notes written as one 32nd each")
    if excess:
        warn.append(f"{where}: 64th notes written as 32nds, the bar runs {excess} quarters over")
    elif not merged:
        warn.append(f"{where}: 64th notes written as 32nds, the time taken from the notes nearest them")
    return out


def piano_bar(layers: list[list[Event]], st: StaffState, q: Fraction, warn: list[str],
              where: str, meter_change: bool = False, opens: bool = False) -> list[list[str]]:
    """One staff's bar, voice by voice -> text2music tokens per voice (no barline).

    The clef and signature belong to the staff: read in its first voice, they
    hold for every voice from where they stand (by onset). text2music changes
    them only at a barline, so the first voice says there what is in force at
    the barline -- a change read later in the bar is said at the next one, two
    changes that undo each other not at all; a clef also waits while the bar
    begins with a held note. A printed accidental holds to the barline on its
    line or space in every voice of the staff, so the notes are spelled in the
    order they sound, all voices together."""
    layers = [sayable(ly, warn, where) for ly in layers]
    out: list[list[str]] = [[] for _ in layers]
    clef0, key0 = st.clef, st.key
    changes: list[tuple[Fraction, Event]] = []
    t = Fraction(0)
    for e in layers[0]:
        if e.kind in ("clef", "key"):
            changes.append((t, e))
            if e.kind == "clef":
                st.clef = e.value
            else:
                st.key = e.value
        elif e.kind in TIMED and not e.grace:
            t += e.quarters
        elif e.kind == "barrest":
            t += q                  # a sign after a whole-bar rest is for the next bar

    def in_force(at: Fraction, kind: str, start: str) -> str:
        v = start
        for o, e in changes:
            if o <= at and e.kind == kind:
                v = e.value
        return v

    bar_clef, bar_key = in_force(Fraction(0), "clef", clef0), in_force(Fraction(0), "key", key0)
    new_key = bar_key != st.t2m_key
    shown = key_alters(bar_key)                  # what text2music reads this bar's notes in
    order: list[tuple[Fraction, int, int]] = []
    for k, events in enumerate(layers):
        t = Fraction(0)
        for i, e in enumerate(events):
            if (e.kind in TIMED or e.kind == "barrest") and not e.grace:
                order.append((t, k, i))
                t += e.quarters if e.kind in TIMED else 0
    order.sort()
    carry: dict[int, int] = {}
    sounded: dict[int, int] = {}
    spelled: dict[tuple[int, int], tuple[list[tuple[int, int, str]], bool]] = {}
    # a tie over a repeat or double bar: text2music holds no value across one,
    # so the note is written again (its alteration still the tied note's)
    no_hold = {k for k in range(len(layers))} if st.barline not in ("bar", "") or opens else set()
    if meter_change or new_key:
        no_hold.add(0)              # nor after a key or meter change written at the barline
    for at, k, i in order:
        e = layers[k][i]
        if e.kind != "note":
            st.ties[k] = None
            continue
        sig = key_alters(in_force(at, "key", key0))
        bottom = clef_bottom(in_force(at, "clef", clef0))
        tied = st.ties[k]
        pitched: list[tuple[int, int, str]] = []
        for h in e.heads:
            dia = bottom + h.pos + 7 * e.ottava
            alter, text = _spell(h, dia, sig, carry, sounded, tied, shown)
            if all(p[0] != dia for p in pitched):
                pitched.append((dia, alter, text))
        hold = tied is not None and {p[0] for p in pitched} == set(tied) and k not in no_hold
        no_hold.discard(k)
        if not hold:
            sounded.update((p[0], p[1]) for p in pitched)
        st.ties[k] = {p[0]: p[1] for p in pitched} if e.tie else None
        spelled[(k, i)] = (pitched, hold)

    for k, events in enumerate(layers):
        toks = out[k]
        for i, e in enumerate(events):
            if e.kind in ("clef", "key", "time") or e.grace:
                continue
            if e.figs:
                warn.append(f"{where}: figures {' '.join(e.figs)} on a piano staff, dropped")
            if e.kind == "barrest":
                toks += ["r" + d for d in rest_values(q)]
                st.durs[k] = None
                continue
            if e.kind in ("rest", "space"):
                if e.length is not None:
                    toks += ["r" + d for d in fill_rests(e.length)]
                    st.durs[k] = None
                else:
                    d = dur_text(e)
                    toks.append("r" + (d if d != st.durs[k] else "") + ("^" if e.ferm else ""))
                    st.durs[k] = d
                continue
            pitched, hold = spelled[(k, i)]
            d = dur_text(e)
            dtext = d if d != st.durs[k] else ""
            st.durs[k] = d
            mark = "^" if e.ferm else ""
            if hold:
                toks.append("-" + dtext + mark)
            elif len(pitched) == 1:
                toks.append(pitched[0][2] + dtext + mark)
            else:
                toks.append("[" + " ".join(p[2] for p in pitched) + "]" + dtext + mark)
    lead: list[str] = []
    # a clef cannot stand before a hold (the tied value runs over the barline,
    # text2music refuses it): it waits -- the pitches are read already, the
    # clef only says where they are drawn
    if bar_clef != st.t2m_clef and not (out[0] and out[0][0].startswith("-")):
        lead.append(f"clef:{clef_t2m(bar_clef)}")
        st.t2m_clef = bar_clef
    if new_key:
        lead.append(f"signature:{key_t2m(bar_key)}")
        st.t2m_key = bar_key
    out[0] = lead + out[0]
    return out


def _piano_voices(parsed: list[list[list[Bar]]], warn: list[str], names: tuple[str, str] = ("RH", "LH")
                  ) -> list[list[str]]:
    """Each piano staff's voices (RH, RH2, ...; LH, ...): as many as it prints at
    once anywhere, MAX_LAYERS at most. `parsed` holds the two staves a system."""
    nl = [1, 1]
    for staves in parsed:
        for s, bars in enumerate(staves[:2]):
            for bar in bars:
                if len(bar.layers) > MAX_LAYERS:
                    warn.append(f"{names[s]}: {len(bar.layers)} voices read in a bar, the last dropped")
                nl[s] = max(nl[s], min(MAX_LAYERS, len(bar.layers)))
    return [list(PIANO_VOICES[s][:nl[s]]) for s in range(2)]


def _piano_head(parsed: list[list[list[Bar]]]) -> tuple[list[StaffState], str, str | None]:
    """The piano staves' states as the first system sets them (the header says
    their clefs and the signature), and the time sign read there."""
    first = parsed[0] if parsed else [[], []]
    states = []
    for s, default in enumerate(("clef.G2", "clef.F4")):
        c = next((e.value for bar in first[s] for e in bar.events if e.kind == "clef"), default)
        states.append(StaffState(c))
    key = next((e.value for bar in first[0][:1] for e in bar.events if e.kind == "key"), "key.0")
    time_tok = next((e.value for x in first for bar in x[:1] for e in bar.events if e.kind == "time"), None)
    for st in states:
        st.key = st.t2m_key = key
        st.t2m_clef = st.clef                      # the header says them
    return states, key, time_tok


def _piano_tokens(n: int, b: SystemRead, staves: list[list[Bar]], nbars: int,
                  plan: list[tuple[Fraction, str | None]], bar_len0: Fraction, opens: list[bool],
                  states: list[StaffState], labels: list[list[str]], written: list[dict[str, list[str]]],
                  warn: list[str], say_meter: bool = True, names: tuple[str, str] = ("RH", "LH")) -> None:
    """One system of the two piano staves -> its voices' tokens, appended to
    `written` (one dict a system: voice -> tokens; the system before it is
    reached back into when its last barline opens a repeat)."""
    lens = [q for q, _ in plan]
    changes = [c for _, c in plan]
    voice_toks: dict[str, list[str]] = {}
    written.append(voice_toks)
    lined: dict[tuple[int, int, int], tuple[list[Event], bool]] = {}      # (staff, voice, bar): with its triplets found
    for j in range(nbars):
        bar_len = lens[j] if j < len(lens) else bar_len0
        for bars in staves:
            if j < len(bars):
                bars[j].events, *bars[j].more = [read_twice(ly, bar_len) for ly in bars[j].layers]
        here = [(s, k, ly) for s in range(2) if j < len(staves[s]) for k, ly in enumerate(staves[s][j].layers)]
        found = lined_up([ly for _, _, ly in here], bar_len)
        for i, events in (found[0] if found else {}).items():
            lined[here[i][0], here[i][1], j] = events, found is not None and found[1]
    for s in range(2):
        st = states[s]
        st.durs = [None] * MAX_LAYERS                     # restate durations per block
        nl = len(labels[s])
        texts: list[list[str]] = [[] for _ in range(nl)]
        for j in range(nbars):
            q = lens[j] if j < len(lens) else bar_len0
            src = staves[s][j] if j < len(staves[s]) else Bar([], "bar")
            where = f"system {n}: {names[s]} bar {b.first_bar + j}"
            fitted: list[tuple[list[Event], Fraction]] = []
            for k in range(nl):
                layer = src.layers[k] if k < len(src.layers) else []
                said: list[str] = []
                lq = layer_quarters(layer)
                if (s, k, j) in lined:
                    layer, sure = lined[s, k, j]
                    said.append("its triplets set by what they stand " + ("under" if s else "over")
                                + ("" if sure else ", which could be read otherwise too"))
                fb, short = fit_bar(Bar(layer, src.barline), q, said, rests_first=True)
                if k == 0:
                    if not layer:
                        warn.append(f"{where} read empty, filled with a rest")
                    elif said:
                        warn.append(f"{where} read {lq} quarters for {q}: {'; '.join(said)}")
                    elif len(fb.events) < len(layer):
                        warn.append(f"{where} read {lq} quarters for {q}: last events dropped")
                    elif fb.quarters < lq:
                        warn.append(f"{where} read {lq} quarters for {q}: last note held to the barline")
                    elif short:
                        warn.append(f"{where} read {lq} quarters for {q}: rest added")
                elif len(fb.events) < len(layer):
                    warn.append(f"{where}, voice {k + 1}: read {lq} quarters for {q}: last events dropped")
                fitted.append((fb.events, short))
            said = say_meter and s == 0 and j < len(changes) and bool(changes[j])
            toks = piano_bar([f[0] for f in fitted], st, q, warn, where, said, opens[j])
            for k in range(nl):
                tk = toks[k]
                if opens[j]:                    # the barline before it opens a repeat
                    before = texts[k] if j else (written[-2].get(labels[s][k]) if len(written) > 1 else None)
                    if before:
                        before[-1] = OPEN_REPEAT.get(before[-1], before[-1])
                    else:
                        tk.insert(0, "|:")
                if fitted[k][1] > 0:
                    tk += ["r" + d for d in fill_rests(fitted[k][1])]
                    st.durs[k] = None
                    st.ties[k] = None
                tk.append(BAR_T2M.get(src.barline, "|") if src.barline else "|")
                st.barline = src.barline
                if said and k == 0:
                    tk.insert(0, f"meter:{changes[j]}")       # one voice says it for all
                texts[k] += tk
        for k in range(nl):
            voice_toks[labels[s][k]] = texts[k]


def _silent(labels: list[list[str]], written: list[dict[str, list[str]]], warn: list[str]) -> set[str]:
    """A piano staff's second or third voice that never sounds: left out (text2music's
    piano layout lays a silent voice by position, which can move a hand)."""
    silent = {label for row in labels for label in row[1:]
              if not any(t[:1] in "abcdefg[" for vt in written for t in vt.get(label, []))}
    if silent:
        warn.append(f"{', '.join(sorted(silent))}: no note read in the whole piece, left out")
    return silent


def piano_work_file(blocks: list[SystemRead], title: str = "untitled", warnings: list[str] | None = None,
                    clef_changes: bool = True) -> str:
    """Systems of a grand staff (treble staff, bass staff) -> a `staves: piano`
    work file: per staff as many voices as it prints at once anywhere (RH, RH2,
    LH, ...), each written in every system; a voice silent in a bar rests
    there (text2music hides a rest under another voice of its staff).

    A second or third voice that never sounds is left out: text2music lays
    each voice on the staff its register suggests, a silent one counting as
    middle C, which can put the left hand on the treble staff.
    `clef_changes=False` writes no `clef:` after the header (text2music's
    pitches are absolute: a clef only says how the notes are drawn)."""
    warn = warnings if warnings is not None else []
    names = ["RH", "LH"]
    parsed: list[list[list[Bar]]] = []
    for n, b in enumerate(blocks, 1):
        staves = list(b.staves)
        if len(staves) != 2:
            warn.append(f"system {n}: {len(staves)} staves read, a piano system has 2"
                        + (": the lowest two kept" if len(staves) > 2 else ""))
            staves = staves[-2:] if len(staves) > 2 else [*staves, *[[] for _ in range(2 - len(staves))]]
        bars = even_bars([parse_tokens(t) for t in staves], f"system {n}", b.first_bar, names, warn)
        parsed.append(even_barlines(bars, f"system {n}", b.first_bar, warn))
    stray_keys(parsed, names, warn)
    one_key(parsed, warn)
    labels = _piano_voices(parsed, warn)
    states, key, time_tok = _piano_head(parsed)
    plan = meter_plan(parsed, piano=2)
    bar_len0 = next((p[0][0] for p in plan if p), Fraction(4))
    lines = [f"title: {title}", f"meter: {meter_text(time_tok, bar_len0)}", "staves: piano",
             "clefs: " + " ".join(clef_t2m(st.clef) for st in states)]
    if key != "key.0":
        lines.append(f"signature: {key_t2m(key)}")
    lines.append("")
    heads: list[str] = []
    written: list[dict[str, list[str]]] = []      # per system: each voice's tokens
    for n, (b, staves) in enumerate(zip(blocks, parsed), 1):
        nbars = max((len(x) for x in staves), default=0)
        for s, x in enumerate(staves):
            if len(x) != nbars:
                warn.append(f"system {n}: {names[s]} has {len(x)} bars, the other {nbars}")
        opens = [any(j < len(x) and x[j].opens for x in staves) for j in range(nbars)]
        heads.append(f"## {n} (bars {b.first_bar}-{b.first_bar + nbars - 1})")
        _piano_tokens(n, b, staves, nbars, plan[n - 1], bar_len0, opens, states, labels, written, warn)
    silent = _silent(labels, written, warn)
    for head, voice_toks in zip(heads, written):
        lines.append(head)
        lines += [f"{label}: " + " ".join(t for t in toks if clef_changes or not t.startswith("clef:"))
                  for label, toks in voice_toks.items() if label not in silent]
        lines.append("")
    return "\n".join(lines)


# --- a song: voices over a piano -------------------------------------------------------
def song_work_file(blocks: list[SystemRead], voices: list[str], title: str = "untitled",
                   warnings: list[str] | None = None, clef_changes: bool = True) -> str:
    """Systems of sung staves over a piano's two -> a `staves: voices` work file
    in which the piano's voices are named for its hands (RH, RH2, ..., LH, ...),
    so text2music engraves them on a braced grand staff under the singers
    (0.20.0). `voices` names the sung staves, top first; the two staves below
    them are the piano. The singers are written as `work_file` writes voices
    (lyrics, figures), the hands as `piano_work_file` writes them (several
    voices a staff); bar counts, barlines and the meter are those of all the
    staves together, the meter said once, by the top voice. `clef_changes=False`
    writes no `clef:` after the header in the piano (`infer.piano_text`)."""
    warn = warnings if warnings is not None else []
    nv = len(voices)
    names = [*voices, "RH", "LH"]
    fixed: list[SystemRead] = []
    for n, b in enumerate(blocks, 1):
        staves = list(b.staves)
        if len(staves) != nv + 2:
            warn.append(f"system {n}: {len(staves)} staves read, the song has {nv + 2}")
            staves = staves[:nv + 2] + [[] for _ in range(nv + 2 - len(staves))]
        fixed.append(SystemRead(b.first_bar, staves))
    parsed = _even(fixed, names, warn)
    stray_keys(parsed, names, warn)
    one_key(parsed, warn)
    sung = [p[:nv] for p in parsed]
    piano = [p[nv:] for p in parsed]
    ficta_to_figures(sung, voices, warn)
    states, clefs, key, time_tok = _sung_head(sung, nv)
    labels = _piano_voices(piano, warn)
    hands, piano_key, piano_time = _piano_head(piano)
    if not nv:
        key, time_tok = piano_key, piano_time
    time_tok = time_tok or piano_time
    for st in hands:                                 # one signature for the score: the singers'
        st.key = st.t2m_key = key
    plan = meter_plan(parsed, piano=2)
    bar_len0 = next((p[0][0] for p in plan if p), Fraction(4))
    heads: list[str] = []
    sung_lines: list[list[str]] = []
    written: list[dict[str, list[str]]] = []
    for n, (b, staves) in enumerate(zip(fixed, parsed), 1):
        nbars = max((len(s) for s in staves), default=0)
        _short_voices(staves, nbars, names, n, warn)
        opens = [any(j < len(x) and x[j].opens for x in staves) for j in range(nbars)]
        heads.append(f"## {n} (bars {b.first_bar}-{b.first_bar + nbars - 1})")
        sung_lines.append(_sung_lines(n, b, staves[:nv], nbars, plan[n - 1], bar_len0, states, voices, warn))
        _piano_tokens(n, b, staves[nv:], nbars, plan[n - 1], bar_len0, opens, hands, labels, written, warn,
                      say_meter=not nv)
    silent = _silent(labels, written, warn)
    hand_voices = [(s, label) for s in range(2) for label in labels[s] if label not in silent]
    lines = [f"title: {title}", f"meter: {meter_text(time_tok, bar_len0)}", "staves: voices",
             "clefs: " + " ".join([*(clef_t2m(c) for c in clefs), *(clef_t2m(hands[s].clef) for s, _ in hand_voices)])]
    if key != "key.0":
        lines.append(f"signature: {key_t2m(key)}")
    lines.append("")
    for head, mine, voice_toks in zip(heads, sung_lines, written):
        lines.append(head)
        lines += mine
        lines += [f"{label}: " + " ".join(t for t in voice_toks[label] if clef_changes or not t.startswith("clef:"))
                  for _, label in hand_voices]
        lines.append("")
    return "\n".join(lines)
