"""The reader's output vocabulary: what is PRINTED on one staff, left to right.

The model transcribes glyphs, not sounding pitch. A note is its staff
position (`n.<pos>`, 0 = bottom line, 1 = the space above it, 8 = top line,
negative below), the accidental printed before it (`acc.*`) or above it as
editorial ficta (`fic.*`), and its value (`d.*`, `dot`). Turning positions
into pitches -- the clef, the key signature, the accidental a modern edition
carries through the bar -- is deterministic code (`gradusomr.decode`), so the
skill's worst misreading class (a carried accidental, a note read on the
wrong line of a bass clef) is not something the network has to learn.

One note, in order:

    [grace] [fic.X] [acc.X] n.P [ch [fic.X] [acc.X] n.P ...] d.V [dot]* [tup3] [tie] [ferm] [ly <chars> ly.-|ly.|] [fb ...|fb._]*

`ch` joins the members of a chord; `ly` opens the syllable printed under the
note, closed by `ly.-` (the word goes on, a hyphen follows) or `ly.|` (it
ends). Figured bass follows the note (and its syllable) it stands under or
over, one `fb` per figure column, left to right:

    fb f.6 f./ f.4          a 6 over a 4
    fb f.s f.6              a sharp before the 6;  `fb f.6 f.+` a raised 6
    fb f.7 fb f.6           7 then 6 under one note

Columns in succession divide their note evenly, as text2music spreads them
(`{7 6}`: the 6 halfway). A column standing elsewhere inside a held note
(from v5) is placed by `fb._`, a place where no new figure begins (text2music's
`_`): the fewest places that put each column where it stands.

    fb f.5 f./ f.3 fb._ fb f.6 f./ f.4      a dotted half: 5/3 on it, 6/4 two quarters in
    fb._ fb._ fb f.5 f./ f.3                a dotted half: 5/3 two quarters in, none on it

`f./` goes down a row; `f.0`..`f.9` are digits, `f.s f.f f.n` a sharp, flat
or natural where it is printed (before or after the number), `f.+` a plus or
the stroke through a raised figure. A rest is `r d.V [dot]* [tup3]` (or `r.bar` for a whole-bar rest;
`tup3` on a rest from v4). Staff
signs: `clef.<shape><line>[v|^]`, `key.<n><s|f>`, `time.<sign>`. Every bar
ends with its barline: `bar`, `bar.dbl`, `bar.end`, `bar.rptend`, ...

A piano staff (from v4) may print two or three voices at once, stems up and
down. A bar then reads voice by voice, the highest first, joined by `lay`:

    n.9 d.2 n.8 d.2 lay sp d.4 n.4 d.4 n.3 d.2 bar

`sp d.V [dot] [tup3]` is the stretch of the bar a voice is silent without a
printed rest (MEI's invisible space), measured against the voice above it;
a voice that stops before the barline just ends. A clef change in the bar
belongs to the staff: it is read in the first voice, where it stands. A
note under an 8va (8vb) line carries `o.8va` (`o.8vb`); its position is
where it is printed. A clef, key or time sign printed after a bar's last
note (a courtesy sign at the end of a line, for the next bar) is read last,
after every voice (v4; earlier labels read it first).

Fixed tokens are listed here; `time.*` signs and lyric characters `c.*` are
collected from the rendered data (`build_vocab`) and saved with each run.
"""
from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

PAD, BOS, EOS, UNK = "<pad>", "<bos>", "<eos>", "<unk>"
SPECIALS = [PAD, BOS, EOS, UNK]

POS_MIN, POS_MAX = -16, 24
DURS = ["L", "B", "1", "2", "4", "8", "16", "32", "64"]
ACCS = ["s", "f", "n", "x", "ff", "ss"]
CLEF_SHAPES = ["G", "F", "C"]
BARS = ["bar", "bar.dbl", "bar.end", "bar.rptend", "bar.rptstart", "bar.rptboth"]
MARKS = ["dot", "tup3", "tup", "tie", "ferm", "grace", "ch", "r", "r.bar", "ly", "ly.-", "ly.|"]
FIG_GAP = "fb._"            # a place in the note where no new figure begins (v5)
FIGURES = ["fb", "f./", "f.+", "f.s", "f.f", "f.n"] + [f"f.{d}" for d in range(10)] + [FIG_GAP]
PIANO = ["lay", "sp", "o.8va", "o.8vb"]
# a notehead above this position is outside the reading window (5 spaces over the top line)
POS_WINDOW_MAX = 17


def fixed_tokens() -> list[str]:
    out = list(SPECIALS)
    out += [f"clef.{s}{ln}{d}" for s in CLEF_SHAPES for ln in range(1, 6) for d in ("", "v", "^")]
    out += ["key.0"] + [f"key.{n}{t}" for t in "sf" for n in range(1, 8)]
    out += [f"acc.{a}" for a in ACCS] + [f"fic.{a}" for a in ACCS]
    out += [f"n.{p}" for p in range(POS_MIN, POS_MAX + 1)]
    out += [f"d.{d}" for d in DURS]
    out += BARS + MARKS
    out += ["time.?", "c.?"]
    out += FIGURES
    out += PIANO
    return out


class Vocab:
    def __init__(self, tokens: list[str]):
        self.tokens = tokens
        self.index = {t: i for i, t in enumerate(tokens)}
        self.pad, self.bos, self.eos, self.unk = (self.index[t] for t in SPECIALS)
        # the subset a CTC head predicts: everything but lyric text
        self.music = [i for i, t in enumerate(tokens) if not t.startswith("c.") and t not in SPECIALS]

    def __len__(self) -> int:
        return len(self.tokens)

    def encode(self, toks: Iterable[str]) -> list[int]:
        out = []
        for t in toks:
            i = self.index.get(t)
            if i is None:
                i = self.index["time.?"] if t.startswith("time.") else self.index["c.?"] if t.startswith("c.") else self.unk
            out.append(i)
        return out

    def decode(self, ids: Iterable[int]) -> list[str]:
        out = []
        for i in ids:
            if i == self.eos:
                break
            if i in (self.bos, self.pad):
                continue
            out.append(self.tokens[i])
        return out

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(self.tokens, ensure_ascii=False, indent=0), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> Vocab:
        return cls(json.loads(path.read_text(encoding="utf-8")))


def extend(vocab: Vocab, counts: Counter[str] | None = None) -> Vocab:
    """An earlier run's vocabulary with the tokens it lacks appended -- the fixed
    ones, and of the rendered data's (`counts`) the time signs and lyric
    characters `build_vocab` would take: every old token keeps its id, so a
    checkpoint carries over (`train --init`)."""
    have = set(vocab.tokens)
    wanted = build_vocab(counts).tokens if counts else fixed_tokens()
    return Vocab(vocab.tokens + [t for t in wanted if t not in have])


def build_vocab(counts: Counter[str], min_time: int = 20, min_char: int = 30) -> Vocab:
    tokens = fixed_tokens()
    have = set(tokens)
    extra_time = sorted(t for t, c in counts.items() if t.startswith("time.") and c >= min_time and t not in have)
    extra_char = sorted(t for t, c in counts.items() if t.startswith("c.") and c >= min_char and t not in have)
    return Vocab(tokens + extra_time + extra_char)


def syllable_tokens(text: str, cont: bool) -> list[str]:
    """`ly c.M c.e c.n ly.-` for 'Men' followed by a hyphen."""
    return ["ly"] + [f"c.{ch}" for ch in text] + ["ly.-" if cont else "ly.|"]
