"""Procedural scores: what the corpora print too rarely to learn from.

Renaissance editions are mostly halves, quarters and the odd sharp. A reader
trained only on them learns to EXPECT that, and reads what is likely instead
of what is printed. These scores keep the look (voices on their own staves,
lyrics, ficta) but draw the content wide: every key signature to 6, simple
and compound meters, dotted figures, sixteenths, triplets, chromatic
alterations (printed by the modern carry rule, sometimes cautionary),
editorial accidentals, ties over the barline, fermatas, two-note chords,
whole-bar rests, a clef change now and then. With `figures` > 0, that share
of the scores has a figured bass (`corpus/figures.py`) under or over its
lowest voice, two figures in succession placed at their beat, and figures
inside a held note where an upper voice moves.

`synth_mei(seed)` returns MEI text; the renderer treats it like any source
(`build --sources synth --synth-count N [--figures P]`).
"""
from __future__ import annotations

import random
from fractions import Fraction
from xml.sax.saxutils import escape

from gradusomr.corpus import figures as fig

LETTERS = "cdefgab"
SHARPS = "fcgdaeb"
FLATS = "beadgcf"
ACC_ATTR = {1: "s", -1: "f", 0: "n"}
METERS = [((4, 4), "common", 0.2), ((2, 2), "cut", 0.12), ((4, 4), None, 0.12), ((3, 2), None, 0.1),
          ((3, 4), None, 0.1), ((2, 4), None, 0.06), ((6, 8), None, 0.07), ((4, 2), None, 0.07),
          ((2, 1), None, 0.04), ((6, 4), None, 0.04), ((9, 8), None, 0.03), ((12, 8), None, 0.02),
          ((3, 1), None, 0.03)]
# (diatonic centre, spread) of the voice types, c4 = 28
RANGES = [(37, 5), (33, 5), (29, 5), (26, 5), (22, 5), (19, 5)]
DUR_CHOICES = [("breve", 8, 0.03), ("1", 4, 0.12), ("2", 2, 0.28), ("4", 1, 0.32), ("8", Fraction(1, 2), 0.18),
               ("16", Fraction(1, 4), 0.07)]


def _pick(rng: random.Random, table):  # type: ignore[no-untyped-def]
    return rng.choices(table, weights=[t[-1] for t in table])[0]


class _Ids:
    def __init__(self, prefix: str):
        self.k, self.prefix = 0, prefix

    def __call__(self) -> str:
        self.k += 1
        return f"{self.prefix}{self.k}"


def _rhythm(rng: random.Random, bar: Fraction, dense: float) -> list[tuple[str, int, Fraction, bool]]:
    """Durations filling a bar: (dur, dots, quarters, triplet)."""
    out: list[tuple[str, int, Fraction, bool]] = []
    left = bar
    while left > 0:
        if rng.random() < 0.05 * dense and left >= 2:                     # a triplet group
            unit = rng.choice([("4", Fraction(2, 3)), ("8", Fraction(1, 3))] if left >= 2 else [("8", Fraction(1, 3))])
            for _ in range(3):
                out.append((unit[0], 0, unit[1], True))
            left -= unit[1] * 3
            continue
        opts = [(d, q) for d, q, w in DUR_CHOICES if q <= left]
        w = [wt * (dense if Fraction(q) < 1 else 1.0) for d, q, wt in DUR_CHOICES if q <= left]
        d, q = rng.choices(opts, weights=w)[0]
        q = Fraction(q)
        dots = 0
        if rng.random() < 0.18 and q * Fraction(3, 2) <= left and d != "16":
            dots, q = 1, q * Fraction(3, 2)
        out.append((d, dots, q, False))
        left -= q
    return out


def synth_mei(seed: int, figures: float = 0.0) -> str:
    rng = random.Random(f"synth#{seed}")
    frng = random.Random(f"synth-figures#{seed}")      # its own stream: the music is the same with or without
    ids = _Ids(f"s{seed}x")
    n_voices = rng.choices([1, 2, 3, 4, 5, 6], weights=[0.06, 0.1, 0.16, 0.3, 0.26, 0.12])[0]
    (num, den), sym, _ = _pick(rng, METERS)
    bar = Fraction(num * 4, den)
    nsig = rng.choices(range(7), weights=[0.28, 0.24, 0.18, 0.12, 0.08, 0.06, 0.04])[0]
    kind = rng.choice("sf")
    sig = {ch: (1 if kind == "s" else -1) for ch in (SHARPS if kind == "s" else FLATS)[:nsig]}
    key_attr = f'{nsig}{kind}' if nsig else "0"
    n_bars = rng.randint(10, 36)
    dense = rng.uniform(0.4, 2.2)
    chroma = rng.uniform(0.0, 0.18)
    starts = sorted(rng.sample(range(len(RANGES)), n_voices))
    voices = [RANGES[i] for i in starts]
    meter = f'meter.count="{num}" meter.unit="{den}"' + (f' meter.sym="{sym}"' if sym else "")
    staff_defs = []
    for k, (centre, _) in enumerate(voices, 1):
        clef = ('G', 2) if centre >= 31 else ('F', 4) if centre <= 23 else ('G', 2)
        dis = ' clef.dis="8" clef.dis.place="below"' if 23 < centre < 31 else ""
        staff_defs.append(f'<staffDef n="{k}" lines="5" clef.shape="{clef[0]}" clef.line="{clef[1]}"{dis}/>')
    # music, voice by voice, bar by bar
    bars_xml: list[list[str]] = [[] for _ in range(n_bars)]
    ties: dict[int, list[str]] = {}
    harms: dict[int, list[str]] = {}
    moving: dict[int, set[Fraction]] = {}               # bar -> when the upper voices begin a note
    fstyle = fig.style(frng) if frng.random() < figures else None
    for k, (centre, spread) in enumerate(voices, 1):
        figured = fstyle is not None and k == len(voices)
        dia = centre + rng.randint(-2, 2)
        tie_prev: str | None = None
        tie_pitch: tuple[int, int] | None = None
        for b in range(n_bars):
            items: list[str] = []
            if (b == 0 and k > 1 and rng.random() < 0.4) or rng.random() < 0.06:
                items.append(f'<mRest xml:id="{ids()}"/>')
                tie_prev = None
                bars_xml[b].append(f'<staff n="{k}"><layer n="1">{"".join(items)}</layer></staff>')
                continue
            state: dict[int, int] = {}
            rhythm = _rhythm(rng, bar, dense)
            if b == n_bars - 1:
                rhythm = [("1" if bar <= 4 else "breve", 0, bar, False)] if bar in (4, 8) else rhythm
            beam: list[str] = []
            trip: list[str] = []

            def flush_beam() -> None:
                if len(beam) >= 2:
                    items.append(f"<beam>{''.join(beam)}</beam>")
                else:
                    items.extend(beam)
                beam.clear()

            at = Fraction(0)
            for j, (dur, dots, q, triplet) in enumerate(rhythm):
                onset, at = at, at + q
                dattr = f'dur="{dur}"' + (f' dots="{dots}"' if dots else "")
                if rng.random() < 0.08 and tie_prev is None:
                    xml = f'<rest xml:id="{ids()}" {dattr}/>'
                    tie_prev = None
                else:
                    if tie_prev is not None and tie_pitch is not None:
                        dia, alter = tie_pitch
                    else:
                        step = rng.choices([0, 1, -1, 2, -2, 3, -3, 4, -4, 5, -5, 7, -7],
                                           weights=[4, 14, 14, 6, 6, 3, 3, 2, 2, 1, 1, 0.5, 0.5])[0]
                        dia += step
                        if abs(dia - centre) > spread + 3:
                            dia -= 2 * step
                        letter = LETTERS[dia % 7]
                        alter = sig.get(letter, 0)
                        if rng.random() < chroma:
                            alter = rng.choice([a for a in (-1, 0, 1) if a != alter] or [0])
                    letter, octave = LETTERS[dia % 7], dia // 7
                    nid = ids()
                    acc, child = "", ""
                    shown = state.get(dia, sig.get(letter, 0))
                    if tie_prev is None and alter != shown:                       # printed, carried to the barline
                        acc = f' accid="{ACC_ATTR[alter]}"'
                        state[dia] = alter
                    elif tie_prev is None and rng.random() < 0.015:              # cautionary, in parentheses
                        child = f'<accid accid="{ACC_ATTR[alter]}" enclose="paren"/>'
                    elif tie_prev is None and rng.random() < 0.03:               # editorial ficta, above
                        child = f'<accid accid="{ACC_ATTR[1 if alter <= 0 else 0]}" func="edit"/>'
                    elif alter != sig.get(letter, 0):
                        acc = f' accid.ges="{ACC_ATTR[alter]}"'
                    ferm = ' fermata="above"' if (b == n_bars - 1 and j == len(rhythm) - 1) or rng.random() < 0.004 else ""
                    body = f'pname="{letter}" oct="{octave}" {dattr}{acc}{ferm}'
                    if rng.random() < 0.02 and not triplet:
                        d2 = dia + rng.choice([2, 4, 5])
                        cid = ids()
                        xml = (f'<chord xml:id="{cid}" {dattr}><note xml:id="{nid}" pname="{letter}" oct="{octave}"/>'
                               f'<note xml:id="{ids()}" pname="{LETTERS[d2 % 7]}" oct="{d2 // 7}"/></chord>')
                    else:
                        cid = nid
                        xml = f'<note xml:id="{nid}" {body}>{child}</note>'
                    if not figured:
                        moving.setdefault(b, set()).add(onset)
                    inner = fig.inner_times(frng, fstyle, onset, q, moving.get(b, set()))                         if figured and fstyle and not triplet else []
                    if inner and fstyle:                       # figures inside the held note
                        hs = harms.setdefault(b, [])
                        if frng.random() < fig.ON_ONSET:
                            hs.append(fig.harm_xml(ids(), str(k), fig.pick(frng, fstyle, False)[0], fstyle, frng,
                                                   startid=cid))
                        for t in inner:
                            beat = 1 + t * Fraction(den, 4)
                            hs.append(fig.harm_xml(ids(), str(k), fig.pick(frng, fstyle, False)[0], fstyle, frng,
                                                   tstamp=f"{float(beat):g}"))
                    elif figured and fstyle and not triplet and frng.random() < fstyle.density:
                        cols = fig.pick(frng, fstyle, q >= 2)
                        hs = harms.setdefault(b, [])
                        hs.append(fig.harm_xml(ids(), str(k), cols[0], fstyle, frng, startid=cid))
                        if len(cols) > 1:                      # the second at the note's middle
                            beat = 1 + (onset + q / 2) * Fraction(den, 4)
                            hs.append(fig.harm_xml(ids(), str(k), cols[1], fstyle, frng, tstamp=f"{float(beat):g}"))
                    if tie_prev is not None:
                        ties.setdefault(b - 1, []).append(f'<tie startid="#{tie_prev}" endid="#{nid}"/>')
                    tie_prev = None
                    last = j == len(rhythm) - 1
                    if last and b < n_bars - 1 and rng.random() < 0.12 and "<chord" not in xml:
                        tie_prev, tie_pitch = nid, (dia, alter)
                if triplet:
                    trip.append(xml)
                    if len(trip) == 3:
                        flush_beam()
                        items.append(f'<tuplet num="3" numbase="2" num.visible="true" bracket.visible="{str(dur != "8").lower()}">'
                                     + (f"<beam>{''.join(trip)}</beam>" if dur == "8" else "".join(trip)) + "</tuplet>")
                        trip.clear()
                    continue
                if dur in ("8", "16") and "<rest" not in xml:
                    beam.append(xml)
                else:
                    flush_beam()
                    items.append(xml)
            flush_beam()
            items.extend(trip)
            bars_xml[b].append(f'<staff n="{k}"><layer n="1">{"".join(items)}</layer></staff>')
    measures = []
    for b, staves in enumerate(bars_xml):
        right = ' right="end"' if b == n_bars - 1 else (' right="dbl"' if rng.random() < 0.02 else "")
        measures.append(f'<measure n="{b + 1}" xml:id="{ids()}"{right}>{"".join(staves)}'
                        + "".join(ties.get(b, [])) + "".join(harms.get(b, [])) + "</measure>")
    title = escape(f"synth {seed}")
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            '<mei xmlns="http://www.music-encoding.org/ns/mei" meiversion="5.0"><meiHead><fileDesc><titleStmt>'
            f'<title>{title}</title></titleStmt><pubStmt/></fileDesc></meiHead><music><body><mdiv><score>'
            f'<scoreDef {meter} key.sig="{key_attr}"><staffGrp symbol="bracket" bar.thru="false">'
            + "".join(staff_defs) + "</staffGrp></scoreDef><section>" + "".join(measures)
            + "</section></score></mdiv></body></music></mei>")
