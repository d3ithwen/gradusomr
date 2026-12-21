"""Lyrics for pieces that come without them.

The Palestrina kern files carry no text and two thirds of the JRP files
none either, but every edition the reader will meet has lyrics under every
staff. So the syllable streams of the texted CRIM voices are collected once
(`lyric_bank.json`: per voice the syllables with their word positions) and
laid under textless voices the way an editor underlays a mass text, by
the rules every underlay keeps (`place`): whole words between two rests (no
word runs over a rest), a syllable on a phrase's first note and on every
note that repeats the one before, never on a tied continuation, a melisma
only over changing notes. The label is whatever ends up printed, so the
words need not fit the music, only be laid as a singer's would be.

A second bank holds a song's words, by language (`song_bank.json`, v6): the
syllables of the Lieder corpus's songs (German, English, French, ...) and,
since it has ten Italian songs only, Italian verse divided as it is sung
(`texts/italian.txt`, `italian`). The vocal pages take a share of them too:
an edition's text is not always Latin. Two syllables on one note are joined
by `‿` in both banks; on the page they stand under the elision's tie, or
with a space between them (`ELISION_TIED`), and the label says which.

    python -m gradusomr.corpus.lyrics        # (re)build the banks from CRIM and the Lieder corpus
"""
from __future__ import annotations

import json
import random
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from lxml import etree

from gradusomr.paths import corpus_dir

TEXTS = Path(__file__).resolve().parent / "texts"
# the languages of a song's words, and of the song words under a vocal page
SONG_LANGUAGES = {"IT": 0.35, "DE": 0.25, "EN": 0.2, "FR": 0.2}
VOCAL_SONG_WORDS = 0.35    # the share of textless vocal voices sung in one of them, the rest in Latin
ELISION_TIED = 0.6         # the share of elisions printed with their tie; the others with a space
BOLD_WORDS = 0.25          # the share of songs with their words in bold (the old plates' heavy type)
SMUFL_ELISION = ("\ue550", "\ue551", "\ue552")

MEI = "{http://www.music-encoding.org/ns/mei}"
XMLID = "{http://www.w3.org/XML/1998/namespace}id"


def bank_path() -> Path:
    return corpus_dir() / "lyric_bank.json"


def build_bank() -> int:
    seqs: list[list[list[str]]] = []
    for f in sorted((corpus_dir() / "crim").glob("*.mei")):
        try:
            root = etree.parse(str(f), etree.XMLParser(recover=True, huge_tree=True)).getroot()
        except Exception:  # noqa: BLE001
            continue
        voices: dict[str, list[list[str]]] = {}
        for staff in root.iter(f"{MEI}staff"):
            for syl in staff.iter(f"{MEI}syl"):
                text = "".join(syl.itertext()).strip()
                if text:
                    voices.setdefault(staff.get("n") or "?", []).append([text, syl.get("wordpos") or "s"])
        seqs += [v for v in voices.values() if len(v) >= 20]
    bank_path().write_text(json.dumps(seqs, ensure_ascii=False), encoding="utf-8")
    return len(seqs)


# --- a song's words ------------------------------------------------------------------------
def syllable_text(texts: list[str], cons: list[str]) -> str:
    """The syllable(s) under one note, from a verse's `syl` elements: MusicXML
    cuts one syllable where its typeface changes (h|ätt|’s) and writes an
    elision as a character of the music font or as `con="b"`. An elision is `‿`.
    Hyphens and extender strokes typed into the text (`- ait`, a word going on
    from the line before) are not part of it."""
    out = ""
    for k, t in enumerate(texts):
        t = " ".join(t.split())
        if t in SMUFL_ELISION:
            out = out.rstrip("‿") + "‿"
            continue
        out += t + ("‿" if cons[k] == "b" and k + 1 < len(texts) else "")
    for ch in SMUFL_ELISION:
        out = out.replace(ch, "‿")
    return out.replace("\u035c", "‿").replace("\xad", "").strip("‿ -_")


_IT_VOWELS = "aeiouàèéìòóùáíúïü"
_IT_STRONG = "aeoàèéìòóùáíúïü"             # a vowel that is its own syllable beside another strong one
_IT_ONSETS = {"ch", "gh", "gn", "gl", "sc", "qu", "chr", "chl", "ghr"} \
    | {c + r for c in "bcdfgptv" for r in "lr"}


def _it_word(word: str) -> list[str]:
    """One Italian word (its punctuation and apostrophes on it) in syllables."""
    low = word.lower()
    vow = [c in _IT_VOWELS for c in low]
    for k in range(1, len(low)):
        if low[k - 1] == "q" and low[k] == "u":
            vow[k] = False                                     # qu- is a consonant
    nuclei: list[tuple[int, int]] = []
    k = 0
    while k < len(low):
        if not vow[k]:
            k += 1
            continue
        j = k + 1
        while j < len(low) and vow[j]:                         # a diphthong: at most one strong vowel
            if low[j] in _IT_STRONG and any(c in _IT_STRONG for c in low[k:j]):
                break
            j += 1
        nuclei.append((k, j))
        k = j
    if len(nuclei) < 2:
        return [word]
    cuts = []
    for (_, a), (b, _) in zip(nuclei, nuclei[1:]):
        mid = low[a:b]
        letters = [i for i, c in enumerate(mid) if c.isalpha()]
        n = len(letters)
        if n <= 1:
            cuts.append(a)
            continue
        plain = "".join(mid[i] for i in letters)
        take = 1                                               # the letters that open the next syllable
        for size in (3, 2):
            tail = plain[-size:]
            if n >= size and (tail in _IT_ONSETS or (tail[0] == "s" and len(tail) > 1 and tail[1] != "s"
                                                     and (len(tail) == 2 or tail[1:] in _IT_ONSETS))):
                take = size
                break
        cuts.append(a + letters[n - take])
    parts = [word[i:j] for i, j in zip([0, *cuts], [*cuts, len(word)])]
    return [p for p in parts if p]


def italian(text: str, rng: random.Random) -> list[list[list[str]]]:
    """Verse as syllable streams, one a poem: [text, word position] pairs. Two
    words that meet in vowels share a note most of the time (`se‿un`), as they
    are sung; the typographic apostrophe, as prints set it."""
    out = []
    for poem in re.split(r"\n\s*\n", text):
        lines = [ln for ln in poem.splitlines() if ln.strip() and not ln.startswith("#")]
        seq: list[list[str]] = []
        for w in " ".join(lines).replace("'", "’").split():
            syls = _it_word(w)
            if not any(c.isalpha() for c in w):
                continue
            pos = ["s"] if len(syls) == 1 else ["i", *["m"] * (len(syls) - 2), "t"]
            if seq and seq[-1][1] in ("s", "t") and "‿" not in seq[-1][0] and seq[-1][0][-1].lower() in _IT_VOWELS \
                    and w[0].lower() in _IT_VOWELS + "h" and rng.random() < 0.7:
                seq[-1][0] += "‿" + syls[0]
                before = seq[-1][1]                            # the word before ends on this note
                seq[-1][1] = ("s" if len(syls) == 1 else "i") if before == "s" else ("t" if len(syls) == 1 else "m")
                syls, pos = syls[1:], pos[1:]
            seq += [[t, p] for t, p in zip(syls, pos)]
        if len(seq) >= 20:
            out.append(seq)
    return out


def song_bank_path() -> Path:
    return corpus_dir() / "song_bank.json"


def _song_streams(job: tuple[str, str]) -> tuple[str, list[list[list[str]]]]:
    """A song's syllables: one stream per sung staff and verse."""
    from gradusomr.render.engrave import load_mei  # noqa: PLC0415

    path, language = job
    try:
        root = etree.fromstring(load_mei(Path(path)).encode("utf-8"), etree.XMLParser(recover=True, huge_tree=True))
    except Exception:  # noqa: BLE001
        return language, []
    streams: dict[tuple[str, str], list[list[str]]] = {}
    for staff in root.iter(f"{MEI}staff"):
        for verse in staff.iter(f"{MEI}verse"):
            syls = list(verse.iter(f"{MEI}syl"))
            text = syllable_text(["".join(s.itertext()) for s in syls], [s.get("con") or "" for s in syls])
            if any(c.isalpha() for c in text):
                streams.setdefault((staff.get("n") or "?", verse.get("n") or "1"), []).append(
                    [text, syls[0].get("wordpos") or "s"])
    seen: list[list[list[str]]] = []
    for s in streams.values():
        if len(s) >= 20 and s not in seen:                     # a choir's voices often sing the same words
            seen.append(s)
    return language, seen


def build_song_bank(workers: int = 12) -> dict[str, int]:
    import multiprocessing as mp  # noqa: PLC0415

    manifest = Path(__file__).resolve().parent / "manifests" / "lieder" / "files.json"
    jobs = []
    for f in json.loads(manifest.read_text(encoding="utf-8")):
        p = corpus_dir() / "lieder" / f"{f['id']}.mxl"         # not the held-out songs: they are not there
        if f["language"] in SONG_LANGUAGES and p.exists():
            jobs.append((str(p), f["language"]))
    out: dict[str, list[list[list[str]]]] = {k: [] for k in SONG_LANGUAGES}
    with mp.Pool(workers) as pool:
        for language, streams in pool.imap(_song_streams, jobs, chunksize=8):
            out[language] += streams
    rng = random.Random(0)
    text = (TEXTS / "italian.txt").read_text(encoding="utf-8")
    for _ in range(3):                                         # with other elisions each time
        out["IT"] += italian(text, rng)
    song_bank_path().write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return {k: sum(len(s) for s in v) for k, v in out.items()}


@lru_cache(maxsize=1)
def song_bank() -> dict[str, list[list[list[str]]]]:
    p = song_bank_path()
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def pick_stream(rng: random.Random, songs: float) -> list[list[str]]:
    """A syllable stream: with chance `songs` one of the song bank's, else Latin."""
    have = {k: w for k, w in SONG_LANGUAGES.items() if song_bank().get(k)}
    if have and rng.random() < songs:
        return rng.choice(song_bank()[rng.choices(list(have), weights=list(have.values()))[0]])
    return rng.choice(bank())


def pick_stream_other(rng: random.Random, seq: list[list[str]]) -> list[list[list[str]]]:
    """The streams of a language other than the one `seq` is in (Latin: any)."""
    have = [k for k, v in song_bank().items() if v and not any(seq is x for x in v)]
    return song_bank()[rng.choice(have)] if have else bank()


def put_syllable(note: Any, text: str, pos: str, con: str | None, rng: random.Random, n: str = "1",
                 style: str | None = None) -> None:
    """A verse under a note, `style` "italic" or "bold". An elision (`‿`) is printed with its tie (MEI's
    `con="b"`) or as two syllables a space apart."""
    verse = etree.SubElement(note, f"{MEI}verse")
    verse.set("n", n)
    parts = [t for t in text.split("‿") if t]
    if len(parts) > 1 and rng.random() >= ELISION_TIED:
        parts = [" ".join(parts)]
    for k, t in enumerate(parts):
        syl = etree.SubElement(verse, f"{MEI}syl")
        syl.set("wordpos", pos)
        if k + 1 < len(parts):
            syl.set("con", "b")
        elif con:
            syl.set("con", con)
        if style:
            rend = etree.SubElement(syl, f"{MEI}rend")
            rend.set("fontweight" if style == "bold" else "fontstyle", style)
            rend.text = t
        else:
            syl.text = t


@lru_cache(maxsize=1)
def bank() -> list[list[list[str]]]:
    p = bank_path()
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


Word = list[tuple[str, str]]          # a word's syllables with their positions (s, i, m, t)


class Words:
    """A stream's whole words, from the first that begins at or after `k`,
    round and round (a stray middle or end syllable is passed over)."""

    def __init__(self, seq: list[list[str]], k: int):
        self.seq, self.k, self.ahead = seq, k, []

    def _next(self) -> Word | None:
        seq, n = self.seq, len(self.seq)
        for _ in range(n + 1):
            text, pos = seq[self.k % n]
            self.k += 1
            if pos == "s":
                return [(text, "s")]
            if pos != "i":
                continue
            w = [(text, "i")]
            while len(w) < 12:
                text, pos = seq[self.k % n]
                if pos not in ("m", "t"):
                    break                            # the word ends unfinished
                w.append((text, pos))
                self.k += 1
                if pos == "t":
                    break
            if w[-1][1] != "t":
                w[-1] = (w[-1][0], "t" if len(w) > 1 else "s")
            return w
        return None

    def fit(self, need: int, target: int, most: int) -> list[Word] | None:
        """The next run of words with `need` to `most` syllables in all, as
        near `target` as the stream allows; words are skipped only where none
        from here on fit (looking 40 words ahead, then 400). The words used
        and skipped are consumed."""
        for look in (40, 400):
            run = self._fit(need, target, most, look)
            if run is not None:
                return run
        return None

    def _fit(self, need: int, target: int, most: int, look: int) -> list[Word] | None:
        while len(self.ahead) < look:
            w = self._next()
            if w is None:
                break
            self.ahead.append(w)
        for start in range(len(self.ahead)):
            total, best = 0, None
            for end in range(start, len(self.ahead)):
                total += len(self.ahead[end])
                if total > most:
                    break
                if total >= need and (best is None or abs(total - target) < abs(best[1] - target)):
                    best = (end + 1, total)
            if best is not None:
                run = self.ahead[start:best[0]]
                del self.ahead[:best[0]]
                return run
        return None


def place(keys: list[Any], ws: Words, rng: random.Random, share: float,
          even: bool = False) -> list[tuple[str, str, bool] | None]:
    """Whole words under one phrase: the notes between two rests, a tied
    continuation left out, `keys` their pitches. A syllable goes on the first
    note and on every note that repeats the one before (sung on one syllable
    it would be one note, or tied), and on about `share` of the others; a note
    without one carries the syllable before it (a melisma) -- spread evenly
    over the phrase (`even`, a song) or anywhere (a motet's long melismas).
    No word runs over a rest. -> per note (text, word position, a melisma
    follows) or None."""
    n = len(keys)
    forced = [i == 0 or keys[i] == keys[i - 1] for i in range(n)]
    need = sum(forced)
    target = min(n, max(need, round(n * share)))
    chosen = ws.fit(need, target, n)
    if chosen is None:
        return [None] * n                            # no run of words fits (rare): the phrase stays textless
    total = sum(len(w) for w in chosen)
    slots = {i for i in range(n) if forced[i]}
    free = [i for i in range(n) if not forced[i]]
    extra = total - need
    if even:
        for _ in range(extra):                       # into the longest run of notes without one
            best, i = (0, 0), 0
            while i < n:
                j = i
                while j < n and j not in slots:
                    j += 1
                if j - i > best[1] - best[0]:
                    best = (i, j)
                i = j + 1
            slots.add(rng.randrange(*best))
    else:
        slots |= set(rng.sample(free, extra))
    order = sorted(slots)
    out: list[tuple[str, str, bool] | None] = [None] * n
    syls = [s for w in chosen for s in w]
    for k, (i, (text, pos)) in enumerate(zip(order, syls)):
        nxt = order[k + 1] if k + 1 < len(order) else n
        out[i] = (text, pos, nxt > i + 1)
    return out


def _pitch(el: Any) -> Any:
    if el.tag == f"{MEI}chord":
        return tuple(sorted((n.get("pname"), n.get("oct")) for n in el.iter(f"{MEI}note")))
    return el.get("pname"), el.get("oct")


def underlay(root: Any, rng: random.Random, staves: set[str] | None = None,
             p_note: tuple[float, float] = (0.45, 0.8), even: bool = False, slurs: bool = False,
             songs: float = VOCAL_SONG_WORDS, second: float = 0.0) -> bool:
    """Lay bank words under every staff of a textless score (in place), or
    under `staves` only, phrase by phrase (`place`): a syllable on a share
    `p_note` (drawn per staff) of the notes that need none. A word's last
    syllable before a melisma gets an extender line most of the time; with
    `slurs` the melisma is slurred, as a song's voice prints it. The words are
    the song bank's on a share `songs` of the staves; `second` is the chance of
    a second line of words under the first, in another language, in italics most
    of the time (Tosti's songs print two): the label stays the first line."""
    seqs = bank()
    if not seqs:
        return False
    tie_end = {(t.get("endid") or "").lstrip("#") for t in root.iter(f"{MEI}tie")}
    by_staff: dict[str, list[Any]] = {}
    for staff in root.iter(f"{MEI}staff"):
        if staves is None or staff.get("n") in staves:
            by_staff.setdefault(staff.get("n") or "?", []).append(staff)
    k = 0
    for staves_n in by_staff.values():
        seq = pick_stream(rng, songs)
        ws = Words(seq, rng.randrange(len(seq)))
        under = rng.choice(pick_stream_other(rng, seq)) if second and rng.random() < second else None
        under_at = rng.randrange(len(under)) if under else 0
        under_style = "italic" if rng.random() < 0.8 else None
        first_style = "bold" if even and rng.random() < BOLD_WORDS else None
        share = rng.uniform(*p_note)
        phrase: list[Any] = []

        def lay() -> None:
            nonlocal k, ws, under_at
            keys = [_pitch(el) for el in phrase]
            got = place(keys, ws, rng, share, even) if phrase else []
            for _ in range(3):                       # no words of this text fit: another text
                if not phrase or any(g is not None for g in got):
                    break
                seq2 = pick_stream(rng, songs)
                ws = Words(seq2, rng.randrange(len(seq2)))
                got = place(keys, ws, rng, share, even)
            for i, (el, put) in enumerate(zip(phrase, got)):
                if put is None:
                    continue
                text, pos, melisma = put
                con = "d" if pos in ("i", "m") else "u" if melisma and rng.random() < 0.85 else None
                put_syllable(el, text, pos, con, rng, style=first_style)
                if under:                            # the other language's words, syllable for syllable
                    t2, p2 = under[under_at % len(under)]
                    under_at += 1
                    put_syllable(el, t2, p2, "d" if p2 in ("i", "m") else None, rng, "2", under_style)
                if slurs and melisma and rng.random() < 0.85:
                    j = next((j for j in range(i + 1, len(got)) if got[j] is not None), len(got))
                    a, z = el.get(XMLID), phrase[j - 1].get(XMLID)
                    measure = next(el.iterancestors(f"{MEI}measure"), None)
                    if a and z and measure is not None:
                        k += 1
                        slur = etree.SubElement(measure, f"{MEI}slur")
                        slur.set(XMLID, f"melisma{k}")
                        slur.set("startid", f"#{a}")
                        slur.set("endid", f"#{z}")
            phrase.clear()

        for staff in staves_n:
            for el in staff.iter(f"{MEI}note", f"{MEI}rest", f"{MEI}mRest", f"{MEI}chord"):
                if el.tag in (f"{MEI}rest", f"{MEI}mRest"):
                    lay()
                    continue
                if el.tag == f"{MEI}note" and el.getparent().tag == f"{MEI}chord":
                    continue
                if el.get("tie") in ("m", "t") or el.get(XMLID) in tie_end or el.get("grace"):
                    continue
                phrase.append(el)
        lay()
    return True


if __name__ == "__main__":
    print(f"{build_bank()} syllable streams -> {bank_path()}")
    print(f"a song's syllables by language: {build_song_bank()} -> {song_bank_path()}")
