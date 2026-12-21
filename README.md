# gradusomr — optical music recognition for early printed polyphony and figured bass

gradusomr reads printed part music (a mass, a book of madrigals, a continuo
print), piano music and songs with piano into **text2music**, a plain-text
score notation, and compiles that to **MEI**. A trained reader, **Lector** (a 24.7 M-parameter
CNN + transformer), reads each staff as printed glyphs: clefs, signatures,
notes and rests, ties, lyrics under the notes, editorial accidentals above
them, mensuration signs and figured bass, figures inside a held note
included. Decoding the glyphs into a work file, checking it and compiling
it is deterministic. A local web GUI splits a whole print into its pieces
and lets you proofread each system against the page before you build the
MEI.

| Test | Result |
|---|---|
| SEILS (*Il Lauro secco*), held out, engraved | 99.65 % of the notes exact, end to end |
| Figured SEILS, figures drawn inside held notes | figures 99.4 % right by text, 93.5 % by text and place |
| Five held-out Mozart sonata movements (grand staff) | 99.0 % of the notes found, 99.5 % of those written right |
| 14 held-out songs with piano (OpenScore Lieder) | 96.1 % of the notes found, 97.3 % of those written right |

These are clean engraved pages. Old plate scans read less well: on ten
systems of Tosti's songs, lector-v6.1 gets 3.5 % of the voice's signs, 4.2 %
of the piano's and 9.1 % of the lyrics' letters wrong
([docs/lector-v6.md](docs/lector-v6.md), "Results").

How Lector is built and trained, and why it reads glyphs rather than
pitches: [ARCHITECTURE.md](ARCHITECTURE.md).

## Quick start

Python 3.11 or later. Developed and tested on Windows 11 (a CUDA GPU helps;
the CPU reads too, slower); other systems are untested.

```
python -m venv .venv
.venv\Scripts\activate                 # Linux/macOS: source .venv/bin/activate
pip install torch                       # or the build for your CUDA, from pytorch.org
pip install -e ".[dev]"
python -m gradusomr.model.fetch         # the trained reader, lector-v6.1 (98 MB)
```

Then:

```
python -m gradusomr.infer SCORE.pdf --out out\piece --staves 5      # one piece -> out\piece\work.txt
python -m gradusomr.omr check out\piece\work.txt --layout out\piece
python -m gradusomr.omr assemble out\piece\work.txt out\piece\piece.txt   # text2music + piece.mei
python -m gradusomr.gui                                           # a whole print, with proofreading
```

The model and data go to `~/gradusomr/data` (`GRADUSOMR_HOME` /
`GRADUSOMR_DATA` move them). `--clean` cleans a scan first, `--piano` reads
grand staves; `python -m gradusomr.infer --help` lists the rest.

## Install on Windows, without Python

`gradusomr-<version>-setup.exe` installs gradusomr with everything it needs:
its own Python, the libraries and the reader, lector-v6.1 (about 1.1 GB on
disk). It installs for your Windows user, without administrator rights.
**gradusomr** in the Start menu opens it in your browser; close its window
to stop it. Your prints and everything read from them are kept in
`%USERPROFILE%\gradusomr\prints` (**gradusomr prints** in the Start menu),
and uninstalling leaves them there. The installed app reads on the
processor, no graphics card needed: a 12-page print of 20 systems took
about two minutes on a desktop PC, longer on a slower laptop.
The setup is not signed yet, so Windows may warn that it comes from an
unknown publisher ("More info", then "Run anyway").

To build the setup (Python 3.12 and [Inno Setup 6](https://jrsoftware.org/isinfo.php)):

```powershell
powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
```

It stages the app in `~\gradusomr\installer\stage\gradusomr` (it runs from
there as it is: `gradusomr.cmd`) and writes
`~\gradusomr\installer\gradusomr-<version>-setup.exe`; `-NoSetup` stops after
the stage. Downloads are checked against pinned hashes, the bundled packages
are the dev venv's versions (`packaging/windows/constraints.txt`) and torch
is its CPU build.

## What is in the repository

| Path | What |
|---|---|
| `gradusomr/` | the reader: layout fitting, Lector, decoding, the whole-print `collection`, review, editor and GUI |
| `text2music/` | the text2music compiler (0.20.0) with the theory modules its figure lines use |
| `gradusomr/omr/` | the OMR toolkit: staff and barline detection, the work-file checks and assembly, comparison with a reference MEI |
| `tools/vendor_gradus.py` | refreshes `text2music/` and `gradusomr/omr/` from Gradus |

text2music and the OMR toolkit are written in **Gradus**, a private music
analysis platform, and copied here unchanged but for their imports
(`text2music/VENDORED` names the Gradus commit). gradusomr runs without
Gradus. Only filing a print in a Gradus catalogue ("Import into Gradus" in
the GUI) needs a Gradus checkout (`GRADUS_SERVER`) and access to its
server.

## Licences

- **Code** (gradusomr, text2music, the toolkit): GNU Affero General Public
  License v3.0 or later, see [LICENSE](LICENSE).
- **Lector's weights** (the `lector-v6.1` and `lector-v5` releases): CC
  BY-NC-SA 4.0. They were trained on JRP and CRIM (CC BY-NC 4.0), the music21
  Palestrina encodings as published, the DCML Mozart sonatas (CC BY-NC-SA 4.0,
  Hentschel, Neuwirth & Rohrmeier 2021) and, v6.1, the OpenScore Lieder Corpus
  (CC0, Gotham & Jonas 2022); SEILS is held out, for evaluation only.
- The corpora themselves are not in this repository; `gradusomr.corpus.fetch`
  downloads them from their pinned sources.

# Development notes

## Setup on Windows with CUDA (once)

```powershell
powershell -ExecutionPolicy Bypass -File setup.ps1
```

Creates `~\gradusomr\venv` (torch cu126 for the RTX 2080 Ti,
verovio, resvg, PyMuPDF, music21 …). Data lives in
`~\gradusomr\data` (`GRADUSOMR_HOME` moves both, `GRADUSOMR_DATA` the
data). Not under `%LOCALAPPDATA%`: the Claude desktop app is an MSIX
package, and what it writes there lands in its private copy, which a
double-click or another terminal never sees.

Background: Gradus's `omr` skill turns a printed score into a text2music
work file with Claude doing the reading. This project trains its own
reader, Lector, on music Gradus holds, engraved in endless variations, and
plugs it into the same pipeline (layout detection, check, assemble,
compare).

## Commands (with the venv's python)

```
python -m gradusomr.corpus.fetch                  # JRP, CRIM, SEILS, Palestrina, Mozart, Lieder (pinned, as Gradus ingests them)
python -m gradusomr.corpus.lyrics                 # syllable banks for textless voices (Latin; the song languages)
python -m gradusomr.render.build --name v1 --variants 2            # corpora -> shards
python -m gradusomr.render.build --name v2 --sources synth --synth-count 6000
python -m gradusomr.train --run lector-v1 --shards v1              # train (resume: --resume)
python -m gradusomr.chain --wait <pid> ...                       # the plan unattended: v1 -> eval -> v2 -> eval
python -m gradusomr.chain --dry-run                                # which steps are done, which would run
python -m gradusomr.evaluate --ckpt <data>\runs\lector-v1\best.pt --source seils   # end to end, held out
python -m gradusomr.evaluate --ckpt <data>\runs\lector-v4\best.pt --source mozart_test --piano   # piano, note by note
python -m gradusomr.evaluate --ckpt <data>\runs\lector-v5\best.pt --source lieder_test --song   # songs: notes, words by letter
python -m gradusomr.infer SCORE.pdf --out scratch\omr\piece --pages 3-9 --staves 5 --voices Canto Alto Tenore Quinto Basso
python -m gradusomr.infer SCAN.pdf --out scratch\omr\scan --pages 2-4 --staves 5 --clean   # a scan: clean the pages first
python -m gradusomr.infer SONATA.pdf --out scratch\omr\sonata --pages 3-9 --piano --clean   # a grand staff
python -m gradusomr.collection plan MASS.pdf --out scans\out\mass --title "Missa …" --composer "…"   # a whole print
python -m gradusomr.collection build scans\out\mass                # after reviewing plan.json
python -m gradusomr.gui                                            # the same in a window (or gui.cmd)
python -m pytest tests
```

`infer` writes `work.txt` in the skill's format; continue with the skill's
own steps 4-7 (`python -m gradusomr.omr check --layout`, `assemble`, `compare`). It reads
with the newest reader it finds, `collection` too (`paths.READERS`:
`lector-v6.1`, trained on songs as well, else `lector-v5`):
voices, figured bass (figures inside a held note too) and, with
`--piano`, grand staves; `--ckpt` for another run. Give `--staves` (staves per system): systems are
fitted to that pattern, so a staff the layout cannot see is put back in its
place. Real PDFs go in `scans/` (git-ignored).

### Piano (Lector v4, 2026-11-11)

`infer --piano` reads grand staves. Lector v4 learned them: 93.0 % of the
notes of five held-out Mozart movements exact, end to end (SEILS, the vocal
test, 99.59 %, as v3). v5 and v6.1 keep piano in their
mix (see "Figures inside a held note" below). How v4 was built (the chain's
last steps; `chain --dry-run` lists what is done):

```
python -m gradusomr.corpus.fetch mozart                                    # the DCML Mozart sonatas (5 movements held out)
python -m gradusomr.render.build --name p1 --sources piano --synth-count 6000 --workers 12
python -m gradusomr.render.build --name mozart --sources mozart --variants 8 --workers 12
python -m gradusomr.train --run lector-v4 --shards v1 v2 v3 p1 mozart --workers 5 --lr 2e-4 --warmup 1000 ^
    --budget 6272000 --steps 30000 --mix piano=0.45 mozart=0.2 ^
    --init <data>\runs\lector-v3\best.pt --vocab <data>\runs\lector-v3\vocab.json
python -m gradusomr.chain                                                  # or all of it, unattended (skips what is done)
```

Or double-click `chain.cmd` (the same, in a window of its own; closing it
stops the run, starting it again resumes). Do not start a long run from a
shell inside the Claude desktop app: an app update ends everything the app
started (it killed v4's first run at step 6800).

Then `infer --piano` writes a `staves: piano` work file (RH, RH2, LH, ...) for
Gradus's own check, assemble and compare. Design, the label grammar, the
figures and what is lost: ARCHITECTURE.md, "Piano".

### Figures inside a held note (Lector v5, 2026-11-27)

A continuo print puts a figure where the harmony changes, often while the
bass holds. text2music 0.19.0 writes it with `_`, an empty place
(`f3/2.{5/3 _ 6/4}`: a 6/4 two thirds into the note), and `lector-v5` reads
it so: on figured SEILS with figures drawn inside held notes it places 354
of 593 such figures (v3 106), all figures 98.3 % right by text, 89.1 % by
text and place; plain SEILS 99.60 %, held-out Mozart 93.66 % of the notes
in the work files that compile (v4 92.98 %; one of the ten engravings does
not, a misread repeat barline). A read with `_` needs text2music 0.19.0
(bundled; Gradus dev 5501d03 or later). The chain's v5 steps built it (`build v5`,
`train lector-v5` from v4, 15000 steps). Design: ARCHITECTURE.md, "Figures
inside a held note".

A whole print (a mass, a book of madrigals) goes through `collection`:

1. `plan` finds every system and cuts the print where the number of staves
   changes. It reads each part with Lector and proposes the pieces:
   - A scan whose staff lines tilt or bow is cleaned first. By default
     `plan` decides from sample pages: it cleans when that shows the layout
     clearly more staves (`--clean` / `--no-clean` decide yourself).
   - An incipit in the original notation (a modern edition's short staves
     above a piece, Expert's "Notation originale") is left out and marks a
     start.
   - A system that lost a staff gets it back where its five lines are
     printed, or where the systems around it show it must have it.
   - A new piece starts below an incipit, at a deeply indented first system,
     at an indented system under a title as tall as the print's, or where the
     number of staves changes (not where a song's piano plays alone).
   - A start under a much smaller heading than the print's titles is a part
     ("Seconde partie"). It stays a section of its piece, or becomes a piece
     named after it when its number of voices differs.
   - A section stays inside its piece; it starts at a shallow indent, or at
     a final barline followed by a new time signature.

   Pieces are named from their text, and a mass's movements by the
   Ordinary. `plan` writes `plan.json` (the proposal), `pagemap.md` (the
   table) and `pagemap.png` (each system outlined in its piece's colour).
2. Review `plan.json`. Its `first`/`last` are `page.system`. You can retitle
   a piece, move a boundary or set `include: false`, and move a voice sung an
   octave from where it is printed (`"octaves": {"Altus": -1}`).
3. `build` writes every piece as text2music (the work file) and as MEI into
   a folder of its own that no later run overwrites:

   ```
   scans\out\<print>\builds\<date>_<time>\
       text2music\NN-title.txt    mei\NN-title.mei    warnings\NN-title.txt
       build.json (what was built, from what)   plan.json   collection.json
   ```

   The MEI of the included pieces marked done (proofread, see the review
   below) also go to `import\` with `import/collection.json`, each named by
   its piece's number. `plan` ends with a build, so every read leaves
   its text2music and MEI too. A piece over 8 voices keeps its text2music
   only: text2music compiles at most 8.
4. Optionally, Gradus files the folder as one collection (a WORK collection for a
   mass, a DATASET for a book):
   `python -m scripts.omr import DIR\import` (cwd `gradus/server` of a Gradus checkout).

### The GUI

Double-click `gui.cmd` (or `python -m gradusomr.gui`). It opens a page at
http://127.0.0.1:8770 that runs the same steps:

- **Read a new print:** choose a PDF from `scans/` (the installed app:
  `%USERPROFILE%\gradusomr\prints`; `GRADUSOMR_PRINTS` moves it) or drop one in, then
  "Read and propose the split". Scan cleaning is automatic unless you set
  it to always or never.
- **Review:** retitle pieces and choose which to import in the table. In the
  page map, click a system to start a new piece there, or click a piece's
  first system to join it to the piece before (where the two print different
  staves, it asks how: see "Systems with fewer staves"). Click a page number
  to see the page large.
- **A work in parts:** a piece keeps one number of voices (as a text2music
  variant does, its `---` parts too), so a work whose parts have other voices
  (Le Jeune's "Plessé d'une playe inhumaine": 4, 3 and 5) stays one piece per
  part. Make them parts of one work: "a part of the piece above" in the
  Pieces table, or click the next part's first system in the page map, which
  offers it where the voices differ. A "Work in parts" row above them holds
  the work's title (the first part's at first); "not a work" and "not a part"
  undo it. Gradus files a work as a WORK collection of its own inside the
  book, its parts in the book's order (`collection.json`: each part's
  `work`). Gradus finds that collection by its title, so give the work its
  title before importing it: retitled later, it is a new collection there,
  the parts move to it, and the old one is left empty.
- **Systems with fewer staves:** an edition may leave out the staves of the
  voices resting (Knüpfer's "Meer, Erd und Sonne": the sinfonia's systems
  print Vn. 1, Vn. 2 and B.c. of its seven voices, the parts parted by `||`).
  `plan` cuts there, as the number of staves changes. Click the next part's
  first system in the page map: it asks whether it is one piece or parts of
  one work. One piece keeps the voices of its widest systems. A system that
  prints fewer gives each of its staves to one of them, guessed from the
  clefs; the others rest through its bars, with its barlines. The Pieces
  table names what each such system prints. "change" sets it by hand (a
  change goes to the systems that printed the same voices too), and "back to
  the guess" undoes it (plan `staff_maps`).
- **The voices' names:** Lector names a piece's voices by how many there are
  (Cantus, Altus, Tenor, Bassus …). Click a piece's voices in the Pieces table
  ("Rename the voices" in the review, "Voices" in the editor) to name them as
  the print does, top staff first; Gradus shows them as the parts' names. The
  new names can go to the other pieces that have the old ones: tick those
  where it is the same part (a print's voice names follow its number of
  voices, so Le Jeune's Haute-Contre is an Altus in one piece and a Tenor in
  another). Ticked at first: the pieces with the same voices in the same
  clefs. The review marks and a voice's octave go along, and a piece done
  stays done; build again (and import) to carry the names into Gradus.
- **A continuo's realization:** a modern edition prints the editor's
  realization on a small staff above the figured bass. The plan leaves that
  staff out of the piece (noted in the piece's notes): Lector reads it, but
  only the voices and the bass with its figures are written, as Gradus keeps
  a continuo. The plan proposes it where the staff above the lowest is
  printed small in most of a piece's systems; in the voices dialog, "leave
  out" sets it by hand for any staff (and takes one back), for the other
  pieces of as many staves too if ticked. The review marks go along.
- **The meter:** a piece opens in the meter Lector read from its first
  system's time signature, its bars as long as most voices fill them. Click a
  piece's meter in the Pieces table ("Meter" in the editor, or change the
  `meter:` line of the header there and save) to set the one the print has,
  such as C| for bars of 2/1. Only a meter whose bars are as long fits:
  another would move every barline, so it is refused, and the dialog offers
  the ones that fit. In text2music C and C| are bars of 2/1; O, O| and C.
  are 3/1; O. is 9/2. A modern common-time C has no sign there, so it stays
  4/4. The same meter can go to the other pieces read in the same one, where
  you tick them. It is kept in `plan.json` (`meter_set`; `meter` is what
  Lector read). The review marks stay applied and a piece done stays done;
  build again to carry it into Gradus. A change further on is a token before
  its bar in one voice line, in the editor or a correction: `meter:3/2` (or
  `3/2` alone), and a mensuration sign only as `meter:C|` (a bare `C|` is no
  change). Gradus's bar check does not follow a sign's bars yet, so it may
  call them too long; the engraving is right.
- **The syntax** (F1, or "Syntax" in the editor and the review): a panel
  beside the text, not over it, so you go on typing. "Work file" is a quick
  reference of what a transcription takes (notes, values, holds, chords,
  ficta, lyrics, marks, figures, what stands at a barline, the header), each
  example checked against Gradus; "text2music in full" is text2music's own
  documentation and the work file's, read from the bundled text2music. Find
  filters both. Esc closes it before it closes the editor or the review.
- **Ficta**: an edition's editorial accidental, printed above the staff, is
  written in brackets after the note's letter (and after its own accidental,
  if it has one): `f(#)4`, `b(b)4`, `bb(n)4`. Lector reads it so, and you can
  add or correct one in the editor or a correction. The note stays as
  printed; the ficta is marked on it in the MEI the way CRIM's editions write
  one (`<supplied reason="edit"><accid … func="edit" place="above"/>`,
  `gradusomr/ficta.py`), so the transcript engraves it small above the note
  and the build sends it to Gradus, which engraves it there and hears it
  (across a tie, too). A piece imported before its ficta were carried gets
  them when it is imported again ("refreshed").
- **Review against the print** (or press R): one system at a time, the
  print as Lector read it beside the transcript as Verovio engraves it
  ("Side by side" / "Stacked" in the header, or L, puts one above the other;
  the browser keeps the choice). The
  queue starts with the flagged systems: a bar the decoder had to fill or cut,
  a problem from Gradus's checks, a staff the layout put back, nothing read.
  The flagged bar is outlined in both pictures (hover a flag to pick it out).
  - **Accept** (A) when the transcript matches the print.
  - **Correct** (C) opens the system's lines of the work file. The
    transcript follows as you type, with what Gradus still finds wrong.
    Save with Ctrl+Enter.
  - **Undo** (U) forgets the mark. J/K (or the arrows) step through the
    queue; Esc closes.
  - **Piece done** (D) once the whole piece is proofread. A piece whose
    every flagged system is reviewed is offered under the header ("Reviewed
    to the last flag: 1 done 2 done …"); one with flags still open asks
    first. The Pieces table's Done column does the same. A done piece leaves
    the review ("show the done pieces" brings it back) and goes into Gradus
    with the next build.
  - **Clefs of the piece** (under the system's header): a voice printed in
    the treble clef to be sung an octave lower (Le Jeune's Haute-Contre) is
    read an octave too high. "8 lower" moves the voice for the whole piece
    and writes it in G2v (the treble clef an octave down). Its corrections
    move with it, and a done piece stays done. The GUI then offers the same
    for the other pieces whose voice of that name is read in the same clef
    and lies as high (a print's voice names follow the number of voices, not
    the part). Kept in `plan.json` as the piece's `octaves`.

  The marks are kept in the print's `review.json`. Every later build writes
  the corrections in and drops the reviewed systems' warnings. The
  collection's description says how much was proofread. A print read again
  keeps a mark only where the system still reads the same; a piece re-cut or
  read again is open again.
- **Edit a piece** (E; "edit" in the Pieces table; in the review, E opens the
  piece at the system shown): for the errors no flag points at, a whole piece
  in three columns, as mei-friend shows an encoding:
  - left, its text2music, or ("MEI" above it) the MEI text2music makes of it,
    read only;
  - middle, the transcript as Verovio engraves it, broken into systems where
    the print breaks them;
  - right, the print's pages as Lector read them, each system outlined with
    its bars.

  Click a note in the transcript: the cursor goes to its token in the text
  and its bar lights on the print. Click a bar on the print, or move the
  cursor in the text, and the other two follow. The notes are linked by
  text2music's ids (`v1-<voice>-n<k>`); a voice whose text and engraving
  disagree from some note on is linked by bar from there, and the editor says
  so. The transcript is engraved again as you type, with what Gradus finds
  below the text (click one to go there). **Save** (Ctrl+S) keeps every system
  you changed as a correction, as Correct in the review does, and the next
  build writes it in; a system changed back to its read is accepted. The
  header (title, clefs) comes from the plan and is not saved from here, but
  for the meter: a `meter:` line changed and saved becomes the piece's meter,
  if its bars are as long as the ones read. Drag between the columns to resize them; − and + zoom the transcript
  and the print. The browser keeps both.
- **Build** the text2music and MEI. "Outputs on this PC" lists every kept
  build, with each piece's text2music and MEI to open.
- **Check with Gradus** runs the import's dry run with a local Gradus checkout
  (optional, like the import).
- **Import into Gradus** copies the MEI of the done pieces to the Gradus
  server over SSH and files them there, in the print's order. Import again as
  more pieces are done or corrected: Gradus knows each piece by the book's
  title and its file name, and adds the new ones. A piece keeps the file name
  it was first built for the import under (`file` in `plan.json`; one
  imported before that takes the name of the latest build that imported it),
  so a piece retitled or renumbered since is the same score, and Gradus takes
  its new title. Retitling the book itself would file every piece anew. A
  piece Gradus has already gets its new notes when its
  MEI changed since the last import ("refreshed" in the log), unless it was
  corrected in Gradus itself since ("kept"). It needs the server's SSH
  target (Render dashboard → gradus-api → Connect → SSH) and your Gradus
  account id ("Find accounts" lists them). Both are kept in
  `~\gradusomr\gui.json`. The SSH key is in Bitwarden's SSH agent, so
  Bitwarden must be running and unlocked: without the agent, Find accounts
  and Import refuse, and say so.

One long step runs at a time; its output is in the log at the bottom. The
page answers only on 127.0.0.1 and only to itself.

## Layout of the repo

| Path | What |
|---|---|
| `gradusomr/vocab.py` | the output vocabulary: what a staff prints |
| `gradusomr/corpus/` | fetch the corpora, lyric bank, procedural scores |
| `gradusomr/render/` | engrave variants (verovio), labels from the SVG, raster (resvg), shards |
| `gradusomr/data/dataset.py` | windows, crops, augmentation, batching |
| `gradusomr/model/lector.py` | the network |
| `gradusomr/train.py` | training + validation metrics |
| `gradusomr/decode.py` | tokens -> work file (clefs, signature, carried accidentals, ties, lyrics; piano: `piano_work_file`) |
| `gradusomr/infer.py` | PDF/images -> work file |
| `gradusomr/ties.py` | ties over a barline held against the print: missed ones read, false ones taken back (sung voices) |
| `gradusomr/layout_fit.py` | Gradus's staff/barline detection, systems fitted to the score's staff pattern |
| `gradusomr/scan.py` | `--clean`: flatten, binarize, deskew, dewarp a scanned page |
| `gradusomr/collection.py` | a whole print: pieces proposed (page map), read, built for import as one collection |
| `gradusomr/review.py` | proofreading system by system: flags, the original of each system, marks written into builds |
| `gradusomr/editor.py` | a whole piece: its work file linked note by note to its engraving and to the print; saved as review corrections |
| `gradusomr/ficta.py` | the work file's ficta (`f(#)4`) marked above their notes in the compiled MEI, for the transcript and the build |
| `gradusomr/gui/` | the local GUI over `collection` (standard-library server + one page) |
| `gradusomr/evaluate.py` | held-out pieces end to end, scored by Gradus's `compare` (piano: `notematch`) |
| `gradusomr/notematch.py` | piano scoring: every note by its offset in the bar and pitch, measures aligned |
| `gradusomr/chain.py` | runs the training plan unattended (resumes crashed runs, keeps the PC awake) |
| `gradusomr/model/fetch.py` | downloads the released reader (lector-v6.1; `fetch lector-v5` the one before) |
| `packaging/windows/` | the Windows setup: `build.ps1` stages the app (embeddable Python, CPU torch, the reader), `gradusomr.iss` makes the setup of it |
| `gradusomr/omr/` | Gradus's OMR toolkit (layout, work file, plausibility, compare), copied by `tools/vendor_gradus.py` |
| `text2music/` | Gradus's text2music compiler, copied the same way |
