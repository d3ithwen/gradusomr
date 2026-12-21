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

    python -m gradusomr.corpus.lyrics        # (re)build the bank from CRIM
"""
from __future__ import annotations

import json
import random
from functools import lru_cache
from pathlib import Path
from typing import Any

from lxml import etree

from gradusomr.paths import corpus_dir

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
             p_note: tuple[float, float] = (0.45, 0.8), even: bool = False, slurs: bool = False) -> bool:
    """Lay bank words under every staff of a textless score (in place), or
    under `staves` only, phrase by phrase (`place`): a syllable on a share
    `p_note` (drawn per staff) of the notes that need none. A word's last
    syllable before a melisma gets an extender line most of the time; with
    `slurs` the melisma is slurred, as a song's voice prints it."""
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
        seq = rng.choice(seqs)
        ws = Words(seq, rng.randrange(len(seq)))
        share = rng.uniform(*p_note)
        phrase: list[Any] = []

        def lay() -> None:
            nonlocal k, ws
            keys = [_pitch(el) for el in phrase]
            got = place(keys, ws, rng, share, even) if phrase else []
            for _ in range(3):                       # no words of this text fit: another text
                if not phrase or any(g is not None for g in got):
                    break
                seq2 = rng.choice(seqs)
                ws = Words(seq2, rng.randrange(len(seq2)))
                got = place(keys, ws, rng, share, even)
            for i, (el, put) in enumerate(zip(phrase, got)):
                if put is None:
                    continue
                text, pos, melisma = put
                verse = etree.SubElement(el, f"{MEI}verse")
                verse.set("n", "1")
                syl = etree.SubElement(verse, f"{MEI}syl")
                syl.set("wordpos", pos)
                if pos in ("i", "m"):
                    syl.set("con", "d")
                elif melisma and rng.random() < 0.85:
                    syl.set("con", "u")
                syl.text = text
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
