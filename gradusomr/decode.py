"""Printed tokens -> the omr skill's work file (text2music, one block per system).

This is where music theory lives -- deterministic, so the network never has
to learn it:

- a note's pitch is its staff position read through the current clef;
- the key signature alters its letters; a printed accidental holds for that
  line or space to the barline (and across a tie), as modern editions do,
  and is written on EVERY note it affects (text2music never carries one);
- editorial ficta stay ficta: `f(#)4`, never folded into the note;
- a tie makes the next note a hold (`-`), which takes no syllable;
- a whole-bar rest gets the bar's length, measured from the other voices.

    blocks = [SystemRead(first_bar, [[tokens of staff 1], [tokens of staff 2], ...]), ...]
    text = work_file(blocks, voices=["Canto", ...], title="...")
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from fractions import Fraction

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
BAR_T2M = {"bar": "|", "bar.dbl": "||", "bar.end": "||", "bar.rptend": ":|", "bar.rptboth": ":|", "bar.rptstart": "|"}
DEFAULT_VOICES = {1: ["Cantus"], 2: ["Cantus", "Tenor"], 3: ["Cantus", "Tenor", "Bassus"],
                  4: ["Cantus", "Altus", "Tenor", "Bassus"], 5: ["Cantus", "Altus", "Quintus", "Tenor", "Bassus"],
                  6: ["Cantus", "Altus", "Quintus", "Sextus", "Tenor", "Bassus"]}


# --- tokens -> events ------------------------------------------------------------
@dataclass
class Head:
    pos: int
    acc: str | None = None
    fic: str | None = None


@dataclass
class Event:
    kind: str                       # note | rest | barrest | clef | key | time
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

    @property
    def quarters(self) -> Fraction:
        q = DUR_Q.get(self.dur, Fraction(1))
        add = q
        for _ in range(self.dots):
            add /= 2
            q += add
        return q * Fraction(2, 3) if self.tup else q


@dataclass
class Bar:
    events: list[Event]
    barline: str = "bar"

    @property
    def quarters(self) -> Fraction:
        return sum((e.quarters for e in self.events if e.kind in ("note", "rest") and not e.grace), Fraction(0))

    @property
    def whole_rest(self) -> bool:
        return any(e.kind == "barrest" for e in self.events)


def parse_tokens(tokens: list[str]) -> list[Bar]:
    """One staff's tokens -> its bars (a trailing bar without barline is kept, open)."""
    bars: list[Bar] = []
    cur: list[Event] = []
    pend_acc: str | None = None
    pend_fic: str | None = None
    pend_grace = False
    heads: list[Head] = []
    ev: Event | None = None
    in_syl: list[str] | None = None

    def flush_note() -> None:
        nonlocal heads, ev
        if heads:
            e = Event("note", heads=heads, grace=pend_grace)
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
            heads.append(Head(pos, pend_acc, pend_fic))
            pend_acc = pend_fic = None
        elif t == "ch":
            continue
        elif t.startswith("d."):
            flush_note()
            if ev is not None and ev.kind in ("note", "rest") and not ev.dur_set:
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
        elif t == "r":
            flush_note()
            ev = Event("rest")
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
                continue
            bars.append(Bar(cur, t))
            cur, ev = [], None
    flush_note()
    if cur:
        bars.append(Bar(cur, ""))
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
             (Fraction(1, 4), "/16")]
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


def fill_rests(q: Fraction) -> list[str]:
    """Rests filling exactly `q` quarters. When `q` carries a triplet remainder (a
    triplet group read short), triplet rests take it first, plain ones the rest."""
    if q <= 0:
        return []
    if _plain(q):
        return rest_values(q)
    for unit in (Fraction(1, 3), Fraction(1, 6)):
        c = unit
        while c <= q:
            if _plain(q - c) and _plain(c * Fraction(3, 2)):
                return [r + "t" for r in rest_values(c * Fraction(3, 2))] + rest_values(q - c)
            c += unit
    return rest_values(q)


def bar_t2m(bar: Bar, st: VoiceState, bar_len: Fraction, warn: list[str], where: str) -> tuple[list[str], list[str]]:
    """One bar -> (note tokens, lyric tokens). Updates the voice state."""
    notes: list[str] = list(st.pending)          # changes held over from the last bar
    st.pending.clear()
    lyr: list[str] = []
    carry: dict[int, int] = {}                   # dia -> alter, printed in this bar
    sig = key_alters(st.key)

    def put_change(token: str) -> None:
        # text2music sets a clef or signature change on a barline only: one read
        # after a note of this bar is written at the next barline (the pitches
        # here are already read through it)
        if any(not t.startswith(("clef:", "signature:")) for t in notes):
            st.pending.append(token)
        else:
            notes.append(token)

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
        if e.grace:
            continue
        if e.kind == "barrest":
            for d in rest_values(bar_len):
                notes.append("r" + d)
            st.dur = None
            st.tied_from = None
            continue
        if e.kind == "rest":
            d = dur_text(e)
            notes.append("r" + (d if d != st.dur else "") + ("^" if e.ferm else ""))
            st.dur = d
            st.tied_from = None
            continue
        bottom = clef_bottom(st.clef)
        pitched = []
        for h in e.heads:
            dia = bottom + h.pos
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
            acc = "" if alter == default else ALTER_T2M[alter]
            fic = f"({ACC_T2M[h.fic]})" if h.fic else ""
            pitched.append((dia, alter, f"{letter}{acc}{fic}{octave}"))
        d = dur_text(e)
        dtext = d if d != st.dur else ""
        st.dur = d
        mark = "^" if e.ferm else ""
        is_hold = (st.tied_from is not None and len(pitched) == 1 and pitched[0][0] == st.tied_from[0])
        if is_hold:
            notes.append("-" + dtext + mark)
        elif len(pitched) == 1:
            notes.append(pitched[0][2] + dtext + mark)
            lyr.append(_lyric(e, st))
        else:
            notes.append("[" + " ".join(p[2] for p in pitched) + "]" + dtext + mark)
            lyr.append(_lyric(e, st))
        st.tied_from = (pitched[-1][0], pitched[-1][1]) if e.tie else None
    notes.append(BAR_T2M.get(bar.barline, "|") if bar.barline else "|")
    return notes, lyr


def _lyric(e: Event, st: VoiceState) -> str:
    if e.syl:
        st.any_syl = True
        text = e.syl.replace(" ", "")
        return text + ("-" if e.cont else "")
    return "_" if st.any_syl else "*"


# --- systems -> work file --------------------------------------------------------------------
@dataclass
class SystemRead:
    first_bar: int
    staves: list[list[str]]         # tokens per staff, top to bottom


def fit_bar(bar: Bar, q: Fraction) -> tuple[Bar, Fraction]:
    """Hold one voice's bar to the length the voices agree on: events past it are
    dropped; -> (bar, quarters still missing, to be filled with rest)."""
    if bar.whole_rest or q <= 0:
        return bar, Fraction(0)
    events = list(bar.events)
    timed = [i for i, e in enumerate(events) if e.kind in ("note", "rest") and not e.grace]
    while timed and Bar(events).quarters > q:
        events.pop(timed.pop())
    out = Bar(events, bar.barline)
    return out, max(Fraction(0), q - out.quarters)


def bar_lengths(staves: list[list[Bar]], nbars: int, fallback: Fraction) -> list[Fraction]:
    """Per bar, its length: the piece's usual bar (`fallback`) unless every voice
    that has notes there agrees on another (whole-bar rests do not vote). One
    misread voice -- or several misread alike -- must not move a barline."""
    out = []
    for k in range(nbars):
        votes = Counter(s[k].quarters for s in staves if k < len(s) and not s[k].whole_rest and s[k].quarters > 0)
        if len(votes) == 1 and sum(votes.values()) >= min(2, len(staves)):
            out.append(next(iter(votes)))
        else:
            out.append(fallback)
    return out


def usual_bar(parsed: list[list[list[Bar]]]) -> Fraction:
    """The bar length most voice-bars of the whole piece fill."""
    votes = Counter(bar.quarters for staves in parsed for staff in staves for bar in staff
                    if not bar.whole_rest and bar.quarters > 0)
    return votes.most_common(1)[0][0] if votes else Fraction(4)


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


def work_file(blocks: list[SystemRead], voices: list[str] | None = None, title: str = "untitled",
              warnings: list[str] | None = None) -> str:
    warn = warnings if warnings is not None else []
    nst = max((len(b.staves) for b in blocks), default=0)
    voices = voices or DEFAULT_VOICES.get(nst, [f"V{k + 1}" for k in range(nst)])
    parsed = [[parse_tokens(t) for t in b.staves] for b in blocks]
    # header from the first system: clefs, signature, meter
    states = [VoiceState() for _ in range(nst)]
    clefs, key, time_tok = [], "key.0", None
    for k in range(nst):
        first = parsed[0][k] if k < len(parsed[0]) else []
        c = next((e.value for b in first for e in b.events if e.kind == "clef"), "clef.G2")
        clefs.append(c)
        states[k].clef = c
        kk = next((e.value for b in first[:1] for e in b.events if e.kind == "key"), None)
        if kk:
            key = kk
        t = next((e.value for b in first[:1] for e in b.events if e.kind == "time"), None)
        time_tok = time_tok or t
    for s in states:
        s.key = key
    bar_len0 = usual_bar(parsed)
    lines = [f"title: {title}", f"meter: {meter_text(time_tok, bar_len0)}", "staves: voices",
             "clefs: " + " ".join(clef_t2m(c) for c in clefs)]
    if key != "key.0":
        lines.append(f"signature: {key_t2m(key)}")
    lines.append("")
    for n, (b, staves) in enumerate(zip(blocks, parsed), 1):
        nbars = max((len(s) for s in staves), default=0)
        for k, s in enumerate(staves):
            if len(s) != nbars:
                warn.append(f"system {n}: {voices[k]} has {len(s)} bars, others {nbars}")
        lens = bar_lengths(staves, nbars, bar_len0)
        lines.append(f"## {n} (bars {b.first_bar}-{b.first_bar + nbars - 1})")
        for k in range(nst):
            st = states[k]
            st.dur = None                                     # restate durations per block
            notes: list[str] = []
            lyr: list[str] = []
            bars = staves[k] if k < len(staves) else []
            for j in range(nbars):
                q = lens[j] if j < len(lens) else bar_len0
                bar, short = fit_bar(bars[j] if j < len(bars) else Bar([], "bar"), q)
                where = f"system {n}: {voices[k]} bar {b.first_bar + j}"
                if j >= len(bars) or not bars[j].events:
                    warn.append(f"{where} read empty, filled with a rest")
                elif len(bar.events) < len(bars[j].events):
                    warn.append(f"{where} read {bars[j].quarters} quarters for {q}: last events dropped")
                elif short:
                    warn.append(f"{where} read {bars[j].quarters} quarters for {q}: rest added")
                nt, ly = bar_t2m(bar, st, q, warn, f"{n}/{k}")
                if short > 0:
                    # keep the voice on the barlines (a misread value must not shift the
                    # rest of the piece, and `||`/repeats must fall on a barline)
                    nt = nt[:-1] + ["r" + d for d in fill_rests(short)] + nt[-1:]
                    st.dur = None
                    st.tied_from = None
                notes += nt
                lyr += ly
            lines.append(f"{voices[k]}: " + " ".join(notes))
            if any(x not in ("*",) for x in lyr) and any(x not in ("_", "*") for x in lyr):
                lines.append("> " + " ".join(lyr))
        lines.append("")
    return "\n".join(lines)
