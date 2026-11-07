"""Lyrics for pieces that come without them.

The Palestrina kern files carry no text and two thirds of the JRP files
none either, but every edition the reader will meet has lyrics under every
staff. So the syllable streams of the texted CRIM voices are collected once
(`lyric_bank.json`: per voice the syllables with their word positions) and
laid under textless voices -- a syllable on the first note after a rest,
then on most notes, never on a tied continuation -- the way an editor
underlays a mass text. The label is whatever ends up printed, so the
underlay need not be good, only plausible-looking.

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


def underlay(root: Any, rng: random.Random) -> bool:
    """Lay bank syllables under every staff of a textless score (in place)."""
    seqs = bank()
    if not seqs:
        return False
    tie_end = {(t.get("endid") or "").lstrip("#") for t in root.iter(f"{MEI}tie")}
    by_staff: dict[str, list[Any]] = {}
    for staff in root.iter(f"{MEI}staff"):
        by_staff.setdefault(staff.get("n") or "?", []).append(staff)
    for staves in by_staff.values():
        seq = rng.choice(seqs)
        k = rng.randrange(len(seq))
        after_rest = True
        mid_word = False
        p_note = rng.uniform(0.45, 0.8)
        for staff in staves:
            for el in staff.iter(f"{MEI}note", f"{MEI}rest", f"{MEI}mRest", f"{MEI}chord"):
                if el.tag in (f"{MEI}rest", f"{MEI}mRest"):
                    after_rest = True
                    continue
                if el.tag == f"{MEI}note" and el.getparent().tag == f"{MEI}chord":
                    continue
                if el.get("tie") in ("m", "t") or el.get(XMLID) in tie_end or el.get("grace"):
                    continue
                if not (after_rest or mid_word or rng.random() < p_note):
                    continue
                text, pos = seq[k % len(seq)]
                k += 1
                verse = etree.SubElement(el, f"{MEI}verse")
                verse.set("n", "1")
                syl = etree.SubElement(verse, f"{MEI}syl")
                syl.set("wordpos", pos)
                if pos in ("i", "m"):
                    syl.set("con", "d")
                elif rng.random() < 0.3:
                    syl.set("con", "u")
                syl.text = text
                mid_word = pos in ("i", "m")
                after_rest = False
    return True


if __name__ == "__main__":
    print(f"{build_bank()} syllable streams -> {bank_path()}")
