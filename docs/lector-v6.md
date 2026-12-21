# Lector v6: what the training needs

Notes of 2026-12-21, from reading Tosti songs (voice + piano) with lector-v5
and the new song support (text2music 0.20.0, gradusomr `dd85570`).

**Read:**

- *Malìa*, a Ricordi plate scan: 7 pages, 25 systems, 107 bars. Compared
  bar by bar with the print.
- `scans/tosti-collection.pdf`, 40 pages, six songs:
  - *La mia canzone*, pp. 1–11
  - *Lamento d'amore*, pp. 12–18
  - *L'ultima canzone*, pp. 19–23
  - *Mattinata*, pp. 24–28, an older print
  - *Petite Valse Romantique*, pp. 29–33
  - *Sleep, and Remember, Beloved*, pp. 34–40

  12 systems sampled across all six (`5.2 12.3 14.2 17.3 19.1 20.2 24.1
  25.2 29.1 31.2 34.1 37.3`).

**In short:** on the clean modern engravings of the collection, the piano
reads well: chords, voices, triplets, clef changes, cross-voice rests. On the
old plate scan (*Malìa*), most bars have an error.

The errors are not random. Four causes explain most of them, and each is
something the training pages never show:

1. a slur or tie at a dotted note;
2. the after-beat chord figure of a song accompaniment;
3. phrase slurs over repeated notes;
4. song lyrics (Italian, English, French) instead of Latin.

Fixes that are not training (layout, collection, decoder) are listed at the
end, so the two are not confused.

## What goes wrong, most damaging first

The counts are for *Malìa*'s 107 bars. The appendix lists them by system.

### 1. Augmentation dots are lost (53 times)

- **What happens.** A dotted half is read as a half note. The decoder then
  fills the bar with a quarter rest, or with a note taken from the other
  voice.
  - In the left hand's lower voice: 43 bars.
  - Under the voice's phrase ends: 6 bars.
  - In the right hand: 4 bars.
- **It is Lector, not the decoder.** The tokens read `d.2` with no `dot`.
  Examples: *Malìa* 4.1 LH `lay n.7 d.2`; the Valse 31.2 LH `n.8 d.2 tie`,
  `n.7 d.2`, `acc.s n.3 d.2 tie`.
- **It is not only the old print.** On the clean collection too:
  - dotted halves in the Valse, b. 51–53;
  - dotted quarters in the voice of *Lamento*, b. 86–89 and 35–37;
  - a dotted quarter in *La mia canzone*, b. 38.
- **What the misses have in common.** A slur or tie starts, ends or passes
  at the dotted note. Often a second voice in the same staff starts beside
  the dot (the rest and half note of the upper voice).
- **What the training pages lack** (`corpus/piano.py`):
  - Slurs are drawn only on the right hand's first voice (`heads` = staff 1,
    voice 1).
  - A slur never crosses a barline, and there is at most one per bar.
  - Ties are drawn only in each staff's first voice (`voices[:1]`).
  - So a slurred or tied note in the left hand, or in a lower voice, has
    never been seen.
  - The vocal pages (`synth.py`, `render/`) draw no slurs at all.
- **v6 needs:**
  - slurs in both hands, in every voice, across barlines, often starting or
    ending on a dotted note;
  - ties in lower voices;
  - hairpins running close over or under dotted notes;
  - dotted halves in a lower voice under an upper voice of "rest + half"
    (the 3/4 song bass);
  - staccato dots against augmentation dots side by side, as a contrast. In
    *Mattinata* the opposite happened: a staccato dot was read as an
    augmentation dot (25.2 LH `n.10 d.2 dot`).

### 2. The song accompaniment's after-beat chords (27 bars)

- **What happens.** The figure is `r/8 [chord]/4 [chord]/4 [chord]/8` under
  a melody that doubles the voice: Tosti, Ricordi, and half of all
  19th-century songs. Lector reads:
  - the leading eighth rest as a quarter rest;
  - the closing eighth chord as a rest, or a single note;
  - sometimes the whole chord layer as rests (b. 12, 37, 60).

  Then the decoder cuts the overfull bar.
- **What the training pages lack.** None of the right-hand textures (melody,
  thirds, chords, octaves, run, two voices, high) or left-hand textures
  (Alberti, broken, chords, oom-pah, octaves, walking, two voices, treble,
  low) is this figure.
- **v6 needs these song textures in `piano.py`:**
  - after-beat chords: `r8 c4 c4 c8` and `r4 c4 c4`, tied over the barline,
    in 3/4, 4/4, 6/8 and 12/8;
  - repeated eighth chords;
  - a melody, stems up, doubling a voice over a chord voice, stems down;
  - the bass on the beat with quarter rests;
  - "bass + tenor": a dotted half below, a rest and a half above, the two
    joined by a slur.

### 3. Chords: seconds and dense lower-voice chords (21 bars)

- **What happens.** Adjacent noteheads printed on both sides of the stem are
  misread: `[Db4 Eb4]` becomes `db4` or `[db4 f4]`, and `[Ab3 Bb3 D4]` loses
  a note. The closing eighth chord is often cut to its lowest note.
- **v6 needs** more 3–4-note chords with seconds in the lower right-hand
  voice, in small eighth values, beside a stems-up melody.

### 4. A repeated note under a slur is read as a tie (12 bars)

- **What happens.** In the voice (b. 11, 16, 19, 61, 64, 78, 90) and the
  right-hand melody (b. 20, 24, 27, 81, 90), the second of two equal notes
  under a phrase slur becomes `-`. The note and its syllable are lost.
- **Cause.** Phrase slurs: the vocal pages have none, and the piano pages
  draw them only within a bar.
- **v6 needs** long phrase slurs (2–4 bars) over repeated pitches, on the
  voice and the melody. Ties should only ever join equal pitches, close to
  the noteheads.
- **Since 2026-12-21** `ties.py` holds the sung voice's ties over a barline
  against the print (ARCHITECTURE.md, Ties over a barline). It takes back two
  of these, b. 16 and 64. The others lie within a bar, have lost the second
  note's syllable, or are the piano's: they still need v6.

### 5. Song lyrics (most phrases)

- **What happens:**
  - Italian elisions are merged or dropped: *ne'l, m'hai, to'l, sa'l, c'è,
    se un, tro, un*.
  - Letters are confused: s/m, l/I, r/f, z/d, n/u, t/l.
  - Punctuation is misread: `!` as `l`, `]` or `t`; `?..` as `?.`.
  - The first syllable after a long rest is lost (*Sleep*: "Here").
  - The worst: a Latin prior. *Malìa* 3.1 reads "Ky- roe_e- ley-" for
    "Ne'l toc- car- lo".
  - English is read no better (*Mattinata*: "dhe se_et hree- des" for "the
    sweet bree- zes").
  - Where two lyric lines are printed (Italian over English, or the
    reverse), the top line is read. That is right, but a syllable of the
    other line slips in now and then.
- **Cause.** The underlay bank is CRIM's Latin syllable streams
  (`corpus/lyrics.py`). The piano pages carry no words at all.
- **v6 needs** a lyric bank in Italian, English, French and German, with:
  - elisions and apostrophes (*l'a-, ne'l, m'hai*);
  - accented vowels (è à ò ù);
  - punctuation (`! ? ; , ..`);
  - extender lines, both dotted and underscored;
  - a second lyric line under the first, in italics, and in another
    language half of the time. The label stays the top line.

  Public-domain poems hyphenated with `pyphen` (it, en, fr, de) are close
  enough to singing syllabification.

### 6. Voices on one staff get mixed (11 bars)

- **What happens:**
  - A chord is put in the melody layer and the melody note in the chord
    layer (b. 11, 20, 21, 38, 77, 86).
  - The left hand's upper voice is lost (b. 30, 76) or read twice (b. 26,
    47).
  - A right-hand chord turns up in the left hand (b. 97, `e2/2 [a4 c5]/4`).
- **Cause.** Mostly the same as items 1–3: these textures are unknown, so
  the layer order guesses.

### 7. Invented rhythms and signs (12 bars)

- Three quarters read as dotted quarter + eighth: the voice in b. 40, 59,
  63, 67; the right hand in b. 16, 39, 87, 95.
- Triplets invented in *Malìa* b. 22 and 28. In *La mia canzone* b. 38, the
  triplets of the bar before spill into the next bar.
- A repeat sign where there is none (*Malìa* b. 67, `|:`).
- A rest read as a note: b. 4 LH, a quarter rest read as `e(#)3`; b. 25 RH.
- **v6 / decoder:**
  - Beam search that keeps each bar's sum to the meter (already in
    ARCHITECTURE "Next") would reject most of these.
  - Triplet state should not carry over a barline.

### 8. The old quarter rest

- **What happens.** *Lamento*'s quarter rests are the old engraving's
  z-shaped form. They are read as eighth rests: 12.3 Canto `r/8 r r f4 r/4`
  for r4 r8 r4 f8.
- **v6 needs** this glyph on a share of the pages (SMuFL `restQuarterOld`,
  U+E4F2, swapped into the SVG if Verovio has no option for it). The same
  goes for other old forms: the old bass clef that *Sleep* prints is read
  correctly already.

### 9. Old plate engraving and scan wear

- *Malìa* (Ricordi, 1890s) and *Mattinata* read far worse than the modern
  engravings of the collection, with the same textures. Every training page
  is engraved by Verovio.
- The scan augmentation (ink, blur, noise, binarization, JPEG) does not make
  a plate engraving: thick beams, broken stems, filled-in half notes, dots
  merging into slurs, lyrics in condensed bold.
- **v6 needs:**
  - stronger morphological wear (erosion and dilation of thin strokes,
    stems cut in places, noteheads swollen);
  - **real pages** (see "Data" below): for evaluation, and to fine-tune on.

### 10. Cross-staff notes

*Lamento*'s right-hand sixteenths are beamed to the left hand (12.3,
14.2). Cross-staff bars are masked in training (`svglabels`), so the model
has never been asked to read them. It does reasonably on the notes but loses
rhythm. A label is needed for "this note is printed on the other staff" (or
the rule "read it where it is printed, and the decoder moves it"). That is a
design decision before v6.

## Data for v6

- **OpenScore Lieder Corpus** (19th-century songs, voice + piano, MusicXML,
  CC0). **Done**, see "Songs, words, wear, vocabulary" below. Songs by Schubert,
  Schumann, Brahms, Fanny Hensel, Mendelssohn and others. It is exactly the
  missing page:
  - a voice staff with phrase slurs and real lyrics (mostly German, some
    French, English and Italian) over a piano that has after-beat chords,
    dotted basses, slurred lower voices and cross-staff passages;
  - it engraves through Verovio's MusicXML import, as the Mozart source
    does.

  Hold out a set of songs for evaluation, as with `mozart_test`.
- **The generator** (`piano.py`, `synth.py`): items 1–4 above. Also a
  `song` mode: one vocal staff with lyrics over the grand staff, the voice
  resting through preludes and interludes. **Done 2026-12-21**, see
  "Generator changes" below.
- **Real pages for evaluation** (**done** with ten systems, scored by token):
  - *Malìa* once corrected in the GUI: 107 bars, all three staves;
  - two or three systems from each collection song (*Lamento*, *L'ultima
    canzone*, *Valse*, *Sleep*: clean engraving; *Mattinata*: older print).

  Score with `notematch` per staff. Fine-tuning on these pages needs a look
  at each edition's rights first (see the copyright check of 2026-12-16): as
  an evaluation set they stay on this machine.
- Other song prints on hand are candidates for more evaluation pages. Not
  looked at yet.

## Generator changes (2026-12-21)

In `corpus/piano.py` and `render/engrave.py`; no shards built yet.

- **Item 1, dots under slurs and ties:**
  - slurs in every voice of both hands, a third of them over a barline,
    starting or ending on a dotted note more often than chance would have it;
  - ties in every voice, within the bar and over it; a tie only ever joins
    the same notes;
  - staccato beside augmentation dots (the note after a dotted one);
  - hairpins above or below a staff, into the next bar;
  - the "bass + tenor" left hand: a held bass (a dotted half in 3/4) under a
    rest and a tenor note, slurred to it now and then.
- **Item 2, the song accompaniment:** chords off the beat (`r8 c4 c4 c8`,
  `r4 c4 c4`, `r8 c8 r8 c8`; `r8 c8 c8` or `r8 c4` per beat in 6/8, 9/8
  and 12/8), staccato in 30 % of the bars; the closing eighth tied over the
  barline in place of the next bar's eighth rest; repeated eighth chords; a
  melody stems up over a chord voice stems down; the bass on the beat with
  rests, in octaves now and then. 30 % of the piano pages use these
  textures and a song's meters (3/4, 6/8, 4/4, 2/4, 12/8 first).
- **Item 3, chords with seconds:** the chord voices are close chords of 2–4
  notes; 45 % hold a second (a note added beside another, or a seventh
  beside its root).
- **Item 4, repeated notes under slurs:** a song's melody repeats a note a
  quarter of the time; phrase slurs of two to four bars on the melody and
  the voice.
- **Item 8, the old quarter rest:** 12 % of the editions of every source
  print quarter rests as SMuFL `restQuarterOld`. Verovio draws it from
  `glyph.num`, in all four music fonts. The label is still `r d.4`.
- **Song mode:** `--sources song`, `song_mei(seed)`. A voice in the treble
  (80 %) or bass clef over the grand staff, resting in the prelude
  (87 %), in an interlude now and then and in the postlude (half the time).
  Phrases often enter after a rest; their last note is held. The right hand
  doubles the voice, in unison or an octave above, in 60 % of its "song"
  phrases. The words come from the CRIM syllable bank (under staff 1 only,
  on 75–97 % of the notes); item 5's lyric bank replaces it when built.
- **Words laid as a singer's are** (after a review of the first
  song pages, which put no new syllable on repeated notes and ran a word
  over three bars of rest). The underlay (`corpus/lyrics.py`, every textless
  source, vocal pages too) now lays whole words phrase by phrase, a phrase
  being the notes between two rests:
  - a syllable on the phrase's first note and on every note that repeats
    the one before (sung on one syllable it would be one note, or tied);
  - no word runs over a rest; the next words that fit the phrase are taken
    (another text where none of this one's do);
  - a melisma only over changing notes, with an extender line after a
    word's last syllable;
  - in a song: the syllables spread evenly (melismas of one or two notes),
    each melisma slurred most of the time, and half the editions in the old
    vocal engraving (a note on its own syllable keeps its flag, a beam joins
    only a melisma's notes).

  Checked on 60 song and 60 vocal pages: no repeated note without a
  syllable, no word open at a rest.

Measured on 200 scores each:

| | before (HEAD) | piano pages now | song pages |
|---|---|---|---|
| slurs per bar | 0.33 | 0.92 | 1.10 (and the melisma slurs) |
| slurs over a barline | 0 % | 37 % | 36 % |
| slurs in the left hand or a lower voice | 0 % | 45 % | 59 % |
| slurs from or to a dotted note | 22 % | 28 % | 37 % |
| ties per bar | 0.10 | 0.36 | 0.48 |

Engraved: 40 piano and 40 song pieces rendered with no failure; 5 of 4,502
cells masked, each a note transposed above the reading window, as on the
other procedural pages.

Still open: the vocal pages (`synth.py`) draw no slurs of their own; the song
voice has them. The rest of the list is the next section.

## Songs, words, wear, vocabulary (2026-12-21)

- **The OpenScore Lieder Corpus** (`corpus.fetch lieder`; CC0, confirmed in
  its repository; pinned commit, every file checked against its git hash):
  1,462 songs. 14 are held out (`lieder_test`), two of Tosti's among them;
  none of the prints read above is in it. 33 have no piano on their two
  lowest staves and are skipped. `--sources lieder` engraves a song with its
  own words: the first verse alone (45 %) or two or three, and under a single
  verse a second line in another language in 20 % of the editions. The label
  is the top line.
- **Item 5, the word bank** (`python -m gradusomr.corpus.lyrics`): the
  corpus's own syllables (German 118,000, English 70,000, French 69,000) and
  9,400 Italian ones from public-domain verse kept in the repo
  (`corpus/texts/italian.txt`), divided into syllables and elided (`se‿un`) by
  rule. Generated songs take 95 % of their words from it, textless vocal
  pages 35 %, the rest stays Latin.
- **The character set.** v5 could not write w, ä, ö, ü, ß, ì, ò, ù, ê or ç, nor 3/4, 2/4 or
  6/8: its shards print none. A new run's vocabulary now takes the letters
  and time signs its shards print, each starting from what v5 knew of
  "unknown letter" and "unknown time sign" (`train.load_grown`; the CTC
  head's blank stays its last row).
- **Item 9, wear** (`data/dataset.py`), drawn on the training window, so every
  shard gets it: `wear` (20 % of the windows: ink spread and thinned from
  place to place, broken strokes, specks) and `coarse` (12 %, and half of the
  worn ones: a black-and-white scan at 100–200 dpi, which is what *Malìa*
  is). Words in bold in a quarter of the songs.
- **Item 10, cross-staff notes: still masked**, now only in the two staves
  concerned. The voice above them is trained on (0.1 % of its bars masked,
  the piano's 9 %). A label for them would need a new token and a decoder
  that moves notes between hands: left for a later version.
- **False barlines** (found by the first evaluation on songs): stems in line
  in every staff were taken for barlines. In staves barred together, a
  barline goes on between them and a stem does not
  (`layout_fit.system_barlines`). On engraved pages the right number of bars
  went from 126 to 211 of 226 systems of Mozart, and from 11 to 17 of 17 in
  two songs. Of 673 systems of real prints on hand, two changed, both rightly
  (*Eugénie*, piano).

- **Decoder, found the same way** (v5's saved readings rescored; two layouts
  a piece; notes of the source found again):

  | | before | now |
  |---|---|---|
  | 14 held-out songs | 77.6 % | 89.8 % |
  | Mozart, 5 movements | 96.1 % | 98.1 % |

  - *Triplets without their 3* (`bare_triplets`): an accompaniment prints the
    3 in its first bar or not at all (*Ideale*: twelve eighths in 4/4), v5
    reads plain eighths, and every bar lost its last third. A piano bar too
    long whose threes make up its length in exactly one way is read so (more
    in the next section).
  - *One key signature* (`one_key`): the staves of a song or a piano share it.
    Read differently, most staves decide, or the next system does. One song
    could not be compiled at all for it.
- **Engraved Mozart pages lost their barline between the staves**: the piano's
  group lies inside an empty one there, and `mutate_piano` took the outer one.
  Fixed; the training pages made here (songs, generated piano) never had it.

- **The training index** is flat arrays mapped into memory (`dataset.Systems`,
  263 MB for v6's 373,581 systems), shared by the trainer and its workers.
  Each of the six used to unpickle its own copy, about 4 GB: v6 filled this
  machine's 16 GB in two minutes. The same systems, windows and batches come
  out of both.

## The triplet labels were wrong (2026-12-21)

The first v6 run (30,000 steps) was better than v5 on every set but one, and
it read triplets where none are printed: a song in 12/8 with a 3 on nearly
every eighth, each bar two quarters short.

- **The cause was the labels, not the model.** `svglabels` marked every
  tuplet of the score `tup3`. Real scores hide most of the numbers (MusicXML's
  hidden 3s, `num.visible="false"`: printed for a bar or two, then dropped).
  Two marks in three stood on notes with no 3 above them: with the labels
  corrected, 184,563 of them in the songs' shard became 64,226, and 49,902 in
  the Mozart movements 19,066. So v4 and v5 learned it too, and the held-out
  songs' own gold labels had it as well.
- **Now a label says `tup3` only where the 3 is drawn**, as every other label
  says what is printed. The songs' shard was relabelled in place: its pages
  engraved again from the same seeds, all but the marks compared, and 1,034
  bars masked where a page broke differently. The Mozart movements were
  engraved anew (`m2`), now with the barline between the staves as well.
- **The unprinted ones are arithmetic, and the decoder's** (it knows the
  meter, a reading window does not):
  - `bare_triplets` also takes a triplet partly marked, 32nds, a quarter and
    an eighth to a beat (two such beats at least), and where several ways fit
    a bar the one in which each triplet repeats one chord.
  - `meter_plan`: a piano staff of twelve eighths under a C votes for four
    quarters, not six (`_triplet_length`). The unmarked bars had outvoted the
    time sign, and a whole song was written in 3/2.
  - `false_triplets`: marks come off where the bar then fills exactly, if
    there are more than three.

  A perfect reading (the labels themselves, decoded) shows what that costs:
  notes found with every triplet marked, and with only the printed marks.

  | | every one marked | printed ones only |
  |---|---|---|
  | Mozart, 48 training movements | 98.38 % | 98.36 % |
  | 110 training songs | 86.20 % | 86.08 % |
  | Mozart, 5 held out | 98.47 % | 98.26 % |
  | 14 held-out songs | 94.17 % | 94.09 % |

  (What is missing in both columns is mostly bars the labels cannot say.)
  Where two groupings fit and no chord repeats, the bar is left as read.
- **A staff of pale lines was put back one line too low** (*K. 282*: lines
  that missed the ink threshold, a beam just under them taken for the lowest).
  A staff put back now settles on five printed lines (`layout_fit.lines_at`),
  and then counts for the barlines too. Four systems of the held-out pages
  changed, all to the right number of bars.

**Evaluation.** `evaluate --source lieder_test --song` reads the held-out
songs end to end. `evaluate --prints scans/eval-songs` reads ten systems of
the Tosti prints (two of *Malìa*, eight of the collection, all seven songs:
614 notes, 100 syllables), transcribed from the print by hand, every bar
checked against its meter. They stay on this machine.

## Not training: fixes in the pipeline

Found on the same prints: layout, collection and decoder issues, not
Lector's. All but item 7 were fixed on 2026-12-21; after the fixes both
prints were read again. *Malìa* is one piece of 107 bars, and the collection
is six pieces, one per song. Every piece compiles with no structure
problems, and every system starts at the bar number printed there (125
systems in the five songs that print them).

1. **Systems joined when barlines line up** (*La mia canzone* pp. 2–9). The
   layout grouped two or three 3-staff systems into one 6- or 9-staff
   "system", which cut the song into 10 pieces. *Fixed:* a group that ends
   on a piano under a voice is a whole system, because a piano closes its
   system (`layout_fit.closes_on_piano`).
2. **A piano-alone system got a borrowed staff** (19.1, 24.1, 29.1, 1.1, and
   the interlude 15.1: found 2, stored as 3). The voice staff of the next
   system was read into it twice. *Fixed:* two staves barred together
   beside a voice over a piano keep their two staves
   (`collection._fill_dips`, `piano_alone`).
3. **A song's prelude became its own piece**: *Lamento* 12.1–12.2, and
   *Malìa* the same. *Fixed:* the piano alone and the voice over it are one
   piece (`one_song`), its piano-alone systems mapped onto RH and LH.
4. **Songs not started at their title.** *Petite Valse* (29.1) and *Sleep*
   (34.1) were sections of *Mattinata*. *Fixed:* an indented system under
   display type at least three quarters as tall as the print's usual title
   starts a piece (`TITLE`). The stored plans of the other prints are
   unchanged by it.
5. **A key change read as two signatures** (cancelling naturals, then the
   new key): *L'ultima canzone* did not compile. *Fixed:* one change of each
   kind at a barline, the later one standing (`decode.bar_t2m`).
6. ***Lamento*'s bars drifted by one.** There were two causes: the interlude
   15.1 read the voice's staff twice (item 2), and a whole-bar rest was read
   among the right hand's notes in b. 78, which no fitting trimmed. *Fixed:*
   such a rest is left out (`decode.fit_bar`).

   A third drift turned up in *La mia canzone* from b. 26 on. There, the
   line taking the right hand's notes down to the left hand is read as a
   barline on both piano staves, and the two outvoted the voice. *Fixed:* a
   one-bar window that reads more than one barline is read again, held to
   one, when another staff read that bar as the layout has it
   (`infer.transcribe`). Where no staff agrees with the layout, the layout
   missed a barline (*Malìa* b. 69–70), and the readings stand.
7. **Titles from lyrics** ("La mia cansone edolce mormorio. Che"). The
   heading above the first system is the real title, but gradusomr has no
   text reader for it. *Not fixed:* titles are typed in the GUI, and Lector
   v6's lyrics should make the incipits readable.
8. **The decoder's fit of an overfull bar** dropped its last events: with
   the after-beat figure, its closing chord. *Fixed* for the piano's
   staves: a rest that is longer than the overflow is shortened first
   (`decode.short_rest`). *Malìa*'s right hand now keeps its closing chord
   in b. 1, 22, 28, 49, 74 and 98. Two variants were tried and left out:
   - Dropping a whole rest: on Mozart it cut as many right notes as it
     saved.
   - Shortening the voice's rests too: *Malìa* b. 70 then kept a dot
     misread on the voice's last note.

   Re-scored from v5's saved readings: SEILS unchanged (99.6 %), Mozart
   6,610 of 7,077 exact against 6,609.

## Appendix: *Malìa*'s deviations, system by system

The bars are the transcript's, which are the print's. Lyrics are wrong in
nearly every system and are not listed. "dot" = a dotted note read without
its dot. "figure" = the after-beat chord figure misread (item 2).

| System | Bars | Deviations |
|---|---|---|
| 2.1 | 1–4 | b1 RH melody B♭4 read G4, figure; b2 last chord → E♭4 alone, LH dot; b3 figure; b4 LH quarter rest read `e(#)3`, C4 half read as a quarter |
| 2.2 | 5–9 | b6 the [D♭4 E♭4] seconds misread; b9 closing chord → rest, LH dot |
| 2.3 | 10–13 | voice b11 third F4 → tie; b10 chord layer → single notes; b11 melody and chords swap layers; b12 chord layer lost, RH F4 → E♭4; b13 last chord → B♭3; LH b11, b13 dot, b12 rhythm |
| 2.4 | 14–17 | voice b16 A♭4 → tie, b17 dot; RH b15 figure, b16 rhythm + figure, b17 chord notes lost + figure; LH b15 dot |
| 3.1 | 18–21 | voice b19 second B♮4 → tie; RH b18 figure, b19 natural lost, b20 tie + layers mixed, b21 C5 lost + chord → tie; LH b21 dot |
| 3.2 | 22–25 | RH b22 triplet invented + figure, b24 G4 → tie, b25 rest read as a note; LH b22 A♭3 read F3, dot |
| 3.3 | 26–29 | RH b26 figure, b27 G4 → tie + figure, b28 triplet invented + chords lost; LH b26 E♭3 read twice, b29 dot |
| 3.4 | 30–33 | voice b33 dot; RH b31 chord note lost, b32 rhythm + seconds split; LH b30 upper voice lost (G♭3 read twice), b31–b33 dot |
| 4.1 | 34–37 | RH b36 chord notes lost, b37 lower voice lost; LH b35, b36 dot, b37 dot |
| 4.2 | 38–41 | voice b40 rhythm (dotted), b41 dot; RH b38 C4 put in the melody + figure, b39 rhythm + chord → rest, b40 chord note lost; LH b39–b41 dot |
| 4.3 | 42–45 | voice b45 last note G4 read as a rest; RH b44 chord note lost, b45 `e##4` invented; LH b42, b45 dot |
| 4.4 | 46–49 | RH b46 melody E♭4 read G3 + chords lost, b47 figure, b48 chords lost, b49 figure; LH b47 an extra F2 |
| 5.1 | 50–53 | RH b51 B♭4 quarter lost; LH b53 dot |
| 5.2 | 54–57 | RH b54 dot + a chord inserted, b54 seconds (F4 for E♭4), b55 chord note lost, b56 closing chord → rest, b57 figure |
| 5.3 | 58–61 | voice b59 rhythm, b60 E♭4 read D4, b61 last note → tie; RH b58, b59 figure, b60 chord layer lost, b61 rhythm; LH b61 dot |
| 5.4 | 62–65 | voice b63 rhythm, b64 A♭4 → tie, b65 dot; RH b62 chords lost, b63 figure, b64 chords lost + `dn4`, b65 dot; LH b65 dot |
| 6.1 | 66–70 | phantom repeat sign at b67; voice b67 rhythm; RH b66 figure, b67 B♮4 read G4 + figure, b68 natural lost + layers mixed, b69 rhythm; LH b70 dot |
| 6.2 | 71–75 | RH b71 rhythm, b72 chord note lost, b73 rest absorbed + chords → rests, b74 figure; LH b72 dot → extra note, b75 dot |
| 6.3 | 76–80 | voice b78 B♭4 → tie; RH b76 chords, b77 melody note in the chord layer, b79 chord notes lost; LH b76 upper voice lost, b77–b79 dot |
| 6.4 | 81–85 | voice b81 dot; RH b81 D5 → tie, b82, b84 chord notes lost; LH b81–b84 dot, b85 dot |
| 7.1 | 86–89 | voice b89 dot; RH b86 chord in the melody, b87 rhythm, b88 closing chord → rest; LH b88, b89 dot |
| 7.2 | 90–93 | voice b90 B♭4 → tie; RH b90 B♭4 → tie + rhythm, b91, b92 chord notes lost; LH b90 rhythm + dot |
| 7.3 | 94–97 | voice b94 natural invented; RH b94 chords, b95 rhythm, b96 chords lost; LH b94 rhythm, b95, b96 dot, b97 RH chord `[a4 c5]` in the LH |
| 7.4 | 98–102 | RH b98 figure, b101 D4 read C4; LH b98, b102 dot |
| 7.5 | 103–107 | RH b104 F4 read D♮4 + chord notes lost, b105, b106 dot; LH b104–b106 dot |

What came out right: key, meter, clefs, the bar count (107), the voice's
rests through the prelude and interludes, the voice's pitches (all but two:
b60, b94),
the harmony of every bar, and most of the right-hand melody.

## Unmarked triplets are set by what they stand under (2026-12-21)

The hard case is Stenhammar's Piano Sonata Op. 12 (Det Nordiske Forlag 1896,
31 pages; the scan is private). Page 4 puts eleven eighths in the left hand
against eight in the right, in 4/4, with one small 3 for the whole passage. The
meter says three triplets are needed, not which notes they are, and the rule
"exactly one way, or none" gave up and dropped the last notes.

The print does say it: notes that sound together stand above each other. So the
reading now keeps where Lector looked as it wrote each note (`infer.place`):

- The later decoder layers look at the note being written. Notes of the two
  hands that sound together are found 0.23-0.29 spaces apart (median of 925
  pairs, three engraved Mozart movements), 0.7-0.9 at the 90th percentile.
- Which heads do so is found from each reading (they go forward from note to
  note and look at one spot), not fixed for one checkpoint. Six are asked, and
  the place is where most of them look; where fewer than three agree it is
  unknown. (Their median was wrong in b. 109: three heads had the held note,
  three its neighbours, and the middle was a spot none looked at.) It costs one
  more pass over each window, for pianos only.
- `decode.lined_up` tries every way to give an overfull voice its triplets and
  takes the one whose notes agree with the other voices; where both hands are
  overfull, the pair that agrees best. Marks read are kept unless the places
  speak against them. Where a second way comes close, the warning says so.
- Places are saved beside the readings (`places.json` of a collection,
  `tokens.json` of an evaluation). Readings from before have none and decode as
  they did.

Added after reading the held-out pieces with v6.1:

- A run the other hand takes over with no rest printed (*K. 457*/1 b. 151) is
  tried plain and as triplets.
- A chord read twice at one place is left out where the bar cannot come out
  otherwise (`read_twice`). A long run one note off, thirteen or eleven for
  twelve, is taken for triplets with a slip in it (`one_off`), where eight
  notes used to be kept and the rest dropped.
- A voice marked throughout and one note short keeps its marks.

**The sonata, read with v6.1 from the cleaned pages** (184 systems):

- 11 bars lose their last notes; without the places it would be 25 (v5: 35, and
  56 without them).
- 98 bars get their triplets from the places. 53 of them were compared with the
  print: 48 right, four are the quintuplets below and say they are unsure, one
  is wrong (b. 836: a run that starts after a rest nobody printed).
- The bars of movements I, III and IV are the catalogue's (Levande Musikarv:
  141, 46 after an upbeat, 414), but for one bar of the finale cut in two
  (b. 499-500, stems taken for a barline) and two empty bars at double
  barlines. Movement II is counted with its repeats there and was not compared.

Still wrong there, for other reasons: runs beamed 5 + 5, 5 + 6 and 4 + 5 without
a number (Lector knows triplets only; the notes are kept and the bar is
reported as unsure), two free cadenzas, and a note read into the wrong voice
(b. 102).

## Results (2026-12-21)

The same pages and the same code for all three, the triplet rule included. In
percent; of the errors, fewer is better.

| | v5 | v6 | v6.1 |
|---|---|---|---|
| SEILS, 30 madrigals: notes exact | 98.99 | **99.66** | 99.65 |
| figured bass: figures found | 98.88 | **99.49** | 99.39 |
| figures inside a held note: in their place | 65.0 | **77.2** | 75.9 |
| Mozart, 5 movements twice: notes found / right | 98.63 / 99.08 | 98.96 / 99.40 | **99.01 / 99.46** |
| 14 songs twice: notes found / right | 92.04 / 95.11 | **96.53 / 97.67** | 96.07 / 97.30 |
| songs, reading errors: voice / piano / letters | 1.98 / 5.62 / 14.19 | 0.48 / 5.14 / 0.54 | **0.20 / 1.56** / 0.54 |
| Tosti's prints, reading errors: voice / piano / letters | 4.10 / 9.28 / 19.69 | 3.79 / 4.57 / 10.88 | **3.47 / 4.20 / 9.07** |

- v6 and v6.1 are both well ahead of v5. v6 finds a few more notes of the
  engraved songs, most of them (163 of 212 before the last rule) in one song
  of repeated triplet chords, *lc5126774*: it writes a 3 on every one, printed
  or not, which happens to be right there. v6.1 reads what is printed, and
  makes the fewest errors on the real prints. It is the default.
- The triplet rule was worked out on these same Mozart movements and songs (v6.1
  on the songs: 95.12 before it, 96.07 after), so its gain there flatters it.
  The sonata is the independent test.
- The Tosti figures rest on ten systems (2,061 signs and letters).
