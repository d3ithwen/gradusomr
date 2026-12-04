# Copied from Gradus (server/scripts/omr/compare.py) by tools/vendor_gradus.py -- change it there, then copy again.
"""Hold a transcription against a reference MEI (a Gradus version, another
edition): note by note per voice, tied notes merged, at the reference's
pitch (`--transpose P4` moves the transcription; spelling is kept), and
syllable by syllable. Voices are paired by what they share, not by order.

`fetch` saves the canonical MEI of a dev-catalogue score, the usual reference.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from music21 import converter, interval as m21interval, note as m21note

from text2music.core import compile_text

from .work import assemble, parse_work


@dataclass(frozen=True)
class Ev:
    onset: Fraction
    dur: Fraction
    midi: int
    name: str
    lyric: str


def mei_of(path: Path, keep_ficta: bool) -> str:
    """MEI of a transcription: an .mei as it is, a work file assembled, a
    text2music file compiled."""
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".mei":
        return text
    if any(line.startswith("## ") for line in text.splitlines()):
        text = assemble(parse_work(text), keep_ficta=keep_ficta)
    return compile_text(text).mei


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFD", text)
    return "".join(c for c in text if c.isalpha()).lower()


def parts(mei: str, iv: m21interval.Interval | None) -> list[tuple[str, list[Ev]]]:
    score = converter.parse(mei, format="mei")
    # a staff's name: its label attribute or <label> child (Gradus MEI often has neither)
    labels = [attr or child for attr, child in re.findall(
        r'<staffDef\b(?:[^>]*?\blabel="([^"]*)")?[^>]*?/?>(?:\s*<label>([^<]*)</label>)?', mei)]
    out: list[tuple[str, list[Ev]]] = []
    for i, part in enumerate(getattr(score, "parts", [score]), 1):
        evs: list[Ev] = []
        for n in part.stripTies().flatten().notes:
            p = max(n.pitches, key=lambda x: x.midi) if not isinstance(n, m21note.Note) else n.pitch
            if iv is not None:
                p = p.transpose(iv)
            lyric = " ".join(l.text for l in n.lyrics if l.text) if n.lyrics else ""
            evs.append(Ev(Fraction(n.getOffsetInHierarchy(part)).limit_denominator(96),
                          Fraction(n.quarterLength).limit_denominator(96), p.midi, p.nameWithOctave, lyric))
        named = labels[i - 1] if i <= len(labels) else ""
        out.append((part.partName or named or f"staff {i}", evs))
    return out


def _overlap(a: list[Ev], b: list[Ev]) -> float:
    sa = {(e.onset, e.midi) for e in a}
    sb = {(e.onset, e.midi) for e in b}
    return len(sa & sb) / max(1, len(sa), len(sb))


def pair(mine: list[tuple[str, list[Ev]]], ref: list[tuple[str, list[Ev]]]) -> list[tuple[int, int, float]]:
    scored = sorted(((_overlap(a[1], b[1]), i, j) for i, a in enumerate(mine) for j, b in enumerate(ref)),
                    reverse=True)
    used_i: set[int] = set()
    used_j: set[int] = set()
    out: list[tuple[int, int, float]] = []
    for s, i, j in scored:
        if i not in used_i and j not in used_j:
            out.append((i, j, s))
            used_i.add(i)
            used_j.add(j)
    return sorted(out)


def _at(onset: Fraction, bar_q: Fraction) -> str:
    bar = int(onset // bar_q) + 1
    return f"m{bar} b{float(onset - (bar - 1) * bar_q + 1):g}"


def compare(mine_mei: str, ref_mei: str, iv: m21interval.Interval | None,
            bar_q: Fraction = Fraction(4), lyrics: bool = True) -> list[str]:
    mine, ref = parts(mine_mei, iv), parts(ref_mei, None)
    lines: list[str] = []
    tot_ref = tot_exact = tot_len = 0
    for i, j, share in pair(mine, ref):
        (name, a_evs), (rname, b_evs) = mine[i], ref[j]
        a = {e.onset: e for e in a_evs}
        b = {e.onset: e for e in b_evs}
        exact = length_only = 0
        diffs: list[str] = []
        for off in sorted(set(a) | set(b)):
            x, y = a.get(off), b.get(off)
            if x and y:
                if x.midi == y.midi:
                    if x.dur == y.dur:
                        exact += 1
                    else:
                        length_only += 1
                        diffs.append(f"{_at(off, bar_q)} {x.name}: length {x.dur} vs {y.dur}")
                    if x.name != y.name:
                        diffs.append(f"{_at(off, bar_q)} spelled {x.name} vs {y.name}")
                else:
                    diffs.append(f"{_at(off, bar_q)} pitch {x.name} vs {y.name}"
                                 + ("" if x.dur == y.dur else f" (length {x.dur} vs {y.dur})"))
            elif x:
                diffs.append(f"{_at(off, bar_q)} only in the transcription: {x.name} {x.dur}")
            elif y:
                diffs.append(f"{_at(off, bar_q)} only in the reference: {y.name} {y.dur}")
        tot_ref += len(b)
        tot_exact += exact
        tot_len += length_only
        lines.append(f"\n== {name} ~ {rname} (shared {share:.0%}): reference {len(b)} notes, "
                     f"transcription {len(a)}; exact {exact}, other length {length_only}")
        lines += ["   " + d for d in diffs]
        if lyrics:
            both = [o for o in a if o in b]
            sa = sum(1 for o in both if _norm(a[o].lyric))
            sb = sum(1 for o in both if _norm(b[o].lyric))
            ld = [o for o in both if _norm(a[o].lyric) != _norm(b[o].lyric)]
            lines.append(f"   lyrics: syllables {sa} vs {sb}, {len(both) - len(ld)} of {len(both)} notes agree")
            lines += [f"     {_at(o, bar_q)} {a[o].lyric!r} vs {b[o].lyric!r}" for o in ld[:15]]
            if len(ld) > 15:
                lines.append(f"     … {len(ld) - 15} more")
    if tot_ref:
        lines.append(f"\nTOTAL: reference {tot_ref} notes; exact {tot_exact} ({100 * tot_exact / tot_ref:.1f} %), "
                     f"right pitch other length {tot_len}")
    return lines
