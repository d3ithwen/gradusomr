# Copied from Gradus (server/scripts/omr/work.py) by tools/vendor_gradus.py -- change it there, then copy again.
"""The work file: a transcription in progress, one block per printed system.

    title: Mentre l'aura spirò
    meter: 4/4
    staves: voices
    clefs: G2 G2 G2v G2v F4

    ## 1 (bars 1-5)
    Canto: r/1 | r/1 | r/4 a4/4 c5/8 b4 a4 g4 | f4/4 a4 g#4/2 | a4/1 |
    > Nel ver- _ _ _ _ de Lau- ro,
    Alto: f4/1 | e4/4 f4/4. f4/8 g4/4 | …

The lines before the first `##` are text2music header lines and pass through
unchanged. A `## n (bars a-b)` block holds EVERY voice of one printed
system, so a system is read, checked and corrected as a unit. Notes are
text2music tokens (one accidental per note — text2music never carries one
through the bar; every bar closed by `|`, `||` or `:|`) plus one addition:
an EDITORIAL accidental, the ficta an edition prints above the staff, in
parentheses after the letter: `f(#)4`, `b(n)4`, `bb(n)4`. It keeps the
edition's suggestion apart from the notes; `assemble --ficta keep|drop`
decides what sounds.

A print may break a bar over two systems: a voice line then ends inside the
bar, without a barline, and the next system goes on with it — its range
begins with that bar (`## 6 (bars 11-12)`, `## 7 (bars 12-14)`). A double
bar or repeat sign may stand inside a bar too, where an edition prints a
repeat that begins on the upbeat: `c5/1 |: r/1 |` in a bar of two wholes.
It ends the bar only when the bar is full; text2music cuts the bar there.

This module parses the file, walks it in time (sticky durations, written
bars), checks its structure, finds accidentals a modern edition carries
through the bar but the transcription did not, lists the ficta, writes the
text2music score, and transposes the work file itself.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

from text2music.core import (
    compile_text,
    parse_key,
    parse_signature,
    signature_accidentals,
    signature_accidentals_of,
)

ACC = r"(?:##|x|bb|#|b|n)"
_DUR = r"(?:/(\d+)(\.{0,2})(t?))?"
_FIG = r"(\{[^}]*\})?"
NOTE_RE = re.compile(rf"^(\(?)([a-g])({ACC})?(?:\(({ACC})\))?(-?\d)?{_DUR}{_FIG}([\^'>_~]*)(\)?)$")
REST_RE = re.compile(rf"^r{_DUR}(\^?)(\)?)$")
HOLD_RE = re.compile(rf"^-{_DUR}{_FIG}(\^?)(\)?)$")
CHORD_RE = re.compile(rf"^(\(?)\[([^\]]*)\]{_DUR}{_FIG}([\^'>_~]*)(\)?)$")
MEMBER_RE = re.compile(rf"(?<![a-z])([a-g])({ACC})?(?:\(({ACC})\))?(-?\d)?(?=$|[\s/()])")
EDITORIAL_RE = re.compile(rf"(?<![a-z])([a-g])({ACC})?\(({ACC})\)")
BAR_END = {"|", "||", ":|", ":|:"}
_SETTLE = 8          # walks at most to learn the inline meter and key changes (`timeline`)
ZERO_RE = re.compile(r'^(!\S+|"[^"]*"|(?:meter|key|signature|sig|clef):\S+|\d+/\d+|O|O\.|O\||C\.|C\||\|:|[1-9]\.|fine)$', re.IGNORECASE)
# A voice line's tokens, split as text2music splits them (its `_TOKEN_RE`): a
# quoted text, a chord or a note whose figures in succession hold a space
# (`[c3 e3]/2{6 5}`, `b2/2{6/4 5/3}`) stay one token. A note may also carry an
# editorial accidental in parentheses before its figures (`f(#)3/2{6 5}`).
TOKEN_RE = re.compile(r'"[^"]*"|\(?\[[^\]]*\](?:/[^\s\]{]+)?(?:\{[^}]*\})?\S*|[^\s{\["]+\{[^}]*\}\S*|\S+')
SYSTEM_RE = re.compile(r"^##\s*(\d+)?\s*(?:\(\s*bars?\s+(-?\d+)\s*(?:[-–]\s*(-?\d+))?\s*\))?")
VOICE_RE = re.compile(r"^([A-Za-z][\w .'-]{0,31}?)\s*:\s*(.*)$")
ALTER = {"#": 1, "##": 2, "x": 2, "b": -1, "bb": -2, "n": 0}
ALTER_TEXT = {0: "n", 1: "#", 2: "##", -1: "b", -2: "bb"}
DUR_VALUES = {"00", "0", "1", "2", "4", "8", "16", "32"}


class WorkError(ValueError):
    pass


# --- the file ---------------------------------------------------------------------
@dataclass
class VoiceBlock:
    label: str
    notes: str
    lyrics: list[str]
    line: int


@dataclass
class SystemBlock:
    n: int
    first_bar: int | None
    last_bar: int | None
    voices: dict[str, VoiceBlock]
    line: int


@dataclass
class WorkFile:
    header: list[str]
    systems: list[SystemBlock]

    @property
    def voices(self) -> list[str]:
        out: list[str] = []
        for s in self.systems:
            out += [v for v in s.voices if v not in out]
        return out

    def header_value(self, key: str) -> str | None:
        for line in self.header:
            m = re.match(rf"^\s*{key}\s*:\s*(.*?)\s*(?://.*)?$", line, re.IGNORECASE)
            if m:
                return m.group(1)
        return None


def _strip_comment(text: str) -> str:
    return re.sub(r"\s//.*$|^//.*$", "", text).rstrip()


def parse_work(text: str) -> WorkFile:
    header: list[str] = []
    systems: list[SystemBlock] = []
    target: tuple[VoiceBlock, str] | None = None     # what an indented line continues
    for no, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        sm = SYSTEM_RE.match(line)
        if line.startswith("##") and sm:
            n = int(sm.group(1)) if sm.group(1) else len(systems) + 1
            a = int(sm.group(2)) if sm.group(2) else None
            b = int(sm.group(3)) if sm.group(3) else a
            systems.append(SystemBlock(n, a, b, {}, no))
            target = None
            continue
        if not systems:
            header.append(raw)
            continue
        body = _strip_comment(line)
        if not body.strip():
            continue
        cur = systems[-1]
        if line[:1].isspace() and target is not None:
            vb, what = target
            if what == "notes":
                vb.notes += " " + body.strip()
            else:
                vb.lyrics[-1] += " " + body.strip()
            continue
        if body.lstrip().startswith(">"):
            if target is None:
                raise WorkError(f"line {no}: lyrics before any voice of system {cur.n}")
            vb = target[0]
            vb.lyrics.append(body.lstrip()[1:].strip())
            target = (vb, "lyrics")
            continue
        vm = VOICE_RE.match(body)
        if not vm:
            raise WorkError(f"line {no}: not a voice line, lyric line or system header: {line!r}")
        label = vm.group(1).strip()
        if label in cur.voices:
            raise WorkError(f"line {no}: {label} twice in system {cur.n}")
        vb = VoiceBlock(label, vm.group(2).strip(), [], no)
        cur.voices[label] = vb
        target = (vb, "notes")
    if not systems:
        raise WorkError("no system blocks (## n (bars a-b))")
    return WorkFile(header, systems)


def read_work(path: Path) -> WorkFile:
    return parse_work(path.read_text(encoding="utf-8"))


def tokens(notes: str) -> list[str]:
    return TOKEN_RE.findall(notes)


# --- time ----------------------------------------------------------------------------
def quarters(d: str | None, dots: str | None, trip: str | None) -> Fraction | None:
    if d is None:
        return None
    if d not in DUR_VALUES:
        raise WorkError(f"duration /{d}")
    base = Fraction(16) if d == "00" else Fraction(8) if d == "0" else Fraction(4, int(d))
    value, add = base, base
    for _ in dots or "":
        add /= 2
        value += add
    return value * Fraction(2, 3) if trip else value


def _signature_of(text: str) -> dict[str, int]:
    return signature_accidentals_of(parse_signature(text))


def _key_signature(text: str) -> dict[str, int]:
    return signature_accidentals(*parse_key(text))


@dataclass
class Timeline:
    """Bar lengths over the piece: the header meter, inline meter changes by
    bar, a pickup bar 0. Positions count quarters from the first written bar."""
    first_bar: int
    bar_len: Fraction
    pickup: Fraction | None = None
    changes: dict[int, Fraction] = field(default_factory=dict)
    signatures: dict[int, dict[str, int]] = field(default_factory=dict)
    signature: dict[str, int] = field(default_factory=dict)

    def length(self, bar: int) -> Fraction:
        if self.pickup is not None and bar == self.first_bar:
            return self.pickup
        current = self.bar_len
        for b in sorted(self.changes):
            if b <= bar:
                current = self.changes[b]
        return current

    def boundary(self, bar: int) -> Fraction:
        """Where `bar` begins."""
        return sum((self.length(b) for b in range(self.first_bar, bar)), Fraction(0))

    def locate(self, t: Fraction) -> tuple[int, Fraction]:
        """(bar, quarters into it) of a position."""
        bar, start = self.first_bar, Fraction(0)
        while start + self.length(bar) <= t:
            start += self.length(bar)
            bar += 1
        return bar, t - start

    def signature_at(self, bar: int) -> dict[str, int]:
        current = self.signature
        for b in sorted(self.signatures):
            if b <= bar:
                current = self.signatures[b]
        return current


def where(bar: int, beat: Fraction) -> str:
    """m19 b4 = bar 19, the fourth quarter (b4.5 its second half)."""
    return f"m{bar} b{float(beat + 1):g}"


def _bar_meter(token: str) -> Fraction | None:
    m = re.match(r"^(?:meter:)?(\d+)/(\d+)$", token, re.IGNORECASE)
    return Fraction(4 * int(m.group(1)), int(m.group(2))) if m else None


def _closes(tok: str, held: Fraction, length: Fraction) -> bool:
    """Whether a barline token ends the bar it stands in. `|` always does. A
    double bar or a repeat sign does when the bar is full — or empty: one
    written right after a barline — and is otherwise a barline INSIDE the bar,
    where an edition prints a repeat that begins on the upbeat (text2music
    0.18.0 cuts the bar there): the bar goes on after it."""
    return tok == "|" or held == 0 or held >= length


@dataclass
class _Run:
    """Where one voice's walk stands between two systems."""
    pos: Fraction
    bar: int
    bar_start: Fraction
    open: bool           # it ended inside a bar: the next system goes on with that bar


def _walk_block(work: WorkFile, tl: Timeline, label: str, si: int, first: int, run: _Run | None,
                cur: Fraction, items: list[Item] | None = None, problems: list[str] | None = None,
                learn: tuple[dict[int, Fraction], dict[int, dict[str, int]]] | None = None,
                ) -> tuple[_Run, Fraction]:
    """One voice's line of system `si` in time, from its first bar — or, when
    the voice's line above ended inside that bar, on from where it ended: a
    print breaks a bar over two systems. Its items go into `items`; the meter
    and key changes it writes, by bar, into `learn` (changes, signatures).
    Returns where it stands at the end and its sticky duration."""
    s = work.systems[si]
    vb = s.voices[label]
    if run is not None and run.open and run.bar == first:
        pos, bar, bar_start = run.pos, run.bar, run.bar_start
    else:
        pos = tl.boundary(first)
        bar, bar_start = first, pos
    for tok in tokens(vb.notes):
        kind, m = "unknown", None
        for name, rx in (("note", NOTE_RE), ("rest", REST_RE), ("hold", HOLD_RE), ("chord", CHORD_RE)):
            m = rx.match(tok)
            if m:
                kind = name
                break
        if tok in BAR_END:
            if _closes(tok, pos - bar_start, tl.length(bar)):
                if items is not None:
                    items.append(Item(label, si, "bar", tok, pos, Fraction(0), bar, pos - bar_start))
                bar, bar_start = bar + 1, pos
            elif items is not None:
                items.append(Item(label, si, "midbar", tok, pos, Fraction(0), bar, pos - bar_start))
            continue
        if kind == "unknown":
            if learn is not None:
                if (m_len := _bar_meter(tok)) is not None:
                    # A meter change begins a bar (text2music refuses one
                    # inside a bar). Met inside one, it stands after a double
                    # bar or repeat sign that the bar's length under the
                    # meter before took for a barline inside the bar — the
                    # header's meter on a first walk — and begins the next
                    # bar. Learned at this one, it made the bar that long,
                    # so the barline stayed inside it on every walk after.
                    learn[0][bar if pos == bar_start else bar + 1] = m_len
                elif (km := re.match(r"^(key|signature|sig):(\S+)$", tok, re.IGNORECASE)):
                    learn[1][bar] = (_key_signature(km.group(2)) if km.group(1).lower() == "key"
                                          else _signature_of(km.group(2)))
            kind = "zero" if ZERO_RE.match(tok) else "unknown"
            if kind == "unknown" and problems is not None:
                problems.append(f"system {s.n} {label}: token {tok!r} not understood")
            if items is not None:
                items.append(Item(label, si, kind, tok, pos, Fraction(0), bar, pos - bar_start))
            continue
        assert m is not None
        gi = {"note": 6, "rest": 1, "hold": 1, "chord": 3}[kind]
        try:
            value = quarters(m.group(gi), m.group(gi + 1), m.group(gi + 2))
        except WorkError as exc:
            if problems is not None:
                problems.append(f"system {s.n} {label}: {tok!r}: {exc}")
            value = None
        if value is not None:
            cur = value
        if items is not None:
            items.append(Item(label, si, kind, tok, pos, cur, bar, pos - bar_start, m))
        pos += cur
    return _Run(pos, bar, bar_start, pos > bar_start), cur


def _opening_bar(work: WorkFile) -> int:
    """The number of the first system's first bar: its header's, else 1 (0 with a pickup)."""
    first = work.systems[0].first_bar
    return first if first is not None else 0 if work.header_value("pickup") else 1


def _first_bars(work: WorkFile, tl: Timeline | None = None) -> list[int]:
    """The first bar of each system: the header's range, else counted on from
    the system above — the bars its first voice closes, and the bar it ends
    inside, which the next system goes on with."""
    first = _opening_bar(work)
    if tl is None and any(s.first_bar is None for s in work.systems[1:]):
        tl = timeline(work)
    out: list[int] = []
    runs: dict[str, _Run] = {}
    durs: dict[str, Fraction] = {}
    for si, s in enumerate(work.systems):
        if s.first_bar is not None:
            first = s.first_bar
        out.append(first)
        label = next(iter(s.voices), None)
        if label is None or tl is None:
            continue
        runs[label], durs[label] = _walk_block(work, tl, label, si, first, runs.get(label),
                                               durs.get(label, Fraction(2)))
        r = runs[label]
        first = (s.last_bar + (0 if r.open else 1)) if s.last_bar is not None else r.bar
    return out


def timeline(work: WorkFile) -> Timeline:
    probe = "\n".join(l for l in work.header if not re.match(r"^\s*(clefs|staves|stages|to)\s*:", l, re.I))
    compiled = compile_text(probe + "\nS: r/1\n")
    if compiled.free:
        raise WorkError("meter: none — a work file needs a meter to check its bars")
    count, unit = compiled.meter
    tl = Timeline(first_bar=_opening_bar(work), bar_len=Fraction(4 * count, unit))
    pickup = work.header_value("pickup")
    if pickup:
        m = re.match(r"^/?(\d+)(\.{0,2})(t?)$", pickup)
        tl.pickup = quarters(m.group(1), m.group(2), m.group(3)) if m else None
    sig = work.header_value("signature")
    key = work.header_value("key")
    tl.signature = _signature_of(sig) if sig else _key_signature(key) if key else _signature_of("0")
    # Inline meter and key changes, by the bar they begin (they hold for all
    # voices). Which bar a token stands in depends on the bars' lengths — a
    # double bar inside a bar does not end it — so the voices are walked again
    # and again: learning the changes as they come, then with all of them
    # known, until a walk learns what the walk before it did. A change learned
    # at the wrong bar moves the bars after it, so one more walk was not
    # always enough: a meter change after each of several double bars (three
    # in a madrigal) settled one at a time.
    for again in range(_SETTLE):
        firsts = _first_bars(work, tl)
        learn: tuple[dict[int, Fraction], dict[int, dict[str, int]]] = (
            ({}, {}) if again else (tl.changes, tl.signatures))
        for label in work.voices:
            run: _Run | None = None
            cur = Fraction(2)
            for si, (s, first) in enumerate(zip(work.systems, firsts)):
                if label not in s.voices:
                    run = None
                    continue
                run, cur = _walk_block(work, tl, label, si, first, run, cur, learn=learn)
        settled = again > 0 and learn == (tl.changes, tl.signatures)
        tl.changes, tl.signatures = learn
        if settled:
            break
    return tl


@dataclass
class Item:
    voice: str
    system: int          # index into work.systems
    kind: str            # note | chord | rest | hold | bar | midbar | zero | unknown
    token: str
    start: Fraction
    dur: Fraction
    bar: int             # the written bar it stands in
    beat: Fraction       # quarters after that bar's written start
    match: re.Match[str] | None = None


def walk(work: WorkFile, tl: Timeline | None = None) -> tuple[dict[str, list[Item]], list[str]]:
    """Every token of every voice in time. Each system starts where its first
    bar begins, so a misread value cannot shift the systems after it — unless
    the voice's line above ended inside that bar (the print breaks the bar
    over the two systems): then it goes on from where that line ended. A
    double bar or repeat sign inside a bar is a `midbar` item: the bar goes on."""
    tl = tl or timeline(work)
    firsts = _first_bars(work, tl)
    out: dict[str, list[Item]] = {}
    problems: list[str] = []
    for label in work.voices:
        items: list[Item] = []
        run: _Run | None = None
        cur = Fraction(2)
        for si, (s, first) in enumerate(zip(work.systems, firsts)):
            if label not in s.voices:
                run = None
                continue
            run, cur = _walk_block(work, tl, label, si, first, run, cur, items, problems)
        out[label] = items
    return out, problems


def _sounding(item: Item) -> bool:
    return item.kind in ("note", "chord")


# --- checks --------------------------------------------------------------------------------
def check_structure(work: WorkFile, layout_bars: list[tuple[int, int]] | None = None) -> list[str]:
    """Problems that make the reading wrong for certain: bars that do not add
    up, barlines inside a value, voices with different bar counts, lyrics that
    do not fit the notes, tokens text2music would not take.

    A voice line may end inside a bar, where the print breaks the bar over
    two systems: the next system goes on with that bar (its range begins
    with it), every voice breaks it at the same place, and the piece does not
    end there. A double bar or repeat sign inside a bar stands at the same
    place in every voice that writes it."""
    tl = timeline(work)
    items, problems = walk(work, tl)
    firsts = _first_bars(work, tl)
    for si, (s, first) in enumerate(zip(work.systems, firsts)):
        counts: dict[str, int] = {}
        breaks: dict[str, tuple[int, Fraction]] = {}       # voice -> (the bar it ends inside, quarters into it)
        inside: dict[int, dict[Fraction, list[str]]] = {}   # bar -> where a barline inside it stands -> voices
        for label in work.voices:
            vb = s.voices.get(label)
            if vb is None:
                problems.append(f"system {s.n}: no line for {label} (write its rests)")
                continue
            mine = [it for it in items[label] if it.system == si]
            bars = [it for it in mine if it.kind == "bar"]
            after = mine[max((k for k, it in enumerate(mine) if it.kind == "bar"), default=-1) + 1:]
            open_end = any(it.dur for it in after)
            counts[label] = len(bars) + open_end
            for it in mine:
                if it.kind == "midbar":
                    inside.setdefault(it.bar, {}).setdefault(it.beat, []).append(label)
            # every written barline at the end of its bar, or inside a value
            # crossing it; the first one that is not names the bar to reread
            last_value = Fraction(0)
            for it in mine:
                if it.kind == "bar":
                    end = tl.boundary(it.bar + 1)
                    if not it.start - last_value < end <= it.start:
                        held = it.start - tl.boundary(it.bar)
                        problems.append(f"system {s.n} {label} m{it.bar}: the bar holds {held} quarters, "
                                        f"needs {tl.length(it.bar)}")
                        break
                elif it.dur:
                    last_value = it.dur
            total = (mine[-1].start + mine[-1].dur) if mine else Fraction(0)
            last = first + len(bars) - 1
            if open_end:
                held = total - tl.boundary(last + 1)
                if held == tl.length(last + 1):
                    problems.append(f"system {s.n} {label} m{last + 1}: the bar is full, but no barline ends it")
                elif held > tl.length(last + 1):
                    problems.append(f"system {s.n} {label} m{last + 1}: the bar holds {held} quarters, "
                                    f"needs {tl.length(last + 1)}")
                else:
                    breaks[label] = (last + 1, held)
            elif mine and total != tl.boundary(last + 1):
                problems.append(f"system {s.n} {label}: ends at {total - tl.boundary(first)} quarters "
                                f"into the system, {len(bars)} bars need {tl.boundary(last + 1) - tl.boundary(first)}")
            sounding = sum(1 for it in mine if _sounding(it))
            for verse, lyr in enumerate(vb.lyrics, 1):
                n = len(lyr.split())
                if n != sounding:
                    problems.append(f"system {s.n} {label}: {sounding} notes but {n} syllables"
                                    + (f" (verse {verse})" if len(vb.lyrics) > 1 else ""))
        if len(set(breaks.values())) > 1:
            said = ", ".join(f"{label} {float(q):g} quarters into bar {b}" for label, (b, q) in breaks.items())
            problems.append(f"system {s.n}: the voices break their last bar at different places: {said}")
        if breaks:
            bar_no = next(iter(breaks.values()))[0]
            if si + 1 == len(work.systems):
                problems.append(f"system {s.n}: the piece ends inside bar {bar_no} (end it with a barline)")
            elif firsts[si + 1] != bar_no:
                problems.append(f"system {s.n} ends inside bar {bar_no}, but system {work.systems[si + 1].n} "
                                f"begins with bar {firsts[si + 1]}: the next system goes on with it")
        for bar_no, at in sorted(inside.items()):
            if len(at) > 1:
                said = ", ".join(f"{', '.join(labels)} after {float(q):g} quarters" for q, labels in sorted(at.items()))
                problems.append(f"system {s.n} m{bar_no}: the barline inside the bar stands at different "
                                f"places: {said}")
        if counts:
            want = (s.last_bar - s.first_bar + 1) if s.first_bar is not None and s.last_bar is not None else None
            if want is None:
                want = max(set(counts.values()), key=list(counts.values()).count)
            for label, c in counts.items():
                if c != want:
                    problems.append(f"system {s.n} {label}: {c} bars written, the system has {want}")
            if layout_bars and si < len(layout_bars):
                lf, ln = layout_bars[si]
                if ln != want or lf != first:
                    problems.append(f"system {s.n}: the print shows bars {lf}-{lf + ln - 1}, "
                                    f"the work file {first}-{first + want - 1}")
    if layout_bars and len(layout_bars) != len(work.systems):
        problems.append(f"the print has {len(layout_bars)} systems, the work file {len(work.systems)}")
    for s in work.systems:
        for label in s.voices:
            if label not in work.voices:
                problems.append(f"system {s.n}: unknown voice {label}")
    return problems


def _pitches(it: Item) -> list[tuple[str, str | None, str | None, str | None, str]]:
    """(letter, accidental, editorial, octave, text) of a note or each chord member."""
    if it.match is None:
        return []
    if it.kind == "note":
        g = it.match
        return [(g.group(2), g.group(3), g.group(4), g.group(5), it.token)]
    if it.kind == "chord":
        return [(m.group(1), m.group(2), m.group(3), m.group(4), m.group(0))
                for m in MEMBER_RE.finditer(it.match.group(2))]
    return []


def check_carry(work: WorkFile) -> list[str]:
    """A modern edition writes an accidental once and it holds to the barline
    for that pitch; text2music reads every note alone. So a note left
    unmarked after a marked one of the same letter and octave in the same bar
    is almost always a missed carry (write the accidental again, or `n` when
    the print cancels it)."""
    tl = timeline(work)
    items, _ = walk(work, tl)
    flags: list[str] = []
    for label, its in items.items():
        seen: dict[tuple[str, str], tuple[str, str]] = {}
        bar = None
        for it in its:
            if it.kind in ("bar", "midbar") or it.bar != bar:
                seen, bar = {}, it.bar      # a barline ends the accidentals, one inside a bar too
                if it.kind in ("bar", "midbar"):
                    continue
            for letter, acc, _ed, octv, text in _pitches(it):
                if octv is None:
                    continue
                key = (letter, octv)
                if acc:
                    seen[key] = (acc, text)
                elif key in seen:
                    sig = tl.signature_at(it.bar).get(letter, 0)
                    if ALTER[seen[key][0]] != sig:
                        flags.append(f"{where(it.bar, it.beat)} {label}: {seen[key][1]} earlier in the bar, "
                                     f"then {text} unmarked — the print's accidental holds to the barline: "
                                     f"write {letter}{seen[key][0]}{octv} (or {letter}n{octv} if the print cancels it)")
    return flags


def ficta(work: WorkFile) -> list[str]:
    """Every editorial accidental: where, the printed note, the suggestion."""
    items, _ = walk(work)
    out: list[str] = []
    for label, its in items.items():
        for it in its:
            for letter, acc, ed, octv, _text in _pitches(it):
                if ed:
                    out.append(f"{where(it.bar, it.beat)} {label}: {letter}{acc or ''}{octv or ''} "
                               f"-> {letter}{ed}{octv or ''}")
    return out


# --- writing --------------------------------------------------------------------------------
def resolve_ficta(notes: str, keep: bool) -> str:
    return EDITORIAL_RE.sub(lambda m: m.group(1) + (m.group(3) if keep else (m.group(2) or "")), notes)


def assemble(work: WorkFile, keep_ficta: bool = False) -> str:
    """The text2music score: the header, then per voice one line per system
    (marked with its first bar) and its lyric lines."""
    firsts = _first_bars(work)
    body: list[str] = []
    for label in work.voices:
        lines: list[str] = []
        verses: dict[int, list[str]] = {}
        for s, first in zip(work.systems, firsts):
            vb = s.voices.get(label)
            if vb is None:
                continue
            notes = resolve_ficta(vb.notes, keep_ficta)
            if notes.startswith("||") and lines:     # a line opening with || is a new variant
                lines[-1] = re.sub(r"(\s+// bar -?\d+)$", r" ||\1", lines[-1])
                notes = notes[2:].lstrip()
            lines.append(("" if not lines else "    ") + notes + f"   // bar {first}")
            for i, lyr in enumerate(vb.lyrics):
                verses.setdefault(i, []).append(lyr)
        if not lines:
            continue
        lines[0] = f"{label}: " + lines[0]
        body += lines
        for i in sorted(verses):
            body += ["> " + verses[i][0]] + ["    " + v for v in verses[i][1:]]
        body.append("")
    head = list(work.header)
    while head and not head[-1].strip():
        head.pop()
    return "\n".join(head + [""] + body)


def write_work(work: WorkFile) -> str:
    out = list(work.header)
    while out and not out[-1].strip():
        out.pop()
    for s in work.systems:
        rng = f" (bars {s.first_bar}-{s.last_bar})" if s.first_bar is not None else ""
        out += ["", f"## {s.n}{rng}"]
        for vb in s.voices.values():
            out.append(f"{vb.label}: {vb.notes}")
            out += [f"> {lyr}" for lyr in vb.lyrics]
    return "\n".join(out) + "\n"


# --- transposition ------------------------------------------------------------------------
def transpose(work: WorkFile, interval_name: str, down: bool, signature: str) -> WorkFile:
    """The work file at another pitch, spelled under `signature` (unmarked
    letters follow it; everything else is written). Editorial accidentals
    move with their notes and stay editorial."""
    from music21 import interval as m21interval, pitch as m21pitch  # noqa: PLC0415

    if work.header_value("key"):
        raise WorkError("transpose: write the source's `signature:` rather than `key:`")
    iv = m21interval.Interval(interval_name)
    if down:
        iv = iv.reverse()  # type: ignore[no-untyped-call]
    src = _signature_of(work.header_value("signature") or "0")
    dst = _signature_of(signature)

    def move(letter: str, alter: int, octave: int) -> tuple[str, int, int]:
        acc = "#" * alter if alter > 0 else "-" * -alter
        p = m21pitch.Pitch(f"{letter.upper()}{acc}{octave}").transpose(iv)
        return p.step.lower(), int(p.accidental.alter) if p.accidental else 0, int(p.octave or 0)

    def one(letter: str, acc: str | None, ed: str | None, octv: str | None, where_: str) -> str:
        if octv is None:
            raise WorkError(f"{where_}: {letter}{acc or ''} has no octave — write octaves to transpose")
        base = ALTER[acc] if acc else src.get(letter, 0)
        step, alter, octave = move(letter, base, int(octv))
        text = step + ("" if alter == dst.get(step, 0) else ALTER_TEXT[alter])
        if ed:
            _s, ed_alter, _o = move(letter, ALTER[ed], int(octv))
            text += f"({ALTER_TEXT[ed_alter]})"
        return text + str(octave)

    systems: list[SystemBlock] = []
    for s in work.systems:
        voices: dict[str, VoiceBlock] = {}
        for label, vb in s.voices.items():
            out_toks: list[str] = []
            for tok in tokens(vb.notes):
                at = f"system {s.n} {label}"
                m = NOTE_RE.match(tok)
                if m:
                    head = one(m.group(2), m.group(3), m.group(4), m.group(5), at)
                    out_toks.append(m.group(1) + head + tok[m.end(5):])   # one() demands the octave
                    continue
                c = CHORD_RE.match(tok)
                if c:
                    inner = MEMBER_RE.sub(lambda mm: one(mm.group(1), mm.group(2), mm.group(3), mm.group(4), at),
                                          c.group(2))
                    out_toks.append(tok[:c.start(2)] + inner + tok[c.end(2):])
                    continue
                if re.match(r"^(key|signature|sig):", tok, re.IGNORECASE):
                    raise WorkError(f"{at}: transpose does not move inline key changes ({tok})")
                out_toks.append(tok)
            voices[label] = VoiceBlock(label, " ".join(out_toks), list(vb.lyrics), vb.line)
        systems.append(SystemBlock(s.n, s.first_bar, s.last_bar, voices, s.line))
    header = [l for l in work.header if not re.match(r"^\s*signature\s*:", l, re.IGNORECASE)]
    meter_at = next((i for i, l in enumerate(header) if re.match(r"^\s*meter\s*:", l, re.IGNORECASE)), len(header))
    header.insert(meter_at, f"signature: {signature}")
    return WorkFile(header, systems)
