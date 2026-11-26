"""Figured bass for the training pages: plausible figures, printed many ways.

No corpus Gradus ingests is figured, so the figures are drawn: from the
figures continuo parts use most (6, 6/4, 7, a raised third, 4 3 at a
cadence, 7 6 over a suspension), under or over the lowest staff, as an
edition prints them. One edition keeps one style:

- above the staff (as many 17th-century prints) or below (as most editions);
- digits in the text face or in the music font's figure digits;
- a raised figure as `6+`, as a slashed digit (SMuFL `figbass6Raised`) or
  with a sharp before it;
- accidentals as the music font's figure sharp, flat and natural (Verovio
  turns U+266F/266D/266E into them), now and then after the number;
- a figure inside a held note, where another voice moves (`inner_times`): a
  6/4 under the tenor's note two quarters into the bass's dotted half, with
  or without a figure on the bass note itself (Schein, Diletti pastorali).

What a figure MEANS is not modelled -- Lector reads what is printed, and the
labels come from the engraving (`svglabels`), not from here.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from fractions import Fraction
from math import gcd
from xml.sax.saxutils import escape

# rows top to bottom; '#', 'b', 'n' an accidental (before the number unless it
# follows it), '+' a raised figure
SINGLE = [("6", 20), ("7", 9), ("#", 8), ("b", 4), ("n", 3), ("6/4", 6), ("6/5", 6), ("4/3", 4),
          ("4/2", 4), ("2", 2), ("5/3", 2), ("#6", 4), ("6+", 4), ("b7", 2), ("7/#", 3), ("6/4/2", 2),
          ("6/4/3", 1), ("6/5/3", 1), ("7/5/3", 1), ("7/4/2", 0.5), ("#6/4/2", 0.5), ("9", 2), ("8", 1), ("5", 2), ("4", 3), ("3", 1), ("#4", 2), ("4+", 2), ("b6", 2),
          ("n6", 1), ("6/#4", 2), ("6/b5", 1), ("#6/4", 1), ("b5", 1), ("9/7", 1), ("6/#", 1), ("b3", 1),
          ("7/b5", 1), ("2+", 1), ("5+", 1), ("10", 0.3), ("11", 0.2)]
PAIRS = [(("4", "3"), 6), (("4", "#"), 3), (("7", "6"), 4), (("9", "8"), 2), (("6", "5"), 2), (("5", "6"), 2),
         (("6/4", "5/3"), 3), (("6/4", "5/#"), 2), (("8", "7"), 1), (("7", "#6"), 1), (("2", "6"), 1),
         (("6", "6/5"), 1)]
SMUFL_DIGIT = {"0": "", "1": "", "2": "", "3": "", "4": "", "5": "",
               "6": "", "7": "", "8": "", "9": ""}
SMUFL_RAISED = {"2": "", "4": "", "5": "", "6": "", "7": "", "9": ""}
ACC_CHAR = {"#": "♯", "b": "♭", "n": "♮"}


@dataclass
class Style:
    place: str              # above | below
    smufl_digits: bool
    raised: str             # plus | stroke | sharp
    acc_after: float        # how often an accidental follows its number
    density: float          # share of bass notes figured
    pairs: float            # share of figured notes with two figures in succession (where they fit)
    inner: float = 0.0      # share of held notes (another voice moving inside) with a figure inside


INNER_MAX_PLACES = 6        # a figure at most this many places into its note (an eighth into a dotted half)
ON_ONSET = 0.65             # a note with a figure inside has one on itself too


def style(rng: random.Random) -> Style:
    return Style(place="above" if rng.random() < 0.25 else "below",
                 smufl_digits=rng.random() < 0.3,
                 raised=rng.choices(["plus", "stroke", "sharp"], weights=[0.4, 0.35, 0.25])[0],
                 acc_after=rng.choice([0.0, 0.0, 0.1, 0.4]),
                 density=rng.uniform(0.25, 0.8),
                 pairs=rng.uniform(0.0, 0.35),
                 inner=rng.uniform(0.15, 0.6))


def _places(onset: Fraction, length: Fraction, times: list[Fraction]) -> int:
    n = 1
    for t in times:
        d = ((t - onset) / length).denominator
        n = n * d // gcd(n, d)
    return n


def inner_times(rng: random.Random, st: Style, onset: Fraction, length: Fraction,
                others: set[Fraction]) -> list[Fraction]:
    """Where figures stand inside a held note (quarters in the bar): one, now
    and then two, of the times another voice begins a note in it, on a beat
    more often than between, on no finer grid than `INNER_MAX_PLACES` places.
    Empty for most notes (`st.inner`) and for any shorter than a quarter."""
    if length < 1 or rng.random() >= st.inner:
        return []
    cands = sorted(t for t in others if onset < t < onset + length and (t - onset).denominator <= 2)
    chosen: list[Fraction] = []
    for _ in range(2 if rng.random() < 0.25 else 1):
        pool = [t for t in cands if t not in chosen and _places(onset, length, chosen + [t]) <= INNER_MAX_PLACES]
        if not pool:
            break
        chosen.append(rng.choices(pool, weights=[3.0 if (t - onset).denominator == 1 else 1.0 for t in pool])[0])
    return sorted(chosen)


def pick(rng: random.Random, st: Style, may_pair: bool) -> list[str]:
    """One figure column, or two in succession: ['6/4', '5/3']."""
    if may_pair and rng.random() < st.pairs:
        return list(rng.choices([p for p, _ in PAIRS], weights=[w for _, w in PAIRS])[0])
    return [rng.choices([s for s, _ in SINGLE], weights=[w for _, w in SINGLE])[0]]


def row_text(fig: str, st: Style, rng: random.Random) -> str:
    """'#6' -> what the edition prints for it (characters Verovio engraves)."""
    acc = fig[0] if fig[0] in ACC_CHAR else ""
    rest = fig[len(acc):]
    raised = rest.endswith("+")
    digits = rest.rstrip("+")
    if not digits:
        return ACC_CHAR[acc] if acc else "+"
    if raised and st.raised == "stroke" and digits in SMUFL_RAISED:
        body = SMUFL_RAISED[digits]
    elif raised and st.raised == "sharp" and not acc:
        acc, body = "#", _digits(digits, st)
    else:
        body = _digits(digits, st) + ("+" if raised else "")
    if not acc:
        return body
    return body + ACC_CHAR[acc] if rng.random() < st.acc_after else ACC_CHAR[acc] + body


def _digits(digits: str, st: Style) -> str:
    return "".join(SMUFL_DIGIT[d] for d in digits) if st.smufl_digits else digits


def harm_xml(xml_id: str, staff: str, column: str, st: Style, rng: random.Random,
             startid: str | None = None, tstamp: str | None = None) -> str:
    where = f'startid="#{startid}"' if startid else f'tstamp="{tstamp}"'
    rows = "".join(f"<f>{escape(row_text(r, st, rng))}</f>" for r in column.split("/"))
    return f'<harm xml:id="{xml_id}" staff="{staff}" {where} place="{st.place}"><fb>{rows}</fb></harm>'
