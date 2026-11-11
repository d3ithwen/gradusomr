"""Note-level score of a transcription against its reference, for piano music.

Gradus's `compare` pairs voices and holds one note per onset, which suits
part books, not a grand staff of chords and inner voices that Lector reads in
other voice splits than the edition's. Here every note of the whole score
counts on its own: the notes of both scores come from Verovio's timemap
(sounding pitch, onset and length in quarters, ties merged, grace notes left
out), grouped by measure; the measures are aligned in order, so a missed or
extra barline costs its own bar and not the rest of the piece, and within a
measure a note is matched by its offset from the barline and its MIDI pitch
(`exact` also by its length).

    s = score(mine_mei, ref_mei)   # {"ref": 812, "mine": 790, "matched": 760, "exact": 731, ...}
"""
from __future__ import annotations

import json
from collections import Counter
from fractions import Fraction

from lxml import etree

MEI_NS = "http://www.music-encoding.org/ns/mei"
Note = tuple[Fraction, int, Fraction]          # offset in its measure, MIDI pitch, length


def _without_graces(mei: str) -> str:
    """Grace notes out (they take their time from a neighbour), and arpeggio
    signs (Verovio's timemap rolls the chord: its notes would start apart)."""
    root = etree.fromstring(mei.encode("utf-8"))
    xid = "{http://www.w3.org/XML/1998/namespace}id"
    gone: set[str] = set()
    for el in list(root.iter(f"{{{MEI_NS}}}note", f"{{{MEI_NS}}}chord", f"{{{MEI_NS}}}arpeg")):
        if (el.get("grace") or el.tag.endswith("arpeg")) and el.getparent() is not None:
            gone.update(x.get(xid) for x in el.iter() if x.get(xid))
            el.getparent().remove(el)
    # and what points at them (a slur from a grace note): Verovio crashes on a dangling id
    for el in list(root.iter()):
        refs = [(el.get(a) or "").replace("#", " ").split() for a in ("startid", "endid", "plist")]
        if any(r in gone for rs in refs for r in rs) and el.getparent() is not None:
            el.getparent().remove(el)
    # repeat barlines too: the notes are read once, in order, and Verovio's
    # timemap crashes on repeats that do not pair up (a transcription's `:|` twice)
    for m in root.iter(f"{{{MEI_NS}}}measure"):
        for side in ("left", "right"):
            if (m.get(side) or "").startswith("rpt"):
                m.set(side, "single")
    # and the playing order a MusicXML import adds (the timemap would follow it)
    for el in list(root.iter(f"{{{MEI_NS}}}expansion")):
        el.getparent().remove(el)
    return etree.tostring(root, encoding="unicode")


def _q(x: float) -> Fraction:
    return Fraction(x).limit_denominator(96)


def measures(mei: str) -> list[list[Note]]:
    """The score's notes, measure by measure, from Verovio's timemap."""
    import verovio  # noqa: PLC0415 - heavy, and only needed here

    tk = verovio.toolkit()
    tk.setOptions({"xmlIdSeed": 1})
    if not tk.loadData(_without_graces(mei)):
        raise ValueError("verovio cannot load the MEI")
    tm = tk.renderToTimemap({"includeMeasures": True})
    if isinstance(tm, str):
        tm = json.loads(tm)
    starts: list[Fraction] = []
    on: dict[str, Fraction] = {}
    off: dict[str, Fraction] = {}
    for ent in tm:
        q = _q(ent.get("qstamp", 0.0))
        if ent.get("measureOn"):
            starts.append(q)
        for nid in ent.get("on", []):
            on.setdefault(nid, q)
        for nid in ent.get("off", []):
            off[nid] = q
    out: list[list[Note]] = [[] for _ in starts] or [[]]
    for nid, q in on.items():
        vals = tk.getMIDIValuesForElement(nid)
        if isinstance(vals, str):
            vals = json.loads(vals)
        pitch = vals.get("pitch") if vals else None
        if pitch is None:
            continue
        m = max((k for k, s in enumerate(starts) if s <= q), default=0)
        base = starts[m] if starts else Fraction(0)
        out[m].append((q - base, int(pitch), off.get(nid, q) - q))
    return out


def _matched(a: list[Note], b: list[Note], exact: bool) -> int:
    if exact:
        return sum((Counter(a) & Counter(b)).values())
    return sum((Counter((o, p) for o, p, _ in a) & Counter((o, p) for o, p, _ in b)).values())


def align(mine: list[list[Note]], ref: list[list[Note]]) -> list[tuple[int, int]]:
    """Measure pairs (mine, ref) in order that match the most notes."""
    n, m = len(mine), len(ref)
    best = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            best[i][j] = max(best[i + 1][j], best[i][j + 1], best[i + 1][j + 1] + _matched(mine[i], ref[j], False))
    pairs: list[tuple[int, int]] = []
    i = j = 0
    while i < n and j < m:
        here = _matched(mine[i], ref[j], False)
        if best[i][j] == best[i + 1][j + 1] + here and (here or (best[i][j] == best[i + 1][j + 1])):
            pairs.append((i, j))
            i, j = i + 1, j + 1
        elif best[i][j] == best[i + 1][j]:
            i += 1
        else:
            j += 1
    return pairs


def score(mine_mei: str, ref_mei: str) -> dict[str, int]:
    mine, ref = measures(mine_mei), measures(ref_mei)
    pairs = align(mine, ref)
    return {"ref": sum(len(x) for x in ref), "mine": sum(len(x) for x in mine),
            "matched": sum(_matched(mine[i], ref[j], False) for i, j in pairs),
            "exact": sum(_matched(mine[i], ref[j], True) for i, j in pairs),
            "ref_measures": len(ref), "mine_measures": len(mine),
            "aligned_measures": sum(1 for i, j in pairs if _matched(mine[i], ref[j], False))}
