"""Procedural piano scores: a grand staff in the textures keyboard music prints.

The Mozart sonatas (the one piano corpus Gradus holds) are 48 movements of
one composer and one engraver's conventions. These scores draw what a
reader of piano music must also cope with, wide:

- the right hand: a melody, a melody in thirds or sixths, block chords,
  octaves, runs and arpeggios (16ths, 32nds, triplets), a melody with a
  second voice under it (stems up and down) that may enter late or stop
  early, a melody high up under an 8va line;
- the left hand: Alberti and broken-chord basses, chords on the beat,
  bass-and-chord (oom-pah), octaves, a walking bass, held notes with a
  moving voice above them, a low bass under an 8vb line, a passage in the
  treble clef;
- every key to seven accidentals, simple and compound meters, chromatic
  notes printed by the modern rule (an accidental holds for its line or
  space to the barline, in every voice of the staff), ties over the
  barline, grace notes, whole-bar rests, repeat signs, a key change;
- what a page also prints and a reader must look past: dynamics and
  hairpins between the staves, slurs, pedal marks, fingerings, staccato
  and accents, trills and turns, arpeggio signs, a tempo word.

A clef change is written into every voice of its staff (the second with
`sameas`), as Verovio's MusicXML import does: with it in one voice only,
Verovio draws the other voice's notes of that bar in the old clef.

`piano_mei(seed)` returns MEI text; `build --sources piano --synth-count N`.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from fractions import Fraction as F
from xml.sax.saxutils import escape

LETTERS = "cdefgab"
SHARPS = "fcgdaeb"
FLATS = "beadgcf"
ACC = {1: "s", -1: "f", 0: "n", 2: "ss", -2: "ff"}
METERS = [((4, 4), "common", 0.20), ((3, 4), None, 0.18), ((2, 4), None, 0.12), ((6, 8), None, 0.10),
          ((2, 2), "cut", 0.08), ((4, 4), None, 0.10), ((3, 8), None, 0.05), ((12, 8), None, 0.04),
          ((9, 8), None, 0.03), ((6, 4), None, 0.03), ((3, 2), None, 0.04), ((5, 4), None, 0.03)]
VALUES = [("1", F(4)), ("2", F(2)), ("4", F(1)), ("8", F(1, 2)), ("16", F(1, 4)), ("32", F(1, 8))]
CLEF_BOTTOM = {"G2": 30, "F4": 18}            # diatonic number of the bottom line, c4 = 28
TEMPI = ["Allegro", "Andante", "Adagio", "Allegretto", "Moderato", "Presto", "Largo", "Andante cantabile",
         "Allegro moderato", "Lento", "Vivace", "Tempo di Minuetto"]
DYNAMICS = ["p", "pp", "f", "ff", "mf", "mp", "sf", "fp", "sfz", "cresc.", "dim.", "dolce"]


@dataclass
class Ev:
    q: F                                   # sounding length, quarters
    dur: str
    dots: int = 0
    trip: int = 0                          # > 0: the triplet group it belongs to
    dias: list[tuple[int, int]] = field(default_factory=list)   # (diatonic number, alteration); [] = rest
    space: bool = False                    # an invisible stretch (no voice there)
    tie: bool = False                      # tied into the next event of the voice
    tied_in: bool = False                  # the continuation of a tie
    grace: tuple[int, int] | None = None   # a grace note before it
    artic: str | None = None
    ottava: int = 0                        # +1 under 8va, -1 under 8vb (written an octave off)
    id: str = ""
    onset: F = F(0)


def value_of(q: F) -> tuple[str, int] | None:
    for d, v in VALUES:
        if v == q:
            return d, 0
        if v * F(3, 2) == q:
            return d, 1
    return None


def split_values(q: F) -> list[tuple[str, int, F]]:
    """A length as written values, largest first (dotted where one fits)."""
    out = []
    while q > 0:
        for d, v in VALUES:
            if v * F(3, 2) <= q and d not in ("32",):
                out.append((d, 1, v * F(3, 2)))
                q -= v * F(3, 2)
                break
            if v <= q:
                out.append((d, 0, v))
                q -= v
                break
        else:
            break
    return out


class Ids:
    def __init__(self, prefix: str):
        self.k, self.prefix = 0, prefix

    def __call__(self) -> str:
        self.k += 1
        return f"{self.prefix}{self.k}"


# --- the piece ------------------------------------------------------------------------
@dataclass
class Piece:
    rng: random.Random
    num: int
    den: int
    sig: dict[str, int]
    minor: bool
    tonic: int                 # scale step of the tonic, 0 = c
    dense: float
    chroma: float
    trips: int = 0

    @property
    def bar(self) -> F:
        return F(self.num * 4, self.den)

    @property
    def beat(self) -> F:
        if self.den == 8 and self.num % 3 == 0:
            return F(3, 2)
        return F(4, self.den) if self.den <= 4 else F(1, 2)

    def alter(self, dia: int) -> int:
        return self.sig.get(LETTERS[dia % 7], 0)

    def chord(self, degree: int) -> tuple[set[int], int | None]:
        """Steps (mod 7) of the chord on `degree` (0 = I), and a raised step:
        the leading tone of V and VII in minor."""
        root = (self.tonic + degree) % 7
        steps = {root, (root + 2) % 7, (root + 4) % 7}
        if self.rng.random() < 0.25:
            steps.add((root + 6) % 7)
        raised = (self.tonic + 6) % 7 if self.minor and degree in (4, 6) else None
        return steps, raised

    def pitch(self, dia: int, raised: int | None, chromatic: bool = True) -> tuple[int, int]:
        a = self.alter(dia)
        if raised is not None and dia % 7 == raised:
            a += 1
        elif chromatic and self.rng.random() < self.chroma:
            a += self.rng.choice([-1, 1])
        return dia, max(-2, min(2, a))

    # -- rhythm
    def rhythm(self, length: F, dense: float, allow_trip: bool = True, shortest: F = F(1, 8)) -> list[Ev]:
        out: list[Ev] = []
        t = F(0)
        beat = self.beat
        while t < length:
            left = length - t
            if allow_trip and t % F(1) == 0 and left >= 1 and self.rng.random() < 0.05 * dense:
                unit = ("8", F(1, 3)) if self.rng.random() < 0.7 or left < 2 or t % 2 else ("4", F(2, 3))
                self.trips += 1
                for _ in range(3):
                    out.append(Ev(unit[1], unit[0], trip=self.trips))
                t += unit[1] * 3
                continue
            weights = []
            for d, v in VALUES:
                for dots in (0, 1):
                    q = v * (F(3, 2) if dots else 1)
                    if q > left or q < shortest or (dots and d == "32"):
                        continue
                    if t % min(q, beat) != 0 and self.rng.random() < 0.85:    # mostly on the beat grid
                        continue
                    w = {"1": 0.4, "2": 1.2, "4": 2.0, "8": 2.0 * dense, "16": 1.0 * dense * dense,
                         "32": 0.25 * dense * dense}[d] * (0.35 if dots else 1.0)
                    weights.append((w, d, dots, q))
            if not weights:
                d, dots, q = split_values(left)[0]
            else:
                _, d, dots, q = self.rng.choices(weights, weights=[w[0] for w in weights])[0]
            out.append(Ev(q, d, dots))
            t += q
        return out

    def even(self, length: F, value: str) -> list[Ev]:
        q = dict(VALUES)[value]
        return [Ev(q, value) for _ in range(int(length / q))]


# --- textures: one bar of one hand -> its voices (top first) ----------------------------------
def _near(steps: set[int], dia: int, rng: random.Random, up: bool | None = None) -> int:
    """The chord tone nearest `dia` (ties at random), up or down if asked."""
    cands = [d for d in range(dia - 6, dia + 7) if d % 7 in steps and (up is None or (d >= dia if up else d <= dia))]
    if not cands:
        return dia
    best = min(abs(d - dia) for d in cands)
    return rng.choice([d for d in cands if abs(d - dia) == best])


def melody(pc: Piece, length: F, harm: tuple[set[int], int | None], state: dict, lo: int, hi: int,
           dense: float) -> list[Ev]:
    steps, raised = harm
    evs = pc.rhythm(length, dense)
    d = state.get("dia", (lo + hi) // 2)
    t = F(0)
    for k, e in enumerate(evs):
        if k and pc.rng.random() < 0.07 and not e.trip:
            t += e.q
            continue                                     # a rest
        if t % pc.beat == 0:
            d = _near(steps, d + pc.rng.choice([-2, -1, 0, 1, 2]), pc.rng)
        else:
            d += pc.rng.choice([-1, 1, -1, 1, 2, -2, 0])
        d = max(lo, min(hi, d))
        e.dias = [pc.pitch(d, raised)]
        t += e.q
    state["dia"] = d
    return evs


def add_interval(pc: Piece, evs: list[Ev], below: int, share: float) -> None:
    """A third or sixth (or octave) below some notes of a melody: a chord."""
    for e in evs:
        if e.dias and pc.rng.random() < share:
            d, _ = e.dias[0]
            e.dias = [pc.pitch(d - below, None, False), e.dias[0]]


def block(pc: Piece, length: F, harm: tuple[set[int], int | None], top: int, size: int, value: F) -> list[Ev]:
    steps, raised = harm
    out = []
    t = F(0)
    while t < length:
        q = min(value, length - t)
        vd = value_of(q) or (split_values(q)[0][0], split_values(q)[0][1])
        q = dict(VALUES)[vd[0]] * (F(3, 2) if vd[1] else 1)
        e = Ev(q, vd[0], vd[1])
        if pc.rng.random() > 0.08:
            tt = _near(steps, top + pc.rng.choice([-1, 0, 1]), pc.rng)
            dias = [tt]
            d = tt - 1
            while len(dias) < size and d > tt - 8:
                if d % 7 in steps:
                    dias.append(d)
                d -= 1
            e.dias = [pc.pitch(x, raised, False) for x in sorted(dias)]
        out.append(e)
        t += q
    return out


def broken(pc: Piece, length: F, harm: tuple[set[int], int | None], bass: int, value: str,
           pattern: str) -> list[Ev]:
    """Alberti (low-high-mid-high), arpeggio up, or up-and-down over a bass."""
    steps, raised = harm
    root = _near({min(steps, key=lambda s: (s - bass) % 7)}, bass, pc.rng, up=False)
    tones = sorted({d for d in range(root, root + 11) if d % 7 in steps})[:4]
    if len(tones) < 3:
        tones = [root, root + 2, root + 4]
    seq = {"alberti": [tones[0], tones[2], tones[1], tones[2]],
           "up": tones[:4] if len(tones) >= 4 else tones + [tones[0] + 7],
           "updown": [tones[0], tones[1], tones[2], tones[1]]}[pattern]
    evs = pc.even(length, value)
    for k, e in enumerate(evs):
        e.dias = [pc.pitch(seq[k % len(seq)], raised, False)]
    return evs


def oompah(pc: Piece, length: F, harm: tuple[set[int], int | None], bass: int) -> list[Ev]:
    steps, raised = harm
    beat = pc.beat if pc.beat <= 1 else F(1) if pc.den == 2 else F(1, 2)
    b = _near({min(steps, key=lambda s: (s - bass) % 7)}, bass, pc.rng)
    out = []
    t = F(0)
    k = 0
    while t < length:
        q = min(beat, length - t)
        vd = value_of(q) or ("8", 0)
        e = Ev(q, vd[0], vd[1])
        if k == 0 or (pc.num == 4 and k == 2 and pc.den == 4):
            e.dias = [pc.pitch(b, raised, False)]
        else:
            tones = sorted({d for d in range(b + 4, b + 12) if d % 7 in steps})[:3]
            e.dias = [pc.pitch(d, raised, False) for d in tones]
        out.append(e)
        t += q
        k += 1
    return out


def hand_bar(pc: Piece, hand: str, texture: str, harm: tuple[set[int], int | None], state: dict,
             reg: int) -> list[list[Ev]]:
    rng, L = pc.rng, pc.bar
    if hand == "R":
        if texture == "melody":
            return [melody(pc, L, harm, state, reg - 5, reg + 6, pc.dense)]
        if texture == "thirds":
            m = melody(pc, L, harm, state, reg - 4, reg + 6, min(pc.dense, 1.3))
            add_interval(pc, m, rng.choice([2, 2, 5, 7]), 0.75)
            return [m]
        if texture == "chords":
            return [block(pc, L, harm, reg + 2, rng.choice([2, 3, 3, 4]), rng.choice([F(1), F(2), F(1, 2), pc.beat]))]
        if texture == "octaves":
            m = melody(pc, L, harm, state, reg - 3, reg + 4, min(pc.dense, 1.0))
            add_interval(pc, m, 7, 0.9)
            return [m]
        if texture == "run":
            d = state.get("dia", reg)
            evs = pc.even(L, rng.choice(["16", "16", "32", "8"]))
            step = rng.choice([1, -1])
            for e in evs:
                d += step if rng.random() < 0.85 else -step
                if not reg - 7 <= d <= reg + 9:
                    step, d = -step, d - 2 * step
                e.dias = [pc.pitch(d, harm[1])]
            state["dia"] = d
            return [evs]
        if texture == "two":
            top = melody(pc, L, harm, state, reg - 1, reg + 7, min(pc.dense, 1.4))
            low = block(pc, L, harm, reg - 5, 1, rng.choice([F(2), F(1), L]))
            return [top, low]
        if texture == "high":
            m = melody(pc, L, harm, state, 42, 50, min(pc.dense, 1.2))
            for e in m:
                e.ottava = 1
            return [m]
    else:
        if texture == "alberti":
            return [broken(pc, L, harm, reg, rng.choice(["8", "16", "16"]), "alberti")]
        if texture == "broken":
            return [broken(pc, L, harm, reg, rng.choice(["8", "16"]), rng.choice(["up", "updown"]))]
        if texture == "chords":
            return [block(pc, L, harm, reg + 5, rng.choice([2, 3, 3]), rng.choice([F(1), F(2), pc.beat, L]))]
        if texture == "oompah":
            return [oompah(pc, L, harm, reg)]
        if texture == "octaves":
            b = block(pc, L, harm, reg + 1, 1, rng.choice([F(1), F(2), L, F(1, 2)]))
            add_interval(pc, b, 7, 0.95)
            return [b]
        if texture == "walking":
            return [melody(pc, L, harm, state, reg - 4, reg + 5, 0.6)]
        if texture == "two":
            upper = block(pc, L, harm, reg + 7, rng.choice([1, 2, 2]), rng.choice([F(1), F(1, 2), F(2)]))
            low = block(pc, L, harm, reg, 1, rng.choice([L, F(2)]))
            return [upper, low]
        if texture == "treble":
            return [broken(pc, L, harm, 30, rng.choice(["8", "16"]), rng.choice(["alberti", "up"]))]
        if texture == "low":
            b = block(pc, L, harm, 13, 1, rng.choice([F(1), F(2), L]))
            add_interval(pc, b, 7, 0.6)
            for e in b:
                e.ottava = -1
            return [b]
    return [melody(pc, L, harm, state, reg - 5, reg + 5, pc.dense)]


R_TEXTURES = [("melody", 0.26), ("thirds", 0.14), ("chords", 0.12), ("octaves", 0.06), ("run", 0.1), ("two", 0.22),
              ("high", 0.05)]
L_TEXTURES = [("alberti", 0.16), ("broken", 0.14), ("chords", 0.16), ("oompah", 0.1), ("octaves", 0.08),
              ("walking", 0.08), ("two", 0.16), ("treble", 0.06), ("low", 0.05)]


def _pick(rng: random.Random, table):  # type: ignore[no-untyped-def]
    return rng.choices([t[0] for t in table], weights=[t[1] for t in table])[0]


def _partial(pc: Piece, evs: list[Ev]) -> list[Ev]:
    """A second voice entering late or stopping early: its first or last events
    become an invisible stretch."""
    rng = pc.rng
    if len(evs) >= 2 and rng.random() < 0.3:
        k = rng.randrange(1, len(evs))
        if not any(e.trip for e in evs[:k]) and not evs[k].trip:
            evs = [Ev(sum((e.q for e in evs[:k]), F(0)), "", space=True)] + evs[k:]
    if len(evs) >= 2 and rng.random() < 0.15 and not evs[-1].trip:
        evs[-1] = Ev(evs[-1].q, "", space=True)
    return evs


# --- MEI ------------------------------------------------------------------------------------
def _note_xml(pc: Piece, ids: Ids, d: int, alter: int, shown: int | None, e: Ev, attrs: str = "",
              nid: str | None = None) -> tuple[str, str]:
    written = d - 7 * e.ottava
    nid = nid or ids()
    acc = f' accid="{"x" if alter == 2 else ACC[alter]}"' if shown is not None else ""   # a double sharp prints as x
    # the sounding accidental wherever none is printed (Verovio's MIDI pitch does
    # not read the key signature, and the notes are the evaluation's reference)
    ges = f' accid.ges="{ACC[alter]}"' if shown is None and (alter or alter != pc.alter(d)) else ""
    oct_ges = f' oct.ges="{d // 7}"' if e.ottava else ""
    return nid, (f'<note xml:id="{nid}" pname="{LETTERS[written % 7]}" oct="{written // 7}"{oct_ges}{acc}{ges}{attrs}/>')


def _accidentals(pc: Piece, layers: list[list[Ev]]) -> dict[tuple[int, int, int], int | None]:
    """The modern rule across a staff's voices, in time: a note shows its
    accidental where it differs from what its line or space holds by now (the
    key, or an accidental earlier in the bar); a tie's continuation shows none
    and changes nothing. -> (voice, event, head) -> alteration shown or None."""
    heads = []
    for v, evs in enumerate(layers):
        for k, e in enumerate(evs):
            for h, (d, a) in enumerate(e.dias):
                heads.append((e.onset, v, k, h, d, a, e.tied_in))
    heads.sort(key=lambda x: (x[0], x[1]))
    state: dict[int, int] = {}
    out: dict[tuple[int, int, int], int | None] = {}
    for _, v, k, h, d, a, tied in heads:
        held = state.get(d, pc.alter(d))
        if tied:
            out[(v, k, h)] = None
            continue
        if a != held:
            out[(v, k, h)] = a
            state[d] = a
        else:
            out[(v, k, h)] = a if pc.rng.random() < 0.01 and a != pc.alter(d) else None   # cautionary
    return out


def _beat_groups(pc: Piece, evs: list[Ev]) -> list[list[int]]:
    """Indices of events beamed together: unbroken runs of notes shorter than a
    quarter inside one beat (a triplet's notes beamed inside their tuplet)."""
    groups: list[list[int]] = []
    cur: list[int] = []
    beat = pc.beat
    for k, e in enumerate(evs):
        beamable = e.dias and not e.space and e.dur in ("8", "16", "32") and not e.trip
        same = cur and (evs[cur[0]].onset // beat == e.onset // beat)
        if beamable and (not cur or same):
            cur.append(k)
            continue
        if len(cur) >= 2:
            groups.append(cur)
        cur = [k] if beamable else []
    if len(cur) >= 2:
        groups.append(cur)
    return groups


def _clef_xml(ids: Ids, clef: str, ref: list[str]) -> str:
    """The clef in the first voice, `sameas` it in the others."""
    if not ref:
        ref.append(ids())
        return f'<clef xml:id="{ref[0]}" shape="{clef[0]}" line="{clef[1]}"/>'
    return f'<clef xml:id="{ids()}" sameas="#{ref[0]}"/>'


def layer_xml(pc: Piece, ids: Ids, evs: list[Ev], shown: dict[tuple[int, int, int], int | None], v: int,
              clef: str | None, clef_ref: list[str], controls: list[str], staff: int,
              clef_end: str | None = None, end_ref: list[str] | None = None) -> str:
    rng = pc.rng
    parts: list[str] = []
    if clef:
        parts.append(_clef_xml(ids, clef, clef_ref))
    beams = {k: g for g in _beat_groups(pc, evs) for k in g}
    k = 0
    while k < len(evs):
        e = evs[k]
        if e.trip:
            grp = [j for j in range(k, len(evs)) if evs[j].trip == e.trip]
            inner = [_event_xml(pc, ids, evs[j], shown, v, j, controls, staff) for j in grp]
            body = "".join(inner)
            if evs[grp[0]].dur in ("8", "16") and all(evs[j].dias for j in grp):
                body = f"<beam>{body}</beam>"
            parts.append(f'<tuplet xml:id="{ids()}" num="3" numbase="2" num.visible="true" '
                         f'bracket.visible="{"true" if rng.random() < 0.3 else "false"}">{body}</tuplet>')
            k = grp[-1] + 1
            continue
        if k in beams and beams[k][0] == k:
            grp = beams[k]
            parts.append("<beam>" + "".join(_event_xml(pc, ids, evs[j], shown, v, j, controls, staff) for j in grp)
                         + "</beam>")
            k = grp[-1] + 1
            continue
        parts.append(_event_xml(pc, ids, e, shown, v, k, controls, staff))
        k += 1
    if clef_end:                     # the next bar's clef, printed before its barline
        parts.append(_clef_xml(ids, clef_end, end_ref if end_ref is not None else []))
    return "".join(parts)


def _event_xml(pc: Piece, ids: Ids, e: Ev, shown: dict, v: int, k: int, controls: list[str], staff: int) -> str:
    rng = pc.rng
    if e.space:
        return "".join(f'<space xml:id="{ids()}" dur="{d}"' + (f' dots="{dots}"' if dots else "") + "/>"
                       for d, dots, _ in split_values(e.q))
    dattr = f'dur="{e.dur}"' + (f' dots="{e.dots}"' if e.dots else "")
    if not e.dias:
        return f'<rest xml:id="{e.id or ids()}" {dattr}/>'
    grace = ""
    if e.grace is not None:
        gd, ga = e.grace
        gid, gx = _note_xml(pc, ids, gd, ga, ga if ga != pc.alter(gd) else None, e,
                            f' dur="{rng.choice(["8", "16"])}" grace="{rng.choice(["unacc", "acc"])}"')
        grace = gx
    artic = f' artic="{e.artic}"' if e.artic else ""
    if len(e.dias) == 1:
        d, a = e.dias[0]
        _, x = _note_xml(pc, ids, d, a, shown.get((v, k, 0)), e, f" {dattr}{artic}", e.id or None)
        return grace + x
    cid = e.id or ids()
    notes = "".join(_note_xml(pc, ids, d, a, shown.get((v, k, h)), e)[1] for h, (d, a) in enumerate(e.dias))
    if rng.random() < 0.04:
        controls.append(f'<arpeg xml:id="{ids()}" plist="#{cid}" staff="{staff}"/>')
    return grace + f'<chord xml:id="{cid}" {dattr}{artic}>{notes}</chord>'


def piano_mei(seed: int) -> str:
    rng = random.Random(f"piano#{seed}")
    ids = Ids(f"p{seed}x")
    (num, den), sym, _ = rng.choices(METERS, weights=[m[2] for m in METERS])[0]
    nsig = rng.choices(range(8), weights=[0.18, 0.2, 0.18, 0.14, 0.12, 0.08, 0.06, 0.04])[0]
    kind = rng.choice("sf")
    sig = {ch: (1 if kind == "s" else -1) for ch in (SHARPS if kind == "s" else FLATS)[:nsig]}
    minor = rng.random() < 0.35
    major_tonic = (LETTERS.index("c") + (4 * nsig if kind == "s" else 3 * nsig)) % 7
    pc = Piece(rng, num, den, sig, minor, (major_tonic + 5) % 7 if minor else major_tonic,
               rng.uniform(0.4, 2.0), rng.uniform(0.0, 0.12))
    n_bars = rng.randint(12, 36)
    # phrases: 2-4 bars, one texture per hand
    phrases: list[tuple[int, int, str, str]] = []
    b = 0
    while b < n_bars:
        n = min(rng.choice([2, 2, 4, 4, 3]), n_bars - b)
        phrases.append((b, b + n, _pick(rng, R_TEXTURES), _pick(rng, L_TEXTURES)))
        b += n
    key_change = rng.randrange(1, len(phrases)) if len(phrases) > 2 and rng.random() < 0.1 else None
    progression = [0, 3, 4, 0, 5, 1, 4, 0, 2, 5, 3, 4]
    reg = {"R": 37 + rng.randint(-2, 2), "L": 18 + rng.randint(-2, 2)}
    state: dict[str, dict] = {"R": {}, "L": {}}
    bars: list[dict[int, list[list[Ev]]]] = []
    clefs_at: dict[tuple[int, int], str] = {}
    clefs_end: dict[tuple[int, int], str] = {}      # a change printed at the end of the bar before
    clef_now = {1: "", 2: ""}
    first_clef = {}
    key_at: dict[int, dict[str, int]] = {}
    sig_of: list[dict[str, int]] = []
    deg = 0
    tie_from: dict[tuple[int, int], Ev] = {}
    for pi, (b0, b1, rt, lt) in enumerate(phrases):
        if key_change == pi:
            n2 = max(0, min(7, nsig + rng.choice([-1, 1, -2, 2, 3])))
            k2 = kind if rng.random() < 0.7 else ("f" if kind == "s" else "s")
            pc.sig = {ch: (1 if k2 == "s" else -1) for ch in (SHARPS if k2 == "s" else FLATS)[:n2]}
            key_at[b0] = dict(pc.sig)
        for bi in range(b0, b1):
            deg = rng.choice(progression) if rng.random() < 0.6 else (deg + rng.choice([3, 4, -1])) % 7
            harm = pc.chord(deg)
            staves: dict[int, list[list[Ev]]] = {}
            for staff, hand, tex in ((1, "R", rt), (2, "L", lt)):
                if bi > 0 and rng.random() < 0.04:
                    staves[staff] = [[Ev(pc.bar, "mrest")]]
                    continue
                voices = hand_bar(pc, hand, tex, harm, state[hand], reg[hand])
                if len(voices) > 1:
                    voices[1] = _partial(pc, voices[1])
                staves[staff] = voices
            bars.append(staves)
            sig_of.append(dict(pc.sig))
        # clefs by the written register of the phrase
        for staff in (1, 2):
            ds = [d - 7 * e.ottava for st in bars[b0:b1] for v in st.get(staff, []) for e in v for d, _ in e.dias]
            if not ds:
                continue
            med = sorted(ds)[len(ds) // 2]
            want = ("F4" if med < 25 else "G2") if staff == 1 else ("G2" if med >= 29 else "F4")
            if not clef_now[staff]:
                first_clef[staff] = want
                clef_now[staff] = want
            elif want != clef_now[staff]:
                if b0 and rng.random() < 0.5:
                    clefs_end[(b0 - 1, staff)] = want
                else:
                    clefs_at[(b0, staff)] = want
                clef_now[staff] = want
    # onsets, ties over the barline, grace notes, articulations
    for bi, staves in enumerate(bars):
        for staff, voices in staves.items():
            for v, evs in enumerate(voices):
                t = F(0)
                for e in evs:
                    e.onset = t
                    t += e.q
                if v == 0 and evs and evs[-1].dias and not evs[-1].trip and bi + 1 < len(bars) \
                        and rng.random() < 0.1:
                    nxt = bars[bi + 1].get(staff)
                    # (not out of an 8va into a bar without one: its line would run
                    # over the other voices of the staff, which then read 8va too)
                    if nxt and nxt[0] and nxt[0][0].dias and not nxt[0][0].space \
                            and len(nxt[0][0].dias) == len(evs[-1].dias) and nxt[0][0].ottava == evs[-1].ottava:
                        nxt[0][0].dias = list(evs[-1].dias)
                        nxt[0][0].tied_in = True
                        evs[-1].tie = True
                for e in evs:
                    if e.dias and not e.tied_in and rng.random() < 0.04 and e.dur in ("4", "2", "1"):
                        d, _ = e.dias[-1]
                        e.grace = pc.pitch(d + rng.choice([1, -1]), None, False)
                    if e.dias and rng.random() < 0.06 and e.dur in ("4", "8", "2"):
                        e.artic = rng.choice(["stacc", "stacc", "acc", "ten", "stacc acc"])
    for staves in bars:
        for voices in staves.values():
            for evs in voices:
                for e in evs:
                    if e.dias:
                        e.id = ids()
    meter = f'meter.count="{num}" meter.unit="{den}"' + (f' meter.sym="{sym}"' if sym else "")
    measures: list[str] = []
    pedal_down = False
    for bi, staves in enumerate(bars):
        pc.sig = sig_of[bi]
        controls: list[str] = []
        staff_xml = []
        for staff in (1, 2):
            voices = staves.get(staff) or [[Ev(pc.bar, "mrest")]]
            clef, clef_end = clefs_at.get((bi, staff)), clefs_end.get((bi, staff))
            if voices[0][0].dur == "mrest":
                c = _clef_xml(ids, clef, []) if clef else ""
                c2 = _clef_xml(ids, clef_end, []) if clef_end else ""
                staff_xml.append(f'<staff n="{staff}"><layer n="1">{c}<mRest xml:id="{ids()}"/>{c2}</layer></staff>')
                continue
            shown = _accidentals(pc, voices)
            ref: list[str] = []
            end_ref: list[str] = []
            lays = "".join(f'<layer n="{v + 1}">'
                           f'{layer_xml(pc, ids, evs, shown, v, clef, ref, controls, staff, clef_end, end_ref)}</layer>'
                           for v, evs in enumerate(voices))
            staff_xml.append(f'<staff n="{staff}">{lays}</staff>')
            # 8va / 8vb: one line over each run of displaced notes in the voice
            for evs in voices[:1]:
                run = [e for e in evs if e.ottava and e.id]
                if run:
                    place = "above" if run[0].ottava > 0 else "below"
                    controls.append(f'<octave xml:id="{ids()}" staff="{staff}" dis="8" dis.place="{place}" '
                                    f'startid="#{run[0].id}" endid="#{run[-1].id}"/>')
            # ties
            for evs in voices[:1]:
                if evs and evs[-1].tie and evs[-1].id and bi + 1 < len(bars):
                    controls.append(("tie", staff, evs[-1].id))  # type: ignore[arg-type]
        # what a page prints besides the notes
        heads = [e for e in (staves.get(1) or [[]])[0] if e.dias and e.id]
        if bi == 0 and rng.random() < 0.6:
            controls.append(f'<tempo xml:id="{ids()}" staff="1" tstamp="1">{rng.choice(TEMPI)}</tempo>')
        if rng.random() < 0.3:
            controls.append(f'<dynam xml:id="{ids()}" staff="{rng.choice([1, 1, 2])}" '
                            f'tstamp="{rng.randint(1, num)}">{rng.choice(DYNAMICS)}</dynam>')
        if rng.random() < 0.12:
            controls.append(f'<hairpin xml:id="{ids()}" staff="1" form="{rng.choice(["cres", "dim"])}" '
                            f'tstamp="1" tstamp2="0m+{num}"/>')
        if len(heads) >= 2 and rng.random() < 0.35:
            a = rng.randrange(len(heads) - 1)
            z = rng.randrange(a + 1, len(heads))
            controls.append(f'<slur xml:id="{ids()}" staff="1" startid="#{heads[a].id}" endid="#{heads[z].id}"/>')
        if heads and rng.random() < 0.1:
            controls.append(f'<fing xml:id="{ids()}" staff="1" startid="#{rng.choice(heads).id}">'
                            f'{rng.randint(1, 5)}</fing>')
        if heads and rng.random() < 0.05:
            orn = rng.choice(["trill", "mordent", "turn"])
            controls.append(f'<{orn} xml:id="{ids()}" staff="1" startid="#{rng.choice(heads).id}"/>')
        if rng.random() < 0.15:
            pedal_down = not pedal_down
            controls.append(f'<pedal xml:id="{ids()}" staff="2" tstamp="1" dir="{"down" if pedal_down else "up"}"/>')
        ties = [c for c in controls if isinstance(c, tuple)]
        controls = [c for c in controls if not isinstance(c, tuple)]
        for _, staff, sid in ties:
            nxt = (bars[bi + 1].get(staff) or [[]])[0]
            if nxt and nxt[0].id:
                controls.append(f'<tie xml:id="{ids()}" startid="#{sid}" endid="#{nxt[0].id}"/>')
        right = ' right="end"' if bi == len(bars) - 1 else ""
        left = ""
        if not right and rng.random() < 0.02:
            right = ' right="rptend"' if rng.random() < 0.5 else ' right="dbl"'
        elif bi and rng.random() < 0.01:
            left = ' left="rptstart"'
        sd = ""
        if bi in key_at:
            ks = key_at[bi]
            n2 = len(ks)
            k2 = "s" if any(v > 0 for v in ks.values()) else "f"
            sd = f'<scoreDef key.sig="{n2}{k2 if n2 else ""}"/>'
        measures.append(f'{sd}<measure n="{bi + 1}" xml:id="{ids()}"{left}{right}>{"".join(staff_xml)}'
                        + "".join(controls) + "</measure>")
    key_attr = f"{nsig}{kind}" if nsig else "0"
    defs = "".join(f'<staffDef n="{s}" lines="5" clef.shape="{first_clef.get(s, "G2" if s == 1 else "F4")[0]}" '
                   f'clef.line="{first_clef.get(s, "G2" if s == 1 else "F4")[1]}"/>' for s in (1, 2))
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            '<mei xmlns="http://www.music-encoding.org/ns/mei" meiversion="5.0"><meiHead><fileDesc><titleStmt>'
            f'<title>{escape(f"piano {seed}")}</title></titleStmt><pubStmt/></fileDesc></meiHead><music><body><mdiv>'
            f'<score><scoreDef {meter} key.sig="{key_attr}"><staffGrp symbol="brace" bar.thru="true">{defs}'
            '</staffGrp></scoreDef><section>' + "".join(measures) + "</section></score></mdiv></body></music></mei>")
