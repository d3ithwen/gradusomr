# Copied from Gradus (server/scripts/omr/plausibility.py) by tools/vendor_gradus.py -- change it there, then copy again.
"""Where a misreading probably sits: spots a correct reading of polyphony
from c. 1450-1650 rarely produces. Not rules — pointers for a second look at
the print, each to be zoomed and either corrected or kept.

From the compiled score (tied notes merged into sounding notes):

* two voices ATTACK a dissonance together on a strong beat (a note read a
  line or space off usually lands so — the blind test's bass misread did);
* a note HELD into a strong-beat dissonance that does not resolve down by
  step (a suspension that is not one) — unless the held note is the bass
  and the struck note is a fourth that moves on by step (the 4-3 or a
  passing 6/4 over a pedal);
* a dissonance against the bass on a weak beat, reached AND left by leap
  (no passing, neighbour, cambiata or anticipation figure does that);
* two voices sounding one letter with different accidentals (C against C#:
  a missed carried accidental, most often);
* augmented or diminished melodic steps, sevenths, major sixths and leaps
  beyond the octave.

A fourth or a tritone counts as dissonant only against the lowest sounding
voice. Strong beats are the bar's halves in an even meter (beats 1 and 3 of
4/4), its downbeat otherwise.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from fractions import Fraction

from text2music.core import CompiledModel

from .work import Timeline, where

LETTERS = "CDEFGAB"
NAME_RE = re.compile(r"^([A-G])(#+|b+)?(-?\d+)$")
PERFECT = {0: 0, 3: 5, 4: 7}
IMPERFECT = {1: (1, 2), 2: (3, 4), 5: (8, 9), 6: (10, 11)}


@dataclass(frozen=True)
class Note:
    voice: int
    onset: Fraction
    dur: Fraction
    midi: int
    name: str

    @property
    def end(self) -> Fraction:
        return self.onset + self.dur

    @property
    def step(self) -> int:
        m = NAME_RE.match(self.name)
        assert m, self.name
        return int(m.group(3)) * 7 + LETTERS.index(m.group(1))


@dataclass(frozen=True)
class Interval:
    generic: int        # steps, 0 = unison, 7 = octave
    semis: int

    @property
    def cls(self) -> int:
        return self.generic % 7

    @property
    def reduced(self) -> int:
        return self.semis - 12 * (self.generic // 7)

    @property
    def altered(self) -> bool:
        """Augmented or diminished."""
        if self.cls in PERFECT:
            return self.reduced != PERFECT[self.cls]
        return self.reduced not in IMPERFECT[self.cls]

    @property
    def name(self) -> str:
        n = self.generic + 1
        r = self.reduced
        if self.cls in PERFECT:
            d = r - PERFECT[self.cls]
            q = "P" if d == 0 else "A" * d if d > 0 else "d" * -d
        else:
            small, large = IMPERFECT[self.cls]
            q = "m" if r == small else "M" if r == large else ("A" * (r - large) if r > large else "d" * (small - r))
        return f"{q}{n}"


def interval(a: Note, b: Note) -> Interval:
    lo, hi = sorted((a, b), key=lambda n: (n.step, n.midi))
    return Interval(hi.step - lo.step, hi.midi - lo.midi)


def _dissonant(iv: Interval, against_bass: bool) -> bool:
    if iv.cls in (1, 6):
        return True
    if iv.cls == 0:
        return iv.altered            # A1 / d8 — reported as a clash instead
    if iv.reduced == 6 or iv.cls == 3:
        return against_bass          # tritone, fourth: only against the bass
    return iv.altered


def steps_down(n: Note, nxt: dict[Note, Note]) -> bool:
    """Does the note go on, without a rest, a diatonic step down?"""
    res = nxt.get(n)
    return res is not None and n.step - res.step == 1 and 1 <= n.midi - res.midi <= 2


def steps(n: Note, nxt: dict[Note, Note]) -> bool:
    """Does the note go on, without a rest, a diatonic step either way?"""
    res = nxt.get(n)
    return res is not None and abs(n.step - res.step) == 1 and 1 <= abs(n.midi - res.midi) <= 2


def voices_of(compiled: CompiledModel) -> tuple[list[str], list[list[Note]]]:
    variant = compiled.variants[0]
    per: list[list[Note]] = [[] for _ in variant.voices]
    for e in variant.events:
        per[e.voice].append(Note(e.voice, e.onset_q, e.dur_q, e.midi, e.name))
    for notes in per:
        notes.sort(key=lambda n: (n.onset, n.midi))
    return [v.label for v in variant.voices], per


def flags(compiled: CompiledModel, tl: Timeline) -> list[tuple[int, Fraction, str]]:
    """(bar, beat, message) per suspicious spot, in score order."""
    labels, per = voices_of(compiled)
    count = compiled.meter[0]
    prev: dict[Note, Note] = {}
    nxt: dict[Note, Note] = {}
    for notes in per:
        for a, b in zip(notes, notes[1:]):
            if b.onset == a.end:                 # contiguous: no rest between
                prev[b], nxt[a] = a, b
    out: list[tuple[int, Fraction, str]] = []

    def add(t: Fraction, msg: str) -> None:
        bar, beat = tl.locate(t)
        out.append((bar, beat, msg))

    every = [n for notes in per for n in notes]
    onsets = sorted({n.onset for n in every})
    for t in onsets:
        sounding = [n for n in every if n.onset <= t < n.end]
        if not any(n.onset == t for n in sounding):
            continue
        bass = min(sounding, key=lambda n: (n.midi, n.step))
        bar, beat = tl.locate(t)
        length = tl.length(bar)
        unit = length / 2 if count % 2 == 0 else length
        strong = beat % unit == 0
        for i, a in enumerate(sounding):
            for b in sounding[i + 1:]:
                if a.voice == b.voice or (a.onset != t and b.onset != t):
                    continue
                iv = interval(a, b)
                lo, hi = sorted((a, b), key=lambda n: (n.step, n.midi))
                la, lb = labels[lo.voice], labels[hi.voice]
                if iv.cls == 0 and iv.altered:
                    add(t, f"{la} {lo.name} against {lb} {hi.name}: one letter, two accidentals "
                           f"(a carried accidental missed?)")
                    continue
                if not _dissonant(iv, lo is bass):
                    continue
                if strong:
                    if a.onset == t and b.onset == t:
                        add(t, f"{la} {lo.name} and {lb} {hi.name} attack a {iv.name} together on a strong beat")
                    else:
                        held, other = (a, b) if a.onset < t else (b, a)
                        ok = steps_down(held, nxt)
                        if not ok and held is lo and iv.cls == 3:
                            # a fourth struck over a held bass that moves on by
                            # step (the 4-3 or a passing 6/4 over a pedal): the
                            # struck note is the dissonance here
                            ok = steps(other, nxt)
                        if not ok:
                            add(t, f"{labels[held.voice]} {held.name} held into a {iv.name} against "
                                   f"{labels[other.voice]} {other.name} does not resolve down by step")
                else:
                    for x, y in ((a, b), (b, a)):
                        if x.onset != t or x is bass:
                            continue
                        p, q = prev.get(x), nxt.get(x)
                        if p and q and abs(x.step - p.step) >= 2 and abs(q.step - x.step) >= 2:
                            add(t, f"{labels[x.voice]} {x.name}, a {iv.name} against {labels[y.voice]} "
                                   f"{y.name}, is reached and left by leap")
    for notes in per:
        for a in notes:
            following = nxt.get(a)
            if following is None:
                continue
            iv = interval(a, following)
            odd = (iv.altered or iv.generic > 7 or (iv.generic == 7 and iv.reduced != 0)
                   or iv.cls == 6 or (iv.cls == 5 and iv.reduced == 9))
            if odd and iv.generic:
                add(following.onset, f"{labels[a.voice]} {a.name} -> {following.name}: melodic {iv.name}")
            elif iv.generic == 0 and iv.semis:
                add(following.onset, f"{labels[a.voice]} {a.name} -> {following.name}: chromatic step")
    out.sort(key=lambda f: (f[0], f[1]))
    return out


def report(compiled: CompiledModel, tl: Timeline) -> list[str]:
    return [f"{where(bar, beat)} {msg}" for bar, beat, msg in flags(compiled, tl)]
