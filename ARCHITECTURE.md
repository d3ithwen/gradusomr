# gradusomr — architecture

A self-trained model that does what the Gradus `omr` skill does: a printed
score (PDF or page images) becomes a text2music **work file**, one
`## n (bars a-b)` block per system, ready for `gradusomr.omr check / assemble /
compare`. The skill has Claude read the systems; here a trained network
(**Lector**) reads them, and everything that is not reading stays
deterministic code — most of it Gradus's own.

## The pipeline, stage by stage (mirrors the skill's steps)

| Skill step | Here | Learned? |
|---|---|---|
| 1. Render: pages → systems → staves → barlines | Gradus's own staff and barline detection (`gradusomr.omr.layout`); systems fitted to the score's staff pattern (`layout_fit.py`); a scan cleaned first (`scan.py`; `collection` decides from sample pages, `--clean` forces it) | no |
| 2. Header: clefs, signature, meter | read by Lector at each system's start (`clef.*`, `key.*`, `time.*`), written by `decode.work_file` | reading yes, writing no |
| 3. Read, system by system | **Lector**, per staff, in windows of whole bars | **yes** |
| 3. check after every system | bar count per window held against the layout; a disagreeing window is re-read bar by bar | no |
| 4. Second look | `gradusomr.omr check` (structure, carried accidentals, LOOK AGAIN) on the work file | no |
| 5. Write | `decode.work_file` → `gradusomr.omr assemble` | no |
| 6. Verify against a reference | `gradusomr.omr compare` (`gradusomr.evaluate` does this for held-out pieces) | no |

## Why read GLYPHS, not pitches

Lector's vocabulary (`gradusomr/vocab.py`) is what the staff *prints*: a note
is its staff position (`n.<pos>`, 0 = bottom line), the accidental printed in
front of it (`acc.*`) or above it as ficta (`fic.*`), its value (`d.*`,
`dot`), tie/fermata/triplet marks, the syllable under it (`ly c.M c.e c.n
ly.-`) and, from v3, the figured bass under or over it (`fb f.6 f./ f.4`).
Turning positions into pitches is `gradusomr/decode.py`:

- clef → bottom-line pitch (treble-8 sounds an octave low),
- key signature on the letters,
- a printed accidental holds for that line or space to the barline and
  across a tie — and is written on every note it affects (text2music never
  carries one),
- ficta stays editorial (`f(#)4`) and does not carry,
- a tie makes the next note a hold `-` (no syllable),
- a whole-bar rest takes the length the other voices fill.

The skill's own lessons are about exactly this: lesson 1 (a carried sharp
lost) and lesson 3 (a bass-clef note read a line low) are, here, deterministic
code and a position read against the staff lines. The network never has to
learn a music rule; it only has to see.

## Lector (the one learned model)

```
staff window, 224 px tall (a staff space = 12 px; 5 spaces above, 9.7 below)
  → residual CNN, stride 32 × 8          → 7 × W/8 cells, 256 ch
  → + 2-D positions, 2 transformer encoder layers (d 384)
  → 6-layer transformer decoder, autoregressive → tokens
  aux: CTC head on the columns (one symbol per printed event)
```

24.5 M parameters; fp16 on the RTX 2080 Ti. v1 and v2 read 192 px (7 spaces
below, 6 rows of cells); v3 reads 224 px, so a stack of figures under a low
bass note is in view. A checkpoint keeps its height (`LectorConfig.height`)
and inference cuts the windows it was trained on. The CTC head is a training aid
(it ties columns to left-to-right event order, so the attention decoder
neither skips nor repeats a bar) and a spare opinion at inference.

A **window** is one staff over bars a..b, cut at the layout's barlines (from
the staff's start when a = 0, so clef and signature are in view). Training
mixes 1-4-bar windows and whole staves and jitters every edge and the scale
by about what layout detection gets wrong, so the reader works line by line
and bar by bar. Inference reads windows up to 1500 px wide and re-reads,
bar by bar, any window whose barline count disagrees with the layout (a
window of one bar only where it read more than one: one that read none ends
at its window's barline); a re-read is held to exactly one closing barline
(constrained greedy: no end before it, the end right after it).

Decoding keeps every voice on the barlines, because text2music lays its
barlines by the meter: every bar takes the meter's length; an overlong bar
first shortens, in a piano's voices, a rest that was read too long (a song
accompaniment's eighth rest read as a quarter), then loses its last events, and a short one gets a
rest (triplet rests for a triplet remainder), each with a warning in the work
file's log. A whole-bar rest read among a voice's notes is left out. Two key
signatures read at one place (cancelling naturals, then the new key) are one
change: the later one. A misread value
therefore costs one bar, not the rest of the voice — and `||` and repeat
signs, which text2music places strictly, still fall on a barline. The length
changes only at a time sign Lector reads (to what most voice-bars fill up to
the next sign) or where three bars in a row agree on a new length in every
voice (a sign it missed); either is written as an inline `meter:` at that
barline. All voices agreeing on ONE odd bar is not enough: a homophonic bar is
easily misread alike in every voice (two SEILS pieces failed that way).

A system has the bars most of its voices read (a tie keeps the longer), and
the collection numbers bars the same way (`decode.bar_count`). Barlines run
through a system, so a voice with a bar more read a barline that is not
there: Donemus's watermark crosses the lowest staff of a page's last system,
and Lector took its diagonal for a barline three times in the Amour mass.
That barline is dropped where the two bars it parts best make one: closest
to the bar's length together, preferring a short bar before it, since a
barline after a full bar is a real one. Until 2026-11-08 the longest voice
won, and every other voice got an empty bar. That put the whole system a bar
out against the print, and a correction of the one voice that was right then
misaligned the rest of the piece. SEILS rescores the same (99.39%), and Le
Jeune reads the same.

Why one network and not several: the reading problem here is one staff of
monophonic vocal music at a time; the decomposition that matters — layout,
reading, music logic, checking — is already a pipeline, and only the reading
needs learning. Lyrics are read by the same decoder because a syllable
belongs to the note above it: emitting it right after the note is the
alignment, for free. (A second network would make sense for a learned layout
on bad scans; see "Next".)

## Training data: Gradus's corpora, engraved many ways

`gradusomr/corpus/fetch.py` fetches the corpora Gradus ingests, from the
pinned sources in `gradus/server/datasets/*.json`: JRP (1380 kern),
CRIM (328 MEI), Palestrina (1297 kern, music21). **SEILS (30 madrigals) is
held out**: it contains Marenzio's *Mentre l'aura spirò*, the skill's blind
test piece.

`gradusomr/render/` turns each piece into editions (`engrave.py`): clefs
refitted per voice (modern G2 / treble-8 / F4, or original C clefs),
transposition (Donemus prints Marenzio a fourth low), Mensurstriche, dashed
barlines, voice labels, lyrics kept/dropped, four SMuFL fonts, seven text
faces, line weights, spacing, page widths. Textless voices get an underlay
from CRIM's syllable streams (`corpus/lyrics.py`), laid as an editor lays
words: whole words between two rests, a syllable on a phrase's first note
and on every note that repeats the one before, melismas only over changing
notes, an extender line after a word's last syllable before one (v6; till
then a random share of the notes, words running over rests). A third of them
get words in the song languages from v6 (`build_song_bank`: the Lieder
corpus's, and Italian verse from `corpus/texts`). Procedural scores
(`corpus/synth.py`) add what the corpora print too rarely: every key to six
accidentals, compound meters, sixteenths, triplets, chromatic alterations
under the carry rule, cautionary and editorial accidentals, chords.

Verovio engraves; `svglabels.py` reads the labels back out of its SVG (each
glyph carries its MEI id), so the label is the print by construction: staff
position from the notehead's y against the staff lines, accidental from a
non-empty `accid` group, value/ties/fermata/syllable from the MEI behind the
id. resvg rasterizes. Shards (`build.py`) store system images + per-(staff,
bar) token cells; cells the vocabulary cannot say (two voices on one staff,
tremolos) are masked, never mislabelled (0.1 %).

Training (`train.py`) adds scan-like augmentation per window: ink weight,
blur, paper texture, noise, binarization, JPEG, small rotation. From v6 also a
worn plate (`wear`) and a coarse black-and-white scan (`coarse`).

**Verified chain:** the gold labels of a Marenzio rendering, decoded to a work
file, give `compare` = 1028 / 1028 notes exact and every syllable aligned,
with `check` clean. Whatever Lector reads right comes out right.

## Figured bass (2026-11-09)

Lector v3 reads basso continuo figures. Gradus already takes them
(text2music 0.8.0: `c3/2{6}`, `{6/4}` a stack, `{7 6}` in succession, `{#}`,
`{b7}`, `{6+}`, `-{6}` on a hold) and writes them to MEI as `<harm><fb>`;
only the reading was missing.

- **Tokens.** A figure column follows its note (and the note's syllable):
  `fb`, then the printed glyphs row by row, top to bottom, `f./` between
  rows: digits `f.0`..`f.9`, `f.s f.f f.n` for a sharp, flat or natural where
  it is printed (before or after the number), `f.+` for a plus or the stroke
  through a raised figure. Two columns under one note are two `fb`s, left to
  right. 16 tokens, appended to v2's vocabulary so every old id is kept.
- **Decoding** writes the column as text2music does (`#6/4`; an accidental
  after its number goes before it; a plus alone is a raised third, `#`),
  after the value: `b2/2{6/4 5/3}`, `[g2 d3]/4{n}`, `-/2{4}`. A figure under a
  rest has no note to stand on and is dropped with a warning.
- **Training pages.** No corpus Gradus ingests is figured, so figures are
  drawn (`corpus/figures.py`): the stacks continuo parts use most (6, 6/4, 7,
  a raised third, 4 3 and 7 6 in succession, 6/4/2...), on a share of each
  bass's notes, in one style per edition: below the staff (75 %) or above,
  text or figure-font digits, a raised figure as `6+`, a slashed digit or `♯6`,
  sometimes an accidental after its number. Procedural scores place a second
  column at its beat; corpus pieces get one column per note. A figured staff
  loses its words 70 % of the time, as a continuo part has none.
- **Engraving.** Verovio sets a figure's sharp, flat, natural and slashed
  digits in the music font, which its SVG only embeds as woff2 in CSS; resvg
  reads no CSS fonts, so they printed as empty boxes. The music fonts are now
  unpacked once for resvg (`engrave.music_font_files`). Lyric elisions (‿),
  set in the same font, now print as the glyph too: unfigured pages differ
  from before only there. Verovio's figures are large (rows 2.2 spaces
  apart), so each edition scales its columns by 0.6-1.0 about the row
  nearest the staff (`tighten_figures`), before the labels are read.
- **Labels.** A column is drawn in the measure, not in the staff, and
  centred on its note: `svglabels` reads its glyphs off the SVG text and puts
  it after the last event starting left of it. A column outside the window
  (above the staff Verovio lifts figures over the stems; about half of those
  land more than 4.4 spaces up) masks its cell rather than teach the reader
  to see what it cannot.
- **Window.** 7 spaces below the staff left 40 % of two-row stacks and 86 %
  of three-row stacks out of view; 9.7 keeps nearly all. The row embedding
  had room for 8 rows, and the staff keeps its rows, so v2's weights carry
  over (`train --init` grows the token embedding, `load_grown`). Systems are
  cut 10 spaces below their lowest staff for reading (`layout_fit`), shard
  crops 10.5.
- **Gradus's checks.** `scripts.omr.work` used to split a voice line on
  spaces, so `{6/4 5/3}` became two tokens it did not understand. Gradus
  keeps a column whole since PR #12 (merged into `dev` 2026-11-09), and the
  `_` joining gradusomr did meanwhile (`decode.checkable`) is gone: the
  checks need Gradus at `dev` 586e4fa or later.
- **A continuo part's accidentals.** Printed over the staff (Knüpfer, A-R),
  a figure's sharp or natural looks like editorial ficta, and v3 read 26 of
  them as ficta, alone or beside the figure: `a(#)2{#}`, an A sharp under an
  A. On a voice figured in a fifth of its bars (at least 3) an accidental over
  a note is a figure (`decode.ficta_to_figures`): it becomes the note's first
  column, or goes if that figure was read too. A part without figures keeps
  its ficta.
- **Built and trained.** Shards v3: 7923 pieces (corpus variant 3 + 5000
  fresh synth scores), 70 % figured, 70673 systems; 2.7 % of cells masked
  (figures above the staff out of the window). lector-v3: 30000 steps from
  v2 on v1 + v2 + v3, 3 h 23 min; best.pt = step 24000.
- **Measured** on SEILS (held out), the same pages and code for both runs:
  plain, v3 99.57 % of 23460 notes exact, v2 99.39 %. With figures drawn on
  every piece's bass (`evaluate --figures 1`; a column counts when its whole
  text is right, in order within its bar, in systems whose bars the layout
  found as printed): figures 1847 of 1872 (recall 98.7 %, precision 98.9 %),
  notes 99.40 % (one system of Marenzio read a bar out on the figured layout).
- **Real prints** (the user's, 2026-11-09), figures checked by eye:

  | Print | Figures | Printed | Read | Right |
  |---|---|---|---|---|
  | Knüpfer, *Ade, du Tausendschatz* (A-R 1999), all 53 bars | text digits above the B.c. | 97 | 98 | 94 |
  | Knüpfer, *Meer, Erd'* (A-R 1999), 10 systems | the same | 36 | 33 | 32 |
  | Hammerschmidt, motet p. 22 (scan of a modern edition) | bold, below | 33 | 33 | 31 |

  Before the continuo rule *Ade* read 79 of 97. What is left: a lone sharp
  printed between notes (the second half of a held note) is missed; `♯ 4`
  under a whole note reads `4 4`; a slashed 6 now and then as 6, a flat over
  a 7 as 7. Both Knüpfer prints need cleaning (pages skewed 0.3°), the
  Hammerschmidt scan straightening (staff lines bowed by up to 20 px).

## Piano (2026-11-10/11: Lector v4)

Lector v4 reads a grand staff with the same model: one staff at a
time, as before, but a staff may now print two or three voices at once
(stems up and down) and chords. Gradus takes piano already (text2music
`staves: piano`, voices `RH RH2 … LH LH2 …`); only the reading was missing.

- **Tokens.** A bar reads voice by voice, joined by `lay`: stems up first,
  then voices without stems, then stems down (the order a pianist names
  them, highest first). `sp d.V [dot] [tup3]` is the stretch a voice is
  silent without a printed rest (MEI's invisible space). A note under an
  8va/8vb line carries `o.8va`/`o.8vb` after it; its position is where it
  is printed. A clef change belongs to the staff and is read in the first
  voice. Four tokens (`lay sp o.8va o.8vb`), appended to v3's vocabulary.
  Two label changes from v4 on, for every new shard: a rest in a triplet
  carries `tup3`, and a clef, key or time sign printed after the bar's last
  note (a courtesy sign at a line's end) is read last, after every voice
  (before, first). The old shards keep the old order.
- **Training pages.** Two sources (a third for v6), engraved through `engrave(piano=True)`
  (no words but a song's, no figures, DCML's harmony labels removed, the brace labelled
  now and then, barlines through the system 90 % of the time):
  - `piano`: procedural grand-staff scores (`corpus/piano.py`): melody,
    thirds and sixths, block chords, octaves, runs, arpeggios and triplets
    over Alberti, broken-chord, oom-pah, octave and walking basses; a second
    voice that enters late or stops early; 8va/8vb lines; the bass in the
    treble clef; every key to seven accidentals, simple and compound meters, ties over
    the barline, graces, whole-bar rests, repeats, a key change; and what a
    reader must look past (dynamics, hairpins, slurs, pedal, fingering,
    ornaments, arpeggio signs, a tempo word). Shard `p1`: 6000 scores.
    For v6 (`docs/lector-v6.md`, items 1–4 and 8): slurs in every voice of
    both hands, across barlines, often from or to a dotted note, and phrase
    slurs of two to four bars on the melody; ties in every voice, within the
    bar and over it; staccato beside augmentation dots; hairpins over or
    under the notes. A song's accompaniment textures: chords off the beat
    (r8 c4 c4 c8, r4 c4 c4, r8 c8 c8 per beat of 6/8), repeated eighth chords,
    a melody of repeated notes over a chord voice, close chords with a second
    in them, the bass on the beat with rests, a held bass under a rest and a
    tenor note slurred to it. 30 % of the pages are drawn like a song's
    accompaniment (its textures and meters).
  - `song` (v6): the same grand staff under a voice (`song_mei`), the voice
    resting through the prelude, an interlude now and then and the postlude,
    entering after a rest, its phrase ends held, the right hand doubling it in
    unison or an octave above in a share of its phrases. The words are laid
    under the voice when engraved (`underlay`, staff 1 only, syllables spread
    evenly, so melismas are short), each melisma slurred most of the time;
    half the editions flag a note sung on its own syllable and beam only a
    melisma's notes (`syllable_flags`, the old vocal engraving).
  - `lieder` (v6): the OpenScore Lieder Corpus (1,448 songs, CC0; 14 more held
    out as `lieder_test`), the piano found as the staff group of the two lowest
    staves (`piano_group`), its own words kept (`own_words`): one verse or
    several, now and then a second language under the only one. The label
    reads the top line.
  - A share of the editions (12 %, every source) prints quarter rests in
    the old form (`old_rests`: SMuFL restQuarterOld, U+E4F2, by `glyph.num`).
  - `mozart`: the DCML Annotated Mozart Sonatas as Gradus keeps them
    (MusicXML through Verovio's import), 48 movements, 8 engravings each
    (shard `mozart`). Five are held out for evaluation (`mozart_test`:
    K282-1, K331-3, K457-1, K545-1, K570-2). CC BY-NC-SA.
- **Labels.** `svglabels` walks each layer of the staff in the bar (an empty
  one left out). A measure with a note drawn on the other
  staff (cross-staff) is masked, as is one with a notehead more than 4.5
  spaces over the top line (outside the window, `POS_WINDOW_MAX`).
  Verovio 6.4.1 draws a double sharp as E269 (E265 is its triple sharp), so
  that glyph reads `acc.ss`; the generator prints double sharps as `x`.
- **Decoding** (`decode.piano_work_file`). Each staff gets as many voices as
  it prints at once anywhere (at most 3, text2music's limit), each written
  in every system block; a voice silent in a bar rests there (text2music
  hides a rest under another voice of its staff). The clef and signature
  are the staff's: read in its first voice, they hold for every voice from
  the onset where they stand. text2music changes them only at a barline, so
  a change read inside a bar is said at the next one, and a clef waits while
  the bar begins with a hold. A printed accidental holds to the barline on
  its line or space in every voice of the staff, so the notes are spelled in
  the order they sound, all voices together. text2music holds no tie over a
  repeat sign or double bar, or into a bar that changes the key or meter at
  its barline; there the note is written again. A repeat that opens is
  written `| |:` (Gradus's checks take `|:` alone for no barline).
  text2music has no 64th note: one is written as a 32nd, the time taken from
  the nearest note that can give it, and a run of 64ths that no note can make
  room for goes as pairs of 64ths written as one 32nd (one note lost, with a
  warning).
- **Which staff a voice sits on is text2music's guess.** `staves: piano` has
  no way to say it: text2music lays each voice on the treble or bass staff
  by its median register (a silent voice counting as middle C), so a left
  hand that plays around middle C (K545's Alberti bass) can share the treble
  staff with the right hand. Two guards: a second or third voice that never
  sounds in the piece is left out, and when text2music refuses the piece
  because two voices of one staff name different clefs at one barline (after
  a misread clef), `infer.piano_text` writes it again without clef changes.
  text2music's pitches are absolute, so the notes stay the same; only the
  drawing loses its clef changes. The real fix is in Gradus: let a piano
  voice name its staff (RH/LH).
- **Training** (`train --mix piano=0.45 mozart=0.2`): windows are drawn so
  each named source gets its share, the others share the rest by their
  number of systems; validation draws its windows the same way and reports
  the music SER per source. The CTC head expects one symbol per printed
  event left to right; on a piano staff that is the first voice only (the
  others follow in the tokens, not on the page) and the first notehead of a
  chord (`dataset.ctc_keep`). v4 starts from v3's weights.
- **Reading** (`infer --piano`): two staves per system; windows at most
  1100 px wide instead of 1500, since a piano bar holds more tokens (a
  training window holds at most 448).
- **Staves** (`layout_fit.find_staves`). Gradus's layout refuses a group of
  more than five line-like rows ("6 line(s) ... not a five-line staff"),
  and on a piano page the long flat beams of an Alberti bass or a row of
  ledger lines join the staff that way: K545 lost staves on four of its
  five pages, and grouping by count then paired a treble staff with the
  next system's. From such a group the five evenly spaced rows that ink the
  page widest are taken. `evaluate --piano` lays out the pages as `infer`
  does (`layout_fit`, staves fitted to the grand staff's pattern), not with
  Gradus's grouping as the SEILS figures. Gradus's barlines still take a stem
  through a whole staff for a barline now and then (a 3-bar system found
  with 4 or 5 bars): that only moves where a reading window is cut.
- **Scoring** (`notematch`, `evaluate --piano`). Gradus's `compare` pairs
  voices, and a reading may split them differently from the edition (which
  notes are RH2, where a voice pauses). So every note of the whole score
  counts: notes come from Verovio's timemap with their measure, the measures
  of reading and source are aligned in order (dynamic programming), and a
  note is right by its offset in its measure and its MIDI pitch, `exact`
  also by its length. Grace notes, arpeggio signs (they roll the onsets),
  repeats and MusicXML's `<expansion>` (they double the notes) are removed
  first. Verovio 6.4.1 crashes on a timemap with an unpaired repeat or an
  id that points at a removed note, so those are cleaned too.
- **Upper bound** (gold labels through the whole chain: tokens → work file →
  text2music → notes against the source): procedural scores 0-59, 99.2 %
  exact (the rest are in masked cells; 0-19 alone 100 %); ten Mozart
  training movements, all compile, 95.9-99.9 % each, about 98 % in all; the
  five held-out movements 98.1 % (6942 / 7077), K545-1 99.9 %. What is lost:
  64ths, a mid-bar clef read in a later voice (placed by that voice's
  onset), and the masked cells.
- **A misread bar must still compile.** text2music refuses a whole piece for
  one bar that does not fill its meter, and its shortest value is a 32nd. So
  `fit_bar` cuts a voice's bar back until what is missing is a length rests
  can say (two triplet 16ths and a plain 32nd leave 1/24 of a quarter, which
  none can), `rest_values` has a 32nd rest, and where the voice-bars of a
  section are split evenly between two lengths the time sign decides. Before
  these, four of the five held-out movements read by the smoke model were
  refused outright. The vocal path decodes v3's SEILS readings exactly as
  before (23358 / 23460).
- **Smoke-tested** (2026-11-10, nothing trained for real): `smoke-v4`, 300
  steps from v3 on v1 + v2 + v3 + a small fresh piano shard (`smoke_p4`:
  200 procedural scores, 8 Mozart movements x 2), mix as planned. Grown
  vocabulary 257 → 261 ids, every old id kept; validation music SER on the
  piano windows 16.6 % at step 150, 10.7 % at step 300, the old sources at
  0.1-1.8 %; about 22 windows/s at step 200, as v3 at the same point. End to
  end on the five held-out movements (`evaluate --piano`): all compile,
  **70.0 % of 7077 notes exact** (recall 72.4 %, precision 74.6 %), K545-1
  93.3 %, K282-1 51 %. `infer --piano --clean` on
  a real plate engraving (Prinsessan Eugénie's *Sorgmarsch*, Levande
  Musikarv, pp. 3-4): 6 systems, 28 bars found, key, meter, double bar and
  most of the left hand read sensibly.
- **Built and trained** (2026-11-11, `chain`): shards `p1` (6000 procedural
  scores, 14 min) and `mozart` (48 movements x 8, 4 min); lector-v4 30000
  steps from v3 on v1 + v2 + v3 + p1 + mozart, mix piano 45 % / Mozart 20 %,
  about 4 h 20 min of training. The Claude desktop app updated itself at
  step 6800 and ended the run with everything it had started; it resumed
  from step 6000, started through Explorer this time (`chain.cmd`). best.pt =
  step 27000: validation music SER 0.37 % (piano windows 0.34 %, the old
  sources 0-0.9 %), 93.2 % of windows exact.
- **Measured.** The five held-out Mozart movements, two engravings each
  (`evaluate --piano --variants 2`), every system found, all compile:
  **93.0 % of 14154 notes exact** (recall 93.8 %, precision 93.8 %;
  the upper bound with gold labels 98.1 %).

  | Movement | v4, engraving 1 / 2 | gold labels |
  |---|---|---|
  | K331-3 | 98.4 / 98.5 % | 99.9 % |
  | K545-1 | 94.7 / 96.8 % | 99.9 % |
  | K570-2 | 92.9 / 92.2 % | 97.6 % |
  | K282-1 | 90.9 / 90.3 % | 97.1 % |
  | K457-1 | 90.0 / 88.4 % | 96.6 % |

  SEILS, the vocal test, is not worse for it: 99.59 % (23363 / 23460), v3
  99.57 %; Marenzio 1028 / 1028, 20 pieces 100 %. No real piano print has
  been scored yet (there is no reference for the *Sorgmarsch*).
- **Known limits.** An upbeat is written as a whole bar (its notes on the
  downbeat, a rest after them): text2music has `pickup:`, the decoder (vocal
  too) does not write it yet. Cross-staff notes are not read (their bars are
  masked in training). The old shards read a courtesy sign first, the new
  ones last. Validation holds about 2 % of the systems by piece hash, so the
  Mozart group may have only one movement there or none; the held-out five
  are the measure.

## Measures

- `train.py` evaluates greedy decoding of 600 fixed validation windows
  (pieces held out by hash): SER, music SER (non-lyric tokens), lyric CER,
  exact-window rate. `best.pt` = lowest music SER.
- `evaluate.py` runs the whole pipeline on held-out pieces from page images
  (layout detection on pixels, no SVG geometry) and scores with Gradus's
  `compare`: the skill's "exact N of M notes".

| Checkpoint | Val windows exact | Marenzio end to end (held out) |
|---|---|---|
| gold labels (upper bound of the chain) | — | 1028 / 1028 |
| lector-v1, step 3000 (17 min) | 52 % | 598 / 1028 (58 %), 0 structure problems |
| lector-v1, best.pt (step 39000 of 40000) | 92.3 % | 969 / 1028; all 30 SEILS: 97.0 % (22764 / 23460), 2 pieces 100 % |
| lector-v2, best.pt (step 24000 of 40000; v1 + underlay + synth) | 93.8 % | **1028 / 1028**; all 30 SEILS: **99.4 %** (23318 / 23460), 20 pieces 100 %, 0 errors |
| lector-v3, best.pt (step 24000 of 30000 from v2; + figured shards, 224 px) | 94.0 % | **1028 / 1028**; all 30 SEILS: **99.57 %** (23358 / 23460), 20 pieces 100 %, 0 errors; v2 on the same pages and code 99.39 % |
| lector-v4, best.pt (step 27000 of 30000 from v3; + piano shards) | 93.2 % | **1028 / 1028**; all 30 SEILS: **99.59 %** (23363 / 23460), 20 pieces 100 %, 0 errors; held-out Mozart (piano, `notematch`): 93.0 % of 14154 notes |
| lector-v5, best.pt (step 15000 of 15000 from v4; + v5 shards, figures inside held notes) | 91.5 % | **1028 / 1028**; all 30 SEILS: **99.60 %** (23367 / 23460), 18 pieces 100 %, 0 errors; held-out Mozart: 85.3 % of 14154 notes, one of the ten engravings not compiling (a misread repeat barline); in the nine that do 93.66 %, v4 93.06 % |
| lector-v6, best.pt (step 30000 of 30000 from v5; + songs) | 89.0 % | **1028 / 1028**; all 30 SEILS: **99.66 %** (23380 / 23460), 21 pieces 100 %, 0 errors; v5 on the same pages and code 98.99 % |
| lector-v6.1, best.pt (8000 more steps, triplets labelled as printed) | 86.0 % | **1028 / 1028**; all 30 SEILS: **99.65 %** (23378 / 23460), 22 pieces 100 %, 0 errors; piano and songs: [docs/lector-v6.md](docs/lector-v6.md), "Results" |

SEILS figures: pages engraved at ~300-dpi scale (20 px per staff space),
plain barlines, layout detected on the pixels; every piece counts, a work file
that does not compile as 0 exact. Validation-window rates are on each run's
own validation set (v2's includes the underlay shards), so compare the
end-to-end column.

Training and evaluation share 16 GB of RAM: run evaluations on the GPU
between runs, not on the CPU beside a training run and a shard build (that
starved the trainer's host allocations once).

## Real prints (2026-11-08)

Three PDFs from the user's library, read by lector-v2 (never trained on a
real page):

| Print | What it tests | Result |
|---|---|---|
| Donemus *Il Lauro Secco* no. 7, Luzzaschi *Se'l lauro è sempre verde* (digital, 150-dpi page images, transposed a fourth, watermark) | the skill's blind-test edition; reference = SEILS (held out) | **895 / 896 notes exact (99.9 %)**, check clean |
| DDT XXIV/XXV, Hassler *Ad Dominum cum tribularer* (scan, grey ink, bowed pages, C clefs) | an old plate engraving, scanned | 11 systems, 67 bars, check clean (structure and carried accidentals); no reference to count against — spot checks right (the chromatic subject and its answer) |
| Levande Musikarv, Eugénie *Sorgmarsch* (piano) | out of scope | does not compile: two voices per staff, chords, tremolos are not in Lector's vocabulary |

What it took, all outside the network:

- **A staff the layout cannot see.** Gradus's `layout.py` drops a staff whose
  lines a watermark breaks (Lauro, p. 35) or that picks up a sixth line, then
  groups by count (every later system shifts by a staff) or by connection (a
  system with broken barlines splits). `layout_fit.py` keeps Gradus's staff and
  barline detection and fits each page's staves to the score's staff pattern
  instead (dynamic programming; the pattern stretches ±15 % as engravers space
  systems differently; an empty slot where five lines are printed is cheap, a
  phantom one dear, so "first staff missing" and "last staff missing" are told
  apart even in an evenly spaced pattern). The put-back staff is snapped to its
  printed lines and Lector reads it like any other.
- **A scan.** `layout.py` wants ink below grey 128 and a staff line inked over
  40 % of one pixel row. The DDT scan has grey ink (~110 on 223 paper) and
  pages bowed by up to 22 px. `scan.py` flattens the paper, binarizes (Otsu),
  removes the dark book edge, deskews, and dewarps (line drift measured strip
  by strip from the staff lines, the page resampled straight). A staff whose
  lines seem to run into the margin is held to its system's extent, or the
  system's opening line passes for a barline.
- **Decoding.** A natural cancelling the bar's sharp is written (`dn4`, as
  Gradus's `check` asks); a note crossing the barline (a final long in a breve
  bar) is held to it instead of dropped; a chord head read twice is one.

These are Gradus-side limitations worth fixing in Gradus itself (proposed, not
done): grey-ink and bowed scans, staves dropped under a watermark, grouping by
count after a dropped staff.

## A whole print: one collection (2026-11-08)

`collection.py` takes a print of several pieces (a mass, a book of madrigals)
to ONE Gradus collection, proposing the split for the user to review first:

1. **Systems across the whole print.** Gradus's systems by connection, then
   groups joined again where only their barlines line up. A double choir is
   bracketed and barred choir by choir, so connection gives two groups of 4
   where the print has one system of 8. Its bars line up (only the barlines
   inside the system count, and one group may miss a barline hidden under a
   note); two systems' bars almost never do. Song systems are the exception:
   a group that ends on a piano under a voice (the piano barred apart from
   the voice) is a whole system, because a piano closes its system. A page
   without staves is front or back matter.
2. **Segments by staff count.** A mass changes scoring inside a movement
   (*Pleni à 6*, *Benedictus à 4*, *Agnus Dei à 12* in a mass *à 8*). Each
   run of one staff count is laid out by `layout_fit` with that count, then
   read.
3. **Boundaries, each with its reason.**
   - A new piece starts where the staff count changes, or at a deep indent:
     the first system of a piece carries the voice names in full. A song's
     piano playing alone (its prelude, an interlude, its postlude: two staves
     barred together next to a voice over the piano) is no change of staff
     count; such a system keeps its two staves.
   - A new piece also starts at a shallower indent under a title as tall as
     the print's usual one (three quarters of it), in a print that titles
     two or more of its pieces.
   - A section starts inside its piece at a shallow indent (short names), or
     at a final barline followed by a new time signature.

   Indents are measured against the deepest in the print, so a book whose
   pieces all open alike has one level.
4. **Names from the text.** The first words sung (the first voice with text
   in the first system with any, followed on). When two or more pieces open
   a movement of the Ordinary, the print is a mass:
   - Its movements are named by their choir incipits (*Et in terra* →
     Gloria, *Patrem* → Credo).
   - A section printed with other voices gets the Palestrina datasets' form,
     "Sanctus (Pleni sunt caeli)".
5. **The proposal** is `plan.json`, which the user edits: titles,
   boundaries as `page.system`, `include`. It comes with a page map as a
   table (`pagemap.md`) and as a picture (`pagemap.png`, every page with each
   system outlined in its piece's colour). `build` writes the work files and
   MEI, plus `import/collection.json`, which Gradus's `scripts.omr import`
   files as a WORK (mass) or DATASET (book) collection.

The fitting got 20× faster on the way, with the same placements:
- The staff pattern is judged on 8 pages spread through the print.
- A placement that cannot beat the best so far is pruned before its empty
  slots are scored.
- The five-line comb is vectorized and cached.
- The stretch fit is closed form.

A 45-page segment had taken minutes.

Two decoder fixes came out of the first mass:
- A bar of a breve's length that is read as one plain whole note is a breve,
  usually the final or a tied breve, and is no longer padded with a rest.
- Two syllables under one note are kept as an elision (`e_e`; written
  `e‿e` until 2026-11-17, which set twice as wide), not run together.

**Result.** The test print was the Donemus *Missa Amour au cueur* (Guyot de
Châtelet), 70 pages, à 8 with sections à 6 and à 4 and an *Agnus Dei* à 12.
- The plan found the edition's own division: 8 pieces with the Christe,
  Qui tollis and Crucifixus kept as sections, and front and back matter
  (pp. 1–6, 70) left out.
- The 12-voice *Agnus* is proposed but not included, because text2music takes
  at most 8 voices.
- 7 pieces compiled to MEI with no structure or carry problems.
- The decoder left 439 warnings across the 7 pieces' 461 bars. 240 of them
  are the breve rule at work. The rest (139 "rest added" and smaller kinds)
  are for the proofreading to look at.
- SEILS is unchanged at 23318/23460 notes exact (99.39 %).

**The GUI** (`gradusomr/gui/`) runs the same steps in a window. The review is
the part a CLI did badly: a boundary was a `page.system` string to edit in
JSON.
- `plan` now stores the pages as small images (`pages/pNNN.jpg`) and each
  system's box on its page. So the page map can be drawn again after an edit,
  without the print: in `pagemap.png`, and live in the GUI.
- `recut` re-derives the pieces from a list of start systems, with no new
  reading:
  - A piece keeps what the user set (title, include) for as long as it
    starts where it did.
  - A piece start dropped becomes a section of the piece before; a section
    split off and joined back is the section it was.
  - A piece of two staff counts is refused.
- The server is the standard library's, bound to 127.0.0.1. It answers only
  requests with its own header and Host, so a web page elsewhere cannot drive
  it.
- The long steps run as the same CLI commands, one at a time.
- The Gradus import pipes the MEI over SSH to the pod and runs
  `scripts.omr import` there. The reading stays on this PC; the pod only
  files the scores.

**Every run keeps its output.** `build` writes into
`builds/<date>_<time>/`, never into an earlier build: each piece as
text2music and as MEI, its decoder warnings, a snapshot of the plan, and
`build.json`. `import/` is only the latest build's included MEI, for Gradus.
`plan` ends with a build, so even an unreviewed read leaves text2music and
MEI on this PC.

## A scanned modern edition: Le Jeune's *Mélanges* (2026-11-08)

The second whole print was Henry Expert's *Maîtres musiciens* edition of
Claude Le Jeune's *Mélanges* (1903), premier fascicule. It is a scan
printed to PDF, 71 pages. Its table lists 13 chansons (I–XIII); several
come in two or three *parties*. Read like the Donemus mass, it gave 47
"pieces", and 43 pages "without music". Lector's reading was not the
problem: where it read a system, pitches, triplets and words were mostly
right. Three layout faults were:

1. **The scan was not cleaned.** Its lines tilt by up to 1.3° and bow by
   2–5 px, so no pixel row is inked over 40 %: Gradus's layout found staves
   on 28 of 71 pages. Cleaning (`scan.py`) finds them on all 69 pages of
   music. Cleaning is now chosen by default (`auto_clean`). An engraved PDF
   (drawn staff lines) is never cleaned. A scan is cleaned when 8 sample
   pages show the layout at least 1.1× the staves cleaned (1.2× until
   Stenhammar's sonata, 73 → 86, lost ten systems without a word):
   - Le Jeune: 29 → 90 (cleaned)
   - DDT Hassler: 6 → 59 (cleaned)
   - Donemus Amour: 92 → 92 (read as it is)
   - Donemus Lauro: 59 → 61 (read as it is)
2. **Incipits read as systems.** Each piece and part opens with Expert's
   "Notation originale": the voices' first notes in the original clefs, as
   short staves side by side. The layout took each row for a system of one
   staff, and every 4 → 1 → 4 cut a piece. Now a lone staff above a page's
   systems, in a print of systems of 3 or more, is left out (never read,
   `Print.drop`) and marks the system below it as a start. A start's heading
   then tells piece from part (`heading`): the summed height of its text
   lines at least 2 staff spaces tall.
   - The pieces' number and title weigh 6–14 spaces; "Seconde partie" and
     page numbers weigh 0–3.
   - A start below half the print's usual title is a part. It becomes a
     section of its piece, or a piece named "Title (incipit)" when its number
     of voices differs.
   - Prints without titles (fewer than two titled starts) are unaffected:
     the Amour mass's movement headings weigh alike (2.2–2.9).
3. **Staves lost inside a piece.** Even cleaned, about 30 systems lose a
   staff (a line broken under a note, a bow the dewarp leaves). Each 4 → 3
   cut a piece. `lines_at` (in `layout_fit`) tests for five lines strip by
   strip across the staff, each strip free to sit a little higher or lower.
   - It scores ≥ 0.93 on 95 % of the staves found, and ≤ 0.10 between them
     (lyrics, titles).
   - A system short of its neighbours gets back the staves whose lines it
     sees one staff-distance away. Where no lines are printed, as in a part
     for 3 voices, nothing is put back.
   - A lone system still short of the systems beside it is taken as one of
     them (`_fill_dips`): a piece changes voices for more than one system.

4. **The reading laid out other systems than the plan found.** `render`
   fitted each page's staves afresh. A first system spaced tighter than the
   rest (Le Jeune p. 23: 134–145 px against 191) does not fit the staff
   pattern, so the fit split it, part of it running up into the incipit. Now
   `read_segments` hands `render` the systems it found (`plan`: each
   system's staves, found or seen), laid on the pattern among themselves.
   Where the pattern does not fit, a lost staff goes by the system's own
   spacing (`_own_spacing`).

**Result.**
- Le Jeune: 15 pieces. These are the table's 13, plus the 3- and 5-voice
  parts of *Blessé d'une playe inhumaine* as pieces named after it; its
  other 5 parts are sections.
  - Pages 1–2 (title, table) have no music.
  - All 208 systems were read and laid out as found.
  - 1153 bars, where the first read had 458.
  - 0.37 decoder warnings per bar (0.36 before).
  - All 15 MEI compiled with no structure problems.
- The Amour mass: the same 8 pieces, and all 118 systems read identically.
- Titles come from Lector's reading of the words, so they need the review:
  "Plessé d'u ne playe in hum" is *Blessé d'une playe inhumaine*, read off
  its decorated initial.

## Proofreading against the print (2026-11-08)

A read print is proofread one system at a time (`review.py`, the GUI's
Review). A system is the unit because it is what Lector reads, what the
layout keeps an image of (`segments/segNN/sysNN.png`), and one block of a
piece's work file.

- **The queue.** It holds every system with its flags:
  - the decoder's warnings for its block (a bar read long or short, a voice
    with fewer bars);
  - Gradus's `check_structure` and `check_carry` on the work file as it
    stands (corrections included);
  - the layout's notes from `plan.json` (a staff put back);
  - a system nothing was read for.

  A flag names its bar and voice where it can, so the view outlines that bar
  in both pictures. In the print the bar comes from the layout's barlines,
  only when the layout and the read agree on the number of bars.
- **The original.** The plan stores each system's image (`laid`, written at
  read time). For a plan made before, the segments' systems are matched to
  the plan's page by page, in order, where the counts agree.
- **The transcript.** The piece is compiled by Gradus (text2music, ficta
  left out), and the system's bars are engraved by Verovio
  (`select measureRange`). One toolkit is kept under a lock: toolkits made
  and dropped in several threads at once engraved nothing.
- **Marks.** They are kept in `review.json`:
  - `accepted`;
  - `corrected` (the block's new lines);
  - each mark also stores the block as it was read.

  `write_works` (so every build) writes a correction in only while the
  system still reads that way. A print read again, or a piece re-cut so that
  a block changes, leaves the mark stale: it is not applied, and a warning
  says so. The bars after a correction are numbered again. A reviewed
  system's decoder warnings are dropped from the build. `build.json` counts
  the reviewed and corrected systems per piece, and `collection.json`'s
  description says how much was proofread.
- **Pieces done.** `review.json` also keeps the pieces the reviewer has
  finished (`pieces`, by first system, with the last and a digest of what
  Lector read in its systems; `review.done`). A done piece leaves the review,
  and only done pieces go into the import, each file named by its piece's
  number (`NN-title.mei`), not by its place among the done ones: Gradus
  knows a piece by the collection and the file name, so a print proofread a
  few pieces at a time is imported again and again, every done piece in
  order each time. A piece re-cut or read again is open again.
- **Checks on a correction.** It must name every voice of the piece, parse,
  and compile. If Gradus still finds a bar that does not add up, the view
  lists the problems and asks before saving. If that bar also stops the piece
  compiling, the system's own problems are given as the reason; text2music
  only trips on it later in the piece.
- **Voices with different bars are refused.** Such a system compiles, but it
  shifts every later bar of the odd voices. Gradus measures the voices
  against the longest one, which may be the wrong one, so the review names
  the voices that differ and leaves the right count to the print
  (`review.uneven`). A reviewed system that still differs (a mark from
  before) goes back into "Flagged, to review".

On Le Jeune, 157 of 208 systems are flagged (423 decoder warnings, 27
layout notes, 1 carried accidental). The structure check finds nothing,
because the decoder fits every bar to the meter. The flags are what the
decoder had to fill or cut, which is where a misread hides.

## A continuo print: Schein's *Diletti pastorali* (2026-11-17)

Bärenreiter's 1969 edition (pp. 14–115): five voices and a continuo on a
grand staff, 7 staves a system. The upper staff of the grand staff is the
editor's realization, printed small (a space of 12.4–12.9 px against the
voices' 15). The lower staff is the bass alone, its figures below.

**Systems.** At first only 167 of 290 systems were found whole; the rest
split 6 + 1 or 5 + 2, or lost a staff. Four causes, each fixed in general:

- **Where a staff starts.** Gradus takes the first column where all five
  lines are inked, so any mark crossing the staff's rows apart from it
  counts: the scan's dotted line at the edge (every staff starts at x 13),
  a continuo's brace a few px left of its staff. The system line is then
  looked for in the wrong place. `staff_extent` (in `layout_fit`) starts a
  staff at the first stretch of two spaces where four of its five lines are
  inked. A piece narrower than 0.6 spaces stands for nothing, so a brace or
  a dotted line does not. Each line is followed strip by strip (64 px) up to
  0.4 spaces off: a small staff's space is measured a little off, and a
  tilted page's lines lie 5 px away at the staff's start (Eugénie).
- **The system line through a gap.** Gradus wants one column inked through
  90 % of the gap. On the scan, the thin line joining the choir to the
  continuo reaches 0.89, or leans 5 px over 300 rows. `connected` tests
  three columns side by side, or one stroke from staff to staff. Between
  two systems, at most 0.21 is inked. The line is looked for up to the
  later of the two staves' starts: the choir's last staff starts at its
  bracket, the continuo's at the system line.
- **Systems still split** are joined again where consecutive groups make
  the print's usual count and lie on its staff pattern (`join_fragments`).
- **A staff lost** is looked for 1.5 spaces either way, not 0.6: under long
  lyrics the staves lie further apart than the system's median, so
  staff-distance alone missed by 16 px. It is also looked for where the
  staff pattern puts it (`empty_slots`). One staff-distance is each of the
  system's own distances, not their median alone: p. 71 opens with a staff
  of rests, 139 px above the next where the median is 164, and was missed
  by 2 px. A gap is searched from both of its staves, since the small staff
  lies close to its bass. Where small staves are printed in a quarter of
  the systems or more, five lines are looked for at their spacing too:
  at the system's own spacing the realization never scores. Before, the
  staff pattern put p. 71's two lost staves in slots 5 and 7: each voice
  was read from the staff below its own, the realization written as the
  Bassus and a blank staff as the Continuo.

The scan's thin marks along the edges are dropped too (`scan.drop_edge_marks`).
This happens after deskew and dewarp: a line along the top edge is what
straightens a top staff with no other line near (Hammerschmidt lost its top
staff on six pages when the line went first).

Now all 290 systems have 7 staves, in one segment.

Lector's crop of a staff and the barline search still start at Gradus's
start when it lies at most 2 spaces left of the lines (a bracket or a brace,
`reading_start`). On Amour, Rore and Lauro every staff is read from where it
was before. On the scans a few start 1 px earlier, and where Gradus started a
staff late (its lines bowed at the start, Hammerschmidt 453 → 202), the crop
now has the clef again.

Choirs (`Sys.groups`, for the voices' default names) are still Gradus's own
grouping, on its own staff starts. On the Amour mass that grouping misses
the system line that runs through both choirs (it looks left of the choir's
bracket), which is what splits it into [4, 4]. The true starts see the line.

The older prints were checked against the code before (systems per page and
the plan's systems): Rore, Amour, Knüpfer 1–3, Hammerschmidt, Lauro and Eugénie are
unchanged. Hassler p. 4 now has four whole systems of 5 (before 2 + 1 + 2 and
three of 5). Le Jeune gets 4 lost staves back where their lines are printed
(before, taken as there by count alone).

**Pieces.** The first plan proposed 4 pieces where the print has 15: from
p. 43 on, each new piece was taken as a part of the one before. Three
causes:

- **Indents.** A piece's first system is indented about 12 spaces (the
  voice names in full). But the scan's margins move from page to page: odd
  pages lie 1 to 10 spaces right of even ones. Measured from the print's
  usual start, every system on such a recto was "indented", and a first
  system on a verso was not deep enough. `indents` now measures each system
  back from its page's right margin, where a justified system ends; a
  piece's last system, ending short, is measured from the margin. A page
  scanned a little smaller (p. 112, its systems 2 % shorter) is measured
  against its own longest system. A page with no full system counts the
  usual start too, the smaller indent taken. Now exactly the 15 first
  systems are deep (11.7–14.4 spaces), and every other system lies below 3.
- **The book's edge** along the top ran on down the side as one stroke,
  its box the whole page, so `drop_edge_marks` kept it. `heading` stopped
  at it as at a staff line and measured no title, and the piece under it
  was taken for a part. A long line now goes when 80 % of its ink lies
  along the edges.
- **A long title's baseline** ("9. Mein Schifflein lief im wilden Meer")
  inks 30 % of its row, as much as an incipit's staff line. A line's row
  must now also run on unbroken for 4 spaces; a title's letters run under 2.

On the older prints every piece and section boundary is unchanged. Rore's
titles are now measured (11.6 and 10.4 spaces, before 0: their type, too,
inked like a line), and Le Jeune loses its 1–2-space indents of noise.

**The realization, left out** (REALIZATION in `collection.py`). The plan
marks each system's small staves (`small`, by line spacing, below 0.9 of the
system's usual). A piece leaves out (`left_out`) the staff above the lowest
where that staff is small in at least half the systems that show it. Lector
reads that staff; it is not written. `voices` names the staves written, and
the bass becomes the "Continuo". These skip a staff left out:

- the writer (`_blocks`);
- the review's and the editor's staff boxes (one per voice);
- the bar count.

The voices dialog sets it by hand. A voice left out leaves the review marks
with its lines; one taken back joins them as read, so a mark still applies.

## Figures inside a held note (2026-11-26/27: Lector v5, the default reader)

A continuo print puts a figure where the harmony changes, and the harmony
often changes while the bass holds its note. *Diletti pastorali* no. 1, bar
1: a 6/4 two quarters into the first held F (under the tenor's B♭), a 5/3 two
quarters into the second. text2music 0.19.0 (Gradus `feat/figures-in-time`)
writes such a figure with `_`, a place where no new figure begins:
`f3/2.{5/3 _ 6/4} f3/4 f3/2.{_ _ 5/3} a2/4{6}`. Lector v3 read
`f3/2.{5/3} f3/4 f3/2. a2/4{6}`: it emits no column for either figure. They
are lost before decoding, for three reasons:

- **Training pages.** `engrave.add_figures` (the corpora) put one column on
  each note's onset. `synth.py` put a second column only at a note's exact
  middle, and only after one on its onset. Lector never saw a figure
  anywhere else inside a note.
- **Tokens.** A column could not say where in its note it stands. Columns
  after one note divide it evenly.
- **Labels.** `place_figures` put each column after the last note left of
  it, by x, with no time.

What changed:

- **Token `fb._`** (`vocab.FIG_GAP`): an empty place, text2music's `_`. A
  note's columns take the fewest even places that put each where it stands:
  `fb 5/3 fb._ fb 6/4` on a dotted half, `fb._ fb._ fb 5/3`. A pair at the
  middle is still `fb 7 fb 6`, so the old shards' labels mean the same.
- **Labels by time.** `svglabels.timeline` reads every event's onset and
  length off the MEI, through beams, tuplets and grace groups. A layer it
  cannot read stops there. A harm stands at its startid's onset or its
  `tstamp` in the meter's unit. A column goes to the note sounding at that
  time (by x when the time is not known). `places` writes the grid. A column
  more than `MAX_PLACES` (8) places into its note masks the cell.
- **Training pages.** `figures.inner_times` places figures in a share of held
  notes (`Style.inner`, 15–60 % by edition), at a time an upper voice begins
  a note. It picks one time, now and then two. A beat is three times as
  likely as an eighth, and the grid is at most 6 places. 65 % of such notes
  also carry a figure on their onset. Both the procedural scores and the
  corpus engraving do this.
- **Decoding.** `fb._` is written `_`. Each note's places are reduced to the
  fewest (`figure_places`, `figure_grid`): `{7 _}` is `{7}`. A column with
  nothing readable keeps its place. A continuo accidental over a note takes
  an empty first place. The existing Diletti reads decode unchanged: none of
  their 1316 columns moves.
- **Scoring.** `score_figures` keeps `matched`, which compares text as
  before. `placed` also needs the place in the note (`6/4@2/3`). `inner`
  counts the gold columns inside a note, and `inner_placed` those read
  there.

Measured on figured SEILS, the engraving now with figures inside held notes
(`evaluate --figures 1`, `data/evals/lector-v3-figures-inner` and
`lector-v5-figures-inner`):

| | v3 | v5 |
|---|---|---|
| notes exact (23460) | 99.51 % | 99.58 % |
| figure columns printed | 2422, 593 of them inside a note | the same |
| read | 2104 | 2407 |
| right by text | 2020 (recall 83.4 %, precision 96.0 %) | 2380 (recall 98.3 %, precision 98.9 %) |
| right by text and place | 1880 (77.6 %) | 2159 (89.1 %) |
| inside a note, placed | 106 of 593 (17.9 %) | 354 of 593 (59.7 %) |

The 106 are mostly figures at a note's middle, where `{7 6}` already puts
them. On the earlier figured engraving (1872 columns, no figure inside a note
except at its middle) v3's recall was 98.7 %.

The reader had to learn the new places. The chain's v5 steps (2026-11-27):

- build the v5 shards (corpus + 5000 fresh synth scores, 80 % figured;
  36 min);
- train lector-v5 from v4's weights on v1 v2 v3 v5 p1 mozart, 15000 steps,
  piano 25 % and Mozart 10 % of the windows (2 h; the trainer crashed once
  near step 9000 and resumed); `best.pt` is step 15000;
- evaluate: SEILS plain 99.60 % (v4 99.59 %), SEILS figured (above), held-out
  Mozart 93.66 % of the notes in the nine engravings that compile (v4
  93.06 % on the same nine). K570-2's second engraving does not compile:
  the left hand read `:|:` where the right hand has `|:`.

`infer` and `collection` read with lector-v5 by default since 2026-11-27,
for piano too (since 2026-12-21 with the newest reader present,
`paths.READERS`: lector-v6.1, released with 0.2.0). A read
with `_` compiles only on text2music 0.19.0, Gradus dev 5501d03 or later (PR #36).

On the print v5 seems to place a figure by where it stands along its note,
not by time. *Diletti* no. 1 bar 1 reads `f3/2.{5/3 _ _ 6/4} f3/4 f3/2.{_ _ 5/3}
a2/4{6}`: both inner figures are there, the second at its place, but the
6/4 one place late. It stands under the realization's chord on beat 2, so
two thirds into the note, yet 0.78 of the way to the next note: the bar's
first beats take more room (eighths and syllables in the upper voices), so
x along the bass note is not its time. Lector reads one staff at a time and
is not told where the other staves' notes stand. Bar 2's whole
note reads `{5/3 _ _ 6/4}` for `{5/3 6/4}` although its 6/4 stands 0.57 of
the way to the barline (the system's last), a miss x does not explain.

## Ties over a barline (2026-12-21)

From v4 on Lector misses ties over a barline on printed editions, though it
reads them on Verovio's pages. `ties.py` holds every reading against its
images, at the end of `infer.transcribe`. It asks two things of a place where
a sung bar opens on the staff position the bar before ended on:

- **The text.** A note sung again takes a new syllable, so one without is
  usually held. On its own this rule put 13 false ties into SEILS, whose
  editions sometimes leave a repeated note without its syllable.
- **The stroke.** A tie is a thin arc through the barline. `ties.stroke`
  follows the longest thin stroke outward from the barline, 2.4 spaces to each
  side. The staff lines, measured where they are printed, hide what lies on
  them: they count neither for the stroke nor against it.

| Stroke through the barline, in spaces | Missed ties | No tie printed |
|---|---|---|
| length seen (`STROKE` 1.35) | 1.49–4.6 | below 1.2, but for lyrics and lines |
| rise and fall (`BEND` 0.15) | 0.18 and more | the extender line of the voice above: below 0.1 |
| nearest to the note's height (`NEAR` 2.0) | up to 1.93, one at 2.2 | lyrics of the voice above: 2.28 |

Where text and stroke agree and no tie was read, one is added (`tie` after the
note's value, so every later step sees a tie Lector read). Where a tie was read
into a note with a syllable of its own and no stroke is there, it is taken
back. A reading and a text that agree are never touched. Over a system break
the arc's first half, before the last barline, is enough (`HALF`).

Lector-v5's readings before and after, against the reference or the
proofread text:

| Print | Ties read before | after | False ties added |
|---|---|---|---|
| Donemus *Se'l lauro* | 50 of 69 | 69 of 69 | 0 |
| Rore, 1st book (proofread) | 57 of 71 | 70 of 71 | 0 |
| Le Jeune, *Mélanges* (proofread) | 222 of 279 | 279 of 279 | 0 |
| SEILS, 30 pieces, and the figured set | — | unchanged | 0 |

- *Se'l lauro* read from its PDF: 876 of 896 notes exact before, 895 after.
- In Le Jeune the check also reads 13 ties that the proofread text does not
  have. All 13 are printed: the proofreading missed them.
- Rore's one left has the breve's strokes read as a natural sign before it.
- Tosti's six songs, not proofread: 26 ties added in the sung line, each
  checked by eye. *Malìa*: 2 false ones taken back.

The limits were set on these same prints, so a new print may show a stroke
they do not allow for.

Left as read:

- **A piano's staves** (`hands`): on Mozart the stroke found six places, none
  of them a tie. Slurs over a repeated note are common there and no text tells
  them from a tie.
- **Staves without text**, such as a continuo bass: a stroke alone was right in
  the prints at hand, but there were too few to trust it.
- **Ties within a bar:** there is no barline to look at.

## Next

- Real scans: the decisive test is a printed edition (the Donemus Marenzio of
  the blind test). Synthetic engraving is verovio's; a model that has only
  seen verovio may stumble on Finale/Sibelius/plate engraving — the fix is
  more engraving variety (other renderers) and a few real pages fine-tuned.
- Beam search + rerank by bar sums across voices (the check as a decoder
  constraint). (Greedy decoding is KV-cached already.)
- Gradus's `layout.py` finds no dashed barlines, so `evaluate` engraves with
  plain barlines by default (`--any-barlines` lifts that); a dashed-barline
  edition would need a fix there, in Gradus, not here.
- A learned layout model if fitted systems + `scan.py` still fail on a scan
  (so far they have not).
- Incipits, mensural notation: out of scope, as in the skill. (Keyboard
  scores were too; Lector v4 reads them with the same model, see Piano.)
- Figured bass: continuation lines (a figure held over the next notes) and
  figures over a rest are not read.
- A figure inside a held note is placed by its x along the note (v5, see
  "Figures inside a held note"). On a print it belongs where another
  staff's note begins above it; aligning the figure's x to the system's
  other events (or snapping it to the nearest upper-voice onset) would put
  it right.
- Piano: K570-2's second engraving (v5) fails to compile: the left hand
  reads `:|:` where the right hand has `|:` (work-file lines 69 and 21).
  `even_barlines` evens a system's barlines; why it did not here is not
  looked into yet.
- Lector stops reading at a final double bar in mid-system: every training
  piece ended at its `bar.end`. Inference no longer trusts such a reading
  (`infer.stopped_early`: the window is read again bar by bar; SEILS Mosto
  had lost three bars and everything after them, 290 of 934 notes). Training
  pages with a section's double bar inside a system would fix it at the root.
- Each bar now ends with the barline most voices read (text2music refuses
  voices that differ: Knüpfer's `:||:` read as `:|` by three voices, `||` by
  two), and a key change one voice reads for a single system is taken back
  (a tie's arc by the clef read as a flat).
- `infer` holds every system to one staff pattern, so a score that leaves out
  resting staves (Knüpfer's opening Sonata: Vn 1, Vn 2, B.c. only) comes out
  scrambled there (not a figure problem). `collection plan` takes a change
  of staff count for a new piece or part instead; not tried on this print.
- Piano (v4): cross-staff notes (masked in training),
  figures in a piano score, 64th notes (text2music has none), the old
  shards' sign order (above). `collection` and the GUI still take vocal
  parts only; `infer --piano` is the way in.
