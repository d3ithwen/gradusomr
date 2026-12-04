# Copied from Gradus (server/app/theory/spelling.py) by tools/vendor_gradus.py -- change it there, then copy again.
"""Line-of-fifths pitch spelling for schema expansion (pure arithmetic).

Scale degrees are spelled, not tempered: degree 7 in A major is G#, not Ab —
the same discipline as the Iteration-2 enharmonic interval work. Everything is
derived from a position on the line of fifths (LoF): … Bb(-2) F(-1) C(0) G(1)
D(2) …, where letter and accidental fall out of the position arithmetic. Real
sequences respell per link by shifting the local tonic along the line, which is
exactly what "down a fifth" means there.
"""
from __future__ import annotations

from dataclasses import dataclass

# LoF position -> letter: position+1 indexes the fifth-ordered letters FCGDAEB.
_FIFTH_LETTERS = "FCGDAEB"

# Spelled tonic name -> LoF position (the keys the platform generates in).
TONIC_LOF: dict[str, int] = {
    "Fb": -8, "Cb": -7, "Gb": -6, "Db": -5, "Ab": -4, "Eb": -3, "Bb": -2, "F": -1,
    "C": 0, "G": 1, "D": 2, "A": 3, "E": 4, "B": 5, "F#": 6, "C#": 7, "G#": 8,
}

# Scale-degree offsets on the LoF relative to the tonic.
_DEGREE_LOF = {
    "major": {1: 0, 2: 2, 3: 4, 4: -1, 5: 1, 6: 3, 7: 5},
    "minor": {1: 0, 2: 2, 3: -3, 4: -1, 5: 1, 6: -4, 7: -2},  # natural minor
}

_LETTER_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_LETTER_STEP = {"C": 0, "D": 1, "E": 2, "F": 3, "G": 4, "A": 5, "B": 6}


@dataclass(frozen=True)
class SpelledPitch:
    """A spelled pitch class (no octave): letter + accidental count."""
    letter: str        # "C".."B"
    accidentals: int   # +1 = one sharp, -1 = one flat

    @property
    def pitch_class(self) -> int:
        return (_LETTER_PC[self.letter] + self.accidentals) % 12

    @property
    def name(self) -> str:
        return self.letter + ("#" * self.accidentals if self.accidentals >= 0
                              else "b" * -self.accidentals)

    def mei_pname(self) -> str:
        return self.letter.lower()

    def mei_accid(self) -> str | None:
        """MEI @accid.ges value; None for natural (the writer relies on the key
        signature only when the pitch IS diatonic — callers pass written accid
        explicitly when it differs)."""
        if self.accidentals == 0:
            return None
        return ("s" * self.accidentals) if self.accidentals > 0 else ("f" * -self.accidentals)

    def midi(self, octave: int) -> int:
        """MIDI number for scientific `octave` (C4 = 60). The octave belongs to
        the LETTER: Cb4 is 59 (a semitone below C4), B#3 is 60."""
        return _LETTER_PC[self.letter] + self.accidentals + 12 * (octave + 1)


def spell_lof(position: int) -> SpelledPitch:
    """The spelled pitch at a line-of-fifths position."""
    return SpelledPitch(
        letter=_FIFTH_LETTERS[(position + 1) % 7],
        accidentals=(position + 1) // 7,
    )


def lof_position(pitch: SpelledPitch) -> int:
    """The inverse of `spell_lof`: a spelled pitch's line-of-fifths position
    (C = 0, F# = 6, Bb = -2, Fx = 13)."""
    return _FIFTH_LETTERS.index(pitch.letter) - 1 + 7 * pitch.accidentals


def degree_lof(key: str, mode: str, degree: int, tonic_shift_fifths: int = 0) -> int:
    """LoF position of `degree` in `key`/`mode`, with the local tonic shifted
    `tonic_shift_fifths` along the line (real sequences)."""
    if key not in TONIC_LOF:
        raise ValueError(f"unsupported key spelling {key!r} (have {sorted(TONIC_LOF)})")
    if mode not in _DEGREE_LOF:
        raise ValueError(f"mode must be major|minor, got {mode!r}")
    if not 1 <= degree <= 7:
        raise ValueError(f"degree must be 1..7, got {degree}")
    return TONIC_LOF[key] + tonic_shift_fifths + _DEGREE_LOF[mode][degree]


def spell_degree(key: str, mode: str, degree: int, tonic_shift_fifths: int = 0) -> SpelledPitch:
    return spell_lof(degree_lof(key, mode, degree, tonic_shift_fifths))


def mei_keysig(key: str, mode: str) -> str:
    """MEI @keysig ("0", "2s", "3f") for the key signature of `key`/`mode`.
    A minor signature sits three fifths flatward of its tonic's major."""
    if key not in TONIC_LOF:
        raise ValueError(f"unsupported key spelling {key!r}")
    sig = TONIC_LOF[key] - (3 if mode == "minor" else 0)
    if sig == 0:
        return "0"
    return f"{sig}s" if sig > 0 else f"{-sig}f"


def diatonic_step(letter: str) -> int:
    """Letter -> staff step (C=0..B=6), for octave bookkeeping in writers."""
    return _LETTER_STEP[letter]


def register_positions(
    pitches: list[SpelledPitch], low: int, high: int, anchor: int = 48
) -> list[int]:
    """Choose octaves for a spelled line (bass registration): the first pitch
    lands nearest `anchor` (C3 by default), each next minimizes melodic staff
    motion with a pull back toward the anchor register — which keeps sequences
    zigzagging in place instead of drifting off the keyboard — inside the
    [low, high] MIDI range. Returns absolute staff positions (letter step +
    7*octave); octave = pos // 7. Raises ValueError when a pitch is unreachable.
    """
    out: list[int] = []
    pos = 0
    for i, sp in enumerate(pitches):
        step = _LETTER_STEP[sp.letter]
        if i == 0:
            legal = [step + 7 * o for o in range(8) if low <= sp.midi((step + 7 * o) // 7) <= high]
            if not legal:
                raise ValueError(f"pitch {sp.name} unreachable in MIDI range [{low}, {high}]")
            pos = min(legal, key=lambda p: (abs(sp.midi(p // 7) - anchor), p))
        else:
            up = (step - pos) % 7
            moves = [up, up - 7] if up != 0 else [0, -7, 7]
            legal_moves = [m for m in moves if low <= sp.midi((pos + m) // 7) <= high]
            if not legal_moves:
                raise ValueError(
                    f"pitch {sp.name} unreachable from staff position {pos} in [{low}, {high}]"
                )
            base = pos
            pos += min(
                legal_moves,
                key=lambda m: abs(m) + 0.15 * abs(sp.midi((base + m) // 7) - anchor),
            )
        out.append(pos)
    return out
