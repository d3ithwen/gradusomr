"""Editorial ficta carried from the work file into the compiled MEI.

A work file writes the ficta an edition prints above the staff in brackets
after the note's letter (and after the note's own accidental, if it has one):
`f(#)4`, `b(b)4`, `bb(n)4`. Gradus compiles the piece with the ficta left
out, each note as printed. Each ficta is then marked on its note, the way
CRIM's editions write one:

    <note …><supplied reason="edit"><accid accid="s" func="edit" place="above"/></supplied></note>

Verovio engraves it small above the note. Gradus hears it: its extraction
(app/music/extract.py, step 10) stamps it as the note's @accid.ges and holds
it across a tie. It does so only on a note without an @accid.ges of its own,
so the note's own (the pitch as printed, which text2music writes on every
altered note) is taken off.

A note is found by the id text2music gives it, counted along its voice in the
work file (`editor.code_map`). From the first note of a voice whose letter
the MEI does not have there (`editor.check_map`), that voice's ficta are not
marked, rather than marked on the wrong notes.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET

MEI_ACCID = {"#": "s", "b": "f", "n": "n", "##": "ss", "x": "x", "bb": "ff"}
MEI_NS = "{http://www.music-encoding.org/ns/mei}"
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"
CHORD_INSIDE = re.compile(r"\[([^\]]*)\]")


def placed(text: str, mei: str) -> dict[str, str]:
    """{MEI note id: MEI accid} of each ficta the work file `text` writes that
    is found in `mei` (compiled from it); a chord's by its member's letter."""
    from gradusomr import editor as ed  # noqa: PLC0415
    from gradusomr.omr import work as wk  # noqa: PLC0415

    if not wk.EDITORIAL_RE.search(text):
        return {}
    mapping = ed.code_map(text, wk.parse_work(text).voices)
    ed.check_map(mapping, mei)
    pname: dict[str, str] = {}
    for el in ET.fromstring(mei.encode("utf-8")).iter(f"{MEI_NS}note"):
        if el.get(XML_ID):
            pname[el.get(XML_ID, "")] = el.get("pname", "")
    lines = text.split("\n")
    out: dict[str, str] = {}
    for key, (ln, a, z, _letter) in mapping["notes"].items():
        tok = lines[ln][a:z]
        inside = CHORD_INSIDE.search(tok)
        if inside is None:                   # a note: its id, or a lone member's
            m = wk.EDITORIAL_RE.match(tok.lstrip("("))
            if m is None:
                continue
            xid = key if key in pname else f"{key}-c1"
            if pname.get(xid) == m.group(1) and f"{key}-c2" not in pname:
                out[xid] = MEI_ACCID[m.group(3)]
            continue
        members = sorted((k for k in pname if re.fullmatch(rf"{re.escape(key)}-c\d+", k)),
                         key=lambda k: int(k.rsplit("-c", 1)[1]))
        seen: dict[str, int] = {}
        for mm in wk.MEMBER_RE.finditer(inside.group(1)):
            step = mm.group(1)
            nth = seen[step] = seen.get(step, 0) + 1
            if mm.group(3) is None:
                continue
            same = [k for k in members if pname[k] == step]
            if len(same) >= nth:              # the nth of its letter in the chord
                out[same[nth - 1]] = MEI_ACCID[mm.group(3)]
    return out


def _supplied(accid: str) -> str:
    return f'<supplied reason="edit"><accid accid="{accid}" func="edit" place="above"/></supplied>'


def mark(text: str, mei: str) -> str:
    """`mei`, compiled from the work file `text` with its ficta left out, with
    each ficta marked on its note: engraved above it, heard in Gradus."""
    for xid, accid in placed(text, mei).items():
        def one(m: re.Match[str], accid: str = accid) -> str:
            head = re.sub(r'\saccid\.ges="[^"]*"', "", m.group(1))
            return f"{head}>{_supplied(accid)}" + ("</note>" if m.group(2) == "/>" else "")

        mei = re.sub(rf'(<note\b[^>]*?\sxml:id="{re.escape(xid)}"[^>]*?)\s*(/>|>)', one, mei, count=1)
    return mei
