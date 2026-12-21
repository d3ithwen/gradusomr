"""One piece -> many printed editions of it.

A source file (kern or MEI) is loaded by verovio and normalized to MEI. Each
VARIANT then makes the choices an editor and an engraver make -- and that a
reader has to cope with:

- clefs: modern (G2 / treble-8 / F4) or the original C clefs, chosen per
  staff to fit the voice's range, as editions do
- transposition (Donemus prints Marenzio a fourth low)
- Mensurstriche (barlines between the staves only), dashed barlines
- voice labels printed, abbreviated, renamed or absent; lyrics kept or dropped
- a figured bass over or under the lowest staff (`corpus/figures.py`), when asked
- a piano score (`piano=True`) keeps its clefs and clef changes, has no words
  and no figures, perhaps "Piano" before its brace, and loses any analysis
  printed in it (DCML's Roman numerals under the bass); a song (`song=True`)
  has words under its voice and the voice's own barlines; a real song
  (`own_words`, the Lieder corpus) keeps its own, one verse or several
- quarter rests in the old engravers' form, in a share of the editions
- music font (Leipzig, Bravura, Leland, Gootville), lyric typeface and size,
  line/stem/barline weights, note spacing, staff and system distances,
  page width (bars per system)

The engraving is verovio's; the labels come from the SVG it writes
(`svglabels`), so whatever the variant does, the label is what is printed.
"""
from __future__ import annotations

import io
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from lxml import etree
from PIL import Image

from gradusomr.render.svglabels import MEI, XMLID, MeiIndex, Page, parse_page

FONTS = [("Leipzig", 0.35), ("Bravura", 0.25), ("Leland", 0.25), ("Gootville", 0.15)]
TEXT_FACES = [("Times New Roman", 0.40), ("Palatino Linotype", 0.15), ("Georgia", 0.12),
              ("Cambria", 0.10), ("Constantia", 0.08), ("Book Antiqua", 0.0), ("Arial", 0.07),
              ("Calibri", 0.08)]
FONT_FILES = ["times.ttf", "timesi.ttf", "georgia.ttf", "georgiai.ttf", "pala.ttf", "palai.ttf",
              "cambria.ttc", "constan.ttf", "arial.ttf", "calibri.ttf",
              # a second language's italics and the old plates' bold words
              "cambriai.ttf", "constani.ttf", "ariali.ttf", "calibrii.ttf", "timesbd.ttf", "georgiab.ttf",
              "palab.ttf", "cambriab.ttf", "constanb.ttf", "arialbd.ttf", "calibrib.ttf"]
SMUFL_TEXT = ("Leipzig", "Bravura", "Leland", "Gootville", "Petaluma")   # music fonts Verovio sets text in
TRANSPOSE = [("", 0.55), ("-P4", 0.10), ("P4", 0.05), ("-M2", 0.06), ("M2", 0.06), ("-m3", 0.04),
             ("m3", 0.04), ("P5", 0.03), ("-P5", 0.03), ("-m2", 0.02), ("M3", 0.02)]
TRANSPOSE_STEPS = {"": 0, "P4": 3, "-P4": -3, "M2": 1, "-M2": -1, "m3": 2, "-m3": -2, "P5": 4,
                   "-P5": -4, "-m2": -1, "M3": 2}
NAMES = [["Cantus", "Altus", "Tenor", "Bassus", "Quintus", "Sextus"],
         ["Canto", "Alto", "Tenore", "Basso", "Quinto", "Sesto"],
         ["Superius", "Contratenor", "Tenor", "Bassus", "Vagans", "Sextus"],
         ["Soprano", "Alto", "Tenor", "Bass", "Quintus", "Sextus"],
         ["S", "A", "T", "B", "Q", "6"]]
STEP = {c: i for i, c in enumerate("cdefgab")}
PIANO_TRANSPOSE = [("", 0.75), ("-M2", 0.05), ("M2", 0.05), ("-m3", 0.04), ("m3", 0.03), ("P4", 0.03),
                   ("-P4", 0.03), ("-m2", 0.02)]
PIANO_LABELS = ["Piano", "PIANO.", "Pianoforte", "Klavier", "Piano."]
VOICE_LABELS = ["Canto", "CANTO.", "Voce", "Voice", "Singstimme", "Chant", "Gesang"]
SECOND_LINE = 0.2          # the share of songs printing a second line of words, in another language
OLD_RESTS = 0.12           # the share of editions printing the old quarter rest (`old_rests`)

# clef -> diatonic number of its bottom line (sounding), c4 = 28
CLEFS = {"G2": 30, "G2v": 23, "G1": 32, "F4": 18, "F3": 20, "F5": 16,
         "C1": 28, "C2": 26, "C3": 24, "C4": 22, "C5": 20}
MODERN = ["G2", "G2v", "F4"]
ORIGINAL = ["G2", "C1", "C2", "C3", "C4", "F3", "F4"]


def _pick(rng: random.Random, table: list[tuple[str, float]]) -> str:
    vals, weights = zip(*table)
    return rng.choices(vals, weights=weights)[0]


@dataclass
class Variant:
    seed: int
    options: dict[str, Any]
    text_face: str
    transpose: str
    clef_mode: str
    space_px: float            # staff space in the raster, pixels


def _verovio():  # type: ignore[no-untyped-def]
    import verovio  # noqa: PLC0415

    verovio.enableLog(verovio.LOG_OFF)
    return verovio


def load_mei(path: Path) -> str:
    """Normalize any verovio input (kern, MEI, MusicXML) to MEI text."""
    tk = _verovio().toolkit()
    tk.setOptions({"xmlIdSeed": 1})
    if not tk.loadFile(str(path)):
        raise ValueError(f"verovio cannot load {path}")
    return tk.getMEI()


# --- MEI edits -----------------------------------------------------------------------
def _dia(note: Any) -> int | None:
    p, o = note.get("pname"), note.get("oct")
    if not p or o is None or p not in STEP:
        return None
    return int(o) * 7 + STEP[p]


def staff_ranges(root: Any) -> dict[str, list[int]]:
    out: dict[str, list[int]] = {}
    for staff in root.iter(f"{MEI}staff"):
        n = staff.get("n")
        for note in staff.iter(f"{MEI}note"):
            d = _dia(note)
            if d is not None:
                out.setdefault(n, []).append(d)
    return out


def choose_clef(dias: list[int], shift: int, cands: list[str], rng: random.Random) -> str:
    """The clef that keeps the voice on the staff, with a little randomness."""
    if not dias:
        return rng.choice(cands)
    lo, hi = np.percentile(dias, 3) + shift, np.percentile(dias, 97) + shift
    scores = []
    for c in cands:
        b = CLEFS[c]
        pos_lo, pos_hi = lo - b, hi - b
        cost = max(0.0, -2 - pos_lo) + max(0.0, pos_hi - 10)     # ledger lines beyond one
        cost += 0.3 * abs((pos_lo + pos_hi) / 2 - 4)
        scores.append(cost)
    w = np.exp(-np.array(scores) / 0.7)
    return rng.choices(cands, weights=w.tolist())[0]


def _set_clef(staff_def: Any, clef: str) -> None:
    shape, line, dis = clef[0], clef[1], "8" if clef.endswith("v") else None
    for k in ("clef.shape", "clef.line", "clef.dis", "clef.dis.place"):
        staff_def.attrib.pop(k, None)
    for old in staff_def.findall(f"{MEI}clef"):
        staff_def.remove(old)
    el = etree.Element(f"{MEI}clef")
    el.set("shape", shape)
    el.set("line", line)
    if dis:
        el.set("dis", dis)
        el.set("dis.place", "below")
    staff_def.insert(0, el)


def _lowest_staff(root: Any) -> str | None:
    defs = [sd.get("n") for sd in root.iter(f"{MEI}staffDef") if sd.get("n")]
    return max(defs, key=int) if defs and all(n.isdigit() for n in defs) else None


def add_figures(root: Any, rng: random.Random) -> int:
    """Figure the lowest staff of a piece: one column under (or over) a share of
    its notes, each tied to its note by `startid`; in a share of its held notes
    a column (or two) where an upper voice begins a note, by `tstamp`, with or
    without one on the note itself (`figures.inner_times`). Returns the columns
    added; a staff with two voices is left alone."""
    from gradusomr.corpus import figures as fig  # noqa: PLC0415
    from gradusomr.render.svglabels import timeline  # noqa: PLC0415

    low = _lowest_staff(root)
    if low is None:
        return 0
    st = fig.style(rng)
    tl = timeline(root)
    added = 0

    def put(k: int, col: str, **where: str) -> None:
        nonlocal added
        xml = fig.harm_xml(f"fig{k}x{added}", low, col, st, rng, **where)
        measure.append(etree.fromstring(f'<x xmlns="{MEI[1:-1]}">{xml}</x>')[0])
        added += 1

    for k, measure in enumerate(root.iter(f"{MEI}measure")):
        staff = next((s for s in measure.findall(f"{MEI}staff") if s.get("n") == low), None)
        if staff is None:
            continue
        layers = [ly for ly in staff.findall(f"{MEI}layer") if next(ly.iter(f"{MEI}note"), None) is not None]
        if len(layers) > 1:
            return 0
        beat = tl.beat.get(measure.get(XMLID) or "")
        moving = {tl.onset[i] for s in measure.findall(f"{MEI}staff") if s.get("n") != low
                  for e in s.iter(f"{MEI}note", f"{MEI}chord")
                  if (i := e.get(XMLID) or "") in tl.onset and tl.length.get(i)}
        for el in (layers[0].iter(f"{MEI}note", f"{MEI}chord") if layers else ()):
            up = el.getparent()
            if el.tag == f"{MEI}note" and up is not None and up.tag == f"{MEI}chord":
                continue
            if el.get("grace") or (up is not None and up.tag in (f"{MEI}tuplet", f"{MEI}graceGrp")):
                continue
            eid = el.get(XMLID)
            if not eid:
                continue
            inner = fig.inner_times(rng, st, tl.onset[eid], tl.length[eid], moving)                 if beat and eid in tl.onset and eid in tl.length else []
            if inner and beat:
                if rng.random() < fig.ON_ONSET:
                    put(k, fig.pick(rng, st, False)[0], startid=eid)
                for t in inner:
                    put(k, fig.pick(rng, st, False)[0], tstamp=f"{float(1 + t / beat):g}")
            elif rng.random() < st.density:
                put(k, fig.pick(rng, st, False)[0], startid=eid)
    return added


def figured_staves(root: Any) -> set[str]:
    return {h.get("staff") for h in root.iter(f"{MEI}harm") if next(h.iter(f"{MEI}fb"), None) is not None}


def old_rests(root: Any) -> int:
    """Quarter rests in the old engravers' form (SMuFL restQuarterOld, a
    mirrored eighth rest), as Ricordi's plates print them. The label still
    says a quarter rest: it is read from the MEI."""
    n = 0
    for r in root.iter(f"{MEI}rest"):
        if r.get("dur") == "4":
            r.set("glyph.auth", "smufl")
            r.set("glyph.num", "U+E4F2")
            n += 1
    return n


def piano_group(root: Any) -> Any | None:
    """A song's piano: the staff group of its two lowest staves (None: it has none)."""
    order = [sd.get("n") for sd in root.iter(f"{MEI}staffDef")]
    for g in root.iter(f"{MEI}staffGrp"):
        own = [sd.get("n") for sd in g.findall(f"{MEI}staffDef")]
        if len(own) == 2 and own == order[-2:] and len(order) > 2:
            return g
    return None


def own_words(root: Any, rng: random.Random, sung: set[str]) -> dict[str, Any]:
    """A real song's words as an edition prints them: the first verse alone, or
    two or three under each other; under a single verse now and then a second
    line in another language (`SECOND_LINE`). Each syllable is one text again
    where MusicXML had cut it (`lyrics.syllable_text`). The label is the top line."""
    from gradusomr.corpus import lyrics  # noqa: PLC0415

    verses = [(note, v) for st in root.iter(f"{MEI}staff") if st.get("n") in sung for v in list(st.iter(f"{MEI}verse"))
              for note in [v.getparent()]]
    numbers = sorted({int(v.get("n") or 1) for _, v in verses if (v.get("n") or "1").isdigit()})
    keep = numbers[: 1 if rng.random() < 0.45 else rng.choice([2, 2, 3])]
    other = None
    if len(numbers) == 1 and rng.random() < SECOND_LINE:
        other = rng.choice(lyrics.song_bank()[rng.choice(sorted(lyrics.song_bank()))]) if lyrics.song_bank() else None
    at = rng.randrange(len(other)) if other else 0
    style = "italic" if rng.random() < 0.8 else None
    first = "bold" if rng.random() < lyrics.BOLD_WORDS else None
    for note, v in verses:
        syls = list(v.iter(f"{MEI}syl"))
        text = lyrics.syllable_text(["".join(s.itertext()) for s in syls], [s.get("con") or "" for s in syls])
        n = int(v.get("n") or 1) if (v.get("n") or "1").isdigit() else 0
        note.remove(v)
        if n not in keep or not text:
            continue
        pos, con = syls[0].get("wordpos") or "s", syls[-1].get("con")
        lyrics.put_syllable(note, text, pos, con if con in ("d", "u") else None, rng, str(keep.index(n) + 1),
                            first if n == keep[0] else None)
        if other:
            t2, p2 = other[at % len(other)]
            at += 1
            lyrics.put_syllable(note, t2, p2, "d" if p2 in ("i", "m") else None, rng, "2", style)
    return {"lyrics": bool(verses), "verses": len(keep) + bool(other)}


def mutate_piano(root: Any, rng: random.Random, song: bool = False, real: bool = False) -> dict[str, Any]:
    """A piano score as an edition prints it: clefs and clef changes as written,
    no words, no analysis (DCML's harmony labels are `harm` text under the bass),
    the brace labelled now and then. A `song` (a voice over the grand staff,
    `corpus.piano.song_mei`) gets words under its voice, its own barlines, and
    perhaps a name before it; a `real` one keeps its own words (`own_words`)."""
    meta: dict[str, Any] = {"piano": True, "lyrics": False}
    hands_n = {sd.get("n") for sd in g.findall(f"{MEI}staffDef")} if real and (g := piano_group(root)) is not None else set()
    if real and not hands_n:
        raise ValueError("no piano on the song's two lowest staves")
    sung = {n for sd in root.iter(f"{MEI}staffDef") if (n := sd.get("n")) and n not in hands_n} if real else set()
    if real:
        meta.update(own_words(root, rng, sung))
    for el in list(root.iter(f"{MEI}harm", f"{MEI}verse")):
        if el.tag == f"{MEI}harm" or next(a.get("n") for a in el.iterancestors(f"{MEI}staff")) not in sung:
            el.getparent().remove(el)
    for sd in root.iter(f"{MEI}staffDef"):
        sd.attrib.pop("label", None)
        sd.attrib.pop("label.abbr", None)
        for lab in sd.findall(f"{MEI}label") + sd.findall(f"{MEI}labelAbbr"):
            sd.remove(lab)
    groups = list(root.iter(f"{MEI}staffGrp"))
    for g in groups:
        for lab in g.findall(f"{MEI}label") + g.findall(f"{MEI}labelAbbr"):
            g.remove(lab)
    # a piano's group is the one its staves are in: MusicXML's (Mozart's) lies inside an empty one
    braced = [g for g in groups if g.find(f"{MEI}staffDef") is not None]
    hands = piano_group(root) if real else groups[1] if song and len(groups) > 1 else braced[0] if braced else None
    if hands is not None and rng.random() < 0.25:
        lab = etree.Element(f"{MEI}label")
        lab.text = rng.choice(PIANO_LABELS)
        hands.insert(0, lab)
        meta["label"] = lab.text
    for g in groups:
        if rng.random() < 0.9:
            g.set("bar.thru", "true" if g is hands else "false")
    if song:
        meta["song"] = True
        defs = list(root.iter(f"{MEI}staffDef"))
        if len(defs) == 3 and rng.random() < 0.4:
            defs[0].set("label", rng.choice(VOICE_LABELS))
            meta["voice_label"] = defs[0].get("label")
        if not real and rng.random() < 0.94:
            from gradusomr.corpus.lyrics import underlay  # noqa: PLC0415

            meta["lyrics"] = underlay(root, rng, staves={"1"}, p_note=(0.75, 0.97), even=True, slurs=True,
                                      songs=0.95, second=SECOND_LINE)
            if meta["lyrics"] and rng.random() < 0.5:
                meta["syllable_flags"] = syllable_flags(root, "1")
    return meta


def syllable_flags(root: Any, staff_n: str) -> int:
    """The old vocal engraving (Ricordi's plates, Tosti): a note sung on its
    own syllable keeps its flag; a beam joins only the notes of one syllable,
    a melisma. Returns the beams split."""
    split = 0
    for staff in root.iter(f"{MEI}staff"):
        if staff.get("n") != staff_n:
            continue
        for beam in list(staff.iter(f"{MEI}beam")):
            groups: list[list[Any]] = []
            for ch in beam:
                if not groups or next(ch.iter(f"{MEI}syl"), None) is not None:
                    groups.append([ch])
                else:
                    groups[-1].append(ch)
            if len(groups) < 2:
                continue
            parent = beam.getparent()
            at = parent.index(beam)
            parent.remove(beam)
            for g in groups:
                if len(g) > 1 and any(x.tag != f"{MEI}rest" for x in g):
                    b = etree.Element(f"{MEI}beam")
                    b.extend(g)
                    g = [b]
                for x in g:
                    parent.insert(at, x)
                    at += 1
            split += 1
    return split


def mutate(mei_text: str, rng: random.Random, transpose: str,
           barlines: str | None = None, figures: float = 0.0, piano: bool = False,
           song: bool = False, real: bool = False) -> tuple[str, str, dict[str, Any]]:
    """`barlines='single'` keeps plain barlines (no Mensurstriche, no dashes);
    `figures` is the chance a piece without figures gets a figured bass."""
    root = etree.fromstring(mei_text.encode("utf-8"), etree.XMLParser(recover=True, huge_tree=True))
    old = rng.random() < OLD_RESTS
    if piano:
        meta = mutate_piano(root, rng, song, real)  # edits the tree: before it is written out
        if old:
            meta["old_rests"] = old_rests(root)
        return etree.tostring(root, encoding="unicode"), "piano", meta
    meta: dict[str, Any] = {}
    # a textless piece gets an underlay most of the time (editions print text)
    if next(root.iter(f"{MEI}syl"), None) is None and rng.random() < 0.65:
        from gradusomr.corpus.lyrics import underlay  # noqa: PLC0415

        meta["underlay"] = underlay(root, rng)
    # a figured bass (no random draw at all when none is asked for or present,
    # so a variant without one is engraved as before)
    if figures > 0 and not figured_staves(root) and rng.random() < figures:
        meta["figures"] = add_figures(root, rng)
    for n in figured_staves(root):
        meta.setdefault("figures", True)
        if rng.random() < 0.7:                      # a continuo part has no words
            for staff in root.iter(f"{MEI}staff"):
                if staff.get("n") == n:
                    for verse in list(staff.iter(f"{MEI}verse")):
                        verse.getparent().remove(verse)
    # lyrics: one verse, sometimes none
    drop_lyrics = rng.random() < 0.12
    for verse in list(root.iter(f"{MEI}verse")):
        if drop_lyrics or verse.get("n") not in (None, "1"):
            verse.getparent().remove(verse)
    meta["lyrics"] = not drop_lyrics
    # clefs, per staff, fitted to the range
    mode = "original" if rng.random() < 0.22 else "modern"
    meta["clef_mode"] = mode
    ranges = staff_ranges(root)
    shift = TRANSPOSE_STEPS.get(transpose, 0)
    if rng.random() < 0.85:                        # else keep the source's clefs
        # inline clef changes would fight the new staff clef: drop them
        for c in list(root.iter(f"{MEI}clef")):
            par = c.getparent()
            if par is not None and par.tag in (f"{MEI}layer", f"{MEI}beam", f"{MEI}tuplet"):
                par.remove(c)
        chosen = {}
        for sd in root.iter(f"{MEI}staffDef"):
            n = sd.get("n")
            if n in chosen:
                _set_clef(sd, chosen[n])
                continue
            cands = MODERN if mode == "modern" else ORIGINAL
            chosen[n] = choose_clef(ranges.get(n, []), shift, cands, rng)
            _set_clef(sd, chosen[n])
        meta["clefs"] = chosen
    # barlines
    r = rng.random()
    if barlines == "single":
        r = 1.0
        for m in root.iter(f"{MEI}measure"):          # the source's own dashed/dotted ones too
            if m.get("right") in ("dashed", "dotted", "dbldashed", "dbldotted"):
                m.set("right", "single")
    groups = list(root.iter(f"{MEI}staffGrp"))
    if r < 0.10 and groups:
        groups[0].set("bar.method", "mensur")
        groups[0].set("bar.thru", "false")
        for sd in root.iter(f"{MEI}staffDef"):
            sd.set("bar.method", "mensur")
        meta["barlines"] = "mensur"
    elif r < 0.18:
        for m in root.iter(f"{MEI}measure"):
            if m.get("right") in (None, "single"):
                m.set("right", "dashed")
        meta["barlines"] = "dashed"
    elif groups and rng.random() < 0.5:
        groups[0].set("bar.thru", "true" if rng.random() < 0.5 else "false")
    # voice labels
    r = rng.random()
    defs = [sd for sd in root.iter(f"{MEI}staffDef")]
    if r < 0.30:
        for sd in defs:
            sd.attrib.pop("label", None)
            sd.attrib.pop("label.abbr", None)
            for lab in sd.findall(f"{MEI}label") + sd.findall(f"{MEI}labelAbbr"):
                sd.remove(lab)
    elif r < 0.55:
        names = rng.choice(NAMES)
        for k, sd in enumerate(defs):
            for lab in sd.findall(f"{MEI}label") + sd.findall(f"{MEI}labelAbbr"):
                sd.remove(lab)
            name = names[k % len(names)]
            sd.set("label", name)
            if rng.random() < 0.5:
                sd.set("label.abbr", name[0])
    if old:
        meta["old_rests"] = old_rests(root)
    return etree.tostring(root, encoding="unicode"), mode, meta


# --- verovio + raster --------------------------------------------------------------------
def random_variant(rng: random.Random) -> Variant:
    font = _pick(rng, FONTS)
    opts: dict[str, Any] = {
        "font": font,
        "pageWidth": rng.randint(1800, 2700),
        "pageHeight": rng.randint(2600, 3300),
        "pageMarginLeft": rng.randint(40, 160),
        "pageMarginRight": rng.randint(40, 160),
        "pageMarginTop": rng.randint(40, 120),
        "pageMarginBottom": rng.randint(40, 120),
        "header": "none",
        "footer": "none",
        "breaks": "auto",
        "adjustPageHeight": False,
        "justifyVertically": rng.random() < 0.3,
        "lyricSize": rng.uniform(3.6, 5.4),
        "spacingLinear": rng.uniform(0.15, 0.38),
        "spacingNonLinear": rng.uniform(0.45, 0.72),
        "spacingStaff": rng.randint(7, 16),
        "spacingSystem": rng.randint(4, 16),
        "staffLineWidth": rng.uniform(0.10, 0.26),
        "stemWidth": rng.uniform(0.14, 0.32),
        "barLineWidth": rng.uniform(0.18, 0.5),
        "ledgerLineThickness": rng.uniform(0.15, 0.3),
        "measureMinWidth": rng.randint(8, 20),
        "mnumInterval": rng.choice([0, 0, 0, 1, 5, 10]),
        "lyricTopMinMargin": rng.uniform(1.5, 4.0),
        "xmlIdSeed": rng.randint(1, 10**6),
    }
    transpose = _pick(rng, TRANSPOSE)
    if transpose:
        opts["transpose"] = transpose
    return Variant(seed=rng.randint(0, 2**31), options=opts, text_face=_pick(rng, TEXT_FACES),
                   transpose=transpose, clef_mode="", space_px=rng.uniform(13.0, 21.0))


FIG_SIZE = re.compile(r'font-size="([\d.]+)px"')


def tighten_figures(svg_text: str, mei: MeiIndex, scale: float) -> str:
    """Verovio's figures are large (rows 2.2 staff spaces apart) where editions
    set them small and close. Every figure column is scaled by `scale` about its
    row nearest the staff (the top row below the staff, the bottom one above),
    before the labels are read, so the labels still describe the print."""
    if scale >= 1.0 or 'class="fb"' not in svg_text:
        return svg_text
    from gradusomr.render.svglabels import SVG, _cls0  # noqa: PLC0415

    root = etree.fromstring(svg_text.encode("utf-8"))
    for g in root.iter(f"{SVG}g"):
        if _cls0(g) != "harm":
            continue
        el = mei.by_id.get(g.get("id") or "")
        above = el is not None and el.get("place") == "above"
        for fb in g.iter(f"{SVG}g"):
            if _cls0(fb) != "fb":
                continue
            texts = list(fb.iter(f"{SVG}text"))
            if not texts:
                continue
            ys = [float(tx.get("y") or 0) for tx in texts]
            pin = max(ys) if above else min(ys)
            for tx, y in zip(texts, ys):
                tx.set("y", f"{pin + (y - pin) * scale:.1f}")
                for span in tx.iter(f"{SVG}tspan"):
                    m = FIG_SIZE.fullmatch(f'font-size="{span.get("font-size") or ""}"')
                    if m and float(m.group(1)) > 0:
                        span.set("font-size", f"{float(m.group(1)) * scale:.0f}px")
    return etree.tostring(root, encoding="unicode")


def render_pages(mei_text: str, variant: Variant, max_pages: int = 50,
                 rng: random.Random | None = None) -> tuple[list[str], MeiIndex]:
    """SVG of up to `max_pages` pages (a random subset when `rng` is given)."""
    tk = _verovio().toolkit()
    tk.setOptions(variant.options)
    if not tk.loadData(mei_text):
        raise ValueError("verovio rejected the mutated MEI")
    mei = MeiIndex.build(tk.getMEI())
    count = tk.getPageCount()
    nos = list(range(1, count + 1))
    if len(nos) > max_pages:
        nos = sorted(rng.sample(nos, max_pages)) if rng else nos[:max_pages]
    return [tk.renderToSVG(p) for p in nos], mei


def music_font_files() -> list[str]:
    """Verovio's music fonts as font files resvg can load.

    Verovio draws SMuFL symbols inside text -- a figure's sharp, flat or natural,
    a raised 6 -- as characters in its music font, which the SVG embeds only as
    woff2 in CSS. resvg reads no CSS fonts, so without these files every such
    glyph prints as an empty box. Unpacked once into the data folder."""
    import base64  # noqa: PLC0415

    from gradusomr.paths import data_dir  # noqa: PLC0415

    global _MUSIC_FONTS
    if _MUSIC_FONTS is not None:
        return _MUSIC_FONTS
    out_dir = data_dir() / "fonts"
    files: list[str] = []
    css_dir = Path(_verovio().__file__).parent / "data"
    for css in sorted(css_dir.glob("*.css")):
        if css.stem == "Liberation":                 # a text face; the editions' faces are Windows fonts
            continue
        target = out_dir / f"{css.stem}.otf"
        if not target.exists():
            m = re.search(r"base64,([A-Za-z0-9+/=]+)", css.read_text(encoding="utf-8"))
            if not m:
                continue
            from fontTools.ttLib import TTFont  # noqa: PLC0415

            out_dir.mkdir(parents=True, exist_ok=True)
            font = TTFont(io.BytesIO(base64.b64decode(m.group(1))))
            font.flavor = None
            tmp = target.with_suffix(".tmp")
            font.save(tmp)
            tmp.replace(target)
        files.append(str(target))
    _MUSIC_FONTS = files
    return files


_MUSIC_FONTS: list[str] | None = None


def rasterize(svg_text: str, width_px: int, face: str) -> np.ndarray:
    import resvg_py  # noqa: PLC0415

    svg_text = svg_text.replace('font-family="Times, serif"', f'font-family="{face}"')
    fonts = [str(Path("C:/Windows/Fonts") / f) for f in FONT_FILES if (Path("C:/Windows/Fonts") / f).exists()]
    if fonts and any(f'font-family="{n}"' in svg_text for n in SMUFL_TEXT):
        fonts += music_font_files()
    png = resvg_py.svg_to_bytes(svg_string=svg_text, width=width_px, background="#ffffff",
                                skip_system_fonts=bool(fonts), font_files=fonts or None)
    return np.asarray(Image.open(io.BytesIO(bytes(png))).convert("L"))


def engrave(path: Path, rng: random.Random, mei_text: str | None = None, max_pages: int = 50,
            transpose: str | None = None, barlines: str | None = None, space_px: float | None = None,
            figures: float = 0.0, piano: bool = False,
            song: bool = False, real: bool = False) -> tuple[list[tuple[np.ndarray, Page, float]], Variant, dict[str, Any]]:
    """Pages of one variant of one piece: (raster, labels, pixels per SVG unit).
    `transpose` overrides the random choice ('' = as written); `barlines='single'`
    forces plain barlines; `space_px` fixes the raster scale (about 20 = a 300-dpi scan);
    `piano` engraves a piano score (`mutate_piano`), with `song` a voice over one,
    with `real` too a song of a corpus, its own words kept."""
    mei_text = mei_text or load_mei(path)
    variant = random_variant(rng)
    if piano:
        variant.transpose = _pick(rng, PIANO_TRANSPOSE)
        variant.options.pop("transpose", None)
        if variant.transpose:
            variant.options["transpose"] = variant.transpose
        variant.options["spacingStaff"] = rng.randint(6, 13)
    if space_px:
        # a scan: fixed scale, and the last system justified like the others
        # (Gradus's layout needs staff lines across 40 % of the page)
        variant.space_px = space_px
        variant.options["minLastJustification"] = 0.0
    if transpose is not None:
        variant.transpose = transpose
        variant.options.pop("transpose", None)
        if transpose:
            variant.options["transpose"] = transpose
    mutated, mode, meta = mutate(mei_text, rng, variant.transpose, barlines, figures, piano, song, real)
    variant.clef_mode = mode
    svgs, mei = render_pages(mutated, variant, max_pages, rng)
    # figures as an edition sets them: a random size per edition (drawn only
    # for a figured piece, so others are engraved exactly as before)
    fig_scale = 1.0
    if meta.get("figures"):
        fig_scale = meta["figure_scale"] = round(rng.uniform(0.6, 1.0), 3)
    out = []
    for svg in svgs:
        svg = tighten_figures(svg, mei, fig_scale)
        page = parse_page(svg, mei)
        if not page.systems:
            continue
        space_units = float(np.median([st.space for s in page.systems for st in s.staves]))
        k = variant.space_px / space_units                 # pixels per SVG unit
        width_px = int(round(page.width_units * k))
        img = rasterize(svg, width_px, variant.text_face)
        out.append((img, page, width_px / page.width_units))
    return out, variant, meta
