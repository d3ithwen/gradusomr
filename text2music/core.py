# Copied from Gradus (server/app/music/text2music.py) by tools/vendor_gradus.py -- change it there, then copy again.
"""text2music — a voice-per-line text notation for harmonic models -> MEI.

Harmonic models (Satzmodelle, galant schemata, cadence formulas, rule-of-the-
octave segments) are metrically simple: a few voices, one pitch per stage, a
tie now and then. Writing them as MEI by hand is mostly markup noise, so this
module accepts a compact text and writes the MEI — the MIDI-keyboard recorder
in the client and typed entry share ONE notation and ONE writer, which keeps a
recorded model hand-editable as text.

The notation
------------

    title: Romanesca
    key: C major            // tonic + mode -> key signature (default C major)
    meter: 4/4              // default 4/4
    S: e5/2 d5 c5 b4 a4 g4
    B: c3 g2 a2 e2 f2 c2
    || with inner voice     // a second VARIANT of the same model
    S: e5/2 d5 c5 b4 a4 g4
    A: c5 b4 a4 g4 f4 e4
    B: c3 g2 a2 e2 f2 c2

* One line per voice, TOP voice first; 1..6 voices. Text before the first
  colon labels the voice (S/A/T/B, Cantus, …); without a colon the voice is
  labelled by position.
* Note token: letter a-g, optional accidental (``#`` ``b`` ``n`` ``##``/``x``
  ``bb``), optional octave (scientific: c4 = middle C, b3 just below it),
  optional ``/duration`` (1 2 4 8 16 32 with up to two dots: ``/4.``; a
  trailing ``t`` makes it a triplet value, three in the time of two: ``/2t``
  is a third of a whole note). Durations stick until changed; the initial
  default is ``/2`` (a half note, two stages per 4/4 bar). An omitted octave picks the octave nearest the
  previous note of that voice (a tritone resolves downward); the first note
  of a voice defaults to octave 4.
* Accidentals read like the score itself: an unmarked letter sounds as the key
  signature says; ``#`` ``b`` ``n`` override for that one note (no carry
  through the bar — every token stands alone). The MEI prints them as a
  modern edition does: a sign holds to the barline for its letter and
  octave, and a note held over the barline with an accidental makes the
  next note on its letter and octave there show its own, a natural too
  (0.19.1).
* ``r`` rests (duration rules as for notes). ``-`` holds: the previous note or
  rest of that voice continues for one more duration unit (written as a tie)
  — the building block of suspensions and pedal points.
* ``[c4 e4 g4]/4`` is a CHORD in one voice: several pitches struck and
  released together (a keyboard hand, a double stop), written low to high,
  the duration after the bracket. A chord is one event of its voice — one
  lyric token, one hold (``-`` ties every note), one cell of the stage
  matrix (its top note). Voices that move independently stay separate
  voice lines; the chord is for what one hand plays as one gesture.
* A MOVING NOTE inside a chord (0.10.0) is a group in parentheses: ``[b4 d5
  (g5 f5)]/4`` holds b4 and d5 for the quarter while the top moves 8-7 in
  eighths. The group's notes divide the chord's value evenly (three make
  triplets), or carry values of their own that fill it (``(g5/8. f5/16)``);
  several groups cut the value at all their onsets. Engraved as a keyboard
  player reads it (0.11.0): the held notes one chord of the whole value on
  one stem, the moving notes a second layer of the staff with their stems
  the other way (up when they lie above the held notes, down otherwise),
  eighths beamed. Where no note is held throughout, consecutive chords on
  one stem, tied. A held note stays one event either way. The chord is
  still one token: one syllable, one figure group, its marks.
* A line starting with ``||`` begins the next VARIANT of the model; the rest
  of that line names it (``variant: name`` inside a block does the same).
  Title, key and meter are written once, before the first variant, and hold
  for all of them. Variants follow each other in the score, separated by
  double barlines and captioned with their names.
* ``|`` is ignored (use it to mark stages or bars for reading); ``//`` starts
  a comment.
* A LONG LINE may go on over several (0.9.0): a line indented deeper than
  the voice line or lyric line above it continues that line, so a new voice
  begins at the margin. An indented line that begins with a voice label
  (``A: …``) still begins a new voice.
* A line starting with ``>`` right under a voice line is that voice's
  lyrics, one token per NOTE in order (holds and rests take none):
  ``Ky- ri- e _ e- lei- son`` — a trailing ``-`` continues the word into the
  next syllable, ``_`` keeps the previous syllable sounding under this note
  (a melisma, written as an extender), ``*`` leaves the note without text.
  A second ``>`` line is verse 2. Written as ``<verse n><syl wordpos con>``.
  A voice with lyrics is beamed as a singer reads it (0.15.0): its eighths
  and shorter that carry one syllable — a melisma — share a beam, and a new
  syllable starts a new one; a rest, a longer note, a triplet or the barline
  ends a beam too, and a lone eighth keeps its flag. A voice without lyrics
  keeps its flags.
* A LABEL LINE (0.13.0) starting with ``>>`` right under the BASS (the last
  voice line; before or after its lyrics) names the chord over each bass
  event, one token per note or chord of the bass in order (holds and rests
  take none), ``_`` for an event left unnamed: a function after de la
  Motte (``T Sp D7 D/7_3 s_3 (D7)[Sp] D64-53 sN DD7_5>``) or a Roman
  numeral (``I ii6 V65 V7/V Ger65 V64-53``) — app.theory.label_line reads
  them. A key token ``G:`` / ``e:`` before a label reads it and the labels
  after it in that key (the header's key until then). EVERY LABEL IS
  CHECKED against the notes it stands under: the bass sounds the tone the
  label puts there, every tone sounding with the bass belongs to the chord
  (a suspension names its held tone), and the chord sounds every tone it
  must — a mismatch is refused with the reason. The labels are written
  under the bass staff, the functions as the viewer engraves them; where
  the bass carries FIGURES too (0.17.0) the figures stand in a row of
  their own above the labels, so neither covers the other.
  NEO-RIEMANNIAN labels (0.16.0, the Tonnetz chapter): a triad in Lewin's
  notation (``C+ eb- F#+``, the chord itself whatever the key, over any of
  its tones) or a P, L, R word (``~R ~LP ~(PL)^3``) naming the chord its path
  leads to from the chord labelled before it, read left to right.
* ``target: 3.3`` (0.13.0) marks the chord at bar 3, beat 3 as a passage's
  TARGET — the chord in its context; ``target: 3.3-4.1`` the target and its
  resolution, from the chord beginning at 3.3 to the one beginning at 4.1
  (``3`` alone is beat 1; the beat counts in the meter's unit). A chord
  must begin at both places. A practice exercise asks for the target in
  its context (app.pedagogy.drills).
* ``signature: 1f`` (``2s``, ``0``, ``1 flat``) sets the key signature
  alone, for music that has a signature and a mode rather than a key (the
  recorder writes a Renaissance piece so); ``key:`` still implies one.
* ``staves: voices`` lays every voice on a staff of its own (a vocal score:
  up to eight voices, bracketed, each staff labelled by its voice), instead
  of the default ``staves: piano``. ``clefs: G2 G2 G2v F4`` names a clef per
  voice in order (``G2`` treble, ``G2v`` treble an octave down, ``C1``–``C4``,
  ``F3``, ``F4``, or the words treble/treble8/soprano/mezzo/alto/tenor/
  baritone/bass); a voice without one takes its clef from its own register.
  On the piano staff ``clefs:`` names two, the treble staff's and the bass
  staff's (``clefs: C1 F4``; unnamed, G2 and F4). ``clef:F4`` standing at a
  barline in a voice changes the clef of that voice's staff from that bar
  (0.7.1).
* THE HANDS of a piano score are named by the voice labels (0.14.0): a
  voice whose label begins with ``RH`` sits on the treble staff, one
  beginning with ``LH`` on the bass staff, whatever its register — ``RH:``
  ``RH2:`` ``RH3:`` ``LH:`` ``LH2:`` ``LH3:``, as a transcription reads the
  print (any case; a letter after the two does not count, so ``Rhythm:`` is
  no hand). A left hand playing around middle C stays below, and its
  ``clef:`` changes are the bass staff's. At most three voices per hand —
  a fourth is refused — and a named voice is never moved or split. Voices
  not named for a hand go by register as below, beside the named ones
  wherever these are; only an unnamed voice is handed to the other staff
  when one is crowded, and the bass rule (the lowest voice below, split
  when it carries chords) holds only when the lowest voice is unnamed. The
  hand is in the name rather than a header of its own, so the voice line
  says where it is engraved and adding or removing a voice moves no other
  voice.
* A SONG (0.20.0): in ``staves: voices`` the voices named for a hand are the
  PIANO — a braced treble and bass staff under every sung voice's staff,
  labelled Piano — ``Canto: …`` ``RH: …`` ``RH2: …`` ``LH: …``, the hands on
  their staves by the rules above (at most three each, never moved or
  split, layers in voice order). The sung voices keep a labelled staff
  each, bracketed when there are two or more; the piano's barlines are
  drawn through both of its staves, the singers' are not joined to it.
  ``clefs:`` still names one per voice in order: a hand's voices name its
  staff's clef (two naming different ones are refused; unnamed, G2 and
  F4). A hand's dynamics stand between the piano staves. Without a voice
  named for a hand the score is the vocal score it always was.
* A MODULATION says where it goes and how (0.49.0): ``to: G major`` names
  the destination key (``key:`` is the origin; the signature stays the
  origin's, and the destination's accidentals are written as accidentals),
  and ``stages: departure 1-2, axis 3, arrival 4, confirmation 5-6`` names
  its stages by bar — ``departure`` (still in the origin key), the means,
  ``sequence`` and/or ``axis`` (the pivot chord), ``arrival`` (the first
  chords in the destination) and ``confirmation`` (its cadence) — in that
  order, each one bar or a range of bars of the first variant, ascending
  and not overlapping. A practice template built on such a realization
  reads the stages as its parts (app.pedagogy.example_source).
* MARKS go after the note, in any order (0.6.0): ``^`` a fermata, ``'`` a
  staccato dot, ``>`` an accent, ``_`` a tenuto stroke, ``~`` a trill —
  ``g4/2^`` ``c4/8'`` ``[c4 e4]/4>``. A fermata sits on the note's end, so
  it may also go on a hold (``c4 -^``) or a rest (``r/2^``); the other marks
  are the note's own.
* A SLUR (legato bow) is written in parentheses around the notes it joins:
  ``(c4 d4 e4)`` — the opening bracket before its first note, the closing
  one after its last note (or after that note's hold). One slur at a time
  per voice; a slur needs two notes.
* DYNAMICS stand alone before the note they belong to: ``!p`` ``!mf`` ``!f``
  ``!ff`` ``!fp`` ``!sfz`` ``!cresc`` ``!dim`` …, and HAIRPINS ``!<``
  (crescendo) and ``!>`` (diminuendo) begin at the next note and end at the
  note before the next dynamic — or before ``!!``, which only ends one. On
  the piano staff they are written between the staves, in a vocal score
  under each voice's own staff.
* A METER CHANGE is the new signature standing alone at a barline: ``c4/2
  d4 | 3/4 e4 f4 g4 |``. It holds for every voice from that bar on (write it
  in one voice; the others follow), and must fall where every voice has a
  barline — mid-bar it is refused. Each variant begins in the header's
  meter again.
* NO METER (0.12.0): ``meter: none`` writes no time signature and lays no
  metric grid, so nothing is strong or weak. The bars are cut by the music
  itself — wherever some voice begins a note, chord or rest and no voice
  sounds across (a held note, a hold, a moving chord member) — and drawn
  without barlines or bar numbers: they are where a line may break, what
  ``stages:`` counts, and nothing more. Notes are never split, so a value
  stays as typed; ``|`` is still ignored, and a double bar, repeat sign,
  key or clef change must stand at such a cut. No ``pickup:`` and no meter
  change in such a score.
* ``tempo: Andante`` writes a tempo mark over the first bar; ``tempo:
  Allegro /4 = 120`` also encodes the metronome value (unit and beats per
  minute — recorded in the MEI, not engraved).
* A KEY CHANGE (0.7.0) stands at a barline like a meter change, in any one
  voice for all: ``key:F`` (``key:d`` is D minor, ``key:Bb``) or
  ``signature:1f``. Unmarked letters follow the new signature from that
  bar; the key signature is restated in the score. ``meter:3/4`` and
  ``meter:C|`` are the inline forms of the meter header.
* A line starting with ``---`` begins the next PART of the model on a new
  system (a motet's secunda pars), headed by the rest of the line: ``---
  Secunda pars``. A part has the variant's voices again, one line per
  voice, and may be shorter or longer than the part before; the bar before
  it closes with a double bar. A ``---`` line before the first voices heads
  the first part (``--- Prima pars``).
* MENSURATION SIGNS: ``meter: O`` is tempus perfectum (a breve of three
  semibreves, barred as 3/1 — the semibreve is the whole note, as the
  platform's transcriptions sound), ``C`` tempus imperfectum (2/1); a dot
  adds prolatio maior (``O.`` 9/2, ``C.`` 6/2), a stroke diminutum (``O|``,
  ``C|`` — alla breve). In words: ``meter: tempus imperfectum prolatio
  maior``. The sign is engraved in place of the numbers. A BREVE is ``/0``
  and a LONGA ``/00`` (``c4/0.`` a perfect breve); the writer uses them for
  whole-bar notes in such meters.
* REPEAT SIGNS and a DOUBLE BAR inside a voice body — ``|:`` ``:|`` ``:|:``
  ``||`` — stand at a barline, written in one voice for all.
* ENDINGS (0.9.0): ``1.`` and ``2.`` at a barline begin the first and the
  second ending, written in one voice for all: ``|: c4 d4 | e4 f4 |1. g4 a4
  :|2. g4 c4 ||``. An ending runs to the repeat sign that closes it; the
  last one (no ``:|`` closes it) runs as many bars as the ending before it,
  unless a double bar, a repeat opening, a new part or the end comes first.
  ``3.`` follows ``2.`` alike; the endings of one passage are numbered from
  1 and follow each other bar by bar.
* ``fine`` at a barline (0.9.0) ends a da capo there: "Fine" over the
  barline, which becomes a final barline unless a repeat sign stands there
  (``:| fine``). A TEXT at the end of a voice, with no note after it, is
  written at the end of its last bar: ``c4/1 "D.C. al Fine"``.
* A TEXT in quotes before a note is written above it: ``"tasto solo" c3/1``.
* FIGURES (0.8.0) go in braces after a bass note's duration: ``c3/2{6}``,
  ``g2/1{6/4}`` stacks top to bottom, ``g2/1{7 6}`` two figures in
  succession dividing the note evenly, ``d3{#}`` a raised third, ``{b7}``
  ``{n6}`` ``{6+}`` the marks as the sources write them. An ``_`` among
  them (0.19.0) is a place where no new figure begins: it takes its share
  of the note and writes nothing, so a figure can stand inside a held note
  — ``f3/2.{5/3 _ 6/4}`` puts the 6/4 two quarters into the dotted half,
  ``f3/2.{_ _ 5/3}`` has none on the note itself, ``c3/2{7 _ _ 6}`` the 6
  a dotted quarter in. A hold takes
  figures too, at the place it begins (``c3/2{5} -{6}``). They are written
  under the voice's staff as figured bass, and a practice task built on the
  realization shows them in place of figures read off the chords.

Triplet values are engraved as 3:2 tuplets, bracketed in threes. Notes that
cross a barline are split and tied; voices shorter than the
longest are padded with rests (with a warning). The default score is a piano
staff: voices sit on the treble or bass staff by register (at most three per
staff, rebalanced when crowded), each voice its own layer, so a six-voice
model reads as a keyboard reduction — and the LOWEST voice is its bass: it
never sits on the treble staff beside other voices, and when it carries
chords (a regola dell'ottava played in one hand, both hands in one voice) the
lowest note of each event goes to the bass staff alone, the rest stays above.
A voice named for a hand (``RH…``, ``LH…``, above) is on its hand's staff
instead, and none of this moves it. Rests are written as a pianist reads
them — per staff, only where no voice of that staff sounds, once (a voice
resting under another voice's notes keeps its place invisibly); a staff
silent for a whole bar gets one whole-bar rest.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from fractions import Fraction
from typing import Any
from xml.sax.saxutils import escape

from text2music.theory.label_line import (
    LabelChord,
    LabelError,
    Sounding,
    TransformWord,
    chord_of,
    harm_xml,
    key_token,
    label_text,
    read_label,
)
from text2music.theory.label_line import check as check_label
from text2music.theory.spelling import TONIC_LOF

MAX_VOICES = 6
MAX_VOICE_STAVES = 8
MAX_LAYERS_PER_STAFF = 3
_MIDDLE_C = 60
# Auto clef of a voice staff by the voice's median pitch: a Cantus or Altus
# reads in the treble, a Tenor in the treble an octave down, a Bassus in the
# bass — the modern vocal-score convention.
_TREBLE_MIN_MIDI = 57   # A3 and above: G2
_TENOR_MIN_MIDI = 50    # D3 .. G#3: G2 an octave below; lower: F4
# Clef tokens of the `clefs:` header -> (shape, line, octave displacement).
_CLEFS: dict[str, tuple[str, int, int]] = {
    "g2": ("G", 2, 0), "treble": ("G", 2, 0),
    "g2v": ("G", 2, -1), "treble8": ("G", 2, -1), "tenor8": ("G", 2, -1),
    "c1": ("C", 1, 0), "soprano": ("C", 1, 0),
    "c2": ("C", 2, 0), "mezzo": ("C", 2, 0),
    "c3": ("C", 3, 0), "alto": ("C", 3, 0),
    "c4": ("C", 4, 0), "tenor": ("C", 4, 0),
    "f3": ("F", 3, 0), "baritone": ("F", 3, 0),
    "f4": ("F", 4, 0), "bass": ("F", 4, 0),
}
# Each clef's canonical token: the symbol form, first in the table.
_CLEF_CANON: dict[tuple[str, int, int], str] = {}
for _token, _clef in _CLEFS.items():
    _CLEF_CANON.setdefault(_clef, _token)
_LAYOUTS = ("piano", "voices")
# The hands of a piano score (0.14.0): a voice labelled RH… plays on the
# treble staff, LH… on the bass staff, as the print it is read from says.
_HAND_RE = re.compile(r"^(RH|LH)(?![A-Za-z])", re.IGNORECASE)
_HAND_STAFF = {"rh": 1, "lh": 2}

_LETTER_PC = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
_ACCID_TEXT = {"#": 1, "##": 2, "x": 2, "b": -1, "bb": -2, "n": 0}
_ACCID_MEI = {1: "s", 2: "ss", -1: "f", -2: "ff", 0: "n"}
_SHARP_ORDER = "fcgdaeb"
_FLAT_ORDER = "beadgcf"
_DURS = (1, 2, 4, 8, 16, 32)
# The long values of mensural music (0.7.0): `/0` a breve (two semibreves),
# `/00` a longa. Represented below 1 so every `dur` stays an int; `_quarters`
# and `_dur_attr` know them.
BREVE = 0
LONGA = -1
_LONG_DURS = (LONGA, BREVE)
_DUR_MEI = {BREVE: "breve", LONGA: "long"}
_DEFAULT_DUR = (2, 0, False)
# Mensuration signs (0.7.0): the sign as typed -> the bar it rules, written as
# a modern count/unit with the semibreve a whole note (as the platform's
# transcriptions sound), and the MEI <mensur> (sign, dot, slash). O = tempus
# perfectum (a breve of three semibreves), C = tempus imperfectum (two); a dot
# = prolatio maior (a semibreve of three minims); a stroke = diminutum.
_MENSURATIONS: dict[str, tuple[int, int, str, bool, bool]] = {
    "O": (3, 1, "O", False, False),
    "C": (2, 1, "C", False, False),
    "O.": (9, 2, "O", True, False),
    "C.": (6, 2, "C", True, False),
    "O|": (3, 1, "O", False, True),
    "C|": (2, 1, "C", False, True),
}
_DEFAULT_OCTAVE = 4
_DEFAULT_LABELS = {
    1: ("V",),
    2: ("S", "B"),
    3: ("S", "T", "B"),
    4: ("S", "A", "T", "B"),
    5: ("S", "A", "T", "Q", "B"),
    6: ("S", "M", "A", "T", "Q", "B"),
}

_NOTE_RE = re.compile(r"^([a-g])(##|x|bb|#|b|n)?(-?\d)?(?:/(\d+)(\.{0,2})(t?))?$")
_REST_RE = re.compile(r"^r(?:/(\d+)(\.{0,2})(t?))?$")
_HOLD_RE = re.compile(r"^-(?:/(\d+)(\.{0,2})(t?))?$")
# A chord token: bracketed pitches (no durations inside), the duration after.
_CHORD_RE = re.compile(r"^\[([^\]]*)\](?:/(\d+)(\.{0,2})(t?))?$")
_CHORD_NOTE_RE = re.compile(r"^([a-g])(##|x|bb|#|b|n)?(-?\d)?$")
# A chord's members (0.10.0): a pitch, or a group in parentheses — a member
# that moves within the chord's value, its notes with values of their own
# or dividing the value evenly.
_CHORD_MEMBER_RE = re.compile(r"\([^()]*\)|[^\s()]+")
_GROUP_NOTE_RE = re.compile(r"^([a-g])(##|x|bb|#|b|n)?(-?\d)?(?:/(\d+)(\.{0,2})(t?))?$")
# A voice body's tokens: a quoted text (spaces inside), a bracketed chord
# (spaces inside; a slur's opening bracket before it, its duration and marks
# after) or a bare token.
_TOKEN_RE = re.compile(r'"[^"]*"|\(?\[[^\]]*\](?:/[^\s\]{]+)?(?:\{[^}]*\})?\S*|\(?[^\s{\[("]+\{[^}]*\}\S*|\S+')
# Figures in braces after a note (0.8.0): groups in succession separated by
# spaces, each a stack top to bottom separated by slashes; a figure is a
# number with an optional accidental before it (or an accidental alone, the
# altered third) and an optional raising stroke after it.
#: The rows under a staff that carries both figures and labels (0.17.0).
_FIGURE_ROW = 1
_LABEL_ROW = 2
_FIGURES_RE = re.compile(r"\{([^}]*)\}")
_FIGURE_RE = re.compile(r"^(?:[#bn]?\d{1,2}\+?|[#bn])$")
#: A place among figures in succession where none begins (0.19.0).
_FIGURE_GAP = "_"
# Barlines a voice body may carry (0.7.0), found before the plain `|` is
# dropped: repeat signs and a double bar. Each becomes a token of its own.
_BARLINE_TOKENS = {":|:": "rptboth", "|:": "rptstart", ":|": "rptend", "||": "dbl"}
_BARLINE_RE = re.compile(r":\|:|\|:|:\||\|\|")
_BARLINE_MARK = "\x00"
# An ending (volta) begins at a barline: `1.`, `2.` … (0.9.0); `fine` ends a
# da capo at one.
_ENDING_RE = re.compile(r"^([1-9])\.$")
_FINE_TOKEN = "fine"
# An indented line that begins like this begins a voice of its own instead
# of continuing the line above — unless the word is an inline header (`key:F`).
_LABEL_LIKE_RE = re.compile(r"^([A-Za-z][A-Za-z0-9 .'_-]{0,31}?)\s*:")
_INLINE_HEADER_NAMES = frozenset({"meter", "key", "signature", "sig", "clef"})
# `meter:3/4`, `meter:O.`, `key:G`, `key:e`, `signature:1f` standing in a voice
# body: the header's change, from the barline it falls on.
_INLINE_HEADER_RE = re.compile(r"^(meter|key|signature|sig|clef)\s*:\s*(\S+)$", re.IGNORECASE)
# A mensuration sign standing alone (`C` alone is the note c; write meter:C).
_SIGN_TOKEN_RE = re.compile(r"^(O|O\.|O\||C\.|C\|)$")
# A triplet value sounds two thirds of its written value (3:2).
_TRIPLET = Fraction(2, 3)
# Marks written after a note, in any order -> what they are (0.6.0). The
# fermata becomes @fermata on the note's last piece (or a <fermata> control
# event over a rest), the articulations @artic on its first, the trill a
# <trill> control event.
_MARKS: dict[str, str] = {"^": "fermata", "'": "stacc", ">": "acc", "_": "ten", "~": "trill"}
_ARTICS = ("stacc", "acc", "ten")   # @artic, in the order they are written
# A dynamic stands alone before the note it belongs to (`!p`); `!<` / `!>`
# open a hairpin from the next note, which the next dynamic — or `!!` — ends
# at the note before it.
_DYNAMIC_RE = re.compile(r"^!(ppp|pp|p|mp|mf|fff|ff|f|fp|sfz|sf|fz|rfz|rf|cresc|decresc|dim|<|>|!)$")
_DYNAMIC_TEXT = {"cresc": "cresc.", "decresc": "decresc.", "dim": "dim."}
# A meter standing alone in a voice body (`3/4`): the signature changes from
# the barline it falls on, for every voice.
_METER_TOKEN_RE = re.compile(r"^(\d+)/(\d+)$")
# `tempo: Andante /4 = 72` — a text, and/or a beat value with its count per minute.
_TEMPO_RE = re.compile(r"^(.*?)\s*(?:/(\d+)(\.{0,2})\s*=\s*(\d+))?$")
_HEADER_RE = re.compile(r"^(title|key|signature|meter|variant|staves|clefs|pickup|to|stages|tempo|target)\s*:\s*(.*)$", re.IGNORECASE)
# `target: 3.3-4.1` (0.13.0): bar.beat, or a range of them; the beat may be fractional (2.5).
_TARGET_RE = re.compile(r"^(\d+)(?:\.(\d+(?:\.\d+)?))?(?:\s*[-–]\s*(\d+)(?:\.(\d+(?:\.\d+)?))?)?$")
# A label line token that only marks a bar (|, ||, |: …) is read past.
_LABEL_BAR_RE = re.compile(r"^[|:]+$")
#: The stages of a modulation, in the order a `stages:` header must name
#: them: still in the origin key; the means (a sequence, an axis chord, or
#: both, in that order); the first chords in the destination; its cadence.
STAGE_NAMES: tuple[str, ...] = ("departure", "sequence", "axis", "arrival", "confirmation")
_STAGE_RE = re.compile(r"^([A-Za-z]+)\s+(\d+)(?:\s*[-–]\s*(\d+))?$")
_PICKUP_TOKEN_RE = re.compile(r"^/?(\d+)(\.{0,2})(t?)$")
_SIGNATURE_RE = re.compile(r"^(?:none|0|(-?[1-7])|([1-7])\s*(s|f|#|b|sharps?|flats?))$", re.IGNORECASE)
_VOICE_RE = re.compile(r"^([^:]{1,32}?)\s*:\s*(.*)$")
_KEY_RE = re.compile(r"^([A-Ga-g])(#|b)?\s*(major|minor|maj|min|dur|moll|m)?$")
_METER_RE = re.compile(r"^(\d+)\s*/\s*(\d+)$")
#: `meter: none` (0.12.0): no time signature and no metric grid — the bars
#: are cut by the music itself (`_free_grid`), invisibly. `free` says the same.
_NO_METER_WORDS = frozenset({"none", "free"})
#: The nominal meter a free bar carries: its control events' @tstamp then
#: counts quarters from the bar's start. Never written as a signature.
_FREE_METER: tuple[int, int] = (4, 4)


class Text2MusicError(ValueError):
    """A notation error, worded for the person typing (line number inside)."""


@dataclass(frozen=True)
class _Pitch:
    letter: str          # "c".."b"
    accid: int           # sounding alteration (explicit, or the signature's)
    written: bool        # an accidental was typed on this token
    octave: int          # of the LETTER (b#3 = 60, cb4 = 59)

    @property
    def midi(self) -> int:
        return _LETTER_PC[self.letter] + self.accid + 12 * (self.octave + 1)

    @property
    def name(self) -> str:
        acc = "#" * self.accid if self.accid > 0 else "b" * -self.accid
        return f"{self.letter.upper()}{acc}{self.octave}"


@dataclass
class _Elem:
    # "note" | "chord" | "rest" sound in time; "meter", "key", "barline",
    # "clef", "ending" and "fine" stand at a barline without duration, and
    # "text" (its `texts`) at the end of the voice.
    kind: str
    dur_q: Fraction
    pitch: _Pitch | None = None            # a note's pitch; a chord's TOP pitch
    pitches: tuple[_Pitch, ...] = ()       # every pitch, low to high (a note: one)
    # As typed, resolved once the key in force at the note is known:
    # (letter, accidental text, octave text) per pitch, low to high as typed.
    raw_pitches: tuple[tuple[str, str | None, str | None], ...] = ()
    token: str = ""                        # the token as typed (messages)
    marks: set[str] = field(default_factory=set)   # values of _MARKS
    slur_open: bool = False                # a slur begins on this element
    slur_close: bool = False               # a slur ends on this element
    dynamics: list[str] = field(default_factory=list)   # `!…` marks before it, in order
    texts: list[str] = field(default_factory=list)      # quoted directions before it
    meter: tuple[int, int] | None = None   # kind "meter": the new signature
    mensur: str | None = None              # kind "meter": its mensuration sign, if one
    keysig: int | None = None              # kind "key": the new signature's count
    # A chord whose members move (0.10.0) is written as SLICES, one element
    # each: per member in typed order, whether it goes on from the slice
    # before (`held`) and into the next one (`holds_on`); `cont` marks every
    # slice after the first (no note number, no syllable of its own). Once
    # spelled, the same as pitches: tied in from before / on into the next.
    held: tuple[bool, ...] = ()
    holds_on: tuple[bool, ...] = ()
    cont: bool = False
    held_midis: frozenset[int] = frozenset()
    holds_on_midis: frozenset[int] = frozenset()
    barline: str = ""                      # kind "barline": rptstart | rptend | rptboth | dbl
    clef: str = ""                         # kind "clef": the staff's new clef (canonical token)
    ending: int = 0                        # kind "ending": its number (1., 2., …)
    # Figures under the note (0.8.0): (quarters after its onset, the stack top to bottom).
    figures: list[tuple[Fraction, tuple[str, ...]]] = field(default_factory=list)
    line: int = 0                          # where it was typed (messages)

    @property
    def sounds(self) -> bool:
        return bool(self.pitches) or bool(self.raw_pitches)

    @property
    def timed(self) -> bool:
        return self.kind in ("note", "chord", "rest")


@dataclass(frozen=True)
class ModelVoice:
    label: str
    staff: int           # piano: 1 = treble, 2 = bass; voices: the voice's own staff, a hand's its piano staff (0.20.0)
    layer: int           # 1-based within its staff
    clef: str = ""       # voices layout: the staff's clef token (G2, G2v, C3, F4 …), a hand's its piano staff's
    #: Piano layout, the lowest voice with chords: the bass-staff layer that
    #: holds each event's lowest note (0 = the voice is not split).
    bass_layer: int = 0


@dataclass(frozen=True)
class ModelEvent:
    variant: int         # 0-based
    voice: int           # 0-based within the variant, top voice first
    onset_q: Fraction    # from the start of the DOCUMENT
    dur_q: Fraction
    midi: int
    name: str
    xml_id: str
    # The figures typed under the note (0.8.0): (quarters after its onset, the
    # stack as text, top to bottom joined by /) — on every pitch of a chord event.
    figures: tuple[tuple[Fraction, str], ...] = ()


@dataclass(frozen=True)
class ModelLabel:
    """One label of the label line (0.13.0), checked against its notes: the
    bass event it stands under (onset from the start of the DOCUMENT, its
    span, its lowest note's id), the label as typed, the key it is read in
    (and whether a key token `G:` stood before it), its kind (function |
    roman), and the chords it names — where each begins, in quarters after
    the onset, with the pitch classes of the chord that the notes sound
    while it lasts (one chord; two for a suspension)."""
    onset_q: Fraction
    dur_q: Fraction
    bass_id: str
    text: str
    key: tuple[str, str]
    key_written: bool
    kind: str
    slices: tuple[tuple[Fraction, tuple[int, ...]], ...]
    line: int = 0

    @property
    def display(self) -> str:
        """The label in one line as engraved (D̸⁷₃, (D⁷)[Sp])."""
        return label_text(read_label(self.text))

    def to_dict(self) -> dict[str, Any]:
        return {
            "onset_q": float(self.onset_q), "dur_q": float(self.dur_q), "bass_id": self.bass_id,
            "text": self.text, "display": self.display,
            "key": {"key": self.key[0], "mode": self.key[1]}, "key_written": self.key_written,
            "kind": self.kind,
            "slices": [{"offset_q": float(off), "pcs": list(pcs)} for off, pcs in self.slices],
        }


@dataclass(frozen=True)
class ModelVariant:
    index: int
    name: str
    start_q: Fraction
    total_q: Fraction
    first_measure: int   # 1-based
    n_measures: int
    voices: list[ModelVoice]
    events: list[ModelEvent]
    # The variant's parts (0.7.0: `---` lines): (first measure, heading),
    # the first part included — one entry, unheaded, when there is no `---`.
    parts: tuple[tuple[int, str | None], ...] = ()
    # The label line (0.13.0): whether one was written, its labels, and the
    # onsets of the bass events it leaves unnamed (`_`, or past its end).
    label_line: bool = False
    labels: tuple[ModelLabel, ...] = ()
    unlabelled: tuple[Fraction, ...] = ()

    @property
    def end_q(self) -> Fraction:
        return self.start_q + self.total_q

    def stages(self) -> list[dict[str, Any]]:
        """The stage matrix — one column per distinct onset, one cell per
        voice: the sounding pitch (``held`` when it began earlier) or null.
        This is the shape a harmonic-model store wants (cf. the galant
        ``stages`` lists), derived from the events, never stored here."""
        onsets = sorted({e.onset_q for e in self.events})
        out: list[dict[str, Any]] = []
        for i, onset in enumerate(onsets):
            end = onsets[i + 1] if i + 1 < len(onsets) else self.end_q
            cells: list[dict[str, Any] | None] = []
            for v in range(len(self.voices)):
                sounding = next(
                    (e for e in self.events
                     if e.voice == v and e.onset_q <= onset < e.onset_q + e.dur_q),
                    None,
                )
                cells.append(
                    None if sounding is None else
                    {"midi": sounding.midi, "name": sounding.name,
                     "held": sounding.onset_q < onset, "xml_id": sounding.xml_id}
                )
            out.append({"onset_q": float(onset), "dur_q": float(end - onset), "voices": cells})
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "name": self.name,
            "start_q": float(self.start_q),
            "total_q": float(self.total_q),
            "first_measure": self.first_measure,
            "n_measures": self.n_measures,
            "voices": [
                {"label": v.label, "staff": v.staff, "layer": v.layer, "clef": v.clef,
                 "bass_layer": v.bass_layer}
                for v in self.voices
            ],
            "events": [_event_dict(e) for e in self.events],
            "stages": self.stages(),
            "parts": [{"measure": no, "heading": heading} for no, heading in self.parts],
            "label_line": self.label_line,
            "labels": [lb.to_dict() for lb in self.labels],
            "unlabelled": [float(q) for q in self.unlabelled],
        }


def _event_dict(e: ModelEvent) -> dict[str, Any]:
    return {"variant": e.variant, "voice": e.voice, "onset_q": float(e.onset_q),
            "dur_q": float(e.dur_q), "midi": e.midi, "name": e.name, "xml_id": e.xml_id,
            "figures": [{"offset_q": float(off), "text": text} for off, text in e.figures]}


@dataclass(frozen=True)
class Stage:
    """One stage of a modulation, as the `stages:` header names it: bars
    `first`..`last` of the first variant (the engraved numbers; the pickup
    bar is 0), and the span in event quarters — from the upbeat's first
    note, so a stage holding the pickup bar starts before 0."""
    name: str
    first: int
    last: int
    start_q: Fraction
    end_q: Fraction

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name, "first": self.first, "last": self.last,
            "start_q": float(self.start_q), "end_q": float(self.end_q),
        }


@dataclass(frozen=True)
class Target:
    """A passage's target (0.13.0, `target:`): the chord at `first` (bar.beat
    as typed) through the chord at `last` — the target and its resolution —
    as the span in event quarters from the first chord's onset to the end of
    the last (where the next chord begins, or the variant ends)."""
    first: str
    last: str
    start_q: Fraction
    end_q: Fraction

    def to_dict(self) -> dict[str, Any]:
        return {"first": self.first, "last": self.last, "start_q": float(self.start_q), "end_q": float(self.end_q)}


@dataclass(frozen=True)
class CompiledModel:
    title: str
    key: str
    mode: str
    meter: tuple[int, int]
    variants: list[ModelVariant]
    n_measures: int
    total_q: Fraction
    mei: str
    warnings: list[str] = field(default_factory=list)
    layout: str = "piano"      # "piano" | "voices"
    keysig: str = "0"          # MEI @keysig ("0", "1f", "2s")
    pickup_q: Fraction = Fraction(0)   # the upbeat's length; events start at its first note
    # A modulation (0.49.0): where it goes (`to:`) and its stages (`stages:`).
    destination: tuple[str, str] | None = None
    stages: tuple[Stage, ...] = ()
    # 0.6.0: the `tempo:` header (words, (unit, dots, per minute) or None) and
    # every bar whose meter differs from the bar before it: (measure, count,
    # unit, mensuration sign or None). 0.7.0: the header meter's mensuration
    # sign, and every bar whose key signature differs from the bar before it.
    tempo: tuple[str, tuple[int, int, int] | None] | None = None
    meter_changes: tuple[tuple[int, int, int, str | None], ...] = ()
    mensur: str | None = None
    key_changes: tuple[tuple[int, str], ...] = ()
    #: 0.12.0: `meter: none` — no meter; `meter` then holds `_FREE_METER`
    #: only so a tstamp counts quarters, and is reported as "none".
    free: bool = False
    #: 0.13.0: the `target:` header — the chord in its context.
    target: Target | None = None

    @property
    def events(self) -> list[ModelEvent]:
        return sorted((e for v in self.variants for e in v.events),
                      key=lambda e: (e.onset_q, e.variant, e.voice))

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "key": self.key,
            "mode": self.mode,
            "meter": "none" if self.free else f"{self.meter[0]}/{self.meter[1]}",
            "layout": self.layout,
            "keysig": self.keysig,
            "pickup_q": float(self.pickup_q),
            "variants": [v.to_dict() for v in self.variants],
            "events": [_event_dict(e) for e in self.events],
            "n_measures": self.n_measures,
            "total_q": float(self.total_q),
            "mei": self.mei,
            "warnings": list(self.warnings),
            "destination": (
                {"key": self.destination[0], "mode": self.destination[1]}
                if self.destination else None
            ),
            "stages": [s.to_dict() for s in self.stages],
            "tempo": (
                {
                    "text": self.tempo[0],
                    "unit": self.tempo[1][0] if self.tempo[1] else None,
                    "dots": self.tempo[1][1] if self.tempo[1] else None,
                    "per_minute": self.tempo[1][2] if self.tempo[1] else None,
                }
                if self.tempo else None
            ),
            "meter_changes": [
                {"measure": no, "meter": f"{count}/{unit}", "sign": sign}
                for no, count, unit, sign in self.meter_changes
            ],
            "mensuration": self.mensur,
            "key_changes": [{"measure": no, "keysig": keysig} for no, keysig in self.key_changes],
            "target": self.target.to_dict() if self.target else None,
        }


# --- parsing -------------------------------------------------------------------
def parse_key(text: str) -> tuple[str, str]:
    """'G', 'G major', 'e minor', 'Bb', 'f# moll', 'Am' -> (tonic, mode).
    A lowercase tonic without a mode word is minor (a = A minor), uppercase
    major — the LilyPond/German habit."""
    m = _KEY_RE.match(text.strip())
    if not m:
        raise Text2MusicError(f"key {text!r}: write a tonic like 'G', 'Bb major' or 'f# minor'")
    letter, accid, mode_word = m.group(1), m.group(2) or "", m.group(3)
    if mode_word is None:
        mode = "minor" if letter.islower() else "major"
    else:
        mode = "major" if mode_word.lower() in ("major", "maj", "dur") else "minor"
    tonic = letter.upper() + accid
    if tonic not in TONIC_LOF:
        raise Text2MusicError(f"key {text!r}: tonic {tonic} has no key signature here")
    return tonic, mode


def signature_count(tonic: str, mode: str) -> int:
    """Sharps (positive) or flats (negative) in the signature of tonic/mode."""
    return TONIC_LOF[tonic] - (3 if mode == "minor" else 0)


def signature_accidentals_of(count: int) -> dict[str, int]:
    """Letter -> alteration under a signature of `count` sharps (negative: flats)."""
    sig = dict.fromkeys(_LETTER_PC, 0)
    if count > 0:
        for letter in _SHARP_ORDER[:count]:
            sig[letter] = 1
    elif count < 0:
        for letter in _FLAT_ORDER[:-count]:
            sig[letter] = -1
    return sig


def signature_accidentals(tonic: str, mode: str) -> dict[str, int]:
    """Letter -> alteration under the key signature of tonic/mode."""
    return signature_accidentals_of(signature_count(tonic, mode))


def mei_keysig_of_count(count: int) -> str:
    if count == 0:
        return "0"
    return f"{count}s" if count > 0 else f"{-count}f"


def mei_keysig_of(tonic: str, mode: str) -> str:
    return mei_keysig_of_count(signature_count(tonic, mode))


def parse_signature(text: str) -> int:
    """'1f', '2s', '1 flat', '2 sharps', '1b', '1#', '-2', '3', '0', 'none'
    -> sharps (positive) or flats (negative)."""
    m = _SIGNATURE_RE.match(text.strip())
    if not m:
        raise Text2MusicError(
            f"signature {text!r}: write the number of sharps or flats like '1f', '2s' or '0'"
        )
    if m.group(1) is not None:
        return int(m.group(1))
    if m.group(2) is None:
        return 0
    count = int(m.group(2))
    return -count if m.group(3).lower()[0] in ("f", "b") else count


# The major tonic of each signature, so a `signature:` text still reports a
# key (the spelling of unmarked letters depends on the signature alone).
_MAJOR_OF_COUNT = {count: tonic for tonic, count in TONIC_LOF.items() if -7 <= count <= 7}


def _parse_clefs(text: str, line_no: int) -> list[str]:
    clefs: list[str] = []
    for raw in text.replace(",", " ").split():
        token = raw.lower()
        if token == "auto":        # this voice's clef from its own register
            clefs.append("")
            continue
        if token not in _CLEFS:
            raise Text2MusicError(
                f"line {line_no}: clef {raw!r} — use G2, G2v (treble an octave down), "
                f"C1, C2, C3, C4, F3 or F4"
            )
        clefs.append(_CLEF_CANON[_CLEFS[token]])   # 'alto' is written back as 'c3'
    if len(clefs) > MAX_VOICE_STAVES:
        raise Text2MusicError(
            f"line {line_no}: {len(clefs)} clefs — at most {MAX_VOICE_STAVES} voices have staves"
        )
    return clefs


def _auto_clef(elems: list[_Elem]) -> str:
    """The clef a voice's register asks for: treble from A3 up, treble an
    octave down from D3, bass below."""
    median = _median_midi(elems)
    if median is None or median >= _TREBLE_MIN_MIDI:
        return "g2"
    return "g2v" if median >= _TENOR_MIN_MIDI else "f4"


def _parse_meter(text: str, line_no: int) -> tuple[int, int, str | None]:
    """'4/4', '3/2' — or a mensuration sign: 'O', 'C.', 'C|' (also written
    'tempus perfectum', 'tempus imperfectum prolatio maior', 'tempus
    imperfectum diminutum') -> (count, unit, the sign or None)."""
    m = _METER_RE.match(text.strip())
    if m:
        count, unit = int(m.group(1)), int(m.group(2))
        if count < 1 or unit not in _DURS:
            raise Text2MusicError(f"line {line_no}: meter {text!r} is not a usable signature")
        return count, unit, None
    sign = _mensuration_of(text)
    if sign is None:
        raise Text2MusicError(
            f"line {line_no}: meter {text!r} must look like 4/4 or 3/2, or be a mensuration "
            f"sign: O, C, O., C., O| or C| (tempus perfectum / imperfectum, prolatio maior, diminutum)"
        )
    count, unit, _s, _d, _sl = _MENSURATIONS[sign]
    return count, unit, sign


def _mensuration_of(text: str) -> str | None:
    """A sign as typed ('O.', 'c|', 'cut') or in words ('tempus perfectum
    prolatio maior') -> its key in `_MENSURATIONS`, else None. Words that
    spell a sign the table does not hold (prolatio maior AND diminutum) are
    None too: the caller refuses them like any other unreadable meter."""
    raw = text.strip()
    if raw.upper() in _MENSURATIONS:
        return raw.upper()
    words = raw.lower()
    if words in ("cut", "alla breve"):
        return "C|"
    if "tempus" not in words and "perfect" not in words:
        return None
    sign = "C" if "imperfect" in words else "O"
    dot = "." if ("maior" in words or "major" in words) else ""
    slash = "|" if "diminut" in words else ""
    spelled = sign + dot + slash
    return spelled if spelled in _MENSURATIONS else None


def _parse_pickup(text: str, line_no: int) -> Fraction:
    """'/4', '/4.', '/4 /8' (duration tokens, summed) -> the upbeat's length
    in quarters. The first bar then holds just that much, before bar 1."""
    total = Fraction(0)
    for raw in text.split():
        m = _PICKUP_TOKEN_RE.match(raw.lower())
        if not m or int(m.group(1)) not in _DURS:
            raise Text2MusicError(
                f"line {line_no}: pickup {text!r} — write the upbeat as durations like /4 or /4. /8"
            )
        total += _quarters(int(m.group(1)), len(m.group(2)), bool(m.group(3)))
    if total <= 0:
        raise Text2MusicError(f"line {line_no}: pickup {text!r} is empty")
    return total


def _duration(dur_text: str | None, dots: str | None, current: tuple[int, int, bool],
              token: str, line_no: int, triplet: str | None = None) -> tuple[int, int, bool]:
    if dur_text is None:
        return current
    if dur_text == "0":
        dur = BREVE
    elif dur_text == "00":
        dur = LONGA
    else:
        dur = int(dur_text)
        if dur not in _DURS:
            raise Text2MusicError(
                f"line {line_no}: {token!r} — duration must be one of "
                f"{', '.join(map(str, _DURS))}, or 0 (a breve), 00 (a longa)"
            )
    return dur, len(dots or ""), bool(triplet)


def _quarters(dur: int, dots: int, triplet: bool = False) -> Fraction:
    base = Fraction(4, dur) if dur > 0 else Fraction(8 if dur == BREVE else 16)
    value = base * (2 - Fraction(1, 2 ** dots))
    return value * _TRIPLET if triplet else value


def _dur_attr(dur: int) -> str:
    """The MEI @dur of a value: the number, or breve / long."""
    return _DUR_MEI.get(dur, str(dur))


def _nearest_octave(letter: str, accid: int, prev_midi: int | None) -> int:
    if prev_midi is None:
        return _DEFAULT_OCTAVE
    pc = _LETTER_PC[letter] + accid
    best: int | None = None
    best_dist = 10**6
    for octave in range(-1, 10):
        midi = pc + 12 * (octave + 1)
        dist = abs(midi - prev_midi)
        # Ties (the tritone) resolve downward: strict < keeps the lower octave.
        if dist < best_dist:
            best, best_dist = octave, dist
    assert best is not None
    return best


def _pitch_of(
    letter: str, accid_text: str | None, octave_text: str | None, prev_midi: int | None,
    sig: dict[str, int], raw: str, line_no: int,
) -> _Pitch:
    written = accid_text is not None
    accid = _ACCID_TEXT[accid_text] if accid_text is not None else sig[letter]
    octave = int(octave_text) if octave_text is not None else _nearest_octave(letter, accid, prev_midi)
    if not -1 <= octave <= 9:
        raise Text2MusicError(f"line {line_no}: {raw!r} — octave out of range")
    pitch = _Pitch(letter, accid, written, octave)
    if not 0 <= pitch.midi <= 127:
        raise Text2MusicError(f"line {line_no}: {raw!r} is outside the MIDI range")
    return pitch


@dataclass
class _VoiceState:
    """What `_parse_voice` carries from token to token besides the duration."""
    pending: list[str] = field(default_factory=list)   # dynamics waiting for their note
    texts: list[str] = field(default_factory=list)     # quoted directions waiting for their note
    slur_open: int | None = None                        # index of the element a slur began on


def _strip_marks(raw: str, line_no: int) -> tuple[str, bool, bool, set[str]]:
    """Peel a token's slur brackets and marks: a leading ``(`` opens a slur,
    a trailing ``)`` closes one, trailing ``^ ' > _ ~`` are its marks (any
    order). Returns (the bare token, opens, closes, marks)."""
    opens = raw.startswith("(")
    bare = raw[1:] if opens else raw
    if bare.startswith("("):
        raise Text2MusicError(f"line {line_no}: {raw!r} — one slur at a time; close it with ) first")
    closes = False
    marks: set[str] = set()
    while bare and (bare[-1] == ")" or bare[-1] in _MARKS):
        if bare[-1] == ")":
            if closes:
                raise Text2MusicError(f"line {line_no}: {raw!r} closes two slurs — only one can be open")
            closes = True
        else:
            marks.add(_MARKS[bare[-1]])
        bare = bare[:-1]
    if not bare:
        raise Text2MusicError(
            f"line {line_no}: {raw!r} — marks and slur brackets go with a note: (c4 d4^)"
        )
    return bare, opens, closes, marks


def _take_figures(raw: str, line_no: int) -> tuple[str, list[tuple[str, ...]]]:
    """Peel the figures in braces off a token: the token without them, and
    the groups in succession, each a stack top to bottom. ``{6/4 5/3}`` is
    two groups of two; ``{#}`` one group of one; ``{5/3 _ 6/4}`` three, the
    second empty (0.19.0: a place where no new figure begins)."""
    m = _FIGURES_RE.search(raw)
    if m is None:
        return raw, []
    groups: list[tuple[str, ...]] = []
    for group in m.group(1).split():
        if group == _FIGURE_GAP:
            groups.append(())
            continue
        if _FIGURE_GAP in group:
            raise Text2MusicError(
                f"line {line_no}: {raw!r} — an _ stands alone between the figures, a place where "
                f"none begins ({{5/3 _ 6/4}}): not in {group!r}"
            )
        stack = tuple(part for part in group.split("/") if part)
        for figure in stack:
            if not _FIGURE_RE.match(figure):
                raise Text2MusicError(
                    f"line {line_no}: {raw!r} — a figure is a number with an accidental before it "
                    f"(6, #6, b7, n3), an accidental alone, or a raised number (6+): not {figure!r}"
                )
        if stack:
            groups.append(stack)
    if not any(groups):
        raise Text2MusicError(f"line {line_no}: {raw!r} — the braces hold no figure")
    rest = raw[: m.start()] + raw[m.end():]
    if _FIGURES_RE.search(rest):
        raise Text2MusicError(f"line {line_no}: {raw!r} — one set of braces per note")
    return rest, groups


def _spread(groups: list[tuple[str, ...]], start_q: Fraction, span_q: Fraction) -> list[tuple[Fraction, tuple[str, ...]]]:
    """Groups in succession over a span: the first at its start, the rest
    dividing it evenly (``{7 6}`` over a half note: 7 on it, 6 at the quarter).
    An empty group (``_``, 0.19.0) takes its share and writes nothing:
    ``{5/3 _ 6/4}`` over a dotted half, 5/3 on it and 6/4 two quarters in."""
    return [(start_q + span_q * k / len(groups), stack) for k, stack in enumerate(groups) if stack]


def _chord_slices(
    inner: str, value_q: Fraction, raw: str, line_no: int,
) -> list[tuple[Fraction, list[tuple[tuple[str, str | None, str | None], bool]]]]:
    """A chord's members -> its slices (0.10.0): (length in quarters, per
    member in typed order (the pitch as typed, held from the slice before)).
    A plain member sounds through the whole value; a group in parentheses
    moves — its notes divide the value evenly, or carry values of their own
    that fill it exactly. Several groups cut the value at all their onsets.
    A chord without a group is one slice."""
    members: list[list[tuple[Fraction, tuple[str, str | None, str | None]]]] = []
    if _CHORD_MEMBER_RE.sub("", inner).strip():
        raise Text2MusicError(
            f"line {line_no}: {raw!r} — a moving note group goes in one pair of parentheses: [b4 d5 (g5 f5)]"
        )
    for part in _CHORD_MEMBER_RE.findall(inner):
        if not part.startswith("("):
            pm = _CHORD_NOTE_RE.match(part)
            if not pm:
                raise Text2MusicError(
                    f"line {line_no}: cannot read {part!r} inside the chord {raw!r} — "
                    f"a chord holds pitches like c4 e4 g4; its duration goes after the ]"
                )
            members.append([(value_q, (pm.group(1), pm.group(2), pm.group(3)))])
            continue
        notes = part[1:-1].split()
        if len(notes) < 2:
            raise Text2MusicError(
                f"line {line_no}: {part!r} in {raw!r} — a moving group holds two notes or more, like (g5 f5)"
            )
        group: list[tuple[Fraction | None, tuple[str, str | None, str | None]]] = []
        for note in notes:
            gm = _GROUP_NOTE_RE.match(note)
            if not gm:
                raise Text2MusicError(
                    f"line {line_no}: cannot read {note!r} in the group {part!r} — "
                    f"write pitches like g5 f5, each with a value (g5/8. f5/16) or none"
                )
            span = None if gm.group(4) is None else _quarters(
                *_duration(gm.group(4), gm.group(5), _DEFAULT_DUR, note, line_no, gm.group(6))
            )
            group.append((span, (gm.group(1), gm.group(2), gm.group(3))))
        given = [span for span, _p in group if span is not None]
        if given and len(given) < len(group):
            raise Text2MusicError(
                f"line {line_no}: {part!r} in {raw!r} — give every note of the group a value, or none "
                f"(then they divide the chord's value evenly)"
            )
        if given and sum(given, Fraction(0)) != value_q:
            raise Text2MusicError(
                f"line {line_no}: {part!r} in {raw!r} — the group's values make "
                f"{float(sum(given, Fraction(0))):g} quarters, the chord's value is {float(value_q):g}"
            )
        members.append([(span if span is not None else value_q / len(group), p) for span, p in group])
    if not members:
        raise Text2MusicError(f"line {line_no}: the chord {raw!r} is empty")
    # Where each member's notes begin, and the slices between all of them.
    onsets: list[list[Fraction]] = []
    for member in members:
        at, starts = Fraction(0), []
        for span, _p in member:
            starts.append(at)
            at += span
        onsets.append(starts)
    cuts = sorted({at for starts in onsets for at in starts} | {value_q})
    slices: list[tuple[Fraction, list[tuple[tuple[str, str | None, str | None], bool]]]] = []
    for k in range(len(cuts) - 1):
        start = cuts[k]
        row: list[tuple[tuple[str, str | None, str | None], bool]] = []
        for member, starts in zip(members, onsets, strict=True):
            i = max(j for j, at in enumerate(starts) if at <= start)
            row.append((member[i][1], starts[i] < start))
        slices.append((cuts[k + 1] - start, row))
    return slices


def _close_slur(elem: _Elem, index: int, state: _VoiceState, line_no: int, raw: str) -> None:
    if state.slur_open is None:
        raise Text2MusicError(
            f"line {line_no}: {raw!r} closes a slur, but none is open — put ( before its first note"
        )
    if state.slur_open == index:
        raise Text2MusicError(f"line {line_no}: {raw!r} — a slur needs two notes")
    elem.slur_close = True
    state.slur_open = None


def _attach(
    elem: _Elem, elems: list[_Elem], marks: set[str], opens: bool, closes: bool,
    state: _VoiceState, line_no: int, raw: str,
) -> None:
    """Give a new note, chord or rest its marks, its slur ends and the
    dynamics typed before it, then append it; the slur bookkeeping lives in
    `state`."""
    if elem.kind == "rest":
        if marks - {"fermata"}:
            raise Text2MusicError(
                f"line {line_no}: {raw!r} — a rest takes a fermata (^) but no other mark"
            )
        if opens or closes:
            raise Text2MusicError(
                f"line {line_no}: {raw!r} — a slur begins and ends on notes, not on a rest"
            )
    elem.marks = marks
    elem.dynamics, state.pending = state.pending, []
    elem.texts, state.texts = state.texts, []
    elem.line = line_no
    if opens:
        if state.slur_open is not None:
            raise Text2MusicError(
                f"line {line_no}: {raw!r} opens a slur while one is open — close it with ) first"
            )
        state.slur_open = len(elems)
        elem.slur_open = True
    if closes:
        _close_slur(elem, len(elems), state, line_no, raw)
    elems.append(elem)


def _meter_elem(text: str, line_no: int) -> _Elem:
    count, unit, sign = _parse_meter(text, line_no)
    return _Elem("meter", Fraction(0), meter=(count, unit), mensur=sign, line=line_no, token=text)


def _parse_voice(segments: list[tuple[int, str]]) -> list[_Elem]:
    """Tokenize one voice — its line and the indented lines continuing it,
    as (line number, text): the timed elements with their pitches still as
    typed (`_resolve_pitches` spells them once the keys in force are known),
    their marks, dynamics, texts and slurs, and the tokens that stand at a
    barline between them — a meter, a key, a clef, a repeat sign, a double
    bar, an ending or a fine. A text with no note after it stands at the end."""
    elems: list[_Elem] = []
    current = _DEFAULT_DUR
    state = _VoiceState()
    tokens = [
        (seg_line, raw)
        for seg_line, body in segments
        for raw in _TOKEN_RE.findall(
            _BARLINE_RE.sub(lambda m: f" {_BARLINE_MARK}{_BARLINE_TOKENS[m.group()]} ", body).replace("|", " ")
        )
    ]
    line_no = segments[0][0]
    for line_no, raw in tokens:
        if raw.startswith('"'):
            text = raw.strip('"').strip()
            if not text:
                raise Text2MusicError(f"line {line_no}: an empty text — write the words between the quotes")
            state.texts.append(text)
            continue
        if raw.startswith(_BARLINE_MARK):
            elems.append(_Elem("barline", Fraction(0), barline=raw[1:], line=line_no))
            continue
        if (em := _ENDING_RE.match(raw)):
            elems.append(_Elem("ending", Fraction(0), ending=int(em.group(1)), line=line_no, token=raw))
            continue
        if raw.lower() == _FINE_TOKEN:
            elems.append(_Elem("fine", Fraction(0), line=line_no, token=raw))
            continue
        if (dm := _DYNAMIC_RE.match(raw.lower())):
            state.pending.append(dm.group(1))
            continue
        if _METER_TOKEN_RE.match(raw) or _SIGN_TOKEN_RE.match(raw):
            elems.append(_meter_elem(raw, line_no))
            continue
        if (im := _INLINE_HEADER_RE.match(raw)):
            name, value = im.group(1).lower(), im.group(2)
            if name == "meter":
                elems.append(_meter_elem(value, line_no))
            elif name == "key":
                tonic, mode = parse_key(value)
                elems.append(_Elem(
                    "key", Fraction(0), keysig=signature_count(tonic, mode), line=line_no, token=raw,
                ))
            elif name == "clef":
                if value.lower() not in _CLEFS:
                    raise Text2MusicError(
                        f"line {line_no}: {raw!r} — a clef is G2, G2v (treble an octave down), "
                        f"C1, C2, C3, C4, F3 or F4"
                    )
                elems.append(_Elem(
                    "clef", Fraction(0), clef=_CLEF_CANON[_CLEFS[value.lower()]], line=line_no, token=raw,
                ))
            else:
                elems.append(_Elem("key", Fraction(0), keysig=parse_signature(value), line=line_no, token=raw))
            continue
        unfigured, groups = _take_figures(raw, line_no)
        bare, opens, closes, marks = _strip_marks(unfigured, line_no)
        token = bare.lower()
        if (hm := _HOLD_RE.match(token)):
            idx = next((i for i in range(len(elems) - 1, -1, -1) if elems[i].timed), None)
            if idx is None:
                raise Text2MusicError(f"line {line_no}: '-' holds a previous note — none yet")
            if marks - {"fermata"}:
                raise Text2MusicError(
                    f"line {line_no}: {raw!r} — a hold takes a fermata (^); other marks go on the note itself"
                )
            if opens or state.pending or state.texts:
                raise Text2MusicError(
                    f"line {line_no}: {raw!r} — a slur, a dynamic or a text begins on a note, not on a hold"
                )
            current = _duration(hm.group(1), hm.group(2), current, token, line_no, hm.group(3))
            last = elems[idx]
            if groups:
                if last.kind == "rest":
                    raise Text2MusicError(f"line {line_no}: {raw!r} — figures go under a bass note, not a rest")
                last.figures += _spread(groups, last.dur_q, _quarters(*current))
            last.dur_q += _quarters(*current)
            last.marks |= marks
            if closes:
                _close_slur(last, idx, state, line_no, raw)
            continue
        if (rm := _REST_RE.match(token)):
            if groups:
                raise Text2MusicError(f"line {line_no}: {raw!r} — figures go under a bass note, not a rest")
            current = _duration(rm.group(1), rm.group(2), current, token, line_no, rm.group(3))
            _attach(_Elem("rest", _quarters(*current)), elems, marks, opens, closes, state, line_no, raw)
            continue
        if (cm := _CHORD_RE.match(token)):
            current = _duration(cm.group(2), cm.group(3), current, token, line_no, cm.group(4))
            slices = _chord_slices(cm.group(1), _quarters(*current), raw, line_no)
            parts = [
                _Elem(
                    "chord" if len(row) > 1 else "note", span,
                    raw_pitches=tuple(p for p, _h in row), token=raw,
                    held=tuple(h for _p, h in row) if len(slices) > 1 else (), cont=k > 0, line=line_no,
                )
                for k, (span, row) in enumerate(slices)
            ]
            for before, after in zip(parts, parts[1:]):
                before.holds_on = after.held
            # The first slice is the attack: its figures (spread over the
            # whole value), articulations, dynamics, texts and a slur's
            # opening; the last one carries the fermata and a slur's close.
            parts[0].figures = _spread(groups, Fraction(0), _quarters(*current))
            single = len(parts) == 1
            _attach(parts[0], elems, marks if single else marks - {"fermata"}, opens, closes and single, state, line_no, raw)
            if not single:
                elems.extend(parts[1:])
                parts[-1].marks = marks & {"fermata"}
                if closes:
                    _close_slur(parts[-1], len(elems) - 1, state, line_no, raw)
            continue
        nm = _NOTE_RE.match(token)
        if not nm:
            raise Text2MusicError(
                f"line {line_no}: cannot read {raw!r} — expected a note like e5, f#4/2, "
                f"bb3, a chord [c4 e4 g4], a rest r, a hold -, a dynamic !p, a meter 3/4 or key:G"
            )
        letter, accid_text, octave_text = nm.group(1), nm.group(2), nm.group(3)
        current = _duration(nm.group(4), nm.group(5), current, token, line_no, nm.group(6))
        _attach(
            _Elem(
                "note", _quarters(*current), raw_pitches=((letter, accid_text, octave_text),), token=raw,
                figures=_spread(groups, Fraction(0), _quarters(*current)),
            ),
            elems, marks, opens, closes, state, line_no, raw,
        )
    if any(d != "!" for d in state.pending):
        raise Text2MusicError(
            f"line {line_no}: the dynamic !{state.pending[-1]} at the end of the voice has no note after it"
        )
    if state.texts:
        # "D.C. al Fine": written at the end of the voice's last bar.
        elems.append(_Elem("text", Fraction(0), texts=state.texts, line=line_no))
    if state.slur_open is not None:
        raise Text2MusicError(f"line {line_no}: a slur is still open — put ) after its last note")
    return elems


def _resolve_pitches(elems: list[_Elem], count: int, changes: dict[Fraction, int]) -> None:
    """Spell a voice's notes: an unmarked letter follows the signature in
    force at the note — `count` at the part's start, then each key change at
    its position (typed in any voice) — and an omitted octave takes the
    nearest to the previous note of the voice."""
    sig = signature_accidentals_of(count)
    pending = sorted(changes.items())
    pos = Fraction(0)
    prev_midi: int | None = None
    prev_slice: list[_Pitch] = []   # the slice before, members in typed order (0.10.0)
    for elem in elems:
        while pending and pending[0][0] <= pos:
            sig = signature_accidentals_of(pending.pop(0)[1])
        if elem.raw_pitches:
            pitches: list[_Pitch] = []
            for j, (letter, accid_text, octave_text) in enumerate(elem.raw_pitches):
                if elem.cont and elem.held[j]:
                    pitch = prev_slice[j]           # a held member keeps its pitch
                else:
                    # A moving note's omitted octave is the nearest to its
                    # own member's note before it.
                    ref = prev_slice[j].midi if elem.cont else prev_midi
                    pitch = _pitch_of(letter, accid_text, octave_text, ref, sig, elem.token, elem.line)
                if any(p.midi == pitch.midi for p in pitches):
                    raise Text2MusicError(f"line {elem.line}: the chord {elem.token!r} repeats {pitch.name}")
                pitches.append(pitch)
                prev_midi = pitch.midi
            prev_slice = list(pitches)
            elem.held_midis = frozenset(p.midi for p, h in zip(pitches, elem.held) if h)
            elem.holds_on_midis = frozenset(p.midi for p, h in zip(pitches, elem.holds_on) if h)
            pitches.sort(key=lambda p: p.midi)
            elem.pitch, elem.pitches = pitches[-1], tuple(pitches)
        pos += elem.dur_q


def _describe(e: _Elem) -> str:
    if e.kind == "meter":
        assert e.meter is not None
        return f"meter {e.mensur}" if e.mensur else f"meter {e.meter[0]}/{e.meter[1]}"
    if e.kind == "key":
        assert e.keysig is not None
        n = abs(e.keysig)
        return "key signature " + ("none" if n == 0 else f"{n} {'sharp' if e.keysig > 0 else 'flat'}{'s' if n > 1 else ''}")
    if e.kind == "clef":
        return f"clef {e.clef.upper()}"
    if e.kind == "ending":
        return f"ending {e.ending}."
    if e.kind == "fine":
        return "fine"
    return f"barline {next(k for k, v in _BARLINE_TOKENS.items() if v == e.barline)}"


def _changes_at(
    kind: str, labels: list[str], voices: list[list[_Elem]], who: str,
) -> dict[Fraction, _Elem]:
    """Position (quarters into the voices) -> the `kind` element standing
    there, over every voice; two voices naming different things at one place
    is refused."""
    out: dict[Fraction, _Elem] = {}
    for label, voice in zip(labels, voices, strict=True):
        pos = Fraction(0)
        for e in voice:
            if e.kind == kind:
                prev = out.get(pos)
                if prev is not None and {prev.barline, e.barline} == {"rptend", "rptstart"}:
                    prev.barline = "rptboth"    # a close in one voice, an opening in another: both
                elif prev is not None and (prev.meter, prev.mensur, prev.keysig, prev.barline, prev.ending) != (
                    e.meter, e.mensur, e.keysig, e.barline, e.ending
                ):
                    raise Text2MusicError(
                        f"line {e.line}: {who}{_describe(e)} in voice {label} where "
                        f"line {prev.line} has {_describe(prev)} at the same place"
                    )
                out.setdefault(pos, e)
            pos += e.dur_q
    return out


@dataclass
class _Part:
    """One part of a variant as typed (0.7.0: a `---` line begins the next
    one, with an optional heading): its raw voice lines — (line, label, the
    body as (line, text) segments, one per line it runs over) — and per
    voice line (by index) the lyric lines under it, one token list per verse."""
    heading: str | None
    line: int
    lines: list[tuple[int, str | None, list[tuple[int, str]]]] = field(default_factory=list)
    verses: dict[int, list[list[str]]] = field(default_factory=dict)
    # The label line (0.13.0): (the voice line it stands under, its line,
    # its tokens with the line each was typed on).
    label_line: tuple[int, int, list[tuple[int, str]]] | None = None


@dataclass
class _Block:
    """One variant as typed: its name and its parts (at least one)."""
    name: str
    first_line: int
    parts: list[_Part] = field(default_factory=list)


@dataclass
class _ParsedPart:
    heading: str | None
    line: int
    voices: list[list[_Elem]]
    verses: list[list[list[str]]]   # per voice, per verse, tokens
    labels: list[tuple[int, str]] | None = None   # the bass's label line: (line, token)


@dataclass
class _ParsedVariant:
    name: str
    labels: list[str]
    parts: list[_ParsedPart]   # in order; every part has the variant's voices


def _syllables(tokens: list[str]) -> list[tuple[str, str | None, str | None] | None]:
    """Lyric tokens, one per note -> per note (text, wordpos, con), or None
    for a note without a syllable. ``syl-`` continues its word in the next
    syllable (``con="d"``); ``_`` keeps the previous syllable sounding under
    this note, which makes that syllable an extender (``con="u"``); ``*``
    (or a bare ``-``) leaves the note without text. Word position: ``i`` when
    a hyphen follows but none precedes, ``m`` when both, ``t`` when only one
    precedes; a one-syllable word has none (music21 knows only i/m/t)."""
    out: list[tuple[str, str | None, str | None] | None] = []
    prev_hyphen = False
    for i, tok in enumerate(tokens):
        if tok in ("*", "_", "-", ""):
            out.append(None)
            continue
        hyphen = tok.endswith("-")
        text = tok[:-1] if hyphen else tok
        extender = i + 1 < len(tokens) and tokens[i + 1] == "_"
        if hyphen and prev_hyphen:
            wordpos: str | None = "m"
        elif hyphen:
            wordpos = "i"
        elif prev_hyphen:
            wordpos = "t"
        else:
            wordpos = None
        con = "d" if hyphen else ("u" if extender else None)
        out.append((text, wordpos, con))
        prev_hyphen = hyphen
    return out


@dataclass
class _Parsed:
    title: str
    tonic: str
    mode: str
    meter: tuple[int, int]
    variants: list[_ParsedVariant]
    sig_count: int = 0            # sharps (+) or flats (-) in the signature
    layout: str = "piano"         # "piano" | "voices"
    clefs: list[str] = field(default_factory=list)   # voices layout, per voice
    pickup_q: Fraction = Fraction(0)                 # an upbeat before bar 1
    destination: tuple[str, str] | None = None       # `to:` — a modulation's goal
    stages: list[tuple[str, int, int]] = field(default_factory=list)   # `stages:` (name, first bar, last bar)
    tempo: tuple[str, tuple[int, int, int] | None] | None = None   # `tempo:` text, (unit, dots, per minute)
    mensur: str | None = None     # the header meter as a mensuration sign (`meter: O.`)
    free: bool = False            # `meter: none` (0.12.0): no meter, bars cut by the music
    # `target:` (0.13.0): ((bar, beat as typed), (bar, beat as typed)) — the beat None = 1.
    target: tuple[tuple[int, str | None], tuple[int, str | None]] | None = None


def _parse_tempo(text: str, line_no: int) -> tuple[str, tuple[int, int, int] | None]:
    """'Andante', 'Allegro /4 = 120', '/4. = 60' -> (the words, the metronome
    value as (unit, dots, beats per minute) or None)."""
    m = _TEMPO_RE.match(text.strip())
    assert m is not None  # every part is optional
    words = m.group(1).strip()
    if not words and m.group(2) is None:
        raise Text2MusicError(f"line {line_no}: tempo {text!r} — write a word like Andante, or /4 = 72")
    if m.group(2) is None:
        return words, None
    unit, per_minute = int(m.group(2)), int(m.group(4))
    if unit not in _DURS or per_minute < 1:
        raise Text2MusicError(
            f"line {line_no}: tempo {text!r} — the beat is a value like /4 or /2., then = and the count per minute"
        )
    return words, (unit, len(m.group(3)), per_minute)


def _parse_stages(text: str, line_no: int) -> list[tuple[str, int, int]]:
    """`departure 1-2, axis 3, arrival 4, confirmation 5-6` -> [(name, first,
    last)]: names from `STAGE_NAMES` in that order, each once, bars
    ascending and not overlapping (the bar numbers are checked against the
    score once it is laid out)."""
    out: list[tuple[str, int, int]] = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        m = _STAGE_RE.match(part)
        if m is None:
            raise Text2MusicError(
                f"line {line_no}: stage {part!r} — write a name and a bar or a range of bars, "
                f"like 'axis 3' or 'departure 1-2'"
            )
        name = m.group(1).lower()
        if name not in STAGE_NAMES:
            raise Text2MusicError(
                f"line {line_no}: stage {name!r} — the stages are {', '.join(STAGE_NAMES)}"
            )
        first = int(m.group(2))
        last = int(m.group(3)) if m.group(3) else first
        if last < first:
            raise Text2MusicError(f"line {line_no}: stage {name!r} runs from bar {first} to bar {last}")
        if out:
            prev_name, _, prev_last = out[-1]
            if STAGE_NAMES.index(name) <= STAGE_NAMES.index(prev_name):
                raise Text2MusicError(
                    f"line {line_no}: stage {name!r} after {prev_name!r} — the order is "
                    f"{', '.join(STAGE_NAMES)}, each once"
                )
            if first <= prev_last:
                raise Text2MusicError(
                    f"line {line_no}: stage {name!r} begins in bar {first}, inside {prev_name!r} "
                    f"(which ends in bar {prev_last})"
                )
        out.append((name, first, last))
    if not out:
        raise Text2MusicError(f"line {line_no}: stages is empty")
    return out


def parse(text: str) -> _Parsed:
    title = ""
    tonic, mode = "C", "major"
    sig_count: int | None = None
    meter = (4, 4)
    layout = "piano"
    clefs: list[str] = []
    pickup_q = Fraction(0)
    destination: tuple[str, str] | None = None
    stages: list[tuple[str, int, int]] = []
    tempo: tuple[str, tuple[int, int, int] | None] | None = None
    mensur: str | None = None
    free = False
    target: tuple[tuple[int, str | None], tuple[int, str | None]] | None = None
    blocks: list[_Block] = [_Block("", 1, [_Part(None, 1)])]
    # The line an indented line continues (0.9.0): its indent, and where the
    # continuation goes — the voice's segments, the verse's tokens or the
    # label line's (0.13.0).
    cont_indent = 0
    cont_voice: list[tuple[int, str]] | None = None
    cont_verse: list[str] | None = None
    cont_labels: list[tuple[int, str]] | None = None
    for line_no, raw in enumerate(text.splitlines(), start=1):
        code = raw.split("//", 1)[0].expandtabs(4)
        line = code.strip()
        if not line:
            continue
        indent = len(code) - len(code.lstrip())
        if (
            (cont_voice is not None or cont_verse is not None or cont_labels is not None)
            and indent > cont_indent
            and not line.startswith(("||", "---", ">"))
        ):
            if cont_verse is not None:
                cont_verse.extend(t for t in line.split() if t != "|")
                continue
            if cont_labels is not None:
                cont_labels.extend((line_no, t) for t in line.split() if not _LABEL_BAR_RE.match(t))
                continue
            lm = _LABEL_LIKE_RE.match(line)
            if lm is None or lm.group(1).split()[-1].lower() in _INLINE_HEADER_NAMES:
                assert cont_voice is not None
                cont_voice.append((line_no, line))
                continue
        cont_voice = cont_verse = cont_labels = None
        if line.startswith("||"):
            blocks.append(_Block(line[2:].strip(), line_no, [_Part(None, line_no)]))
            continue
        if line.startswith("---"):
            # The next part of the variant (a motet's secunda pars): a new
            # system, headed by the rest of the line. Before any voice line
            # it only heads the part the voices are about to begin.
            heading = line[3:].strip() or None
            part = blocks[-1].parts[-1]
            if part.lines:
                blocks[-1].parts.append(_Part(heading, line_no))
            else:
                part.heading, part.line = heading, line_no
            continue
        # The label line (0.13.0) BEFORE the lyrics: `>` would read `>>` as a verse.
        if line.startswith(">>"):
            part = blocks[-1].parts[-1]
            if not part.lines:
                raise Text2MusicError(
                    f"line {line_no}: the label line ('>>') goes under the bass — write the voices first"
                )
            if part.label_line is not None:
                raise Text2MusicError(
                    f"line {line_no}: a second label line — one '>>' line names the chords, under the bass "
                    f"(line {part.label_line[1]} is the first)"
                )
            label_tokens = [(line_no, t) for t in line[2:].split() if not _LABEL_BAR_RE.match(t)]
            part.label_line = (len(part.lines) - 1, line_no, label_tokens)
            cont_indent, cont_labels = indent, label_tokens
            continue
        if line.startswith(">"):
            part = blocks[-1].parts[-1]
            if not part.lines:
                raise Text2MusicError(
                    f"line {line_no}: lyrics ('>') need a voice line above them"
                )
            tokens = [t for t in line[1:].split() if t != "|"]
            part.verses.setdefault(len(part.lines) - 1, []).append(tokens)
            cont_indent, cont_verse = indent, tokens
            continue
        if (hm := _HEADER_RE.match(line)):
            name, value = hm.group(1).lower(), hm.group(2).strip()
            if name == "variant":
                blocks[-1].name = value
                continue
            if len(blocks) > 1:
                raise Text2MusicError(
                    f"line {line_no}: {name} belongs before the first '||' — "
                    f"it holds for every variant"
                )
            if name == "title":
                title = value
            elif name == "key":
                tonic, mode = parse_key(value)
                sig_count = None
            elif name == "signature":
                sig_count = parse_signature(value)
                tonic, mode = _MAJOR_OF_COUNT[sig_count], "major"
            elif name == "staves":
                if value.lower() not in _LAYOUTS:
                    raise Text2MusicError(
                        f"line {line_no}: staves {value!r} — write 'piano' or 'voices'"
                    )
                layout = value.lower()
            elif name == "clefs":
                clefs = _parse_clefs(value, line_no)
            elif name == "pickup":
                pickup_q = _parse_pickup(value, line_no)
            elif name == "to":
                destination = parse_key(value)
            elif name == "stages":
                stages = _parse_stages(value, line_no)
            elif name == "tempo":
                tempo = _parse_tempo(value, line_no)
            elif name == "target":
                target = _parse_target(value, line_no)
            elif value.lower() in _NO_METER_WORDS:
                meter, mensur, free = _FREE_METER, None, True
            else:
                m_count, m_unit, mensur = _parse_meter(value, line_no)
                meter, free = (m_count, m_unit), False
            continue
        # A repeat sign before the label's colon would be read as the label:
        # hide the barline tokens first (the body parser reads them back).
        guarded = _BARLINE_RE.sub(lambda m: f" {_BARLINE_MARK}{_BARLINE_TOKENS[m.group()]} ", line)
        if (vm := _VOICE_RE.match(guarded)):
            segments = [(line_no, vm.group(2))]
            blocks[-1].parts[-1].lines.append((line_no, vm.group(1).strip(), segments))
        else:
            segments = [(line_no, guarded)]
            blocks[-1].parts[-1].lines.append((line_no, None, segments))
        cont_indent, cont_voice = indent, segments

    filled = [b for b in blocks if any(p.lines for p in b.parts)]
    if not filled:
        raise Text2MusicError("no voices — write one line of notes per voice, top voice first")

    header_count = signature_count(tonic, mode) if sig_count is None else sig_count
    max_voices = MAX_VOICE_STAVES if layout == "voices" else MAX_VOICES
    variants: list[_ParsedVariant] = []
    for b in filled:
        for p in b.parts:
            if not p.lines:
                raise Text2MusicError(
                    f"line {p.line}: the part {p.heading!r} has no voices — write them under its '---' line"
                )
            if p.label_line is not None and p.label_line[0] != len(p.lines) - 1:
                raise Text2MusicError(
                    f"line {p.label_line[1]}: the label line ('>>') goes under the bass — the last voice "
                    f"line ({p.lines[-1][1] or 'line ' + str(p.lines[-1][0])}), not under "
                    f"{p.lines[p.label_line[0]][1] or 'line ' + str(p.lines[p.label_line[0]][0])}"
                )
        first = b.parts[0]
        if len(first.lines) > max_voices:
            where = f"variant {b.name!r}" if b.name else f"the block starting at line {b.first_line}"
            raise Text2MusicError(
                f"{len(first.lines)} voices in {where} — at most {max_voices} are supported"
            )
        defaults = _DEFAULT_LABELS.get(
            len(first.lines), tuple(f"V{i + 1}" for i in range(len(first.lines)))
        )
        labels = [label or defaults[i] for i, (_ln, label, _body) in enumerate(first.lines)]
        count = header_count          # every variant begins in the header's key
        parts: list[_ParsedPart] = []
        for p in b.parts:
            if len(p.lines) != len(labels):
                raise Text2MusicError(
                    f"line {p.lines[0][0]}: the part {p.heading or 'beginning there'!r} has "
                    f"{len(p.lines)} voices — the variant has {len(labels)}"
                )
            voices: list[list[_Elem]] = []
            for line_no, _label, segments in p.lines:
                elems = _parse_voice(segments)
                if not any(e.timed for e in elems):
                    raise Text2MusicError(f"line {line_no}: the voice has no notes")
                voices.append(elems)
            # A key change typed in any voice spells every voice from there on.
            keys = {
                pos: e.keysig for pos, e in _changes_at("key", labels, voices, "").items()
                if e.keysig is not None
            }
            for elems in voices:
                _resolve_pitches(elems, count, keys)
            if keys:
                count = keys[max(keys)]
            parts.append(_ParsedPart(
                p.heading, p.line, voices, [p.verses.get(i, []) for i in range(len(labels))],
                labels=p.label_line[2] if p.label_line is not None else None,
            ))
        variants.append(_ParsedVariant(b.name, labels, parts))
    if free and pickup_q:
        raise Text2MusicError(
            "pickup: an upbeat leads into a bar's first beat — with meter: none there is none; "
            "write the notes as they come"
        )
    return _Parsed(
        title, tonic, mode, meter, variants, header_count, layout, clefs, pickup_q,
        destination=destination, stages=stages, tempo=tempo, mensur=mensur, free=free, target=target,
    )


def _parse_target(text: str, line_no: int) -> tuple[tuple[int, str | None], tuple[int, str | None]]:
    """`3.3`, `3.3-4.1`, `3` -> ((bar, beat), (bar, beat)): the beat as typed
    (None = beat 1); the places are checked once the score is laid out."""
    m = _TARGET_RE.match(text.strip())
    if m is None:
        raise Text2MusicError(
            f"line {line_no}: target {text!r} — write the bar and the beat of the chord, like '3.3', "
            f"or of the chord and its resolution, like '3.3-4.1'"
        )
    first = (int(m.group(1)), m.group(2))
    last = (int(m.group(3)), m.group(4)) if m.group(3) else first
    if (last[0], Fraction(last[1] or 1)) < (first[0], Fraction(first[1] or 1)):
        raise Text2MusicError(f"line {line_no}: target {text!r} ends before it begins")
    return first, last


# --- MEI writing ---------------------------------------------------------------
# Writable note values, longest first, for greedy decomposition of a span.
_VALUES: list[tuple[Fraction, int, int]] = sorted(
    ((_quarters(d, dots), d, dots) for d in (*_LONG_DURS, *_DURS) for dots in (0, 1)),
    key=lambda v: -v[0],
)


def _decompose(span_q: Fraction) -> list[tuple[int, int]]:
    """A span (quarters) -> note values that fill it exactly, longest first."""
    out = _try_decompose(span_q)
    if out is None:
        raise Text2MusicError(
            f"a span of {span_q} quarters cannot be written with notes down to a 32nd"
        )
    return out


def _try_decompose(span_q: Fraction) -> list[tuple[int, int]] | None:
    out: list[tuple[int, int]] = []
    remaining = span_q
    while remaining > 0:
        for value_q, dur, dots in _VALUES:
            if value_q <= remaining:
                out.append((dur, dots))
                remaining -= value_q
                break
        else:
            return None
    return out


def _pieces(span_q: Fraction) -> list[tuple[int, int, bool]]:
    """A sounding span -> written values (dur, dots, triplet): binary values
    where they fill it, else 3:2 values (a span of 8/3 quarters is a triplet
    whole note), else a binary head and a 3:2 tail."""
    binary = _try_decompose(span_q)
    if binary is not None:
        return [(d, dots, False) for d, dots in binary]
    triplets = _try_decompose(span_q / _TRIPLET)
    if triplets is not None:
        return [(d, dots, True) for d, dots in triplets]
    head = span_q - (span_q % Fraction(1, 8))
    while head > 0:
        tail = _try_decompose((span_q - head) / _TRIPLET)
        if tail is not None:
            return [(d, dots, False) for d, dots in _decompose(head)] + [
                (d, dots, True) for d, dots in tail
            ]
        head -= Fraction(1, 8)
    raise Text2MusicError(
        f"a span of {span_q} quarters cannot be written with notes or triplets down to a 32nd"
    )


# Rest values, longest first: undotted, so a rest can sit on its own grid.
_REST_VALUES: list[tuple[Fraction, int]] = sorted(
    ((_quarters(d, 0), d) for d in (*_LONG_DURS, *_DURS)), key=lambda v: -v[0],
)


def _rest_values(offset_q: Fraction, span_q: Fraction) -> list[tuple[int, int, bool]]:
    """A rest from `offset_q` (quarters after the barline) -> written values,
    each starting on a multiple of its own length, so a rest never hides a
    beat (4/4 beats 2-4 = quarter + half, not a dotted half). A remainder on
    no grid (after a dotted 32nd) falls back to `_decompose`; a rest in a
    stretch of triplets is written in 3:2 values."""
    if _try_decompose(span_q) is None or _try_decompose(offset_q % 4 or Fraction(4)) is None:
        return _pieces(span_q)
    out: list[tuple[int, int, bool]] = []
    t, end = offset_q, offset_q + span_q
    while t < end:
        for value_q, dur in _REST_VALUES:
            if value_q <= end - t and t % value_q == 0:
                out.append((dur, 0, False))
                t += value_q
                break
        else:
            out.extend((d, dots, False) for d, dots in _decompose(end - t))
            break
    return out


def _median_midi(elems: list[_Elem]) -> int | None:
    midis = sorted(p.midi for e in elems for p in e.pitches)
    return midis[len(midis) // 2] if midis else None


def _has_chords(elems: list[_Elem]) -> bool:
    return any(len(e.pitches) > 1 for e in elems)


def _hand_staff(label: str) -> int | None:
    """The piano staff a voice's label names (0.14.0): a label beginning
    with RH the treble staff (1), with LH the bass staff (2) — in any case,
    and not followed by a letter (`RH`, `RH2`, `lh 2`; not `Rhythm`); None
    for every other label."""
    m = _HAND_RE.match(label.strip())
    return _HAND_STAFF[m.group(1).lower()] if m else None


def _assign_staves(
    voices: list[list[_Elem]], labels: list[str], who: str = "",
) -> tuple[list[int], list[bool]]:
    """Treble (1) or bass (2) staff per voice, voice order kept within a
    staff. A voice NAMED for a hand (`_hand_staff`: RH…, LH…) sits on that
    hand's staff whatever its register — never moved, never split; more than
    MAX_LAYERS_PER_STAFF named for one staff is refused. Every other voice
    goes by register (0.5.1), the named ones held where they are: a crowded
    staff (> MAX_LAYERS_PER_STAFF) hands its nearest-to-middle unnamed
    voices to the other one. A silent voice goes by position. The LOWEST
    voice (ties: the later one), when it is unnamed, is the bass: beside
    other voices it never sits on the treble staff, and when it carries
    chords it is SPLIT instead — the second list says so — its lowest note
    per event going to the bass staff (`_write_voice`)."""
    n = len(voices)
    named = [_hand_staff(label) for label in labels]
    for s, hand, where in ((1, "right", "treble"), (2, "left", "bass")):
        pinned = [labels[i] for i in range(n) if named[i] == s]
        if len(pinned) > MAX_LAYERS_PER_STAFF:
            raise Text2MusicError(
                f"{who}{len(pinned)} voices are named for the {hand} hand ({', '.join(pinned)}) — "
                f"the {where} staff holds at most {MAX_LAYERS_PER_STAFF}"
            )
    medians = [_median_midi(v) for v in voices]
    staff = [
        named[i] or (1 if (m if m is not None else (_MIDDLE_C if i < n / 2 else _MIDDLE_C - 1)) >= _MIDDLE_C else 2)
        for i, m in enumerate(medians)
    ]

    def keyed(i: int) -> int:
        m = medians[i]
        return m if m is not None else _MIDDLE_C

    split = [False] * n
    if n:
        lowest = min(range(n), key=lambda i: (keyed(i), -i))
        if named[lowest] is not None:
            pass   # a named hand is where its name says
        elif staff[lowest] == 1 and _has_chords(voices[lowest]):
            split[lowest] = True
        elif n >= 2 and staff[lowest] == 1:
            staff[lowest] = 2

    # At most MAX_LAYERS_PER_STAFF are named per staff (above), so a crowded
    # staff always holds an unnamed voice to hand over.
    while staff.count(1) > MAX_LAYERS_PER_STAFF:
        lowest = min((i for i in range(n) if staff[i] == 1 and named[i] is None), key=lambda i: (keyed(i), -i))
        staff[lowest] = 2
    while staff.count(2) > MAX_LAYERS_PER_STAFF:
        highest = max((i for i in range(n) if staff[i] == 2 and named[i] is None), key=lambda i: (keyed(i), -i))
        staff[highest] = 1
    return staff, split


def _song_staves(
    voices: list[list[_Elem]], labels: list[str], header_clefs: list[str], n_sung: int, who: str = "",
) -> tuple[list[int], list[int], list[str]]:
    """Staff, layer and clef per voice of a vocal score (``staves: voices``).
    A voice not named for a hand has a staff of its own, numbered in voice
    order, in the clef `clefs:` names for it or its register's. A song
    (0.20.0): a voice named for a hand (`_hand_staff`) plays on the piano
    staff under the `n_sung` sung staves — RH… the treble one, LH… the bass
    one — its layer in voice order, at most MAX_LAYERS_PER_STAFF per hand;
    its clef is its staff's, named by its voices (alike) or G2 / F4."""
    staves: list[int] = []
    layers: list[int] = []
    clefs: list[str] = []
    sung = 0
    played = {1: 0, 2: 0}
    for i, elems in enumerate(voices):
        named = header_clefs[i] if i < len(header_clefs) else ""
        hand = _hand_staff(labels[i])
        if hand is None:
            sung += 1
            staves.append(sung)
            layers.append(1)
            clefs.append(named or _auto_clef(elems))
        else:
            played[hand] += 1
            staves.append(n_sung + hand)
            layers.append(played[hand])
            clefs.append(named)
    for s, hand_name, where, usual in ((1, "right", "treble", "g2"), (2, "left", "bass", "f4")):
        mine = [i for i in range(len(voices)) if staves[i] == n_sung + s and _hand_staff(labels[i])]
        if len(mine) > MAX_LAYERS_PER_STAFF:
            raise Text2MusicError(
                f"{who}{len(mine)} voices are named for the {hand_name} hand "
                f"({', '.join(labels[i] for i in mine)}) — the {where} staff holds at most {MAX_LAYERS_PER_STAFF}"
            )
        named_clefs = {clefs[i] for i in mine if clefs[i]}
        if len(named_clefs) > 1:
            raise Text2MusicError(
                f"{who}clefs: names {' and '.join(sorted(c.upper() for c in named_clefs))} for the voices of "
                f"the {hand_name} hand ({', '.join(labels[i] for i in mine)}) — they share the piano's {where} staff"
            )
        for i in mine:
            clefs[i] = next(iter(named_clefs)) if named_clefs else usual
    return staves, layers, clefs


@dataclass(frozen=True)
class _Piece:
    """One timed item of a voice inside one measure: a written note piece
    (its MEI element), or a stretch of rest (`xml` None) that `_lay_staff`
    writes once the whole staff is known. `triplet`: written as a 3:2 value."""
    start_q: Fraction    # quarters after the barline
    dur_q: Fraction      # sounding
    xml: str | None
    triplet: bool = False


@dataclass(frozen=True)
class _Bar:
    """One bar of a variant's grid: where it starts (quarters from the
    variant's first bar, a pickup's hidden lead included), its length, the
    meter it is written in (and its mensuration sign, if one) and the key
    signature in force — as a count and as letter -> alteration. A bar cut
    by a barline or key change inside it (0.18.0) is two or more of these:
    `cut` numbers its pieces from 1 (0: a whole bar), and a piece after the
    first keeps the bar's number."""
    start_q: Fraction
    len_q: Fraction
    meter: tuple[int, int]
    mensur: str | None = None
    keysig: int = 0
    sig: dict[str, int] = field(default_factory=dict)
    cut: int = 0

    @property
    def end_q(self) -> Fraction:
        return self.start_q + self.len_q


def _bar_labels(bars: list[_Bar], first: int) -> list[tuple[int, str]]:
    """Each bar's number as engraved and the id it is written with, from
    `first`: the pieces of a cut bar (0.18.0) share its number, the second
    one's id is `<n>b`, the third's `<n>c` …"""
    out: list[tuple[int, str]] = []
    n = first - 1
    for b in bars:
        if b.cut <= 1:
            n += 1
            out.append((n, str(n)))
        else:
            out.append((n, f"{n}{chr(ord('a') + b.cut - 1)}"))
    return out


def _meter_map(changes: dict[Fraction, _Elem]) -> dict[Fraction, tuple[tuple[int, int], str | None]]:
    return {pos: (e.meter, e.mensur) for pos, e in changes.items() if e.meter is not None}


def _bar_grid(
    total_q: Fraction, meter: tuple[int, int], mensur: str | None, keysig: int,
    meters: dict[Fraction, tuple[tuple[int, int], str | None]], keys: dict[Fraction, int],
    cuts: frozenset[Fraction] = frozenset(),
) -> list[_Bar]:
    """The bars covering `total_q` quarters: the header's meter and key,
    switched at every change that stands on a barline (one that does not is
    left for `_check_on_barlines` to refuse). At least one bar; the last one
    is whole.

    A position of `cuts` inside a bar and before the end of the music — a
    double bar, a repeat sign or a key change typed there (0.18.0), as a
    modern edition prints a repeat that begins on the upbeat — cuts the bar
    in pieces at it: measures shorter than the meter (MEI @metcon false)
    that keep the bar's number, the key changing at the piece it begins."""
    bars: list[_Bar] = []
    pos = Fraction(0)
    sig = signature_accidentals_of(keysig)
    while pos < total_q or not bars:
        if pos in meters:
            meter, mensur = meters[pos]
        if pos in keys:
            keysig = keys[pos]
            sig = signature_accidentals_of(keysig)
        len_q = Fraction(4 * meter[0], meter[1])
        end = pos + len_q
        inner = sorted(c for c in cuts if pos < c < end and c < total_q)
        if not inner:
            bars.append(_Bar(pos, len_q, meter, mensur, keysig, sig))
        for k, (a, z) in enumerate(zip([pos, *inner], [*inner, end]) if inner else ()):
            if k and a in keys:
                keysig = keys[a]
                sig = signature_accidentals_of(keysig)
            bars.append(_Bar(a, z - a, meter, mensur, keysig, sig, cut=k + 1))
        pos = end
    return bars


def _free_grid(
    voices: list[list[_Elem]], total_q: Fraction, keysig: int, keys: dict[Fraction, int],
) -> list[_Bar]:
    """The bars of a variant written with `meter: none` (0.12.0): cut by the
    music, not by a meter, at every point where some voice begins a note, a
    chord or a rest and no voice sounds across it — a note held through, a
    chord whose member moves on (its slices are one sounding span), a hold.
    Nothing is split there that was written whole, so no tie is invented; a
    rest may be cut, as rests are written per bar anyway. Every bar gets the
    nominal `_FREE_METER` and is written without a signature, its barline
    invisible: the bars exist for the engraver's line breaks, for `stages:`
    and the control events' anchors, and imply no metric weight. A key
    change applies at the bar it falls on, as in `_bar_grid`."""
    starts: set[Fraction] = {Fraction(0)}
    spans: list[tuple[Fraction, Fraction]] = []   # sounding spans, no cut inside
    for voice in voices:
        pos = Fraction(0)
        for e in voice:
            if e.timed:
                if e.cont and spans:
                    a, _b = spans[-1]
                    spans[-1] = (a, pos + e.dur_q)
                else:
                    starts.add(pos)
                    if e.sounds:
                        spans.append((pos, pos + e.dur_q))
            pos += e.dur_q
    spans.sort()
    cuts: list[Fraction] = []
    reach = Fraction(0)
    k = 0
    for p in sorted(s for s in starts if s < total_q):
        while k < len(spans) and spans[k][0] < p:
            reach = max(reach, spans[k][1])
            k += 1
        if reach <= p:
            cuts.append(p)
    bars: list[_Bar] = []
    sig = signature_accidentals_of(keysig)
    for i, start in enumerate(cuts):
        if start in keys:
            keysig = keys[start]
            sig = signature_accidentals_of(keysig)
        end = cuts[i + 1] if i + 1 < len(cuts) else total_q
        bars.append(_Bar(start, end - start, _FREE_METER, None, keysig, sig))
    return bars


def _check_on_barlines(
    items: dict[Fraction, tuple[str, int]], bars: list[_Bar], first_measure: int,
    at_end_ok: bool = False, free: bool = False,
) -> None:
    """Every (position -> (what, line)) must stand on a bar's start — or, when
    `at_end_ok`, on the end of the last bar (a closing repeat sign may). In a
    score without meter (`free`) a bar's start is a cut of `_free_grid`, and
    the refusal says so."""
    starts = {b.start_q for b in bars}
    end = bars[-1].end_q
    for pos, (what, line) in sorted(items.items()):
        if pos in starts or (at_end_ok and pos == end):
            continue
        if pos >= end:
            raise Text2MusicError(f"line {line}: {what} at the end of the voice has no bar to apply to")
        idx = _bar_index(bars, pos)
        if free:
            raise Text2MusicError(
                f"line {line}: {what} — with meter: none it must stand where no voice sounds across; "
                f"a note of another voice is still sounding {float(pos - bars[idx].start_q):g} quarters "
                f"after the last such place"
            )
        whole = idx
        while bars[whole].cut > 1:        # a cut bar's pieces: counted from the bar's own start
            whole -= 1
        raise Text2MusicError(
            f"line {line}: {what} must stand on a barline — it comes "
            f"{float(pos - bars[whole].start_q):g} quarters into bar {_bar_labels(bars, first_measure)[idx][0]}"
        )


def _endings(
    elems: dict[Fraction, _Elem], bars: list[_Bar], lefts: dict[int, str], rights: dict[int, str],
    first_measure: int,
) -> list[tuple[int, int, int, bool]]:
    """The endings typed at barlines (0.9.0) -> (first bar index, last bar
    index, number, open at its end). An ending runs to the repeat sign that
    closes it; the last of its passage, which none closes, runs as many bars
    as the ending before it. A double bar, a final barline, a repeat opening
    or the next ending ends one sooner, the variant's end at the latest.
    The endings of a passage follow each other bar by bar, numbered from 1,
    and each but the last closes with a repeat sign; a `1.` always begins a
    passage. The last of two or more is left open at its end."""
    starts = sorted(((_bar_index(bars, p), e) for p, e in elems.items()), key=lambda s: s[0])
    out: list[tuple[int, int, int, bool]] = []
    for k, (first, e) in enumerate(starts):
        limit = starts[k + 1][0] if k + 1 < len(starts) else len(bars)
        last, repeats = limit - 1, False
        for b in range(first, limit):
            if rights.get(b) in ("rptend", "rptboth"):
                last, repeats = b, True
                break
            if rights.get(b) in ("dbl", "end") or lefts.get(b + 1) == "rptstart":
                last = b
                break
        prev = out[-1] if out else None
        follows = prev is not None and prev[1] == first - 1 and e.ending != 1
        if e.ending != 1 and not follows:
            raise Text2MusicError(
                f"line {e.line}: ending {e.ending}. in bar {first_measure + first} follows no "
                f"ending {e.ending - 1}. — the endings of a passage begin with 1. and follow each other"
            )
        if prev is not None and follows:
            p_first, p_last, p_no, p_open = prev
            if e.ending != p_no + 1:
                raise Text2MusicError(
                    f"line {e.line}: ending {e.ending}. in bar {first_measure + first} follows "
                    f"ending {p_no}. — number them in order"
                )
            if p_open:
                raise Text2MusicError(
                    f"line {e.line}: ending {p_no}. (bars {first_measure + p_first}-{first_measure + p_last}) "
                    f"has no :| to send the player back before ending {e.ending}."
                )
            if not repeats:
                last = min(last, first + p_last - p_first)
        # Open, for now, unless a repeat sign closes it; the next ending of
        # its passage refuses an open one above.
        out.append((first, last, e.ending, not repeats))
    # Only the last ending of a passage of two or more stays open.
    return [
        (first, last, no, is_open and no > 1)
        for first, last, no, is_open in out
    ]


def _pad(voice: list[_Elem], span_q: Fraction) -> None:
    """Append a rest of `span_q` quarters to a voice — before the text that
    ends it, if one does: that text stays at the end of the last bar."""
    at = len(voice)
    while at and voice[at - 1].kind == "text":
        at -= 1
    voice.insert(at, _Elem("rest", span_q))


def _join_parts(
    pv: _ParsedVariant, who: str, warnings: list[str], meter: tuple[int, int], mensur: str | None,
    free: bool = False,
) -> tuple[
    list[list[_Elem]], list[list[list[str]]], list[tuple[Fraction, str | None]],
    list[tuple[int, str, tuple[str, str] | None]] | None,
]:
    """A variant's parts one after the other, as one list of elements per
    voice: within a part every voice is padded to the longest (warning), and
    a part that ends mid-bar is padded to the barline (warning) so the next
    one begins a bar — unless the score has no meter (`free`), where a part
    ends where its voices do. A voice's verses are joined part by part, a part
    without a verse giving its notes no text; syllables beyond a part's last
    note are dropped (warning). The bass's label line (0.13.0) is joined
    alike, a part without one naming nothing; a label line with more labels
    than its part's bass has notes is refused. Returns the voices, the
    verses, where each part begins with its heading, and the labels — one
    (line, token, the key token before it) per bass event, `_` unnamed —
    or None when no part has a label line."""
    nv = len(pv.labels)
    voices: list[list[_Elem]] = [[] for _ in range(nv)]
    verses: list[dict[int, list[str]]] = [{} for _ in range(nv)]
    notes_so_far = [0] * nv
    starts: list[tuple[Fraction, str | None]] = []
    labelled = any(part.labels is not None for part in pv.parts)
    labels: list[tuple[int, str, tuple[str, str] | None]] = []
    pos = Fraction(0)
    for k, part in enumerate(pv.parts):
        if labelled:
            labels.extend(_part_labels(part, who, sum(1 for e in part.voices[-1] if e.sounds and not e.cont)))
        where = (
            f"part {part.heading!r}, " if part.heading
            else (f"part {k + 1}, " if len(pv.parts) > 1 else "")
        )
        totals = [sum((e.dur_q for e in v), Fraction(0)) for v in part.voices]
        part_q = max(totals)
        for i, t in enumerate(totals):
            if t < part_q:
                _pad(part.voices[i], part_q - t)
                warnings.append(
                    f"{who}{where}voice {pv.labels[i]} is {float(part_q - t):g} quarters shorter "
                    f"than the longest voice — padded with rests"
                )
        starts.append((pos, part.heading))
        for i in range(nv):
            n_notes = sum(1 for e in part.voices[i] if e.sounds and not e.cont)
            for vn, tokens in enumerate(part.verses[i]):
                if len(tokens) > n_notes:
                    warnings.append(
                        f"{who}{where}voice {pv.labels[i]}, verse {vn + 1}: {len(tokens) - n_notes} "
                        f"syllables beyond the last note were dropped"
                    )
                    tokens = tokens[:n_notes]
                verses[i].setdefault(vn, ["*"] * notes_so_far[i]).extend(
                    tokens + ["*"] * (n_notes - len(tokens))
                )
            for vn in verses[i]:
                if vn >= len(part.verses[i]):
                    verses[i][vn].extend(["*"] * n_notes)
            notes_so_far[i] += n_notes
            voices[i].extend(part.voices[i])
        pos += part_q
        if k < len(pv.parts) - 1 and not free:
            bars = _bar_grid(pos, meter, mensur, 0, _meter_map(_changes_at("meter", pv.labels, voices, who)), {})
            if pos < bars[-1].end_q:
                warnings.append(
                    f"{who}{where}the part ends mid-bar ({float(pos):g} quarters) — "
                    f"padded with rests to the barline"
                )
                for v in voices:
                    _pad(v, bars[-1].end_q - pos)
                pos = bars[-1].end_q
    return (
        voices, [[verses[i][vn] for vn in sorted(verses[i])] for i in range(nv)], starts,
        labels if labelled else None,
    )


def _part_labels(
    part: _ParsedPart, who: str, events: int,
) -> list[tuple[int, str, tuple[str, str] | None]]:
    """A part's label line as one entry per bass event: (line, token, the key
    token standing before it). A key token belongs to the label after it; a
    part with fewer labels than bass events leaves the rest unnamed, more
    are refused."""
    out: list[tuple[int, str, tuple[str, str] | None]] = []
    pending: tuple[int, tuple[str, str]] | None = None
    for line_no, token in part.labels or []:
        try:
            key = key_token(token)
        except LabelError as exc:
            raise Text2MusicError(f"line {line_no}: {exc}") from None
        if key is not None:
            if pending is not None:
                raise Text2MusicError(f"line {line_no}: two keys in a row ({token}) — a key goes before a label")
            pending = (line_no, key)
            continue
        out.append((line_no, token, pending[1] if pending else None))
        pending = None
    if pending is not None:
        raise Text2MusicError(f"line {pending[0]}: the key before the end of the label line names no label")
    if len(out) > events:
        line_no = out[events][0]
        raise Text2MusicError(
            f"line {line_no}: {who}the label line has {len(out)} labels and the bass {events} "
            f"{'note' if events == 1 else 'notes'} — one label per note or chord of the bass, '_' for none"
        )
    return out + [(0, "_", None)] * (events - len(out))


def _bar_index(bars: list[_Bar], pos: Fraction) -> int:
    """The bar `pos` falls in: the first whose end lies after it, the last
    bar for a position at or past the end of the piece.

    Bars follow one another in time, so their ends ascend and the first one
    past `pos` is found by halving. It was a scan from bar 1 for every note,
    which made the whole compile quadratic in the length of the text (four
    voices of 800 quarters: 0.8 s, now 0.2 s; twice that: 3x, now 2x)."""
    if not bars:
        return -1
    lo, hi = 0, len(bars) - 1
    while lo < hi:
        mid = (lo + hi) // 2
        if pos < bars[mid].end_q:
            hi = mid
        else:
            lo = mid + 1
    return lo


def _tstamp(offset_q: Fraction, meter: tuple[int, int]) -> str:
    """A position in a bar (quarters after the barline) as an MEI @tstamp:
    beats of the meter's unit, counted from 1."""
    beat = 1 + offset_q * meter[1] / 4
    return f"{float(beat):g}"


@dataclass(frozen=True)
class _Anchor:
    """Where one timed element of a voice landed: the ids of its first and
    last written piece (None for a rest), the bar it begins in and the beat
    there — what a control event points at."""
    first_id: str | None
    last_id: str | None
    measure: int
    tstamp: str
    sounds: bool


def _hairpin_xml(start: _Anchor, end: _Anchor, form: str, staff: int) -> str:
    return (
        f'<hairpin xml:id="{start.first_id}-{form}" staff="{staff}" form="{form}" '
        f'startid="#{start.first_id}" endid="#{end.last_id}" place="below"/>'
    )


def _controls(
    elems: list[_Elem], anchors: list[_Anchor], n_measures: int, staff: int, dyn_staff: int,
) -> list[list[str]]:
    """The voice's control events, per measure (each in the measure where it
    begins): trills, fermatas over rests, slurs, dynamics and hairpins. A
    hairpin runs from the first note after its mark to the last note before
    the next dynamic mark (or `!!`), or to the voice's last note."""
    out: list[list[str]] = [[] for _ in range(n_measures)]
    timed = [e for e in elems if e.timed]
    assert len(timed) == len(anchors)
    slur_from: int | None = None
    hairpin: tuple[int, str] | None = None   # (index of its first note, form)
    for i, (elem, a) in enumerate(zip(timed, anchors, strict=True)):
        for text in elem.texts:
            ref = f'startid="#{a.first_id}"' if a.first_id else f'tstamp="{a.tstamp}"'
            out[a.measure].append(f'<dir staff="{staff}" {ref} place="above">{escape(text)}</dir>')
        if "trill" in elem.marks:
            out[a.measure].append(
                f'<trill xml:id="{a.first_id}-trill" staff="{staff}" startid="#{a.first_id}" place="above"/>'
            )
        if "fermata" in elem.marks and not elem.sounds:
            out[a.measure].append(f'<fermata staff="{staff}" tstamp="{a.tstamp}" place="above"/>')
        if elem.slur_open:
            slur_from = i
        if elem.slur_close:
            assert slur_from is not None
            s = anchors[slur_from]
            out[s.measure].append(
                f'<slur xml:id="{s.first_id}-slur" staff="{staff}" startid="#{s.first_id}" endid="#{a.last_id}"/>'
            )
            slur_from = None
        for d in elem.dynamics:
            if hairpin is not None:
                start, form = hairpin
                end = next((j for j in range(i - 1, start - 1, -1) if anchors[j].sounds), None)
                if end is None:
                    raise Text2MusicError(f"line {elem.line}: the hairpin before !{d} has no note under it")
                out[anchors[start].measure].append(_hairpin_xml(anchors[start], anchors[end], form, dyn_staff))
                hairpin = None
            if d in ("<", ">"):
                begin = next((j for j in range(i, len(anchors)) if anchors[j].sounds), None)
                if begin is None:
                    raise Text2MusicError(f"line {elem.line}: the hairpin !{d} has no note after it")
                hairpin = (begin, "cres" if d == "<" else "dim")
            elif d != "!":
                ref = f'startid="#{a.first_id}"' if a.first_id else f'tstamp="{a.tstamp}"'
                out[a.measure].append(
                    f'<dynam staff="{dyn_staff}" {ref} place="below">{_DYNAMIC_TEXT.get(d, d)}</dynam>'
                )
    if hairpin is not None:
        start, form = hairpin
        last = next(j for j in range(len(anchors) - 1, start - 1, -1) if anchors[j].sounds)
        out[anchors[start].measure].append(_hairpin_xml(anchors[start], anchors[last], form, dyn_staff))
    return out


def _write_voice(
    variant_index: int, voice_index: int, elems: list[_Elem], bars: list[_Bar],
    events: list[ModelEvent], start_q: Fraction,
    verses: list[list[str]] | None = None, split_bottom: bool = False,
    staff: int = 1, dyn_staff: int = 1, fb_staff: int = 1,
) -> tuple[list[list[_Piece]], list[list[_Piece]] | None, list[list[_Piece]], list[list[str]]]:
    """Lay one voice into its variant's bars: per-measure note pieces
    (MEI written, each note's syllables inside its first piece), rest
    stretches (written per staff by `_lay_staff`), and the voice's control
    events per measure (`_controls`: slurs, dynamics, trills, fermatas over
    rests; `staff` is the voice's own, `dyn_staff` where its dynamics go).
    With `split_bottom` (the piano layout's lowest voice when it has
    chords) every event's lowest pitch goes into a SECOND stream for the
    bass staff — a plain note with the event's value and tie — and the rest
    of the chord stays in the first; a lone note goes below entirely, the
    treble resting; rests go to both. Ids, events and syllables are the
    same either way. A chord's later slices (0.10.0) take the chord's note
    number with `-s2`, `-s3` … and no syllable; a member held from the slice
    before is tied note by note and stays ONE event, lengthened.

    A chord whose moving notes go under or over members held through its
    whole value (0.11.0, `_held_through`) is engraved as a keyboard player
    reads it: the held members as ONE chord of the full value in the voice's
    layer, the moving notes in a third stream (`inner`, laid as an extra
    layer of the voice's staff where it sounds) with the opposite stems —
    down when they lie under the held top, up when above it all — eighths
    and shorter beamed. Ids and events are those of the slices: the moving
    notes carry the ids their events name. A hold after the chord (`-`)
    lengthens its last slice, so the held chord and the last moving note
    alike. In the split voice (0.11.1) the bass goes to the bass staff as
    ever, when it is held through and stays the lowest note and something
    above it is held too; otherwise the split voice keeps the slices."""
    n_measures = len(bars)
    measures: list[list[_Piece]] = [[] for _ in range(n_measures)]
    bottom: list[list[_Piece]] | None = [[] for _ in range(n_measures)] if split_bottom else None
    inner: list[list[_Piece]] = [[] for _ in range(n_measures)]
    anchors: list[_Anchor] = []
    harms: list[list[str]] = [[] for _ in range(n_measures)]   # figured bass per measure (`fb_staff`)
    pos = Fraction(0)
    note_no = 0
    slice_no = 1
    sounding: dict[int, int] = {}   # midi -> index in `events` of the slice before's note
    prefix = f"v{variant_index + 1}-{voice_index + 1}"
    syls_by_verse = [_syllables(tokens) for tokens in (verses or [])]
    # A sung voice's eighths and shorter are beamed as a singer reads them
    # (0.15.0, `_beam_melismas`): each beamable piece of its own layer, by
    # `id`, with whether a syllable begins on it. Not the piano layout's split
    # voice, and not a voice without text, whose flags stay as they were.
    texted = bottom is None and any(e is not None for syls in syls_by_verse for e in syls)
    beamable: dict[int, bool] = {}
    # Written-accidental state per (letter, octave), one per measure — and
    # per staff, so a split voice's bass staff shows its own accidentals.
    # None (0.19.1): the next note on that letter and octave shows its
    # accidental whatever it is — a tie carried one over the barline.
    states: dict[tuple[int, str], dict[tuple[str, int], int | None]] = {}

    def bar_state(m: int, stream: str) -> dict[tuple[str, int], int | None]:
        return states.setdefault((m, stream), {})

    def tied_over(pitch: _Pitch, m: int, offset: Fraction, stream: str = "top") -> None:
        """A tie continues `pitch` into bar `m` at `offset`. Over a barline
        (offset 0), a held note that carries an accidental — written on it
        or in force before it in its bar, or one bar `m`'s key does not
        have — makes the next note on its letter and octave in bar `m` show
        its own, a natural too (0.19.1)."""
        if offset or m == 0:
            return
        key = (pitch.letter, pitch.octave)
        if key in bar_state(m - 1, stream) or pitch.accid != bars[m].sig[pitch.letter]:
            bar_state(m, stream)[key] = None

    def split(at: Fraction, length: Fraction, base_id: str) -> list[tuple[int, str, int, int, bool, Fraction]]:
        """(measure, id, dur, dots, triplet, quarters after the barline) of
        every written piece of a value from `at`: cut at the barlines."""
        out: list[tuple[int, str, int, int, bool, Fraction]] = []
        p, rest, n = at, length, 0
        while rest > 0:
            m = _bar_index(bars, p)
            span = min(rest, bars[m].end_q - p)
            off = p - bars[m].start_q
            for dur, dots, triplet in _pieces(span):
                n += 1
                out.append((m, base_id if n == 1 else f"{base_id}-t{n}", dur, dots, triplet, off))
                off += _quarters(dur, dots, triplet)
            p += span
            rest -= span
        return out

    def written_accid(pitch: _Pitch, m: int, stream: str = "top") -> str:
        """The written accidental where the bar needs one (and the state
        moved on), the gestural alteration on every altered note."""
        state = bar_state(m, stream)
        key = (pitch.letter, pitch.octave)
        out = ""
        if pitch.accid != state.get(key, bars[m].sig[pitch.letter]):
            out += f' accid="{_ACCID_MEI[pitch.accid]}"'
            state[key] = pitch.accid
        if pitch.accid != 0:
            out += f' accid.ges="{_ACCID_MEI[pitch.accid]}"'
        return out

    def continued_accid(pitch: _Pitch, m: int, offset: Fraction, stream: str = "top") -> str:
        """A tie's continuation: no written accidental, the gestural
        alteration on an altered note — and over a barline the bar told
        what the held note carries (`tied_over`)."""
        tied_over(pitch, m, offset, stream)
        return f' accid.ges="{_ACCID_MEI[pitch.accid]}"' if pitch.accid else ""

    def syllables(number: int) -> str:
        out = ""
        for vn, syls in enumerate(syls_by_verse, start=1):
            entry = syls[number - 1] if number - 1 < len(syls) else None
            if entry is None:
                continue
            syl_text, wordpos, con = entry
            wp = f' wordpos="{wordpos}"' if wordpos else ""
            cn = f' con="{con}"' if con else ""
            out += f'<verse n="{vn}"><syl{wp}{cn}>{escape(syl_text)}</syl></verse>'
        return out

    def write_layered(group: list[_Elem], through: frozenset[int]) -> None:
        """A chord's slices as the held chord in the voice's layer and the
        moving notes in `inner` (see the docstring above)."""
        nonlocal pos, note_no, slice_no, sounding
        note_no += 1
        base = f"{prefix}-n{note_no}"
        first, last = group[0], group[-1]
        start, total = pos, sum((e.dur_q for e in group), Fraction(0))
        held = [(j, p) for j, p in enumerate(first.pitches, start=1) if p.midi in through]
        # A split voice (the piano layout's lowest, with chords): its bass —
        # held through, the lowest throughout — goes alone to the bass staff.
        bass = held[0] if bottom is not None else None
        if bass is not None:
            held = held[1:]
        moving = [p.midi for e in group for p in e.pitches if p.midi not in through]
        above = min(moving) > max(p.midi for _j, p in held)
        held_dir, move_dir = ("down", "up") if above else ("up", "down")
        # The held chord: the whole value, in the voice's own layer.
        main = split(start, total, base)
        for k, (m, pid, dur, dots, triplet, offset) in enumerate(main):
            value = f' dur="{_dur_attr(dur)}"{_dots_attr(dots)}'
            attrs = f'{value} stem.dir="{held_dir}"'
            marks = ""
            if len(main) > 1:
                marks += f' tie="{"i" if k == 0 else ("t" if k == len(main) - 1 else "m")}"'
            if k == 0 and (artics := [x for x in _ARTICS if x in first.marks]):
                marks += f' artic="{" ".join(artics)}"'
            if k == len(main) - 1 and "fermata" in last.marks:
                marks += ' fermata="above"'
            attrs += marks
            body = syllables(note_no) if k == 0 else ""
            if bass is not None and bottom is not None:
                j, pitch = bass
                accid = written_accid(pitch, m, "bottom") if k == 0 else continued_accid(pitch, m, offset, "bottom")
                bottom[m].append(_Piece(
                    offset, _quarters(dur, dots, triplet),
                    f'<note xml:id="{pid}-c{j}" pname="{pitch.letter}" oct="{pitch.octave}"{value}{accid}{marks}/>',
                    triplet,
                ))
            notes = []
            for n, (j, pitch) in enumerate(held):
                accid = written_accid(pitch, m) if k == 0 else continued_accid(pitch, m, offset)
                inside = body if n == 0 else ""
                nid = f"{pid}-c{j}"
                head = f'<note xml:id="{nid}" pname="{pitch.letter}" oct="{pitch.octave}"{accid}'
                notes.append(f"{head}>{inside}</note>" if inside else f"{head}/>")
            xml = f'<chord xml:id="{pid}"{attrs}>' + "".join(notes) + "</chord>"
            measures[m].append(_Piece(offset, _quarters(dur, dots, triplet), xml, triplet))
        # The moving notes, slice by slice, in the inner stream.
        written: list[tuple[int, _Piece, bool]] = []    # (measure, piece, beamable)
        at = start
        for s_no, e in enumerate(group, start=1):
            slice_id = base if s_no == 1 else f"{base}-s{s_no}"
            mv = [(j, p) for j, p in enumerate(e.pitches, start=1) if p.midi not in through]
            pieces = split(at, e.dur_q, f"{slice_id}-m")
            for k, (m, pid, dur, dots, triplet, offset) in enumerate(pieces):
                members: list[tuple[str, str]] = []
                for j, pitch in mv:
                    tie_in = k > 0 or pitch.midi in e.held_midis
                    tie_out = k < len(pieces) - 1 or pitch.midi in e.holds_on_midis
                    tie = "m" if tie_in and tie_out else "i" if tie_out else "t" if tie_in else ""
                    accid = continued_accid(pitch, m, offset) if tie_in else written_accid(pitch, m)
                    # The first piece's notes carry the ids their events name.
                    nid = f"{slice_id}-c{j}" if k == 0 else (f"{pid}-c{j}" if len(mv) > 1 else pid)
                    tie_attr = f' tie="{tie}"' if tie else ""
                    members.append((nid, f'pname="{pitch.letter}" oct="{pitch.octave}"{accid}{tie_attr}'))
                value = f' dur="{_dur_attr(dur)}"{_dots_attr(dots)} stem.dir="{move_dir}"'
                if len(members) == 1:
                    nid, attrs = members[0]
                    xml = f'<note xml:id="{nid}" {attrs}{value}/>'
                else:
                    xml = f'<chord xml:id="{pid}"{value}>' + "".join(
                        f'<note xml:id="{nid}" {attrs}/>' for nid, attrs in members
                    ) + "</chord>"
                piece = _Piece(offset, _quarters(dur, dots, triplet), xml, triplet)
                written.append((m, piece, dur >= 8 and not triplet))
            at += e.dur_q
        # Eighths and shorter of one bar under one beam.
        run: list[_Piece] = []
        run_m = -1
        for m, piece, beamable in written + [(-1, _Piece(Fraction(0), Fraction(0), None), False)]:
            if beamable and m == run_m:
                run.append(piece)
                continue
            if len(run) > 1:
                inner[run_m].append(_Piece(
                    run[0].start_q, sum((r.dur_q for r in run), Fraction(0)),
                    "<beam>" + "".join(r.xml or "" for r in run) + "</beam>",
                ))
            elif run:
                inner[run_m].append(run[0])
            run, run_m = ([piece], m) if beamable else ([], -1)
            if not beamable and piece.xml is not None:
                inner[m].append(piece)
        # Per slice: its anchor (control events point at the held chord), its
        # figures at their beat, its events (a held member: ONE, lengthened).
        at = start
        for s_no, e in enumerate(group, start=1):
            m0 = _bar_index(bars, at)
            anchors.append(_Anchor(main[0][1], main[-1][1], m0, _tstamp(at - bars[m0].start_q, bars[m0].meter), True))
            for off, stack in e.figures:
                fat = at + off
                fm = _bar_index(bars, fat)
                ref = f'startid="#{main[0][1]}"' if (s_no == 1 and off == 0) else (
                    f'tstamp="{_tstamp(fat - bars[fm].start_q, bars[fm].meter)}"'
                )
                harms[fm].append(
                    f'<harm staff="{fb_staff}" {ref} place="below"><fb>'
                    + "".join(f"<f>{escape(figure)}</f>" for figure in stack)
                    + "</fb></harm>"
                )
            slice_id = base if s_no == 1 else f"{base}-s{s_no}"
            now: dict[int, int] = {}
            for j, pitch in reversed(list(enumerate(e.pitches, start=1))):
                if pitch.midi in e.held_midis:
                    held_at = sounding[pitch.midi]
                    events[held_at] = replace(events[held_at], dur_q=events[held_at].dur_q + e.dur_q)
                    now[pitch.midi] = held_at
                    continue
                now[pitch.midi] = len(events)
                events.append(ModelEvent(
                    variant=variant_index, voice=voice_index, onset_q=start_q + at,
                    dur_q=e.dur_q, midi=pitch.midi, name=pitch.name, xml_id=f"{slice_id}-c{j}",
                    figures=tuple((off, "/".join(stack)) for off, stack in e.figures),
                ))
            sounding = now
            at += e.dur_q
        pos = start + total
        slice_no = len(group)

    timed = [e for e in elems if e.timed]
    layered: dict[int, tuple[int, frozenset[int]]] = {}    # first slice -> (slices, held through)
    if not split_bottom:
        for i, e in enumerate(timed):
            if e.cont or i + 1 >= len(timed) or not timed[i + 1].cont:
                continue
            n = 1
            while i + n < len(timed) and timed[i + n].cont:
                n += 1
            through = _held_through(timed[i:i + n])
            if through:
                layered[i] = (n, through)
    else:
        # The split voice: only where its bass is held through and stays the
        # lowest note, and something above it is held through as well.
        for i, e in enumerate(timed):
            if e.cont or i + 1 >= len(timed) or not timed[i + 1].cont:
                continue
            n = 1
            while i + n < len(timed) and timed[i + n].cont:
                n += 1
            group = timed[i:i + n]
            through = _held_through(group)
            low = group[0].pitches[0].midi
            if (
                len(through) >= 2 and low in through
                and all(g.pitches and g.pitches[0].midi == low for g in group)
            ):
                layered[i] = (n, through)
    index = 0
    while index < len(timed):
        if index in layered:
            n, through = layered[index]
            write_layered(timed[index:index + n], through)
            index += n
            continue
        elem = timed[index]
        index += 1
        remaining = elem.dur_q
        if elem.kind == "rest":
            m0 = _bar_index(bars, pos)
            anchors.append(_Anchor(None, None, m0, _tstamp(pos - bars[m0].start_q, bars[m0].meter), False))
            while remaining > 0:
                m = _bar_index(bars, pos)
                span = min(remaining, bars[m].end_q - pos)
                measures[m].append(_Piece(pos - bars[m].start_q, span, None))
                if bottom is not None:
                    bottom[m].append(_Piece(pos - bars[m].start_q, span, None))
                pos += span
                remaining -= span
            continue
        # (measure, id, dur, dots, triplet, quarters after the barline)
        pieces: list[tuple[int, str, int, int, bool, Fraction]] = []
        elem_start = pos
        if elem.cont:
            slice_no += 1
            base_id = f"{prefix}-n{note_no}-s{slice_no}"
        else:
            note_no += 1
            slice_no = 1
            base_id = f"{prefix}-n{note_no}"
        piece_no = 0
        while remaining > 0:
            m = _bar_index(bars, pos)
            room = bars[m].end_q - pos
            span = min(remaining, room)
            offset = pos - bars[m].start_q
            for dur, dots, triplet in _pieces(span):
                piece_no += 1
                pid = base_id if piece_no == 1 else f"{base_id}-t{piece_no}"
                pieces.append((m, pid, dur, dots, triplet, offset))
                offset += _quarters(dur, dots, triplet)
            pos += span
            remaining -= span
        assert pieces
        chord = len(elem.pitches) > 1
        # A chord's slices tie their held members note by note (0.10.0).
        note_ties = bool(elem.held_midis or elem.holds_on_midis)
        for k, (m, pid, dur, dots, triplet, offset) in enumerate(pieces):
            dots_attr = f' dots="{dots}"' if dots else ""
            tie_attr = ""
            if len(pieces) > 1 and not note_ties:
                tie = "i" if k == 0 else ("t" if k == len(pieces) - 1 else "m")
                tie_attr = f' tie="{tie}"'
            # Articulations on the attack, the fermata on the note's end.
            if k == 0 and (artics := [x for x in _ARTICS if x in elem.marks]):
                tie_attr += f' artic="{" ".join(artics)}"'
            if k == len(pieces) - 1 and "fermata" in elem.marks:
                tie_attr += ' fermata="above"'

            def own_tie(pitch: _Pitch) -> str:
                """A slice's note: tied in from the piece or slice before,
                on into the next."""
                if not note_ties:
                    return ""
                tie_in = k > 0 or pitch.midi in elem.held_midis
                tie_out = k < len(pieces) - 1 or pitch.midi in elem.holds_on_midis
                tie = "m" if tie_in and tie_out else "i" if tie_out else "t" if tie_in else ""
                return f' tie="{tie}"' if tie else ""

            # The syllables sit on the note's first piece (a tie continues the
            # sound, not the text); in a chord on its lowest note.
            verse_xml = syllables(note_no) if k == 0 and not elem.cont else ""

            def note_xml(pitch: _Pitch, j: int, stream: str, standalone: bool) -> str:
                """One <note>: `standalone` carries the value and the tie
                itself (a chord's live on the <chord>)."""
                nid = f"{pid}-c{j}" if chord else pid
                attrs = f'pname="{pitch.letter}" oct="{pitch.octave}"'
                if standalone:
                    attrs += f' dur="{_dur_attr(dur)}"{dots_attr}'
                # The written symbol only where the bar needs one; a tie's
                # continuation (a later piece, a held member) shows none. The
                # gestural alteration on every altered note so any reader
                # sounds it right.
                if k > 0 or pitch.midi in elem.held_midis:
                    attrs += continued_accid(pitch, m, offset, stream)
                else:
                    attrs += written_accid(pitch, m, stream)
                attrs += own_tie(pitch)
                if standalone:
                    attrs += tie_attr
                body = verse_xml if j == 1 else ""
                return (
                    f'<note xml:id="{nid}" {attrs}>{body}</note>' if body
                    else f'<note xml:id="{nid}" {attrs}/>'
                )

            span_q = _quarters(dur, dots, triplet)
            if bottom is not None:
                # The lowest pitch alone on the bass staff; what is left above.
                bottom[m].append(_Piece(offset, span_q, note_xml(elem.pitches[0], 1, "bottom", True), triplet))
                upper = elem.pitches[1:]
                if upper:
                    notes_xml = [note_xml(p, j, "top", False) for j, p in enumerate(upper, start=2)]
                    xml = f'<chord xml:id="{pid}" dur="{_dur_attr(dur)}"{dots_attr}{tie_attr}>' + "".join(notes_xml) + "</chord>"
                    measures[m].append(_Piece(offset, span_q, xml, triplet))
                else:
                    measures[m].append(_Piece(offset, span_q, None))
                continue
            notes_xml = [note_xml(p, j, "top", not chord) for j, p in enumerate(elem.pitches, start=1)]
            xml = (
                f'<chord xml:id="{pid}" dur="{_dur_attr(dur)}"{dots_attr}{tie_attr}>' + "".join(notes_xml) + "</chord>"
                if chord else notes_xml[0]
            )
            piece = _Piece(offset, span_q, xml, triplet)
            measures[m].append(piece)
            if texted and dur >= 8 and not triplet:
                beamable[id(piece)] = bool(verse_xml)
        # The figures under the note: on its first piece, or at their beat.
        first_id = pieces[0][1]
        for off, stack in elem.figures:
            at = elem_start + off
            fm = _bar_index(bars, at)
            ref = f'startid="#{first_id}"' if off == 0 else f'tstamp="{_tstamp(at - bars[fm].start_q, bars[fm].meter)}"'
            harms[fm].append(
                f'<harm staff="{fb_staff}" {ref} place="below"><fb>'
                + "".join(f"<f>{escape(figure)}</f>" for figure in stack)
                + "</fb></harm>"
            )
        # One event per pitch, top first (the stage matrix shows the top note).
        anchors.append(_Anchor(
            first_id, pieces[-1][1], pieces[0][0],
            _tstamp(pieces[0][5], bars[pieces[0][0]].meter), True,
        ))
        # A member held from the slice before is that slice's event, longer.
        now: dict[int, int] = {}
        for j, pitch in reversed(list(enumerate(elem.pitches, start=1))):
            if pitch.midi in elem.held_midis:
                held_at = sounding[pitch.midi]
                events[held_at] = replace(events[held_at], dur_q=events[held_at].dur_q + elem.dur_q)
                now[pitch.midi] = held_at
                continue
            now[pitch.midi] = len(events)
            events.append(ModelEvent(
                variant=variant_index, voice=voice_index, onset_q=start_q + pos - elem.dur_q,
                dur_q=elem.dur_q, midi=pitch.midi, name=pitch.name,
                xml_id=f"{first_id}-c{j}" if chord else first_id,
                figures=tuple((off, "/".join(stack)) for off, stack in elem.figures),
            ))
        sounding = now
    if beamable:
        measures = [_beam_melismas(items, beamable) for items in measures]
    controls = _controls(elems, anchors, n_measures, staff, dyn_staff)
    return measures, bottom, inner, [h + c for h, c in zip(harms, controls, strict=True)]


def _beam_melismas(items: list[_Piece], beamable: dict[int, bool]) -> list[_Piece]:
    """One bar of a sung voice with its eighths and shorter beamed as a singer
    reads them (0.15.0): the notes that carry one syllable — a melisma — under
    one beam, broken where a new syllable begins. `beamable` holds the pieces
    that may be beamed (eighths and shorter, not triplets) by `id`, each with
    whether a syllable begins on it; a note sung to `_` or `*`, or the rest of
    a tied value, carries none, so it stays under the beam of the note before.
    Anything else in the bar — a rest, a longer note, a triplet — ends the
    beam, as the barline does; a lone note keeps its flag."""
    out: list[_Piece] = []
    run: list[_Piece] = []

    def close() -> None:
        if len(run) > 1:
            out.append(_Piece(
                run[0].start_q, sum((r.dur_q for r in run), Fraction(0)),
                "<beam>" + "".join(r.xml or "" for r in run) + "</beam>",
            ))
        else:
            out.extend(run)
        run.clear()

    for piece in items:
        begins = beamable.get(id(piece))
        if begins is None:
            close()
            out.append(piece)
            continue
        if run and (begins or run[-1].start_q + run[-1].dur_q != piece.start_q):
            close()
        run.append(piece)
    close()
    return out


def _held_through(group: list[_Elem]) -> frozenset[int]:
    """The members a chord holds through all its slices — what makes it
    two layers (0.11.0): none when nothing is held throughout or every
    member is (no note moves), or when the chord is tied in or out."""
    first, last = group[0], group[-1]
    if first.held_midis or last.holds_on_midis:
        return frozenset()
    through = frozenset(p.midi for p in first.pitches)
    for e in group[1:]:
        through &= e.held_midis
    return through if len(through) < len(first.pitches) else frozenset()


def _filled(pieces: list[_Piece], measure_q: Fraction) -> list[_Piece]:
    """A stream that holds notes in part of a bar, its gaps made rests
    (written as <space> in any layer after the first)."""
    out: list[_Piece] = []
    t = Fraction(0)
    for p in sorted(pieces, key=lambda x: x.start_q):
        if p.start_q > t:
            out.append(_Piece(t, p.start_q - t, None))
        out.append(p)
        t = p.start_q + p.dur_q
    if t < measure_q:
        out.append(_Piece(t, measure_q - t, None))
    return out


def _lay_staff(
    layers: list[list[_Piece]], measure_q: Fraction, rest_id: str, clip_q: Fraction = Fraction(0),
    whole_rest: bool = True,
) -> list[list[str]]:
    """One staff of one measure as a pianist reads it: a rest is written
    only where NO voice of the staff sounds, and then once, in the first
    layer; a voice resting under another's notes holds its place with an
    invisible <space>. A staff silent all bar is one whole-bar rest — unless
    `whole_rest` is off (a bar of `meter: none`, which has no whole to rest
    for): then its rest is written in values like any other. Every
    voice keeps its layer, so the layer numbers stay stable bar to bar.
    `clip_q`: a pickup bar — the first `clip_q` quarters are a hidden lead
    (silent in every voice by construction) and are cut away, so the bar
    holds only the upbeat; rest values still sit on the real bar's grid."""
    if clip_q:
        clipped: list[list[_Piece]] = []
        for layer in layers:
            items: list[_Piece] = []
            for p in layer:
                end = p.start_q + p.dur_q
                if end <= clip_q:
                    continue
                if p.xml is not None and p.start_q < clip_q:
                    raise Text2MusicError("a note begins inside the pickup's hidden lead")
                start = max(p.start_q, clip_q)
                items.append(_Piece(start - clip_q, end - start, p.xml, p.triplet))
            clipped.append(items)
        layers = clipped
        measure_q = measure_q - clip_q
    sounding = sorted(
        (p.start_q, p.start_q + p.dur_q) for layer in layers for p in layer if p.xml is not None
    )
    if not sounding and whole_rest:
        return [[f'<mRest xml:id="{rest_id}1"/>']] + [["<mSpace/>"] for _ in layers[1:]]
    silent: list[tuple[Fraction, Fraction]] = []
    reach = Fraction(0)
    for a, b in sounding:
        if a > reach:
            silent.append((reach, a))
        reach = max(reach, b)
    if reach < measure_q:
        silent.append((reach, measure_q))

    written: list[str] = []  # the staff's rest ids, in order
    out: list[list[str]] = []
    for li, layer in enumerate(layers):
        elems: list[tuple[str, Fraction | None]] = []   # (xml, written value of a 3:2 item)
        run: tuple[Fraction, Fraction] | None = None  # the rest stretch being gathered
        for p in layer:
            if p.xml is None:
                run = (run[0] if run else p.start_q, p.start_q + p.dur_q)
                continue
            if run:
                elems += _rest_stretch(*run, silent if li == 0 else [], rest_id, written, clip_q)
                run = None
            elems.append((p.xml, p.dur_q / _TRIPLET if p.triplet else None))
        if run:
            elems += _rest_stretch(*run, silent if li == 0 else [], rest_id, written, clip_q)
        out.append(_wrap_tuplets(elems))
    return out


def _wrap_tuplets(elems: list[tuple[str, Fraction | None]]) -> list[str]:
    """Consecutive 3:2 items as <tuplet num="3" numbase="2"> groups, closed
    whenever the written values reach three of the group's first value (three
    triplet minimae; a whole and a half; …), or where the run ends."""
    out: list[str] = []
    group: list[str] = []
    unit = total = Fraction(0)
    for xml, value in elems + [("", None)]:
        if value is None:
            if group:
                out.append(_tuplet_xml(group))
                group, total = [], Fraction(0)
            if xml:
                out.append(xml)
            continue
        if not group:
            unit = value
        group.append(xml)
        total += value
        if total % (3 * unit) == 0:
            out.append(_tuplet_xml(group))
            group, total = [], Fraction(0)
    return out


def _tuplet_xml(items: list[str]) -> str:
    return '<tuplet num="3" numbase="2">' + "".join(items) + "</tuplet>"


def _rest_stretch(
    start: Fraction, end: Fraction, silent: list[tuple[Fraction, Fraction]],
    rest_id: str, written: list[str], shift: Fraction = Fraction(0),
) -> list[tuple[str, Fraction | None]]:
    """One voice's rest from `start` to `end`: the parts inside the staff's
    `silent` spans as written rests (ids appended to `written`), the rest as
    <space> — each with its written value where it is a 3:2 item. `shift`:
    quarters the bar's start lies after the real barline (a pickup bar), so
    rest values keep the real bar's grid."""
    cuts: list[tuple[Fraction, Fraction, bool]] = []  # (from, to, written)
    t = start
    for a, b in silent:
        a, b = max(a, start), min(b, end)
        if a >= b:
            continue
        if a > t:
            cuts.append((t, a, False))
        cuts.append((a, b, True))
        t = b
    if t < end:
        cuts.append((t, end, False))
    out: list[tuple[str, Fraction | None]] = []
    for a, b, shown in cuts:
        if not shown:
            for dur, dots, triplet in _pieces(b - a):
                out.append((
                    f'<space dur="{_dur_attr(dur)}"{_dots_attr(dots)}/>',
                    _quarters(dur, dots) if triplet else None,
                ))
            continue
        for dur, dots, triplet in _rest_values(shift + a, b - a):
            written.append(f"{rest_id}{len(written) + 1}")
            out.append((
                f'<rest xml:id="{written[-1]}" dur="{_dur_attr(dur)}"{_dots_attr(dots)}/>',
                _quarters(dur, dots) if triplet else None,
            ))
    return out


def _dots_attr(dots: int) -> str:
    return f' dots="{dots}"' if dots else ""


@dataclass
class _LaidOutVariant:
    variant: ModelVariant
    caption: str | None
    # per measure: staff (1|2) -> list of layers, each a list of MEI elements
    measures: list[dict[int, list[list[str]]]]
    # per measure: its control events (slurs, dynamics, …) and its bar
    controls: list[list[str]]
    bars: list[_Bar]
    # per measure index: a typed barline on its left / right
    lefts: dict[int, str] = field(default_factory=dict)
    rights: dict[int, str] = field(default_factory=dict)
    # the variant's parts: (measure index, heading) — the first part included
    parts: list[tuple[int, str | None]] = field(default_factory=list)
    # per measure index: staff -> the clef it changes to there (`clef:` tokens)
    clefs: dict[int, dict[int, str]] = field(default_factory=dict)
    # the endings (`_endings`): (first measure index, last, number, open at its end)
    endings: list[tuple[int, int, int, bool]] = field(default_factory=list)
    # per measure index: its number as engraved and its id (`_bar_labels`;
    # empty: counted from the variant's first measure)
    labels: list[tuple[int, str]] = field(default_factory=list)


def compile_text(text: str) -> CompiledModel:
    """Text notation -> CompiledModel (MEI + events + stage matrices)."""
    parsed = parse(text)
    warnings: list[str] = []
    count, unit = parsed.meter
    measure_q = Fraction(4 * count, unit)
    multi = len(parsed.variants) > 1
    voice_staves = parsed.layout == "voices"
    # A vocal score has one staff per sung voice of the widest variant; a
    # variant with fewer voices leaves the remaining staves resting. A song
    # (0.20.0): the voices named for a hand play on a piano staff under them.
    n_sung = max(sum(1 for label in pv.labels if _hand_staff(label) is None) for pv in parsed.variants)
    with_piano = voice_staves and any(_hand_staff(label) for pv in parsed.variants for label in pv.labels)
    n_staves = n_sung + (2 if with_piano else 0) if voice_staves else 2
    staff_clefs: list[str] = [""] * n_staves if voice_staves else []
    staff_labels: list[str] = [""] * n_staves if voice_staves else []
    if not voice_staves:
        # The piano staff's two clefs (0.7.1): `clefs:` names the treble
        # staff's, then the bass staff's; unnamed, G2 and F4.
        if len(parsed.clefs) > 2:
            raise Text2MusicError(
                f"clefs: names {len(parsed.clefs)} clefs — the piano staff has two, "
                f"the treble staff's and the bass staff's (staves: voices gives every voice one)"
            )
        staff_clefs = [
            parsed.clefs[0] if parsed.clefs and parsed.clefs[0] else "g2",
            parsed.clefs[1] if len(parsed.clefs) > 1 and parsed.clefs[1] else "f4",
        ]
    # An upbeat: the first bar (numbered 0) holds only the pickup. Inside,
    # every voice is given a hidden lead so the barline grid stays regular;
    # the lead is cut away when the bar is laid out, and events, variant
    # starts and the total count from the upbeat's first note.
    pickup_q = parsed.pickup_q
    if pickup_q >= measure_q:
        raise Text2MusicError(
            f"pickup {float(pickup_q):g} quarters is not shorter than a {count}/{unit} bar"
        )
    lead_q = measure_q - pickup_q if pickup_q else Fraction(0)

    laid: list[_LaidOutVariant] = []
    first_bars: list[_Bar] = []   # the first variant's grid: what `stages:` bars mean
    cursor_q = Fraction(0)
    next_measure = 0 if lead_q else 1
    pieces_before = 0             # the pieces of cut bars so far after their first (0.18.0): no number of their own
    for vi, pv in enumerate(parsed.variants):
        who = f"variant {vi + 1}{' ' + repr(pv.name) if pv.name else ''}: " if multi else ""
        if vi == 0 and lead_q:
            for v in pv.parts[0].voices:
                v.insert(0, _Elem("rest", lead_q))
        voices, verses, part_starts, label_entries = _join_parts(
            pv, who, warnings, parsed.meter, parsed.mensur, parsed.free,
        )
        total_q = max(sum((e.dur_q for e in v), Fraction(0)) for v in voices)
        meter_elems = _changes_at("meter", pv.labels, voices, who)
        key_elems = _changes_at("key", pv.labels, voices, who)
        bar_elems = _changes_at("barline", pv.labels, voices, who)
        ending_elems = _changes_at("ending", pv.labels, voices, who)
        fine_elems = _changes_at("fine", pv.labels, voices, who)
        key_map = {p: e.keysig for p, e in key_elems.items() if e.keysig is not None}
        if parsed.free:
            if meter_elems:
                e = meter_elems[min(meter_elems)]
                raise Text2MusicError(
                    f"line {e.line}: {who}the {_describe(e)} — the score has no meter (meter: none) "
                    f"to change from"
                )
            bars = _free_grid(voices, total_q, parsed.sig_count, key_map)
        else:
            # A double bar, a repeat sign or a key change inside a bar cuts it
            # (0.18.0); a meter change may not stand there: it begins a bar.
            cuts = frozenset(bar_elems) | frozenset(key_map)
            bars = _bar_grid(
                total_q, parsed.meter, parsed.mensur, parsed.sig_count, _meter_map(meter_elems), key_map, cuts,
            )
        labels = _bar_labels(bars, next_measure - pieces_before)
        for i, b in enumerate(bars):
            at = meter_elems.get(b.start_q)
            if at is not None and b.cut > 1:
                raise Text2MusicError(
                    f"line {at.line}: {who}the {_describe(at)} must begin a bar — it comes "
                    f"{float(b.start_q - bars[i - b.cut + 1].start_q):g} quarters into bar {labels[i][0]}, "
                    f"at the barline or key change written inside it"
                )
        _check_on_barlines(
            {p: (f"the {_describe(e)}", e.line) for p, e in {**meter_elems, **key_elems, **ending_elems}.items()},
            bars, next_measure, free=parsed.free,
        )
        _check_on_barlines(
            {p: (f"the {_describe(e)}", e.line) for p, e in {**bar_elems, **fine_elems}.items()},
            bars, next_measure, at_end_ok=True, free=parsed.free,
        )
        if vi == 0:
            first_bars = bars
        n_measures = len(bars)
        span_q = bars[-1].end_q
        if total_q < span_q:
            last_count, last_unit = bars[-1].meter
            warnings.append(
                f"{who}the model ends mid-bar ({float(total_q):g} quarters in {last_count}/{last_unit}) — "
                f"the last bar is padded with rests"
            )
            for v in voices:
                _pad(v, span_q - total_q)
        # Typed barlines: a repeat's opening on the bar it begins, its close
        # (and a double bar) on the bar it ends; a part's first bar closes
        # the bar before it with a double bar unless a sign stands there.
        lefts: dict[int, str] = {}
        rights: dict[int, str] = {}
        for p, e in bar_elems.items():
            if e.barline == "rptstart":
                if p >= span_q:
                    raise Text2MusicError(f"line {e.line}: the repeat opening |: at the end has nothing after it")
                lefts[_bar_index(bars, p)] = "rptstart"
            else:
                if p == 0:
                    raise Text2MusicError(f"line {e.line}: the {_describe(e)} at the very beginning closes nothing")
                rights[next(i for i, b in enumerate(bars) if b.end_q == p)] = e.barline
        # A fine (0.9.0) ends its bar with a final barline, unless a repeat
        # sign stands there.
        fines: list[int] = []
        for p, e in fine_elems.items():
            if p == 0:
                raise Text2MusicError(f"line {e.line}: fine at the very beginning ends nothing")
            fines.append(next(i for i, b in enumerate(bars) if b.end_q == p))
            rights.setdefault(fines[-1], "end")
        parts = [(_bar_index(bars, start), heading) for start, heading in part_starts]
        for idx, _heading in parts[1:]:
            rights.setdefault(idx - 1, "dbl")
        # A key change inside a bar (0.18.0) stands after a double bar, as
        # editions print one, unless another sign is typed there.
        for i, b in enumerate(bars):
            if b.cut > 1 and b.start_q in key_map and lefts.get(i) != "rptstart":
                rights.setdefault(i - 1, "dbl")
        endings = _endings(ending_elems, bars, lefts, rights, next_measure)

        events: list[ModelEvent] = []
        nv = len(voices)
        split = [False] * nv
        bass_layer = [0] * nv
        if voice_staves:
            staves, layer_of, clefs = _song_staves(voices, pv.labels, parsed.clefs, n_sung, who)
            # The first variant names and clefs the staves; a later one only
            # names those it is the first to reach.
            for i in range(nv):
                s = staves[i]
                if not staff_clefs[s - 1]:
                    staff_clefs[s - 1] = clefs[i]
                    staff_labels[s - 1] = "" if s > n_sung else pv.labels[i]
        else:
            staves, split = _assign_staves(voices, pv.labels, who)
            layer_of = []
            seen = {1: 0, 2: 0}
            for s in staves:
                seen[s] += 1
                layer_of.append(seen[s])
            # A split voice's bottoms are one more layer of the bass staff,
            # after the voices that live there.
            for i, sp in enumerate(split):
                if sp:
                    seen[2] += 1
                    bass_layer[i] = seen[2]
            clefs = [""] * nv
        # Clef changes (0.7.1): `clef:F4` at a barline changes the clef of the
        # STAFF its voice sits on, from that bar; two voices of one staff
        # naming different clefs at one place is refused.
        clef_at: dict[int, dict[int, tuple[str, int]]] = {}
        for i, voice in enumerate(voices):
            pos = Fraction(0)
            for e in voice:
                if e.kind == "clef":
                    _check_on_barlines({pos: (f"the {_describe(e)}", e.line)}, bars, next_measure, free=parsed.free)
                    here = clef_at.setdefault(_bar_index(bars, pos), {})
                    prev = here.get(staves[i])
                    if prev is not None and prev[0] != e.clef:
                        raise Text2MusicError(
                            f"line {e.line}: {who}{_describe(e)} in voice {pv.labels[i]} where line "
                            f"{prev[1]} has clef {prev[0].upper()} on the same staff at the same place"
                        )
                    here[staves[i]] = (e.clef, e.line)
                pos += e.dur_q
        clefs_by_bar = {m: {s: c for s, (c, _l) in d.items()} for m, d in clef_at.items()}
        per_voice = [
            _write_voice(
                vi, i, elems, bars, events, cursor_q - lead_q,
                verses=verses[i], split_bottom=split[i],
                staff=staves[i], dyn_staff=min(staves[i], n_sung + 1) if voice_staves else 1,
                fb_staff=2 if split[i] else staves[i],
            )
            for i, elems in enumerate(voices)
        ]
        bottoms = [b for _top, b, _inner, _ctl in per_voice if b is not None]
        model_voices = [
            ModelVoice(label, staves[i], layer_of[i], clefs[i], bass_layer[i])
            for i, label in enumerate(pv.labels)
        ]
        measures: list[dict[int, list[list[str]]]] = []
        controls: list[list[str]] = []
        for m in range(int(n_measures)):
            by_staff: dict[int, list[list[str]]] = {}
            for s in range(1, n_staves + 1):
                layers = [per_voice[i][0][m] for i in range(nv) if staves[i] == s]
                if s == 2:
                    layers += [b[m] for b in bottoms]
                # A voice's moving notes (0.11.0): a layer of their own after
                # every voice's, only in the bars where they sound, so the
                # voices keep their layer numbers.
                for i in range(nv):
                    if staves[i] == s and any(p.xml for p in per_voice[i][2][m]):
                        layers.append(_filled(per_voice[i][2][m], bars[m].len_q))
                clip = lead_q if (vi == 0 and m == 0) else Fraction(0)
                by_staff[s] = _lay_staff(
                    layers, bars[m].len_q, f"m{labels[m][1]}-s{s}-r", clip, whole_rest=not parsed.free,
                ) if layers else []
            measures.append(by_staff)
            controls.append([c for _top, _b, _inner, ctl in per_voice for c in ctl[m]])
        # The label line (0.13.0): every label checked against the notes it
        # stands under, written under the bass staff.
        variant_labels: list[ModelLabel] = []
        unlabelled: list[Fraction] = []
        if label_entries is not None:
            label_staff = 2 if split[-1] else staves[-1]
            variant_labels, unlabelled, label_harms = _variant_labels(
                label_entries, voices[-1], events, nv - 1, cursor_q - lead_q, bars, next_measure,
                (parsed.tonic, parsed.mode), label_staff, who,
            )
            # Figures and labels under ONE staff (0.17.0): an engraver lays
            # every <harm> below a staff on one line, where they would stand
            # on each other — so the figures take row 1 and the labels row 2
            # (@n, as the viewer's analysis layers do). A staff with only one
            # of the two is written as before.
            own = f'<harm staff="{label_staff}" '
            if label_harms and any(c.startswith(own) and "<fb>" in c for ctl in controls for c in ctl):
                for ctl in controls:
                    ctl[:] = [
                        c.replace("<harm ", f'<harm n="{_FIGURE_ROW}" ', 1) if c.startswith(own) and "<fb>" in c else c
                        for c in ctl
                    ]
                label_harms = [(idx, xml.replace("<harm ", f'<harm n="{_LABEL_ROW}" ', 1)) for idx, xml in label_harms]
            for idx, xml in label_harms:
                controls[idx].append(xml)
        # What stands at the end of a bar, right-aligned on its barline: a
        # fine, and a voice's closing text ("D.C. al Fine") on its staff.
        for idx in sorted(fines):
            controls[idx].append(
                f'<dir xml:id="v{vi + 1}-fine-m{labels[idx][1]}" staff="1" '
                f'tstamp="{_tstamp(bars[idx].len_q, bars[idx].meter)}" place="above">'
                f'<rend halign="right">Fine</rend></dir>'
            )
        closing: list[tuple[int, int, str]] = []
        for i, voice in enumerate(voices):
            pos = Fraction(0)
            for e in voice:
                pos += e.dur_q
                if e.kind == "text":
                    idx = next(k for k, b in enumerate(bars) if b.end_q >= pos)
                    closing += [(idx, staves[i], t) for t in e.texts if (idx, staves[i], t) not in closing]
        for idx, staff, text in closing:
            controls[idx].append(
                f'<dir staff="{staff}" tstamp="{_tstamp(bars[idx].len_q, bars[idx].meter)}" place="above">'
                f'<rend halign="right">{escape(text)}</rend></dir>'
            )
        events.sort(key=lambda e: (e.onset_q, e.voice))
        variant = ModelVariant(
            index=vi, name=pv.name, start_q=cursor_q - lead_q if vi else Fraction(0),
            total_q=span_q - (lead_q if vi == 0 else Fraction(0)),
            first_measure=next_measure, n_measures=int(n_measures), voices=model_voices, events=events,
            parts=tuple((next_measure + idx, heading) for idx, heading in parts),
            label_line=label_entries is not None, labels=tuple(variant_labels), unlabelled=tuple(unlabelled),
        )
        caption = pv.name or (f"Variant {vi + 1}" if multi else None)
        laid.append(_LaidOutVariant(
            variant, caption, measures, controls, bars, lefts, rights, parts, clefs_by_bar, endings, labels,
        ))
        cursor_q += span_q
        next_measure += int(n_measures)
        pieces_before += sum(1 for b in bars if b.cut > 1)

    # Every bar written in another meter or key than the bar before it (a
    # variant begins in the header's again) gets a scoreDef restating it.
    meter_changes: list[tuple[int, int, int, str | None]] = []
    key_changes: list[tuple[int, str]] = []
    prev_meter, prev_mensur, prev_key = parsed.meter, parsed.mensur, parsed.sig_count
    for lv in laid:
        for m, bar in enumerate(lv.bars):
            if (bar.meter, bar.mensur) != (prev_meter, prev_mensur):
                meter_changes.append((lv.variant.first_measure + m, bar.meter[0], bar.meter[1], bar.mensur))
                prev_meter, prev_mensur = bar.meter, bar.mensur
            if bar.keysig != prev_key:
                key_changes.append((lv.variant.first_measure + m, mei_keysig_of_count(bar.keysig)))
                prev_key = bar.keysig
    # The changes as the MEI numbers its bars: a cut bar's pieces share one (0.18.0).
    shown_no = {lv.variant.first_measure + m: n for lv in laid for m, (n, _id) in enumerate(lv.labels)}
    keysig = mei_keysig_of_count(parsed.sig_count)
    if with_piano:
        # A hand no variant plays still has its staff, in its usual clef.
        for s, clef in ((n_sung + 1, "g2"), (n_sung + 2, "f4")):
            staff_clefs[s - 1] = staff_clefs[s - 1] or clef
    mei = _mei_document(
        parsed, laid, keysig, n_staves, staff_clefs, staff_labels, meter_changes, key_changes,
        piano_from=n_sung + 1 if with_piano else None,
    )
    # A modulation's stages: bars of the first variant, as engraved (the
    # pickup bar is 0); their spans in event quarters, which count from the
    # upbeat's first note (a stage holding bar 0 begins at -lead_q).
    first = laid[0].variant
    stages: list[Stage] = []
    for name, lo, hi in parsed.stages:
        last_bar = first.first_measure + first.n_measures - 1
        if lo < first.first_measure or hi > last_bar:
            raise Text2MusicError(
                f"stage {name!r} names bars {lo}-{hi}; the model has bars "
                f"{first.first_measure}-{last_bar}"
            )
        stages.append(Stage(
            name=name, first=lo, last=hi,
            start_q=first_bars[lo - first.first_measure].start_q - lead_q,
            end_q=first_bars[hi - first.first_measure].end_q - lead_q,
        ))
    target = _target_of(parsed.target, first, first_bars, lead_q) if parsed.target else None
    return CompiledModel(
        title=parsed.title, key=parsed.tonic, mode=parsed.mode, meter=parsed.meter,
        variants=[lv.variant for lv in laid], n_measures=next_measure - (0 if lead_q else 1),
        total_q=cursor_q - lead_q, mei=mei, warnings=warnings, layout=parsed.layout,
        keysig=keysig, pickup_q=pickup_q, destination=parsed.destination, stages=tuple(stages),
        tempo=parsed.tempo, meter_changes=tuple((shown_no[no], c, u, sign) for no, c, u, sign in meter_changes),
        mensur=parsed.mensur, key_changes=tuple((shown_no[no], ks) for no, ks in key_changes),
        free=parsed.free, target=target,
    )


def _tonic_pc(tonic: str) -> int:
    return (_LETTER_PC[tonic[0].lower()] + tonic.count("#") - tonic[1:].count("b")) % 12


def _variant_labels(
    entries: list[tuple[int, str, tuple[str, str] | None]], bass: list[_Elem], events: list[ModelEvent],
    bass_voice: int, start_q: Fraction, bars: list[_Bar], first_measure: int, key: tuple[str, str],
    staff: int, who: str,
) -> tuple[list[ModelLabel], list[Fraction], list[tuple[int, str]]]:
    """The label line of one variant (0.13.0), one entry per bass event: each
    label read in the key in force (the header's, until a key token), its
    chord (an applied one pointing at the next label's), checked against the
    notes under its bass event (app.theory.label_line.check) — a mismatch
    refused with the reason and the place. Returns the labels, the onsets of
    the bass events left unnamed, and the <harm> per bar (index) that writes
    each label under the bass staff."""
    # The bass events: a note or chord (with the slices of its moving notes),
    # at its place in the variant's own time (pickup lead included).
    spans: list[tuple[Fraction, Fraction]] = []
    pos = Fraction(0)
    for i, e in enumerate(bass):
        if e.sounds and not e.cont:
            span = e.dur_q
            j = i + 1
            while j < len(bass) and bass[j].cont:
                span += bass[j].dur_q
                j += 1
            spans.append((pos, span))
        pos += e.dur_q
    assert len(spans) == len(entries), "the label entries are one per bass event"

    def where(at: Fraction) -> tuple[int, str]:
        idx = _bar_index(bars, at)
        return idx, _tstamp(at - bars[idx].start_q, bars[idx].meter)

    keyed: list[tuple[tuple[str, str], bool]] = []
    in_force = key
    for _line, _token, written in entries:
        if written is not None:
            in_force = written
        keyed.append((in_force, written is not None))
    chords: list[LabelChord | None] = [None] * len(entries)
    following: LabelChord | None = None
    words: list[int] = []
    for i in reversed(range(len(entries))):
        line_no, token, _written = entries[i]
        if token == "_":
            following = None
            continue
        (tonic, mode), _ = keyed[i]
        idx, beat = where(spans[i][0])
        try:
            label = read_label(token)
            if isinstance(label, TransformWord):
                # a word walks from the chord before it: read on the way forward
                words.append(i)
                following = None
                continue
            chords[i] = chord_of(label, _tonic_pc(tonic), mode, following)
        except LabelError as exc:
            raise Text2MusicError(
                f"line {line_no}: {who}the label {token} (bar {first_measure + idx}, beat {beat}): {exc}"
            ) from None
        following = chords[i]
    if words:
        preceding: LabelChord | None = None
        for i in range(len(entries)):
            line_no, token, _written = entries[i]
            if token == "_":
                continue
            if i in words:
                (tonic, mode), _ = keyed[i]
                idx, beat = where(spans[i][0])
                try:
                    chords[i] = chord_of(read_label(token), _tonic_pc(tonic), mode, None, preceding)
                except LabelError as exc:
                    raise Text2MusicError(
                        f"line {line_no}: {who}the label {token} (bar {first_measure + idx}, beat {beat}): {exc}"
                    ) from None
            preceding = chords[i] or preceding

    labels: list[ModelLabel] = []
    unlabelled: list[Fraction] = []
    harms: list[tuple[int, str]] = []
    for i, ((at, span), (line_no, token, written), chord) in enumerate(zip(spans, entries, chords, strict=True)):
        onset = start_q + at
        if chord is None:
            unlabelled.append(onset)
            continue
        idx, beat = where(at)
        here = [e for e in events if e.onset_q < onset + span and e.onset_q + e.dur_q > onset]
        lowest = min((e for e in here if e.voice == bass_voice and e.onset_q == onset), key=lambda e: e.midi)
        try:
            offsets = check_label(
                chord, onset=onset, end=onset + span,
                bass=Sounding(lowest.onset_q, lowest.onset_q + lowest.dur_q, lowest.midi, lowest.name),
                notes=[Sounding(e.onset_q, e.onset_q + e.dur_q, e.midi, e.name) for e in here],
            )
        except LabelError as exc:
            raise Text2MusicError(
                f"line {line_no}: {who}the label {token} (bar {first_measure + idx}, beat {beat}): {exc}"
            ) from None
        (tonic, mode), key_written = keyed[i]
        # Each chord as the notes sound it: the tones of the chord heard while
        # it lasts — the check has made sure every tone it must sound is
        # among them, the notes settle which of the rest (an optional fifth) are.
        bounds = [*(onset + off for off in offsets), onset + span]
        sounded = [
            tuple(sorted({e.midi % 12 for e in here if e.onset_q < hi and e.onset_q + e.dur_q > lo} & s.pcs))
            for lo, hi, s in zip(bounds[:-1], bounds[1:], chord.slices, strict=True)
        ]
        labels.append(ModelLabel(
            onset_q=onset, dur_q=span, bass_id=lowest.xml_id, text=token, key=(tonic, mode),
            key_written=key_written, kind=chord.label.kind,
            slices=tuple(zip(offsets, sounded, strict=True)),
            line=line_no,
        ))
        harms.append((idx, harm_xml(
            chord.label, f'staff="{staff}" tstamp="{beat}" place="below"',
            (tonic, mode) if key_written else None,
        )))
    return labels, unlabelled, harms


def _target_of(
    target: tuple[tuple[int, str | None], tuple[int, str | None]], first: ModelVariant,
    bars: list[_Bar], lead_q: Fraction,
) -> Target:
    """The `target:` places in the first variant (0.13.0): a chord must begin
    at each; the span runs from the first's onset to the end of the last
    chord — where the next chord begins, or the variant ends."""
    onsets = sorted({e.onset_q for e in first.events})
    end_of_variant = first.start_q + first.total_q
    found: list[Fraction] = []
    names: list[str] = []
    for bar_no, beat_text in target:
        name = f"{bar_no}.{beat_text}" if beat_text else str(bar_no)
        names.append(name)
        last_bar = first.first_measure + first.n_measures - 1
        if not first.first_measure <= bar_no <= last_bar:
            raise Text2MusicError(
                f"target {name}: the model has bars {first.first_measure}-{last_bar}"
            )
        bar = bars[bar_no - first.first_measure]
        beat = Fraction(beat_text) if beat_text else Fraction(1)
        at = bar.start_q + (beat - 1) * Fraction(4, bar.meter[1]) - lead_q
        if not (bar.start_q - lead_q <= at < bar.end_q - lead_q) or at not in onsets:
            begin = [
                _tstamp(o + lead_q - bar.start_q, bar.meter) for o in onsets
                if bar.start_q - lead_q <= o < bar.end_q - lead_q
            ]
            raise Text2MusicError(
                f"target {name}: no chord begins there — in bar {bar_no} chords begin on "
                f"beat{'s' if len(begin) != 1 else ''} {', '.join(begin) or 'none'}"
            )
        found.append(at)
    later = [o for o in onsets if o > found[1]]
    return Target(
        first=names[0], last=names[1], start_q=found[0], end_q=later[0] if later else end_of_variant,
    )


def _staff_xml(staff_no: int, layers: list[list[str]], free: bool = False) -> str:
    """One staff of a measure. A staff no voice sits on rests the whole bar —
    in a score without meter it is left blank instead (there is no whole bar
    to rest for, and a rest per cut would only clutter it)."""
    if not layers:
        layers = [["<mSpace/>" if free else "<mRest/>"]]
    layer_xml = []
    for li, elems in enumerate(layers, start=1):
        content = "\n                  ".join(elems) if elems else "<mRest/>"
        layer_xml.append(
            f'                <layer n="{li}">\n'
            f'                  {content}\n'
            f'                </layer>'
        )
    return (
        f'              <staff n="{staff_no}">\n'
        + "\n".join(layer_xml)
        + "\n              </staff>"
    )


def _clef_attrs(clef: str) -> str:
    """A clef token's staffDef attributes: shape, line, and the octave
    displacement of a treble clef an octave down."""
    shape, line, dis = _CLEFS[clef]
    octave = ' clef.dis="8" clef.dis.place="below"' if dis < 0 else ""
    return f' clef.shape="{shape}" clef.line="{line}"{octave}'


def _mensur_xml(sign: str) -> str:
    """The MEI <mensur> of a mensuration sign: O or C, dotted for prolatio
    maior, struck through for diminutum."""
    _count, _unit, shape, dot, slash = _MENSURATIONS[sign]
    return f'<mensur sign="{shape}"' + (' dot="true"' if dot else "") + (' slash="1"' if slash else "") + "/>"


def _scoredef_xml(
    keysig: str | None, meter: tuple[int, int, str | None] | None, n_staves: int, after_mensur: bool,
    clefs: dict[int, str] | None = None,
) -> str:
    """A scoreDef inside the section restating a key signature, a meter
    and/or a staff's clef for the bar that follows. A mensuration sign hides
    the numeric meter and is written on every staff; a numeric meter after a
    sign shows itself again; a clef change is its staff's staffDef."""
    attrs = f' keysig="{keysig}"' if keysig else ""
    sign: str | None = None
    if meter is not None:
        count, unit, sign = meter
        attrs += f' meter.count="{count}" meter.unit="{unit}"'
        if sign:
            attrs += ' meter.form="invis"'
        elif after_mensur:
            attrs += ' meter.form="norm"'
    defs: list[str] = []
    for i in range(1, n_staves + 1):
        clef = (clefs or {}).get(i)
        if clef is None and not sign:
            continue
        clef_attrs = _clef_attrs(clef) if clef else ""
        defs.append(
            f'<staffDef n="{i}"{clef_attrs}>{_mensur_xml(sign)}</staffDef>' if sign
            else f'<staffDef n="{i}"{clef_attrs}/>'
        )
    if defs:
        return f"            <scoreDef{attrs}><staffGrp>{''.join(defs)}</staffGrp></scoreDef>\n"
    return f"            <scoreDef{attrs}/>\n"


def _staff_defs(
    layout: str, clefs: list[str], labels: list[str], mensur: str | None = None, piano_from: int | None = None,
) -> str:
    """The staffGrp: a braced piano staff, or one bracketed, labelled staff
    per voice with its clef; a mensuration sign on every staff. A song
    (0.20.0, `piano_from`: the piano's treble staff): the sung staves
    (bracketed when two or more) over a braced piano staff labelled Piano,
    its barlines drawn through both of its staves only."""
    sign = _mensur_xml(mensur) if mensur else ""
    if piano_from is not None:
        sung = _staff_defs(layout, clefs[: piano_from - 1], labels[: piano_from - 1], mensur)
        if piano_from == 2:   # one voice: its staff alone, no bracket
            sung = "\n".join(line for line in sung.split("\n")[1:-1])
        close = f">{sign}</staffDef>" if sign else "/>"
        grand = "\n".join(
            f'                <staffDef n="{n}" lines="5"{_clef_attrs(clefs[n - 1])}{close}'
            for n in (piano_from, piano_from + 1)
        )
        return (
            '            <staffGrp bar.thru="false">\n'
            + (sung + "\n" if piano_from > 1 else "")
            + '              <staffGrp symbol="brace" bar.thru="true">\n'
            + '                <label>Piano</label>\n'
            + grand
            + '\n              </staffGrp>\n'
            + '            </staffGrp>'
        )
    if layout != "voices":
        close = f">{sign}</staffDef>" if sign else "/>"
        piano: list[str] = []
        for i, clef in enumerate(clefs[:2] or ["g2", "f4"], start=1):
            piano.append(f'              <staffDef n="{i}" lines="5"{_clef_attrs(clef)}{close}')
        return (
            '            <staffGrp symbol="brace" bar.thru="true">\n'
            + "\n".join(piano)
            + '\n            </staffGrp>'
        )
    defs: list[str] = []
    for i, (clef, label) in enumerate(zip(clefs, labels, strict=True), start=1):
        defs.append(
            f'              <staffDef n="{i}" lines="5"{_clef_attrs(clef)}>{sign}\n'
            f'                <label>{escape(label)}</label>\n'
            f'              </staffDef>'
        )
    return (
        '            <staffGrp symbol="bracket" bar.thru="false">\n'
        + "\n".join(defs)
        + "\n            </staffGrp>"
    )


_NOTE_GLYPH = {1: "\U0001D15D", 2: "\U0001D15E", 4: "\U0001D15F", 8: "\U0001D160", 16: "\U0001D161", 32: "\U0001D162"}


def _tempo_xml(tempo: tuple[str, tuple[int, int, int] | None]) -> str:
    """The `tempo:` header over the first bar: its words, and when a
    metronome value is given, the beat as a note glyph with its count per
    minute — also encoded as @mm / @mm.unit / @mm.dots."""
    words, mm = tempo
    attrs = ""
    text = escape(words)
    if mm is not None:
        unit, dots, per_minute = mm
        attrs = f' mm="{per_minute}" mm.unit="{unit}"' + (f' mm.dots="{dots}"' if dots else "")
        beat = _NOTE_GLYPH[unit] + "." * dots
        text = f"{text} {beat} = {per_minute}".strip()
    return f'<tempo xml:id="tempo-1" staff="1" tstamp="1" place="above"{attrs}>{text}</tempo>'


def _mei_document(
    parsed: _Parsed, laid: list[_LaidOutVariant], keysig: str, n_staves: int,
    staff_clefs: list[str], staff_labels: list[str],
    meter_changes: list[tuple[int, int, int, str | None]] | None = None,
    key_changes: list[tuple[int, str]] | None = None,
    piano_from: int | None = None,
) -> str:
    count, unit = parsed.meter
    restate_meter = {no: (c, u, s) for no, c, u, s in (meter_changes or [])}
    restate_key = dict(key_changes or [])
    mensur_now = parsed.mensur
    sections: list[str] = []
    for vi, lv in enumerate(laid):
        measures: list[str] = []
        parts_at = {idx: (k, heading) for k, (idx, heading) in enumerate(lv.parts)}
        ending_at = {first: (no, is_open) for first, _last, no, is_open in lv.endings}
        ending_ends = {last for _first, last, _no, _open in lv.endings}
        for m, by_staff in enumerate(lv.measures):
            no = lv.variant.first_measure + m
            # its number as engraved and its id: a cut bar's pieces share the bar's (0.18.0)
            shown, ident = lv.labels[m] if lv.labels else (no, str(no))
            last_of_variant = m == len(lv.measures) - 1
            if m in lv.rights:
                right = f' right="{lv.rights[m]}"'
            else:
                # Without a meter (0.12.0) a bar is only where the music may
                # break: its barline is not drawn.
                right = (
                    ' right="end"' if last_of_variant and vi == len(laid) - 1
                    else ' right="dbl"' if last_of_variant
                    else ' right="invis"' if parsed.free else ""
                )
            left = f' left="{lv.lefts[m]}"' if m in lv.lefts else ""
            above: list[str] = []
            if vi == 0 and m == 0 and parsed.tempo is not None:
                above.append(_tempo_xml(parsed.tempo))
            if m == 0 and lv.caption:
                above.append(
                    f'<dir xml:id="v{vi + 1}-caption" staff="1" tstamp="1" '
                    f'place="above">{escape(lv.caption)}</dir>'
                )
            # A part (0.7.0) begins a new system under its heading.
            before = ""
            if m in parts_at:
                k, heading = parts_at[m]
                if k > 0:
                    before += "            <sb/>\n"
                if heading:
                    above.append(
                        f'<dir xml:id="v{vi + 1}-part{k + 1}" staff="1" tstamp="1" '
                        f'place="above">{escape(heading)}</dir>'
                    )
            controls = "".join(f"\n              {c}" for c in above + lv.controls[m])
            # A bar in another key, meter or clef than the bar before it restates it.
            clefs_here = lv.clefs.get(m)
            if no in restate_key or no in restate_meter or clefs_here:
                meter_here = restate_meter.get(no)
                before += _scoredef_xml(
                    restate_key.get(no), meter_here, n_staves, mensur_now is not None, clefs_here,
                )
                if meter_here is not None:
                    mensur_now = meter_here[2]
            # An ending (0.9.0) holds its measures; the last of a passage is
            # drawn open.
            if m in ending_at:
                ending_no, is_open = ending_at[m]
                before += (
                    f'            <ending xml:id="ending-m{ident}" n="{ending_no}" label="{ending_no}."'
                    + (' lendsym="none"' if is_open else "") + ">\n"
                )
            # Measure 0 is the upbeat: shorter than the signature says; so is
            # each piece of a bar cut by a barline or key change inside it.
            metcon = ' metcon="false"' if no == 0 or lv.bars[m].cut else ""
            measures.append(
                before
                + f'            <measure n="{shown}" xml:id="m{ident}"{metcon}{left}{right}>\n'
                + "\n".join(_staff_xml(s, by_staff.get(s, []), parsed.free) for s in range(1, n_staves + 1))
                + controls
                + "\n            </measure>"
                + ("\n            </ending>" if m in ending_ends else "")
            )
        sections.append(
            f'          <section xml:id="variant-{vi + 1}">\n'
            + "\n".join(measures)
            + "\n          </section>"
        )
    body = "\n".join(sections)
    title = escape(parsed.title or "Harmonic model")
    # No meter (0.12.0): no signature to write or to read a beat from, and
    # no bar numbers — the bars are the music's own cuts, not counted time.
    meter_attrs = (
        ' mnum.visible="false"' if parsed.free
        else f' meter.count="{count}" meter.unit="{unit}"' + (' meter.form="invis"' if parsed.mensur else "")
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<mei xmlns="http://www.music-encoding.org/ns/mei" meiversion="4.0.1">
  <meiHead>
    <fileDesc>
      <titleStmt>
        <title>{title}</title>
      </titleStmt>
      <pubStmt/>
    </fileDesc>
    <encodingDesc>
      <appInfo>
        <application xml:id="gradus-text2music" version="0.15.0">
          <name>Gradus text2music</name>
        </application>
      </appInfo>
    </encodingDesc>
    <workList>
      <work>
        <titleStmt>
          <title>{title}</title>
        </titleStmt>
      </work>
    </workList>
  </meiHead>
  <music>
    <body>
      <mdiv>
        <score>
          <scoreDef keysig="{keysig}"{meter_attrs}>
{_staff_defs(parsed.layout, staff_clefs, staff_labels, parsed.mensur, piano_from)}
          </scoreDef>
{body}
        </score>
      </mdiv>
    </body>
  </music>
</mei>
"""
