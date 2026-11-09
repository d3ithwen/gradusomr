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
  hold; a figure under a rest has no note to stand on and is dropped, with a
  warning.

    blocks = [SystemRead(first_bar, [[tokens of staff 1], [tokens of staff 2], ...]), ...]
    text = work_file(blocks, voices=["Canto", ...], title="...")
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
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
FIG_ACC = {"s": "#", "f": "b", "n": "n"}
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
    figs: list[str] = field(default_factory=list)   # figure columns, text2music: '6/4', '#'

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
    fig_rows: list[list[str]] | None = None      # the figure column being read
    fig_ev: Event | None = None                  # the event it stands at

    def close_figure() -> None:
        nonlocal fig_rows
        if fig_rows is not None and fig_ev is not None:
            text = figure_text(fig_rows)
            if text:
                fig_ev.figs.append(text)
        fig_rows = None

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
        if t == "fb":
            close_figure()
            flush_note()
            fig_rows, fig_ev = [[]], ev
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
    close_figure()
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
    sounded: dict[int, int] = {}                 # dia -> alter of the last note written there in this bar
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
        if e.figs and (e.kind != "note" or e.grace):
            what = "a grace note" if e.grace else "a rest"
            warn.append(f"{where}: figures {' '.join(e.figs)} under {what}, dropped")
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
            if alter != default:
                acc = ALTER_T2M[alter]
            elif sounded.get(dia, alter) != alter or h.acc == "n":
                acc = "n"          # a printed natural cancelling this bar's sharp/flat: say so (Gradus's check asks for it)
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
        # token joined by text2music's elision mark
        text = "‿".join(e.syl.split())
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


def fit_bar(bar: Bar, q: Fraction) -> tuple[Bar, Fraction]:
    """Hold one voice's bar to the length the voices agree on: events past it are
    dropped; -> (bar, quarters still missing, to be filled with rest)."""
    if bar.whole_rest or q <= 0:
        return bar, Fraction(0)
    events = list(bar.events)
    timed = [i for i, e in enumerate(events) if e.kind in ("note", "rest") and not e.grace]
    while timed and Bar(events).quarters > q:
        i = timed.pop()
        start = Bar(events[:i]).quarters
        fits = value_of(q - start) if start < q and not events[i].tup else None
        if fits:
            # it begins inside the bar: held to the barline (a final long note in
            # a breve bar, a half read as a whole) rather than lost
            events[i] = replace(events[i], dur=fits[0], dots=fits[1], dur_set=True)
        else:
            events.pop(i)
    timed = [i for i, e in enumerate(events) if e.kind in ("note", "rest") and not e.grace]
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
            s[j:j + 2] = [Bar(s[j].events + s[j + 1].events, s[j + 1].barline)]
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


def _sign_len(tok: str | None) -> Fraction | None:
    """'time.3/2' -> 6 quarters; a sign without plain numbers -> None."""
    if not tok:
        return None
    num, _, den = tok.split(".", 1)[1].partition("/")
    return Fraction(int(num) * 4, int(den)) if num.isdigit() and den.isdigit() and int(den) else None


def _bar_value(q: Fraction | None) -> bool:
    """A length a meter can say (no triplet remainder)."""
    return q is not None and q > 0 and q.denominator in (1, 2, 4, 8)


def meter_plan(parsed: list[list[list[Bar]]]) -> list[list[tuple[Fraction, str | None]]]:
    """Per system, per bar: (its length, the meter change written before it or None).

    text2music lays its barlines by the meter, so every bar must fill it: a bar of
    another length moves every later barline of its voice, and a `||` off its
    barline does not compile -- also when all voices misread one bar alike, as a
    homophonic triplet bar easily is. So the length changes only at a time sign
    Lector reads (to what most voice-bars fill up to the next sign, else the
    sign's numbers) or where IMPLICIT_RUN bars in a row agree on a new length in
    every voice with notes (a sign it missed). Whole-bar rests do not vote."""
    nst = max((len(st) for st in parsed), default=1)
    flat: list[tuple[int, int, Counter[Fraction]]] = []
    signs: dict[int, str] = {}
    for n, staves in enumerate(parsed):
        for j in range(max((len(s) for s in staves), default=0)):
            bars = [s[j] for s in staves if j < len(s)]
            for b in bars:
                sounded = False
                for e in b.events:
                    if e.kind in ("note", "rest") and not e.grace:
                        sounded = True
                    elif e.kind == "time":
                        # a sign after the notes is a courtesy one: it heads the next bar
                        signs.setdefault(len(flat) + (1 if sounded else 0), e.value)
            flat.append((n, j, Counter(b.quarters for b in bars if not b.whole_rest and b.quarters > 0)))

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
        mode = votes.most_common(1)[0][0] if votes else None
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
    column, or goes if that figure was read as well. Continuo parts carry no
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
                    if FIG_ACC[fic] not in e.figs:
                        e.figs.insert(0, FIG_ACC[fic])
                    moved += 1
        if moved:
            name = voices[k] if k < len(voices) else f"voice {k + 1}"
            warn.append(f"{name}: a continuo part, {moved} accidental(s) over notes read as figures, not ficta")


def work_file(blocks: list[SystemRead], voices: list[str] | None = None, title: str = "untitled",
              warnings: list[str] | None = None) -> str:
    warn = warnings if warnings is not None else []
    nst = max((len(b.staves) for b in blocks), default=0)
    voices = voices or DEFAULT_VOICES.get(nst, [f"V{k + 1}" for k in range(nst)])
    parsed = [even_barlines(even_bars([parse_tokens(t) for t in b.staves], f"system {n}", b.first_bar, voices, warn),
                            f"system {n}", b.first_bar, warn) for n, b in enumerate(blocks, 1)]
    stray_keys(parsed, voices, warn)
    ficta_to_figures(parsed, voices, warn)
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
    plan = meter_plan(parsed)
    bar_len0 = next((p[0][0] for p in plan if p), Fraction(4))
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
        lens = [q for q, _ in plan[n - 1]]
        changes = [c for _, c in plan[n - 1]]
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
                if k == 0 and j < len(changes) and changes[j]:
                    nt = [f"meter:{changes[j]}", *nt]            # one voice says it for all
                notes += nt
                lyr += ly
            lines.append(f"{voices[k]}: " + " ".join(notes))
            if any(x not in ("*",) for x in lyr) and any(x not in ("_", "*") for x in lyr):
                lines.append("> " + " ".join(lyr))
        lines.append("")
    return "\n".join(lines)
