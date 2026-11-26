"""A piece's lyrics, typed in once, put right what Lector misread in them.

Lector reads the text under the notes syllable by syllable, and the small
type of a print is where it errs most: `pen- set` for `pen- ser`, `beu- reux`,
`commmmme`, a hyphen lost (`por _ _ te`) or a word broken (`tour nen- te`).
The piece's text, typed in once as the print or the poem has it (plan
`lyrics`; line breaks, hyphens and spacing as they come), is what every voice
is matched to:

- WORDS. A voice's syllables are joined into words by their hyphens, verse
  by verse (each `>` line under a voice line is a verse). `_`, `*` and a bare
  `-` (a note without a syllable of its own) are passed over and stay.
- MATCHING. A voice runs through the text in order. It may go back to sing a
  phrase again (cheapest from where a phrase begins: after a stop or a line
  break) and it may leave words out. Its words are matched to the text's as a
  whole: the cheapest path through both (dynamic programming), a read word
  against a word of the text by edit distance on its letters alone (case,
  accents, apostrophes and punctuation folded away; a `?` of the read is a
  letter Lector could not make out). Two read words can be one word of the
  text (a hyphen lost), one read word two of the text (an elision, or a space
  lost). A read word too unlike the text's word it meets is left as read,
  and listed.
- WRITING. A matched word is spelled as the text spells it, cut into as many
  syllables as the read had, where the read cut it (the read's letters
  aligned to the text's), each syllable on the note it was on: no syllable
  moves to another note, and `_` stays `_`. A cut inside a word takes `-`;
  two words on one note are joined by `_` (an elision). A syllable whose
  respelling is more than half unlike it is no misreading but a cut the
  read and the text do not share: then the whole word stays as read.
- AS PRINTED. Only the spelling is the text's. The punctuation around a
  word and the case of its first letter are the print's (a voice ends and
  begins its phrases where the poem's lines do not), the case the text's
  only where that first letter is itself misread (`blais` for `Mais`); the
  apostrophe the one the print uses most.
- STRICT. Every syllable from the text, none left as read. The voices are
  matched as they are without it (but that two read words may be one of the
  text, or one two, wherever together they are more like it than apart:
  `ob- Herz` for `ohn Herz`); then no read word is too unlike the
  text's word it meets to be respelled (`id` -> `ich`), and one matched to
  no word of the text (a syllable the text does not have) holds the
  syllable before: `_`. So does a read syllable that meets
  no letter of the text's word (`O- o` for `O`), and a note too many where a
  word is sung on more notes than it has syllables (as typed, else as it is
  sung most).
- ONE CUT PER WORD. A word is cut into its syllables the same way wherever
  it is sung on as many notes: as the text typed in cuts it, if it is typed
  with its hyphens (`A-ma-ril-li`); else as a cut just put right in the text
  being edited (`chosen`: kept in the text typed in from then on, as its
  hyphens); else where Lector's read cuts it in most of its places (the
  print's cut: what an earlier correction or respelling made of it does not
  count), then as most places have it now, the first at a tie. Each
  syllable stays on its note: only where the word is cut moves.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from itertools import accumulate
from typing import Any

import numpy as np
from rapidfuzz.distance import Levenshtein
from rapidfuzz.process import cdist

VOICE_START = re.compile(r"^(\s*)([A-Za-z][\w .'-]{0,31}?)\s*:\s*")    # as editor.VOICE_START
TOKEN = re.compile(r"\S+")
NO_TEXT = {"_", "*", "-"}       # a note without a syllable of its own
STOPS = ".,;:!?"                # a word ending in one ends a phrase

ACCEPT = 0.6        # a read word at least this like the text's word it is matched to is respelled ...
ACCEPT_HELD = 0.5   # ... or this like, where the words before and after it follow the text too
NOT_IN_TEXT = 0.65  # a read word matched to no word of the text (as costly as one 35 % like it)
MERGE = 0.1         # two read words for one of the text, or one for two ...
BETTER = 0.1        # ... where together they are this much likelier than either alone
AGAIN_PHRASE = 0.25  # going back to a phrase's start (a voice repeating its text)
AGAIN = 0.6          # going back elsewhere
SKIP = 0.35          # leaving one word of the text out ...
SKIP_MORE = 0.1      # ... and each further one
ENTER = 0.4          # a voice beginning at a phrase further on (else ENTER + SKIP)


@dataclass
class Slot:
    """A lyric token with a syllable: where it is written, and what it says."""
    ln: int
    a: int
    z: int
    tok: str
    voice: str

    @property
    def hyphen(self) -> bool:
        return self.tok.endswith("-")

    @property
    def core(self) -> str:
        return self.tok[:-1] if self.hyphen else self.tok


@dataclass
class Word:
    slots: list[Slot]
    key: str = ""


@dataclass
class TextWord:
    text: str           # as typed, with its punctuation
    key: str            # its letters, folded
    phrase: bool        # it begins a phrase
    split: tuple[int, ...] = ()   # typed with its hyphens: each syllable's letters (A-ma-ril-li: 1 2 3 2)


@dataclass
class Result:
    text: str
    changed: list[dict[str, Any]] = field(default_factory=list)
    unmatched: list[dict[str, Any]] = field(default_factory=list)
    words: int = 0      # words of the text typed in
    matched: int = 0    # read words matched to one of them
    recut: int = 0      # places of a word cut again as the word is cut elsewhere
    chosen: dict[str, tuple[int, ...]] = field(default_factory=dict)   # cuts put right in the text: to keep


# --- folding: what is compared ---------------------------------------------------------
UNREAD = "?"         # what Lector writes for a letter it cannot read (`da?`, `?ier,`)
UNREAD_KEY = "\x01"  # ... as it is compared: a letter like no other
APOSTROPHES = "'’ʼ`´"


def folded(s: str, read: bool = False) -> tuple[str, list[int]]:
    """`s`'s letters and digits, lower case and without accents, and for each
    the index of the character of `s` it comes from. In a `read` syllable a
    `?` is a letter Lector could not read."""
    out: list[str] = []
    at: list[int] = []
    for i, ch in enumerate(s):
        if read and ch == UNREAD:
            out.append(UNREAD_KEY)
            at.append(i)
            continue
        for c in unicodedata.normalize("NFKD", ch).lower():
            if c.isalnum():
                out.append(c)
                at.append(i)
    return "".join(out), at


def fold(s: str, read: bool = False) -> str:
    return folded(s, read)[0]


def edges(s: str, read: bool = False) -> tuple[str, str, str]:
    """`s` as (what precedes its first letter, its letters and what lies
    between them, what follows its last letter): `«Ah,` -> ('«', 'Ah', ',')."""
    _, at = folded(s, read)
    if not at:
        return s, "", ""
    return s[:at[0]], s[at[0]:at[-1] + 1], s[at[-1] + 1:]


# --- the text typed in -----------------------------------------------------------------
def text_words(lyrics: str) -> list[TextWord]:
    """The words of the lyrics typed in. A hyphen inside a word (`Ky-ri-e`)
    joins it, and says where it is cut into syllables; `_` parts two words
    (`comme_il`); a word after a stop or at the start of a line begins a
    phrase."""
    words: list[TextWord] = []
    for line in lyrics.replace("\r\n", "\n").split("\n"):
        new_line = True
        for raw in re.split(r"[\s_]+", line.strip()):
            parts = INNER_HYPHEN.split(raw)
            raw = "".join(parts).strip("-–—")
            key = fold(raw)
            if not key:
                if raw and words and any(c in STOPS for c in raw):
                    new_line = True                 # a stop on its own ends the phrase
                continue
            phrase = new_line or not words or words[-1].text.rstrip("»”’'\")]").endswith(tuple(STOPS))
            lengths = tuple(len(fold(p)) for p in parts)
            words.append(TextWord(raw, key, phrase, lengths if len(parts) > 1 and all(lengths) else ()))
            new_line = False
    return words


INNER_HYPHEN = re.compile(r"(?<=\w)[-­](?=\w)")   # a hyphen (or soft hyphen) inside a word


def with_splits(lyrics: str, chosen: dict[str, tuple[int, ...]]) -> str:
    """The lyrics typed in, each word of `chosen` (by its letters) written
    with its hyphens where it is cut: `schönste,` -> `schön-ste,`."""
    def recut(m: re.Match[str]) -> str:
        tok = m.group(0)
        joined = INNER_HYPHEN.sub("", tok)
        split = chosen.get(fold(joined))
        if not split or sum(split) != len(fold(joined)):
            return tok
        return "".join(cut(joined, split))
    return re.sub(r"[^\s_]+", recut, lyrics)


# --- the lyrics of the work file -------------------------------------------------------
def streams(text: str, voices: list[str]) -> dict[tuple[str, int], list[Slot]]:
    """Every voice's syllables, verse by verse, in the order the work file
    writes them: {(voice, verse): [Slot, …]} (verses from 1)."""
    out: dict[tuple[str, int], list[Slot]] = {}
    voice: str | None = None
    verse = 0
    last: tuple[str, int] | None = None     # ("voice" | "lyric", indent) of the line above
    for ln, line in enumerate(text.split("\n")):
        code = line.split("//", 1)[0]
        if not code.strip():
            continue
        indent = len(code) - len(code.lstrip())
        body = code.lstrip()
        m = VOICE_START.match(code)
        if m and m.group(2).strip() in voices:
            voice, verse, last = m.group(2).strip(), 0, ("voice", indent)
            continue
        if body.startswith(">") and not body.startswith(">>"):
            if voice is None:
                continue
            verse += 1
            last = ("lyric", indent)
            start = indent + 1
        elif last is not None and last[0] == "lyric" and indent > last[1] and voice is not None:
            start = indent                       # a lyric line going on
        else:
            if body.startswith("## ") or not (last and indent > last[1]):
                last = None
            if body.startswith("## "):
                voice = None
            continue
        key = (voice, verse)
        for t in TOKEN.finditer(code, start):
            tok = t.group(0)
            if tok in NO_TEXT or not fold(tok.rstrip("-"), read=True):
                continue
            out.setdefault(key, []).append(Slot(ln, t.start(), t.end(), tok, voice))
    return out


def read_words(slots: list[Slot]) -> list[Word]:
    """A voice's syllables joined into its words by their hyphens."""
    words: list[Word] = []
    cur: list[Slot] = []
    for s in slots:
        cur.append(s)
        if not s.hyphen:
            words.append(Word(cur))
            cur = []
    if cur:
        words.append(Word(cur))
    for w in words:
        w.key = "".join(fold(s.core, read=True) for s in w.slots)
    return words


# --- matching --------------------------------------------------------------------------
def _sims(a: list[str], b: list[str]) -> np.ndarray:
    if not a or not b:
        return np.zeros((len(a), len(b)), dtype=np.float32)
    return cdist(a, b, scorer=Levenshtein.normalized_similarity, dtype=np.float32)


def align(read: list[Word], text: list[TextWord], strict: bool = False) -> list[tuple[int, int, int, int, float]]:
    """The cheapest path of a voice's words through the text: one step per
    match, (first read word, read words, first text word, text words, how
    alike), the read words left unmatched not among them. `strict`: two
    read words may be one of the text, or one two, wherever together they are
    more like it than apart and at least half like it (else a word not in
    the text, left as read and seen, would be swallowed by its neighbour:
    strict holds it instead)."""
    R, N = len(read), len(text)
    if not R or not N:
        return []

    def joins(together: float, a: float, b: float) -> bool:
        if strict:
            return together > max(a, b) and together >= ACCEPT_HELD
        return together >= max(a, b) + BETTER
    rk, tk = [w.key for w in read], [w.key for w in text]
    s11 = _sims(rk, tk)
    s21 = _sims([rk[i] + rk[i + 1] for i in range(R - 1)], tk)
    s12 = _sims(rk, [tk[j] + tk[j + 1] for j in range(N - 1)])
    inf = float("inf")
    again = [AGAIN_PHRASE if w.phrase else AGAIN for w in text]
    enter = [0.0] + [ENTER if w.phrase else ENTER + SKIP for w in text[1:]]
    # best[r][j]: r read words taken, the last text word taken j; start[r]: none taken yet
    best = [[inf] * N for _ in range(R + 1)]
    back: list[list[tuple[Any, ...] | None]] = [[None] * N for _ in range(R + 1)]
    start = [r * NOT_IN_TEXT for r in range(R + 1)]
    for r in range(R):
        row = best[r]
        # the cheapest way to arrive at each text word j, and from where: ("start",) or ("at", i)
        arrive = [inf] * N
        came: list[tuple[Any, ...] | None] = [None] * N
        suffix, suffix_at = inf, -1
        for j in range(N - 1, -1, -1):           # back to j from i >= j: a phrase again
            if row[j] < suffix:
                suffix, suffix_at = row[j], j
            if suffix + again[j] < arrive[j]:
                arrive[j], came[j] = suffix + again[j], ("at", suffix_at)
        lead, lead_at = inf, -1                   # on to j from i <= j - 2: words left out
        for j in range(N):
            if start[r] + enter[j] < arrive[j]:
                arrive[j], came[j] = start[r] + enter[j], ("start",)
            if j >= 1 and row[j - 1] < arrive[j]:
                arrive[j], came[j] = row[j - 1], ("at", j - 1)
            if j >= 2:
                if row[j - 2] - SKIP_MORE * (j - 2) < lead:
                    lead, lead_at = row[j - 2] - SKIP_MORE * (j - 2), j - 2
                cost = lead + SKIP + SKIP_MORE * (j - 2)
                if cost < arrive[j]:
                    arrive[j], came[j] = cost, ("at", lead_at)
        nxt = best[r + 1]
        for i in range(N):                        # read word r not in the text
            if row[i] + NOT_IN_TEXT < nxt[i]:
                nxt[i], back[r + 1][i] = row[i] + NOT_IN_TEXT, ("none", i)
        for j in range(N):
            if arrive[j] == inf:
                continue
            c = arrive[j] + 1.0 - float(s11[r, j])
            if c < nxt[j]:
                nxt[j], back[r + 1][j] = c, ("match", r, 1, j, 1, came[j])
            # two words for one only where together they are likelier than either alone:
            # else a word that is not in the text would be swallowed by its neighbour
            if r + 1 < R and joins(float(s21[r, j]), float(s11[r, j]), float(s11[r + 1, j])):
                c = arrive[j] + 1.0 - float(s21[r, j]) + MERGE
                if c < best[r + 2][j]:
                    best[r + 2][j], back[r + 2][j] = c, ("match", r, 2, j, 1, came[j])
            if j + 1 < N and joins(float(s12[r, j]), float(s11[r, j]), float(s11[r, j + 1])):
                c = arrive[j] + 1.0 - float(s12[r, j]) + MERGE
                if c < nxt[j + 1]:
                    nxt[j + 1], back[r + 1][j + 1] = c, ("match", r, 1, j, 2, came[j])
    end = min(range(N), key=lambda j: best[R][j])
    if start[R] <= best[R][end]:
        return []
    steps: list[tuple[int, int, int, int, float]] = []
    r, j = R, end
    while r > 0:
        b = back[r][j]
        if b is None:
            break
        if b[0] == "none":
            r, j = r - 1, b[1]
            continue
        _, r0, nr, j0, nt, came_from = b
        sim = {(1, 1): s11, (2, 1): s21, (1, 2): s12}[(nr, nt)][r0, j0]
        steps.append((r0, nr, j0, nt, float(sim)))
        if came_from[0] == "start":
            break                                 # the words before it: none matched
        r, j = r0, came_from[1]
    steps.reverse()
    return steps


# --- writing ---------------------------------------------------------------------------
VOWELS = set("aeiouy")
# the consonants a syllable may begin with, beyond one (Latin, Italian, French, German): where
# the text has letters the read lacks at a cut, the next syllable takes as many as it can
ONSETS = {"bl", "br", "ch", "chr", "cl", "cr", "dr", "fl", "fr", "gl", "gn", "gr", "kl", "kn", "kr", "pf", "ph",
          "pl", "pr", "ps", "sc", "sch", "schl", "schm", "schn", "schr", "schw", "scr", "sk", "sl", "sm", "sn",
          "sp", "spl", "spr", "st", "str", "sv", "sw", "th", "thr", "tr", "tw", "wr", "zw"}


def _onset(target: str, q: int) -> int:
    """How many consonants the syllable beginning at target[q] begins with,
    if a syllable can begin so (else -1)."""
    k = q
    while k < len(target) and target[k] not in VOWELS:
        k += 1
    if k == len(target) or not any(c in VOWELS for c in target[:q]):
        return -1                                  # a syllable each side needs its vowel
    n = k - q
    return n if n <= 1 or target[q:k] in ONSETS else -1


def _cut_at(p: int, ops: Any, bounds: set[int], target: str = "") -> int:
    """Where a cut after the read's p-th letter falls in the text's word(s):
    at a word's start where it can; among letters of the text the read lacks,
    where the next syllable begins with as many consonants as a syllable may
    (un-ge-zwun-gen, pen-ser); else after them."""
    cands: list[int] = []
    for op in ops:
        i1, i2, j1, j2 = op.src_start, op.src_end, op.dest_start, op.dest_end
        if not i1 <= p <= i2:
            continue
        if op.tag == "insert":
            cands += list(range(j1, j2 + 1))
        elif op.tag == "delete":
            cands.append(j1)
        else:
            cands.append(j1 + round((p - i1) * (j2 - j1) / max(1, i2 - i1)))
    if not cands:
        return p
    lo, hi = min(cands), max(cands)
    at_word = [q for q in sorted(bounds) if lo <= q <= hi]
    if at_word:
        return at_word[-1]
    if target and hi > lo:
        best = max(range(lo, hi + 1), key=lambda q: (_onset(target, q), q))
        if _onset(target, best) >= 0:
            return best
    return hi


def _letters(words: list[str]) -> tuple[str, list[tuple[int, int]], set[int]]:
    """`words` (one or two, as typed) as one run of folded letters: the run,
    each letter's (word, index in it), and where each word after the first
    begins in the run."""
    letters: list[tuple[int, int]] = []
    bounds: set[int] = set()
    target = ""
    for w, word in enumerate(words):
        f, at = folded(word)
        if w:
            bounds.add(len(target))
        target += f
        letters += [(w, i) for i in at]
    return target, letters, bounds


def _read_cuts(cores: list[str], target: str, bounds: set[int]) -> list[int]:
    """Where the read's syllables `cores` are cut, as places in the text's
    letters `target` (the read's letters aligned to the text's)."""
    read = ""
    cuts_read = []
    for c in cores:
        read += fold(c, read=True)
        cuts_read.append(len(read))
    ops = Levenshtein.opcodes(read, target)
    return [_cut_at(p, ops, bounds, target) for p in cuts_read[:-1]]


def respell(cores: list[str], words: list[str], strict: bool = False) -> list[str] | None:
    """`words` of the text (one or two, as typed) cut into len(cores) syllables
    where the read's syllables `cores` are cut, with `-` where a cut is inside
    a word and `_` where two words share a syllable. None where they cannot
    be cut so (fewer letters than syllables). `strict`: a read syllable that
    meets no letter of the text's (a syllable too many, `O- o` for `O`) is a
    note holding the syllable before, `_`."""
    target, letters, bounds = _letters(words)
    cuts = _read_cuts(cores, target, bounds)
    if strict:
        for i in range(len(cuts)):
            cuts[i] = min(max(cuts[i], cuts[i - 1] if i else 0), len(target))
        return _write(words, letters, [0, *cuts, len(target)])
    if len(target) < len(cores):
        return None
    for i in range(len(cuts)):                    # every syllable a letter at least
        cuts[i] = max(cuts[i], (cuts[i - 1] if i else 0) + 1)
    for i in range(len(cuts) - 1, -1, -1):
        cuts[i] = min(cuts[i], len(target) - (len(cuts) - i))
    spans = [0, *cuts, len(target)]
    if any(b <= a for a, b in zip(spans, spans[1:])):
        return None
    return _write(words, letters, spans)


def cut(word: str, split: tuple[int, ...] | list[int]) -> list[str]:
    """One word, as written, cut into syllables of `split` letters each (its
    folded letters: punctuation and apostrophes do not count): `Amarilli,`,
    (1, 2, 3, 2) -> A- ma- ril- li,"""
    target, letters, _ = _letters([word])
    return _write([word], letters, [0, *accumulate(split)][:-1] + [len(target)])


def _snapped(word: str, cuts: list[int], split: tuple[int, ...] | list[int]) -> list[str]:
    """Strict: a word cut at `cuts` (places in its letters) on a voice that
    sings it on another number of notes than its syllables `split` (as typed,
    or as most of its places cut it). Each cut goes to the syllables' cut
    nearest it; a note left without letters holds the syllable before (`_`),
    a note with two syllables sings them as one. Each note keeps its place."""
    target, letters, _ = _letters([word])
    typed = [0, *accumulate(split)]
    cuts = [min(typed, key=lambda t: (abs(t - p), t)) for p in cuts]
    return _write([word], letters, [0, *cuts, len(target)])


def _write(words: list[str], letters: list[tuple[int, int]], spans: list[int]) -> list[str]:
    """The syllables `spans` cut `words` into (places in their letters; an
    empty one is a note without a syllable of its own, `_`), with `-` where a
    cut is inside a word and `_` where two words share a syllable."""
    k = len(spans) - 1
    # each word's first and last letter, counted in `target`
    w_first: dict[int, int] = {}
    w_last: dict[int, int] = {}
    for t, (w, _) in enumerate(letters):
        w_first.setdefault(w, t)
        w_last[w] = t
    out: list[str] = []
    for s in range(k):
        if spans[s + 1] <= spans[s]:
            out.append("_")
            continue
        a, z = spans[s], spans[s + 1] - 1          # the syllable's first and last letter
        wa, wz = letters[a][0], letters[z][0]
        pieces: list[str] = []
        for w in range(wa, wz + 1):
            word = words[w]
            # from the word's start where the syllable begins it (its leading marks with it),
            # else from the syllable's first letter (what lies between two syllables of a
            # word, an apostrophe, goes with the one before)
            begin = 0 if w > wa or a == w_first[w] else letters[a][1]
            # to the word's end where the syllable ends it (its punctuation with it),
            # else up to the next syllable's first letter
            end = len(word) if w < wz or z == w_last[w] else letters[z + 1][1]
            pieces.append(word[begin:end])
        inside = z != w_last[wz]                   # the word goes on in the next syllable
        out.append("_".join(pieces) + ("-" if inside else ""))
    return out


def as_printed(new: str, old: str, first: bool) -> str:
    """The syllable `new`, respelled from the text, written as the print has
    `old` (the read): the print's punctuation around it (a voice punctuates
    where it ends a phrase, which the text cannot know), and in a word's
    `first` syllable the print's case (it capitalizes where a voice begins a
    phrase, the text typed in where its lines begin) -- unless that first
    letter is itself misread (`blais` for `Mais`): then the text's. The
    spelling, and so what lies between the letters, is the text's. The
    print's marks before a syllable go only to one that begins its word, its
    marks after only to one that ends it: a read syllable that comes to stand
    inside a word (`setz,` read for `frei`'s first half) brings none in."""
    hyphen = new.endswith("-")
    _, letters, _ = edges(new[:-1] if hyphen else new)
    lead, was, trail = edges(old[:-1] if old.endswith("-") else old, read=True)
    if first and letters and was and was[0].isalpha() and fold(was[0]) == fold(letters[0]):
        letters = (letters[0].upper() if was[0].isupper() else letters[0].lower()) + letters[1:]
    return (lead if first else "") + letters + ("" if hyphen else trail) + ("-" if hyphen else "")


def close(old: str, new: str) -> bool:
    """Whether a read syllable and its respelling are near enough to be the
    same syllable misread: at most half its letters changed (one, in a short
    one). A cut the read and the text do not share would else hand a syllable
    another's text (`Pe- che` -> `c- he`)."""
    a, b = fold(old, read=True), fold(new)
    return Levenshtein.distance(a, b) <= max(1, (len(a) + 1) // 2)


def apostrophe(slots: list[Slot]) -> str | None:
    """The apostrophe the read writes most (the print's: ' or ’), if any."""
    counts = {c: sum(s.tok.count(c) for s in slots) for c in APOSTROPHES}
    best = max(counts, key=counts.get)
    return best if counts[best] else None


def _held(steps: list[tuple[int, int, int, int, float]], k: int) -> bool:
    """Whether step k's neighbours follow the text on both sides of it."""
    r0, nr, j0, nt, _ = steps[k]
    before = k > 0 and steps[k - 1][2] + steps[k - 1][3] == j0 and steps[k - 1][0] + steps[k - 1][1] == r0
    after = k + 1 < len(steps) and steps[k + 1][2] == j0 + nt and steps[k + 1][0] == r0 + nr
    return before and after


def _written(cores: list[str], tws: list[TextWord], spelt: list[str], strict: bool) -> list[str] | None:
    """The syllables a voice's read syllables `cores` are written as, put to
    the text's word(s) `tws` (spelled `spelt`): cut as the text is typed, where
    it is typed with its hyphens and sung on as many notes; else where the
    read cut it. Strict, never None."""
    k = len(cores)
    if len(tws) == 1 and tws[0].split:
        if len(tws[0].split) == k:
            return cut(spelt[0], tws[0].split)
        if strict:
            target, _, bounds = _letters(spelt[:1])
            return _snapped(spelt[0], _read_cuts(cores, target, bounds), tws[0].split)
    return respell(cores, spelt, strict)


def correct(text: str, voices: list[str], lyrics: str, strict: bool = False,
            chosen: dict[str, tuple[int, ...]] | None = None, as_read: str | None = None) -> Result:
    """The work file `text` with its lyrics matched to `lyrics` (see the
    module): the text with the matched words respelled and every word cut as
    it is cut elsewhere, what changed and the read words left as read, where
    they now are (line, columns from 0). `strict`: none left as read.
    `chosen`: words whose cut was just put right in `text` ({letters: each
    syllable's letters}, `splits_changed`): cut so everywhere. `as_read`: the
    piece as Lector read it, whose cuts say how a word is cut (else the cut
    most places have)."""
    words = text_words(lyrics)
    res = Result(text, words=len(words))
    if not words:
        return res
    edits: dict[tuple[int, int], tuple[int, str]] = {}   # (line, start) -> (end, new token)
    left: list[Slot] = []
    found = streams(text, voices)
    mark = apostrophe([s for slots in found.values() for s in slots])
    spelt = [re.sub(f"[{APOSTROPHES}]", mark, w.text) if mark else w.text for w in words]
    for slots in found.values():
        read = read_words(slots)
        taken: set[int] = set()
        steps = align(read, words, strict)
        for k, (r0, nr, j0, nt, sim) in enumerate(steps):
            group = [s for w in read[r0:r0 + nr] for s in w.slots]
            if not strict and sim < ACCEPT and not (sim >= ACCEPT_HELD and _held(steps, k)):
                continue
            new = _written([s.core for s in group], words[j0:j0 + nt], spelt[j0:j0 + nt], strict)
            if new is None:
                continue
            starts = {id(w.slots[0]) for w in read[r0:r0 + nr]}
            new = [tok if tok == "_" else as_printed(tok, s.tok, id(s) in starts) for s, tok in zip(group, new)]
            if not strict and not all(close(s.core, tok.rstrip("-")) for s, tok in zip(group, new)):
                continue
            taken.update(range(r0, r0 + nr))
            res.matched += nr
            for s, tok in zip(group, new):
                if tok != s.tok:
                    edits[(s.ln, s.a)] = (s.z, tok)
        out_of_text = [s for i, w in enumerate(read) if i not in taken for s in w.slots]
        if strict:                                # none left as read: held
            edits.update({(s.ln, s.a): (s.z, "_") for s in out_of_text})
        else:
            left += out_of_text
    _one_cut(found, edits, words, chosen or {}, res, strict, _read_slots(found, text, as_read, voices) if as_read else None)
    lines = text.split("\n")
    shift: dict[int, list[tuple[int, int]]] = {}          # per line: (old start, length change)
    for (ln, a), (z, tok) in sorted(edits.items()):
        shift.setdefault(ln, []).append((a, len(tok) - (z - a)))

    def moved(ln: int, a: int) -> int:
        return a + sum(d for at, d in shift.get(ln, []) if at < a)

    old_lines = list(lines)
    for (ln, a), (z, tok) in sorted(edits.items(), reverse=True):
        lines[ln] = lines[ln][:a] + tok + lines[ln][z:]
    res.text = "\n".join(lines)
    systems = _systems(old_lines)
    for (ln, a), (z, tok) in sorted(edits.items()):
        at = moved(ln, a)
        res.changed.append({"ln": ln, "a": at, "z": at + len(tok), "old": old_lines[ln][a:z], "new": tok,
                            "voice": _voice_of(old_lines, ln), "system": systems[ln]})
    for s in sorted(left, key=lambda s: (s.ln, s.a)):
        at = moved(s.ln, s.a)
        res.unmatched.append({"ln": s.ln, "a": at, "z": at + (s.z - s.a), "word": s.tok, "voice": s.voice,
                              "system": systems[s.ln]})
    return res


Place = list[tuple[Slot, str]]       # a word where a voice sings it: its syllables, as written


def _words_of(slots: list[Slot], edits: dict[tuple[int, int], tuple[int, str]] | None = None) -> list[Place]:
    """A voice's syllables as they are to be written (`edits` in), joined into
    words by their hyphens; a note made `_` has none."""
    out: list[Place] = []
    cur: Place = []
    for s in slots:
        tok = edits[(s.ln, s.a)][1] if edits and (s.ln, s.a) in edits else s.tok
        if tok in NO_TEXT:
            continue
        cur.append((s, tok))
        if not tok.endswith("-"):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def _cut_of(place: Place) -> tuple[str, str, tuple[int, ...]] | None:
    """A word's syllables as (the word written whole, its letters, each
    syllable's letters); None for an elision (two words on one note) or a
    syllable without letters."""
    cores = [t[:-1] if t.endswith("-") else t for _, t in place]
    if any("_" in c for c in cores):
        return None
    split = tuple(len(fold(c, read=True)) for c in cores)
    if 0 in split:
        return None
    return "".join(cores), "".join(fold(c, read=True) for c in cores), split


def _read_slots(found: dict[tuple[str, int], list[Slot]], text: str, read: str,
                voices: list[str]) -> dict[tuple[int, int], Slot]:
    """Each syllable of `text` with the one Lector read on its note (`read`,
    the piece as read): by voice, verse and system, where both have as many."""
    def by_system(streamed: dict[tuple[str, int], list[Slot]], t: str) -> dict[tuple[str, int, int], list[Slot]]:
        systems = _systems(t.split("\n"))
        out: dict[tuple[str, int, int], list[Slot]] = {}
        for (voice, verse), slots in streamed.items():
            for s in slots:
                out.setdefault((voice, verse, systems[s.ln]), []).append(s)
        return out
    now, was = by_system(found, text), by_system(streams(read, voices), read)
    out: dict[tuple[int, int], Slot] = {}
    for at, slots in now.items():
        old = was.get(at, [])
        if len(old) == len(slots):
            out.update({(s.ln, s.a): r for s, r in zip(slots, old)})
    return out


def _as_read(place: Place, whole: str, read_of: dict[tuple[int, int], Slot]) -> tuple[int, ...] | None:
    """The cut of a word where Lector's read cut it (its syllables respelled
    to the word), or None where its read is not known."""
    rs = [read_of.get((s.ln, s.a)) for s, _ in place]
    if not read_of or any(r is None for r in rs):
        return None
    new = respell([r.core for r in rs if r is not None], [whole])
    return tuple(len(fold(t[:-1] if t.endswith("-") else t)) for t in new) if new else None


def _one_cut(found: dict[tuple[str, int], list[Slot]], edits: dict[tuple[int, int], tuple[int, str]],
             words: list[TextWord], chosen: dict[str, tuple[int, ...]], res: Result, strict: bool = False,
             read_of: dict[tuple[int, int], Slot] | None = None) -> None:
    """Every word of the text cut the same way wherever it is sung on as many
    notes (the module's ONE CUT PER WORD), into `edits`. Strict, a place with
    more notes than the word has syllables (as typed, else where it is sung
    most) is cut so too, a note left over holding the syllable (`_`)."""
    read_of = read_of or {}
    known = {w.key for w in words}
    typed: dict[tuple[str, int], tuple[int, ...]] = {}
    for w in words:
        if w.split:
            typed.setdefault((w.key, len(w.split)), w.split)
    places: dict[tuple[str, int], list[tuple[Place, str, tuple[int, ...]]]] = {}
    for slots in found.values():
        for place in _words_of(slots, edits):
            c = _cut_of(place)
            if c and c[1] in known:
                places.setdefault((c[1], len(c[2])), []).append((place, c[0], c[2]))
    usual: dict[tuple[str, int], tuple[int, ...]] = {}
    for (key, n), here in places.items():
        counts = Counter(split for _, _, split in here)
        printed = Counter(sp for place, whole, _ in here if (sp := _as_read(place, whole, read_of)))
        untouched = Counter(split for place, _, split in here if not any((s.ln, s.a) in edits for s, _ in place))
        # the cut Lector read in most places, else the one most places not respelled now have,
        # else most places; a tie: the first
        usual[(key, n)] = typed.get((key, n)) or max(
            [*printed, *counts], key=lambda sp: (printed[sp], untouched[sp], counts[sp]))
        mine, was = chosen.get(key), typed.get((key, n))
        if mine is not None and len(mine) == n:
            # kept as typed hyphens where it cuts another place again, or the typed hyphens otherwise
            if mine != was and (was is not None or any(split != mine for _, _, split in here)):
                res.chosen[key] = mine
            usual[(key, n)] = mine
    sung: dict[str, tuple[int, ...]] = {}        # strict: each word's syllables, as typed or sung most
    if strict:
        for w in words:
            if w.split:
                sung.setdefault(w.key, w.split)
        for (key, n), here in sorted(places.items(), key=lambda kv: -len(kv[1])):
            sung.setdefault(key, usual[(key, n)])
    for (key, n), here in places.items():
        ref = sung.get(key)
        for place, whole, split in here:
            if ref is not None and n > len(ref):
                new = _snapped(whole, list(accumulate(split))[:-1], ref)
            elif split != usual[(key, n)]:
                new = cut(whole, usual[(key, n)])
            else:
                continue
            if [t for _, t in place] == new:
                continue
            res.recut += 1
            for (s, _), tok in zip(place, new):
                if tok != s.tok:
                    edits[(s.ln, s.a)] = (s.z, tok)
                else:
                    edits.pop((s.ln, s.a), None)


def splits_changed(before: str, after: str, voices: list[str]) -> dict[str, tuple[int, ...]]:
    """The words `after` cuts otherwise than `before` where both sing them
    (the same word, by its letters, in the same voice, verse and system): a
    cut put right by hand, to be carried to the word's other places -- {its
    letters: each syllable's letters in `after`}."""
    old, new = _places(before, voices), _places(after, voices)
    out: dict[str, tuple[int, ...]] = {}
    for at, now in new.items():
        was = old.get(at, [])
        sm = SequenceMatcher(None, [k for k, _ in was], [k for k, _ in now], autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                for (_, s0), (key, s1) in zip(was[i1:i2], now[j1:j2]):
                    if s0 != s1:
                        out[key] = s1
    return out


def _places(text: str, voices: list[str]) -> dict[tuple[str, int, int], list[tuple[str, tuple[int, ...]]]]:
    """Each voice's words, verse by verse and system by system: (letters, cut)."""
    systems = _systems(text.split("\n"))
    out: dict[tuple[str, int, int], list[tuple[str, tuple[int, ...]]]] = {}
    for (voice, verse), slots in streams(text, voices).items():
        for place in _words_of(slots):
            c = _cut_of(place)
            if c:
                out.setdefault((voice, verse, systems[place[0][0].ln]), []).append((c[1], c[2]))
    return out


def _systems(lines: list[str]) -> list[int]:
    """Each line's system (its `## ` block, from 1; 0 = the header)."""
    out, k = [], 0
    for line in lines:
        if line.startswith("## "):
            k += 1
        out.append(k)
    return out


def _voice_of(lines: list[str], ln: int) -> str:
    for i in range(ln, -1, -1):
        m = VOICE_START.match(lines[i])
        if m and not lines[i].lstrip().startswith(">"):
            return m.group(2).strip()
    return ""
