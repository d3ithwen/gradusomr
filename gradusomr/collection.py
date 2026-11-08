"""A whole print -- a mass, a book of madrigals -- split into its pieces and
read, for import into Gradus as ONE collection.

    python -m gradusomr.collection plan PRINT.pdf --out DIR [--clean] [--pages 7-69]
        [--title "Missa Amour au cueur"] [--composer "Jean Guyot de Chatelet"]
    python -m gradusomr.collection build DIR      # after reviewing DIR/plan.json
    python -m gradusomr.collection views DIR      # page views for a plan made before they were stored
    python -m gradusomr.gui                       # the same in a window: propose, review, build, import

plan:
1. SYSTEMS -- every system of every page: Gradus's staves, grouped by what
   connects them and joined again where only aligned barlines show two
   groups are one system (a double choir is bracketed choir by choir).
   A page without staves is front or back matter.
2. READ -- the print is cut where the number of staves changes (segments);
   each segment is laid out by `layout_fit` and read by Lector.
3. PROPOSE -- a new piece starts where the number of staves changes or where
   a system is deeply indented (a piece's first system carries the voice
   names in full); a section starts inside a piece where a system is
   indented less (short names), or where a final barline is followed by a
   new time signature. Every boundary says why.
4. NAME -- from the text: the first words the top voice sings; the movements
   of a mass by the incipits of the Ordinary.
5. WRITE -- `plan.json` (the proposal: edit titles, move or drop boundaries,
   exclude pieces), `pagemap.md` (the table) and `pagemap.png` (every page,
   each system outlined in its piece's colour), one work file per piece.

build: every piece of `plan.json` as reviewed -> text2music (the work file) ->
MEI (checked), kept in `builds/<date>_<time>/` (text2music/, mei/, warnings/,
build.json; no build overwrites another), plus `import/collection.json` with
the included pieces' MEI, which Gradus files as one collection:
`python -m scripts.omr import DIR/import` (cwd gradus/server). `plan` ends
with a build, so every read leaves its text2music and MEI.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from gradusomr.decode import DEFAULT_VOICES, SystemRead, parse_tokens, work_file
from gradusomr.layout_fit import systems_of
from gradusomr.paths import runs_dir, use_gradus

MAX_VOICES = 8          # text2music's voice staves (`staves: voices`)
SECTION_INDENT = 3.0    # spaces: a system starting this far right of the others is indented
DEEP = 0.75             # of the deepest indent: a piece's first system (full voice names)

# The Ordinary, by the words a movement or section opens with. A Gloria and a
# Credo usually open after the priest's intonation, so their first words are
# the choir's ("Et in terra", "Patrem").
ORDINARY: list[tuple[str, str, list[str]]] = [
    ("Kyrie", "Kyrie", ["kyrie"]),
    ("Kyrie", "Christe", ["christe"]),
    ("Gloria", "Gloria", ["gloria", "et in terra"]),
    ("Gloria", "Qui tollis", ["qui tollis"]),
    ("Gloria", "Domine Deus", ["domine deus"]),
    ("Gloria", "Qui sedes", ["qui sedes"]),
    ("Gloria", "Quoniam", ["quoniam"]),
    ("Gloria", "Cum Sancto Spiritu", ["cum sancto"]),
    ("Credo", "Credo", ["credo", "patrem"]),
    ("Credo", "Et incarnatus", ["et incarnatus"]),
    ("Credo", "Crucifixus", ["crucifixus"]),
    ("Credo", "Et resurrexit", ["et resurrexit"]),
    ("Credo", "Et in Spiritum Sanctum", ["et in spiritum"]),
    ("Credo", "Confiteor", ["confiteor"]),
    ("Sanctus", "Sanctus", ["sanctus"]),
    ("Sanctus", "Pleni sunt caeli", ["pleni"]),
    ("Sanctus", "Osanna", ["osanna", "hosanna"]),
    ("Sanctus", "Benedictus", ["benedictus"]),
    ("Agnus Dei", "Agnus Dei", ["agnus"]),
]


# --- 1. systems ------------------------------------------------------------------
@dataclass
class Sys:
    page: int
    k: int                      # its place on the page, 1 = top
    staves: list[Any]           # Gradus Staff, page coordinates
    groups: list[int]           # staves per connected group (a double choir: [4, 4])
    x0: float
    sp: float
    count: int = 0              # staves it has once a dropped one is put back

    @property
    def id(self) -> str:
        return f"{self.page}.{self.k}"


@dataclass
class Print:
    """The pages as Gradus's layout loads them: the PDF itself, or (a scan,
    `--clean`) one cleaned image per page. Pages are always the print's numbers."""
    pdf: Path
    pages: list[int]
    cleaned: dict[int, Path] | None = None

    def load_args(self, pages: list[int]) -> tuple[list[Path], list[int] | None, dict[int, int]]:
        """(sources, pages, loaded number -> print page) for `load_pages` / `render`."""
        if self.cleaned is None:
            return [self.pdf], pages, {p: p for p in pages}
        return [self.cleaned[p] for p in pages], None, {k + 1: p for k, p in enumerate(pages)}


def find_systems(lay: Any, pr: Print) -> tuple[list[Sys], list[int], dict[int, Any]]:
    """(every system in print order, the pages without staves, page images)."""
    systems: list[Sys] = []
    empty: list[int] = []
    images: dict[int, Any] = {}
    sources, pages, to_print = pr.load_args(pr.pages)
    for loaded, img in lay.load_pages(sources, pages, lay.DPI):
        page_no = to_print[loaded]
        images[page_no] = img
        ink = np.asarray(img) < lay.INK
        staves, _ = lay.find_staves(ink)
        if not staves:
            empty.append(page_no)
            continue
        for k, g in enumerate(systems_of(lay, ink, staves), 1):
            parts = [len(x) for x in lay.group_systems(ink, g, None)]
            systems.append(Sys(page_no, k, g, parts, float(np.median([s.x0 for s in g])),
                               float(np.median([s.space for s in g]))))
    for i, s in enumerate(systems):
        s.count = len(s.staves)
        prev = systems[i - 1].count if i > 0 else None
        nxt = len(systems[i + 1].staves) if i + 1 < len(systems) else None
        # one staff short between two systems that agree: a staff the layout
        # could not see (a watermark, a faint line) -- layout_fit puts it back
        if prev is not None and prev == nxt and len(s.staves) < prev <= len(s.staves) + 2:
            s.count = prev
    return systems, empty, images


def indents(systems: list[Sys]) -> list[float]:
    """How far each system starts right of the print's usual start, in spaces."""
    base = float(np.median([s.x0 for s in systems])) if systems else 0.0
    return [max(0.0, (s.x0 - base) / s.sp) for s in systems]


# --- 2. read ---------------------------------------------------------------------
@dataclass
class Segment:
    count: int
    systems: list[Sys]


def segments_of(systems: list[Sys]) -> list[Segment]:
    out: list[Segment] = []
    for s in systems:
        if out and out[-1].count == s.count:
            out[-1].systems.append(s)
        else:
            out.append(Segment(s.count, [s]))
    return out


def read_segments(lay: Any, segs: list[Segment], pr: Print, out: Path, ckpt: Path,
                  device_name: str | None, log: list[str]) -> dict[str, list[list[str]]]:
    """Lay out and read every segment: {system id: tokens per staff}."""
    import torch  # noqa: PLC0415

    from gradusomr.infer import load_model, transcribe  # noqa: PLC0415
    from gradusomr.layout_fit import render  # noqa: PLC0415

    device = torch.device(device_name or ("cuda" if torch.cuda.is_available() else "cpu"))
    model, vocab = load_model(ckpt, device)
    reads: dict[str, list[list[str]]] = {}
    for n, seg in enumerate(segs, 1):
        first, last = seg.systems[0], seg.systems[-1]
        lo = first.staves[0].top - 2 * first.sp
        hi = last.staves[-1].top + 2 * last.sp

        pages = sorted({s.page for s in seg.systems})
        sources, load_pages, to_print = pr.load_args(pages)

        def keep(loaded: int, staff: Any, first: Sys = first, last: Sys = last, lo: float = lo, hi: float = hi,
                 to_print: dict[int, int] = to_print) -> bool:
            page = to_print[loaded]
            if page == first.page and staff.top < lo:
                return False
            return not (page == last.page and staff.top > hi)

        seg_dir = out / "segments" / f"seg{n:02d}"
        seg_log: list[str] = []
        layout = render(lay, sources, seg_dir, load_pages, seg.count, 1, seg_log, keep)
        blocks = transcribe(seg_dir, model, vocab, device, seg_log)
        log += [f"segment {n}: {x}" for x in seg_log]
        laid = layout["systems"]
        if len(laid) != len(seg.systems):
            log.append(f"segment {n} (pages {pages[0]}-{pages[-1]}): {len(seg.systems)} systems found, "
                       f"{len(laid)} laid out -- matched by page and height")
        for sy, j in zip(seg.systems, _match(seg.systems, laid, to_print)):
            if j is None:
                log.append(f"system {sy.id}: not laid out -- nothing read")
            else:
                reads[sy.id] = blocks[j].staves
        print(f"segment {n}/{len(segs)}: {len(laid)} systems of {seg.count} staves read", flush=True)
    return reads


def _match(systems: list[Sys], laid: list[dict[str, Any]], to_print: dict[int, int]) -> list[int | None]:
    """For each found system, the laid-out one it is (they agree but for a
    put-back staff): on its page, the one whose top staff is nearest."""
    tops = [(to_print[ls["page"]], ls["crop"][1] + ls["staves"][0]["top"]) for ls in laid]
    out: list[int | None] = []
    for s in systems:
        cand = [j for j, (page, _) in enumerate(tops) if page == s.page]
        out.append(min(cand, key=lambda j: abs(tops[j][1] - s.staves[0].top)) if cand else None)
    return out


# --- 3. propose ------------------------------------------------------------------
def _share(flags: list[bool]) -> float:
    return sum(flags) / len(flags) if flags else 0.0


def signals(systems: list[Sys], reads: dict[str, list[list[str]]]) -> list[dict[str, Any]]:
    ind = indents(systems)
    deepest = max(ind, default=0.0)
    out = []
    for i, s in enumerate(systems):
        staves = [parse_tokens(t) for t in reads.get(s.id, [])]
        time_at_start = _share([any(e.kind == "time" for e in b[0].events[:4]) for b in staves if b])
        prev = [parse_tokens(t) for t in reads.get(systems[i - 1].id, [])] if i else []
        final_before = _share([b[-1].barline == "bar.end" for b in prev if b])
        double_before = _share([b[-1].barline in ("bar.end", "bar.dbl") for b in prev if b])
        out.append({
            "indent": round(ind[i], 1),
            "deep": ind[i] >= SECTION_INDENT and ind[i] >= DEEP * deepest,
            "shallow": SECTION_INDENT <= ind[i] < DEEP * deepest,
            "count_change": i > 0 and s.count != systems[i - 1].count,
            "time_at_start": time_at_start >= 0.5,
            "final_before": final_before >= 0.5,
            "double_before": double_before >= 0.5,
        })
    return out


def boundaries(systems: list[Sys], sig: list[dict[str, Any]]) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    """([(system index, why) where a piece starts], [... where a section starts])."""
    pieces: list[tuple[int, str]] = []
    sections: list[tuple[int, str]] = []
    for i, (s, g) in enumerate(zip(systems, sig)):
        if i == 0:
            pieces.append((i, "the first system"))
        elif g["count_change"]:
            pieces.append((i, f"{systems[i - 1].count} staves before, {s.count} here"))
        elif g["deep"]:
            pieces.append((i, f"indented {g['indent']} spaces: a first system with the voice names"))
        elif g["shallow"]:
            sections.append((i, f"indented {g['indent']} spaces"))
        elif g["double_before"] and g["time_at_start"]:
            sections.append((i, "a double or final barline, then a new time signature"))
    return pieces, sections


# --- 4. name ---------------------------------------------------------------------
def _norm(text: str) -> str:
    text = text.replace("æ", "ae").replace("Æ", "Ae").replace("œ", "oe")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z ]+", "", text.lower()).strip()


HEADER_KEYS = ("title:", "meter:", "staves:", "clefs:", "signature:")


def incipit(work_text: str, words: int = 6) -> str:
    """The first words sung: the top voice that has text in the first system
    with any, followed on through the piece."""
    lines = work_text.splitlines()
    out: list[str] = []
    voice: str | None = None
    for k, line in enumerate(lines[:-1]):
        m = re.match(r"^([^:#>\s][^:]*):\s", line)
        if not m or line.startswith(HEADER_KEYS) or not lines[k + 1].startswith(">"):
            continue
        toks = [t for t in lines[k + 1][1:].split() if t not in ("_", "*")]
        if voice is None and toks:
            voice = m.group(1)
        if m.group(1) != voice:
            continue
        for tok in toks:
            tok = tok.replace("‿", " ")
            if out and out[-1].endswith("-"):
                out[-1] = out[-1][:-1] + tok
            else:
                out.append(tok)
        if sum(1 for w in out if not w.endswith("-")) >= words:
            break
    text = " ".join(w.rstrip("-") for w in out[:words])
    return text[:1].upper() + text[1:]


def ordinary(text: str) -> tuple[str, str] | None:
    """(movement, section) of the Ordinary a text opens, if it opens one."""
    t = _norm(text)
    best: tuple[float, tuple[str, str] | None] = (0.0, None)
    for movement, section, starts in ORDINARY:
        for st in starts:
            r = difflib.SequenceMatcher(None, t[:len(st) + 2], st).ratio()
            if t.startswith(st):
                r = 1.0
            if r > best[0]:
                best = (r, (movement, section))
    return best[1] if best[0] >= 0.75 else None


def voice_names(groups: list[int], count: int) -> list[str]:
    """Default voice names: by choir when the system is bracketed in choirs."""
    if len(groups) > 1 and sum(groups) == count and all(g in DEFAULT_VOICES for g in groups):
        roman = ["I", "II", "III", "IV"]
        return [f"{v} {roman[c]}" for c, g in enumerate(groups) for v in DEFAULT_VOICES[g]]
    return DEFAULT_VOICES.get(count, [f"V{k + 1}" for k in range(count)])


# --- pieces ----------------------------------------------------------------------
@dataclass
class Piece:
    n: int
    title: str
    first: str                          # system ids, "page.k"
    last: str
    staves: int
    voices: list[str]
    pages: str = ""
    include: bool = True
    why: str = ""
    sections: list[dict[str, str]] = field(default_factory=list)
    incipit: str = ""
    bars: int = 0
    meter: str = ""
    clefs: str = ""
    notes: list[str] = field(default_factory=list)


def _blocks(systems: list[Sys], reads: dict[str, list[list[str]]]) -> list[SystemRead]:
    blocks, bar = [], 1
    for s in systems:
        staves = reads.get(s.id, [[] for _ in range(s.count)])
        blocks.append(SystemRead(bar, staves))
        bar += max((len(parse_tokens(t)) for t in staves), default=0)
    return blocks


def write_piece(p: Piece, systems: list[Sys], reads: dict[str, list[list[str]]], title: str) -> tuple[str, list[str]]:
    warn: list[str] = []
    text = work_file(_blocks(systems, reads), p.voices, title, warn)
    return text, warn


def _header(text: str, key: str) -> str:
    m = re.search(rf"^{key}:\s*(.*)$", text, re.M)
    return m.group(1).strip() if m else ""


def _pages(systems: list[Sys]) -> str:
    a, b = systems[0].page, systems[-1].page
    return str(a) if a == b else f"{a}-{b}"


def _count(p: Piece, run: list[Sys], reads: dict[str, list[list[str]]]) -> None:
    """What a piece's systems hold: pages, incipit, meter, clefs, bars, notes."""
    text, warn = write_piece(p, run, reads, p.title)
    p.pages = _pages(run)
    p.incipit = incipit(text)
    p.meter, p.clefs = _header(text, "meter"), _header(text, "clefs")
    p.bars = sum(max((len(parse_tokens(t)) for t in reads.get(s.id, [])), default=0) for s in run)
    p.notes = []
    if p.staves > MAX_VOICES:
        p.notes.append(f"{p.staves} voices: text2music takes at most {MAX_VOICES} -- not importable as it stands")
    if warn:
        p.notes.append(f"{len(warn)} decoder warnings (its warnings.txt)")


def _name(text: str, mass: bool) -> str | None:
    """A piece's title from its incipit: the Ordinary's name in a mass. A
    section printed apart (fewer voices) is filed as Gradus files the
    Palestrina masses' sections: "Sanctus (Pleni sunt caeli)"."""
    h = ordinary(text) if mass else None
    if h:
        return h[1] if h[0] == h[1] else f"{h[0]} ({h[1]})"
    return text or None


def propose(systems: list[Sys], reads: dict[str, list[list[str]]], collection_title: str
            ) -> tuple[list[Piece], str]:
    """The pieces, and the collection's kind: "mass" when its pieces open the Ordinary."""
    sig = signals(systems, reads)
    starts, secs = boundaries(systems, sig)
    cut = [i for i, _ in starts] + [len(systems)]
    pieces: list[Piece] = []
    for n, ((i, why), j) in enumerate(zip(starts, cut[1:]), 1):
        run = systems[i:j]
        s0 = run[0]
        p = Piece(n, f"Piece {n}", s0.id, run[-1].id, s0.count, voice_names(s0.groups, s0.count),
                  _pages(run), why=why)
        _count(p, run, reads)
        if p.staves > MAX_VOICES:
            p.include = False
        for k, swhy in secs:
            if i <= k < j:
                p.sections.append({"at": systems[k].id, "why": swhy})
        pieces.append(p)
    # names: the Ordinary's when the pieces open it, else the incipit
    hits = [ordinary(p.incipit) for p in pieces]
    mass = sum(1 for h in hits if h and h[0] == h[1]) >= 2
    for p in pieces:
        p.title = _name(p.incipit, mass) or p.title
    if mass:
        for p in pieces:
            for sec in p.sections:
                body = reads_text(sec["at"], systems, reads, p)
                h = ordinary(incipit(body))
                if h:
                    sec["name"] = h[1]
    return pieces, ("mass" if mass else "collection")


def reads_text(at: str, systems: list[Sys], reads: dict[str, list[list[str]]], p: Piece) -> str:
    """The work file of a piece from system `at` on (for a section's incipit)."""
    ids = [s.id for s in systems]
    i, j = ids.index(at), ids.index(p.last) + 1
    return work_file(_blocks(systems[i:j], reads), p.voices, "x", [])


# --- 5. write --------------------------------------------------------------------
# a piece's colour on the page maps; no grey, which marks a piece left out
COLOURS = [(31, 119, 180), (255, 127, 14), (44, 160, 44), (214, 39, 40), (148, 103, 189),
           (140, 86, 75), (227, 119, 194), (0, 128, 128), (188, 189, 34), (23, 190, 207)]


VIEW_H = 1100      # px: the height of the stored page views (pages/pNNN.jpg)


def save_views(out: Path, images: dict[int, Any], systems: list[Sys]) -> dict[str, list[float]]:
    """Every page as a small image, `pages/pNNN.jpg`, and each system's box on
    its page as fractions of the page: {system id: [left, top, right, bottom]}.
    The page map and the GUI draw from these, so a plan edited later is drawn
    again without the print."""
    d = out / "pages"
    d.mkdir(parents=True, exist_ok=True)
    for no, img in images.items():
        w, h = img.size
        img.convert("L").resize((max(1, round(w * VIEW_H / h)), VIEW_H)).save(d / f"p{no:03d}.jpg", quality=85)
    boxes: dict[str, list[float]] = {}
    for s in systems:
        w, h = images[s.page].size
        top = max(0.0, s.staves[0].top - 1.5 * s.sp)
        bot = min(float(h), s.staves[-1].bottom + 1.5 * s.sp)
        boxes[s.id] = [round(min(st.x0 for st in s.staves) / w, 4), round(top / h, 4),
                       round(max(st.x1 for st in s.staves) / w, 4), round(bot / h, 4)]
    return boxes


def owners(plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """{system id: the piece it belongs to}."""
    ids = [s["id"] for s in plan["systems"]]
    out: dict[str, dict[str, Any]] = {}
    for p in plan["pieces"]:
        for sid in ids[ids.index(p["first"]): ids.index(p["last"]) + 1]:
            out[sid] = p
    return out


def page_map(path: Path, views: dict[int, Any], plan: dict[str, Any], cols: int = 10) -> None:
    """Every page, each system outlined in its piece's colour (grey: left out)."""
    from PIL import Image, ImageDraw, ImageFont  # noqa: PLC0415

    owner = owners(plan)
    pages = sorted(views)
    w0, h0 = views[pages[0]].size
    tw, th = int(w0 * 200 / h0), 200
    rows = (len(pages) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (tw + 6), rows * (th + 22)), "white")
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("arial.ttf", 14)
        big = ImageFont.truetype("arialbd.ttf", 22)
    except OSError:
        font = big = ImageFont.load_default()
    for k, no in enumerate(pages):
        x, y = (k % cols) * (tw + 6) + 3, (k // cols) * (th + 22) + 3
        sheet.paste(views[no].convert("RGB").resize((tw, th)), (x, y))
        draw.text((x + 2, y + th + 2), f"p. {no}", fill=(60, 60, 60), font=font)
        for s in plan["systems"]:
            if int(s["id"].split(".")[0]) != no or "box" not in s:
                continue
            p = owner.get(s["id"])
            col = COLOURS[(p["n"] - 1) % len(COLOURS)] if p else (0, 0, 0)
            top, bot = s["box"][1] * th, s["box"][3] * th
            draw.rectangle((x + 2, y + top, x + tw - 2, y + bot), outline=col if p and p["include"] else (170, 170, 170),
                           width=3)
            if p and s["id"] == p["first"]:
                draw.text((x + 6, y + top - 2), str(p["n"]), fill=col, font=big)
    sheet.save(path)


def load_views(out: Path) -> dict[int, Any]:
    from PIL import Image  # noqa: PLC0415

    return {int(f.stem[1:]): Image.open(f) for f in sorted((out / "pages").glob("p*.jpg"))}


def save_plan(out: Path, plan: dict[str, Any]) -> None:
    """plan.json, pagemap.md and (with page views) pagemap.png, as the plan now stands."""
    (out / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "pagemap.md").write_text(pagemap_md(plan), encoding="utf-8")
    views = load_views(out)
    if views and all("box" in s for s in plan["systems"]):
        page_map(out / "pagemap.png", views, plan)


# --- re-cutting a plan by hand (the GUI) ----------------------------------------------
def recut(out: Path, plan: dict[str, Any], starts: list[str]) -> dict[str, Any]:
    """The plan with its pieces beginning at `starts` (system ids). A piece
    keeps what the user set (title, include, voices) where it still starts at
    the same system; a new one is named from its text. A piece start dropped
    becomes a section of the piece before. Raises ValueError where a piece
    would hold systems of different staff counts."""
    systems = _systems_from_plan(plan)
    ids = [s.id for s in systems]
    unknown = [s for s in starts if s not in ids]
    if unknown:
        raise ValueError(f"not systems of this print: {', '.join(unknown)}")
    starts = sorted(set(starts) | {ids[0]}, key=ids.index)
    reads = json.loads((out / "reads.json").read_text(encoding="utf-8"))
    by_first = {p["first"]: p for p in plan["pieces"]}
    sections = {sec["at"]: sec for p in plan["pieces"] for sec in p["sections"]}
    # the sections the plan found, kept so a section split off and joined again is itself again
    found = plan.get("found_sections") or dict(sections)
    for p in plan["pieces"]:
        if p["first"] not in starts:     # joined to the piece before: now a section of it
            sections[p["first"]] = found.get(p["first"]) or {
                "at": p["first"], "why": "joined to the piece before by hand", "name": p["title"], "title": p["title"]}
    mass = plan["kind"] == "mass"
    cut = [ids.index(s) for s in starts] + [len(ids)]
    pieces: list[dict[str, Any]] = []
    for n, (i, j) in enumerate(zip(cut, cut[1:]), 1):
        run = systems[i:j]
        counts = sorted({s.count for s in run})
        if len(counts) > 1:
            raise ValueError(f"systems {run[0].id}–{run[-1].id} have {counts} staves: a piece keeps one number "
                             "of voices, so it must start where they change")
        old = by_first.get(run[0].id)
        p = Piece(n, old["title"] if old else f"Piece {n}", run[0].id, run[-1].id, run[0].count,
                  old["voices"] if old and old["staves"] == run[0].count else voice_names(run[0].groups, run[0].count),
                  include=old["include"] if old else run[0].count <= MAX_VOICES,
                  why=old["why"] if old else "set by hand")
        _count(p, run, reads)
        if not old:
            sec = sections.get(p.first, {})
            p.title = sec.get("title") or _name(sec.get("name") or p.incipit, mass) or p.title
        p.sections = [sections[s.id] for s in run[1:] if s.id in sections]
        pieces.append(p.__dict__)
    return {**plan, "pieces": pieces, "found_sections": found}


def edit(plan: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """The plan with the user's edits: the collection's title, composer and
    kind; each piece's title and include (by its number)."""
    plan = {**plan, "pieces": [dict(p) for p in plan["pieces"]]}
    for key in ("title", "composer", "kind"):
        if key in changes:
            plan[key] = changes[key]
    if plan["kind"] not in ("mass", "collection"):
        raise ValueError(f"kind must be mass or collection, not {plan['kind']!r}")
    by_n = {p["n"]: p for p in plan["pieces"]}
    for ch in changes.get("pieces", []):
        p = by_n.get(ch.get("n"))
        if p is None:
            raise ValueError(f"no piece {ch.get('n')}")
        if "title" in ch:
            if not str(ch["title"]).strip():
                raise ValueError(f"piece {p['n']} needs a title")
            p["title"] = str(ch["title"]).strip()
        if "include" in ch:
            p["include"] = bool(ch["include"])
    return plan


def pagemap_md(plan: dict[str, Any]) -> str:
    out = [f"# {plan['title']}", "",
           f"{plan['source']} -- proposed as a {plan['kind']} of {len(plan['pieces'])} pieces.", ""]
    if plan["front_matter"]:
        out.append(f"Pages without music: {', '.join(map(str, plan['front_matter']))}.")
        out.append("")
    out += ["| # | Title | Pages | From–to (page.system) | Voices | Bars | Meter | Import | Why it starts here |",
            "|---|---|---|---|---|---|---|---|---|"]
    for p in plan["pieces"]:
        out.append(f"| {p['n']} | {p['title']} | {p['pages']} | {p['first']}–{p['last']} | {p['staves']} | "
                   f"{p['bars']} | {p['meter']} | {'yes' if p['include'] else 'no'} | {p['why']} |")
    secs = [(p, s) for p in plan["pieces"] for s in p["sections"]]
    if secs:
        out += ["", "Sections kept inside their piece:", ""]
        out += [f"- {p['n']} {p['title']}: {s.get('name', 'section')} at {s['at']} ({s['why']})" for p, s in secs]
    notes = [(p, x) for p in plan["pieces"] for x in p["notes"]]
    if notes:
        out += ["", "Notes:", ""] + [f"- {p['n']} {p['title']}: {x}" for p, x in notes]
    return "\n".join(out) + "\n"


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", _norm(text)).strip("-")[:40] or "piece"


def plan_main(a: argparse.Namespace) -> int:
    use_gradus()
    from scripts.omr import layout as lay  # noqa: PLC0415

    out: Path = a.out
    out.mkdir(parents=True, exist_ok=True)
    log: list[str] = []
    pdf: Path = a.source
    pr = Print(pdf, lay.parse_pages(a.pages) or _all_pages(pdf))
    if a.clean:
        from gradusomr.scan import clean  # noqa: PLC0415

        pr.cleaned = dict(zip(pr.pages, clean([pdf], pr.pages, out / "clean", log)))
    systems, empty, images = find_systems(lay, pr)
    segs = segments_of(systems)
    print(f"{len(systems)} systems on {len({s.page for s in systems})} pages, {len(segs)} segments "
          f"({', '.join(str(sg.count) for sg in segs)} staves)", flush=True)
    ckpt = a.ckpt or runs_dir() / "lector-v2" / "best.pt"
    reads = read_segments(lay, segs, pr, out, ckpt, a.device, log)
    title = a.title or _pdf_title(pdf)
    pieces, kind = propose(systems, reads, title)
    boxes = save_views(out, images, systems)
    plan = {
        "source": str(pdf.resolve()), "clean": a.clean, "pages": a.pages,
        "title": title, "composer": a.composer, "kind": kind,
        "front_matter": empty,
        "systems": [{"id": s.id, "staves": s.count, "found": len(s.staves),
                     "groups": s.groups, "indent": g["indent"], "box": boxes[s.id]}
                    for s, g in zip(systems, signals(systems, reads))],
        "pieces": [p.__dict__ for p in pieces],
        "log": log,
    }
    (out / "reads.json").write_text(json.dumps(reads, ensure_ascii=False), encoding="utf-8")
    save_plan(out, plan)
    print(pagemap_md(plan))
    print(f"wrote {out / 'plan.json'}, {out / 'pagemap.md'}, {out / 'pagemap.png'}")
    # every read leaves its text2music and MEI, as proposed; a reviewed plan is built again
    build(out)
    return 0


def views_main(a: argparse.Namespace) -> int:
    """Page views and system boxes for a plan made before they were stored:
    the systems are found again (no reading) and must be the plan's."""
    use_gradus()
    from scripts.omr import layout as lay  # noqa: PLC0415

    out: Path = a.dir
    plan = json.loads((out / "plan.json").read_text(encoding="utf-8"))
    pdf = Path(plan["source"])
    pr = Print(pdf, lay.parse_pages(plan["pages"]) or _all_pages(pdf))
    if plan["clean"]:
        pr.cleaned = {p: out / "clean" / f"{pdf.stem}-p{p:02d}.png" for p in pr.pages}
    systems, _, images = find_systems(lay, pr)
    if [s.id for s in systems] != [s["id"] for s in plan["systems"]]:
        raise SystemExit("the systems found now are not the plan's -- make the plan again")
    boxes = save_views(out, images, systems)
    for s in plan["systems"]:
        s["box"] = boxes[s["id"]]
    save_plan(out, plan)
    print(f"wrote {len(images)} page views to {out / 'pages'} and {out / 'pagemap.png'}")
    return 0


def _all_pages(pdf: Path) -> list[int]:
    import pymupdf  # noqa: PLC0415

    return list(range(1, pymupdf.open(pdf).page_count + 1))


def _pdf_title(pdf: Path) -> str:
    try:
        import pymupdf  # noqa: PLC0415

        t = (pymupdf.open(pdf).metadata or {}).get("title") or ""
    except Exception:  # noqa: BLE001 -- a title is a convenience
        t = ""
    return t.split(" | ")[0].strip() or pdf.stem


# --- build -----------------------------------------------------------------------
def _systems_from_plan(plan: dict[str, Any]) -> list[Sys]:
    from types import SimpleNamespace  # noqa: PLC0415

    out = []
    for d in plan["systems"]:
        page, k = (int(x) for x in d["id"].split("."))
        out.append(Sys(page, k, [SimpleNamespace(top=0.0, bottom=0.0)] * d["staves"], d["groups"], 0.0, 1.0, d["staves"]))
    return out


def write_works(out: Path, plan: dict[str, Any], systems: list[Sys] | None = None,
                reads: dict[str, list[list[str]]] | None = None) -> list[tuple[dict[str, Any], Path]]:
    """One work file per piece of the plan: pieces/NN-slug/work.txt (the
    folder is written afresh: a piece re-cut must not leave its old files)."""
    import shutil  # noqa: PLC0415

    systems = systems or _systems_from_plan(plan)
    reads = reads if reads is not None else json.loads((out / "reads.json").read_text(encoding="utf-8"))
    ids = [s.id for s in systems]
    shutil.rmtree(out / "pieces", ignore_errors=True)
    done = []
    for p in plan["pieces"]:
        if p["first"] not in ids or p["last"] not in ids:
            raise SystemExit(f"piece {p['n']}: {p['first']}-{p['last']} are not systems of this print")
        run = systems[ids.index(p["first"]): ids.index(p["last"]) + 1]
        if len({s.count for s in run}) > 1:
            raise SystemExit(f"piece {p['n']} {p['title']!r}: its systems have {sorted({s.count for s in run})} "
                             "staves -- a piece keeps one number of voices; split it where they change")
        d = out / "pieces" / f"{p['n']:02d}-{_slug(p['title'])}"
        d.mkdir(parents=True, exist_ok=True)
        piece = Piece(**{k: v for k, v in p.items() if k in Piece.__dataclass_fields__})
        full = f"{plan['title']} — {p['title']}" if plan["kind"] == "mass" else p["title"]
        text, warn = write_piece(piece, run, reads, full)
        (d / "work.txt").write_text(text, encoding="utf-8", newline="\n")
        (d / "warnings.txt").write_text("\n".join(warn) + "\n", encoding="utf-8")
        done.append((p, d / "work.txt"))
    return done


BUILDS = "builds"     # one folder per build, never overwritten: builds/<date>_<time>/
LICENSE = "Modern edition: rights with its publisher -- a private transcription for study"


def _new_build(out: Path) -> Path:
    from datetime import datetime  # noqa: PLC0415

    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    run, k = out / BUILDS / stamp, 1
    while run.exists():
        k += 1
        run = out / BUILDS / f"{stamp}-{k}"
    for sub in ("text2music", "mei", "warnings"):
        (run / sub).mkdir(parents=True)
    return run


def build(out: Path, epoch: str = "Renaissance", license: str = LICENSE, visibility: str = "PRIVATE") -> Path:  # noqa: A002
    """Every piece of the plan as it stands, as text2music and as MEI, kept in a
    build folder of its own that no later run touches:

        builds/<date>_<time>/text2music/NN-title.txt   the work file, as read
                             mei/NN-title.mei          compiled (ficta left out)
                             warnings/NN-title.txt     the decoder's, for proofreading
                             build.json                what was built, from what
                             plan.json, collection.json

    A piece left out of the import keeps its text2music and, if it compiles, its
    MEI. The included pieces' MEI also go to import/ (replaced each build),
    which Gradus files. Returns the build folder."""
    import shutil  # noqa: PLC0415
    from datetime import datetime  # noqa: PLC0415

    plan = json.loads((out / "plan.json").read_text(encoding="utf-8"))
    works = write_works(out, plan)
    use_gradus()
    from gradusomr.evaluate import tolerate_tuplet_rests  # noqa: PLC0415
    from scripts.omr import compare as cmp  # noqa: PLC0415
    from scripts.omr import work as wk  # noqa: PLC0415

    tolerate_tuplet_rests()
    run = _new_build(out)
    imp = out / "import"
    imp.mkdir(exist_ok=True)
    for old in imp.glob("*.mei"):
        old.unlink()
    entries: list[dict[str, Any]] = []
    record: list[dict[str, Any]] = []
    for p, work in works:
        stem = f"{p['n']:02d}-{_slug(p['title'])}"
        shutil.copyfile(work, run / "text2music" / f"{stem}.txt")
        warn = [x for x in work.with_name("warnings.txt").read_text(encoding="utf-8").splitlines() if x.strip()]
        if warn:
            (run / "warnings" / f"{stem}.txt").write_text("\n".join(warn) + "\n", encoding="utf-8")
        w = wk.read_work(work)
        struct, carry = wk.check_structure(w, []), wk.check_carry(w)
        row: dict[str, Any] = {"n": p["n"], "title": p["title"], "pages": p["pages"], "voices": p["staves"],
                               "bars": p["bars"], "include": p["include"], "text2music": f"text2music/{stem}.txt",
                               "mei": None, "warnings": len(warn), "structure": len(struct),
                               "carried_accidentals": len(carry)}
        record.append(row)
        try:
            mei = cmp.mei_of(work, keep_ficta=False)
        except Exception as exc:  # noqa: BLE001 -- one piece must not stop the rest
            row["error"] = str(exc).splitlines()[0][:300] if str(exc) else type(exc).__name__
            print(f"{p['n']:2d} {p['title']}: text2music kept; does not compile -- {row['error'][:160]}")
            continue
        (run / "mei" / f"{stem}.mei").write_text(mei, encoding="utf-8")
        row["mei"] = f"mei/{stem}.mei"
        status = f"structure {len(struct)}, carried accidentals {len(carry)}"
        if not p["include"]:
            print(f"{p['n']:2d} {p['title']}: text2music and MEI kept, left out of the import "
                  f"({'; '.join(p['notes']) or 'excluded in the plan'})")
            continue
        name = f"{len(entries) + 1:02d}-{_slug(p['title'])}.mei"
        (imp / name).write_text(mei, encoding="utf-8")
        entries.append({"file": name, "title": (f"{plan['title']} — {p['title']}" if plan["kind"] == "mass"
                                                 else p["title"]),
                        "pages": p["pages"], "voices": p["staves"], "bars": p["bars"]})
        print(f"{p['n']:2d} {p['title']}: {name} ({status})")
    spec = {
        "name": plan["title"],
        "kind": "WORK" if plan["kind"] == "mass" else "DATASET",
        "composer": plan.get("composer"),
        "epoch": epoch,
        "genre": "mass" if plan["kind"] == "mass" else None,
        "description": f"Read from {Path(plan['source']).name} by Lector (gradusomr OMR); not yet proofread.",
        "source": Path(plan["source"]).name,
        "license": license,
        "visibility": visibility,
        "pieces": entries,
    }
    text = json.dumps(spec, ensure_ascii=False, indent=1)
    (imp / "collection.json").write_text(text, encoding="utf-8")
    (run / "collection.json").write_text(text, encoding="utf-8")
    (run / "plan.json").write_text(json.dumps({k: v for k, v in plan.items() if k != "log"}, ensure_ascii=False,
                                              indent=1), encoding="utf-8")
    (run / "build.json").write_text(json.dumps({
        "built": datetime.now().isoformat(timespec="seconds"), "print": plan["source"], "title": plan["title"],
        "kind": plan["kind"], "composer": plan.get("composer"), "epoch": epoch, "license": license,
        "visibility": visibility, "imported_files": [e["file"] for e in entries], "pieces": record,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    n_mei = sum(1 for r in record if r["mei"])
    print(f"kept this build: {run}  ({len(record)} text2music, {n_mei} MEI)")
    print(f"wrote {len(entries)} MEI files and {imp / 'collection.json'} for Gradus")
    print(f"import into Gradus: python -m scripts.omr import \"{imp}\"   (cwd gradus/server)")
    return run


def build_main(a: argparse.Namespace) -> int:
    build(a.dir, a.epoch, a.license, a.visibility)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m gradusomr.collection", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan", help="find the pieces of a print and read them -> plan.json + page map")
    p.add_argument("source", type=Path, help="the print, a PDF")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--pages", help="1-based, e.g. 7-69 (default: all; pages without staves are skipped)")
    p.add_argument("--title", help="the collection's name (default: the PDF's title)")
    p.add_argument("--composer")
    p.add_argument("--clean", action="store_true", help="a scan: clean the pages first (gradusomr.scan)")
    p.add_argument("--ckpt", type=Path)
    p.add_argument("--device")
    p = sub.add_parser("build", help="plan.json (as reviewed) -> work files, MEI and import/collection.json")
    p.add_argument("dir", type=Path)
    p.add_argument("--epoch", default="Renaissance")
    p.add_argument("--license", default=LICENSE)
    p.add_argument("--visibility", choices=("PRIVATE", "PUBLIC"), default="PRIVATE")
    p = sub.add_parser("views", help="page views + system boxes for a plan made before they were stored")
    p.add_argument("dir", type=Path)
    a = ap.parse_args(argv)
    return {"plan": plan_main, "build": build_main, "views": views_main}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
