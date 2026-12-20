"""The piece editor: a whole piece's work file beside its engraving and the
print, linked note by note -- as mei-friend links its encoding, its notation
and its facsimile through the notes' xml:ids.

- THE MAP. text2music names every note it writes by voice and number:
  `v1-<voice>-n<k>` is voice <voice>'s k-th note or chord, a value it splits
  over a barline or into tied values adds `-t2` …, a chord's notes `-c0` …,
  the moving notes inside a chord `-s2` …. Counting each voice line's notes
  the same way gives every id its token in the work file, so a note clicked
  in the engraving shows its token and the cursor in the text lights its
  note. Rests and holds take no number: they are found by bar. Each mapped
  note is checked against the MEI (the same letter); from the first that
  differs, a voice is mapped by bar only.
- THE ENGRAVING. The whole piece, a line for each system of the print,
  broken exactly where the print breaks it, so each line is its ## block in
  the text (`with_breaks`). A bar the print breaks over two systems is cut
  there for the engraving alone, its barline unseen as on the print; the MEI
  built for Gradus keeps the bar whole and its lines free.
- THE PRINT. The pages the piece is on, as Lector read them (cleaned), with
  each system's bars and staves where the layout found them, as fractions of
  the page: what a click is outlined with, and what a click on the page finds.
- SAVING. The edited text is cut into its systems again; a system whose
  lines changed is kept as a review correction (`review.json`, as the review
  keeps one), so every later build writes it in. The header comes from the
  plan and is not edited here, but for the meter the piece opens in: that
  goes into the plan (as long to the bar as the one Lector read).
- LYRICS. The piece's text, typed in once (kept in the plan, `lyrics`), puts
  right the words Lector misread in every voice (`gradusomr.lyrics`): into
  the text being edited, to be checked and saved as any other edit.
"""
from __future__ import annotations

import io
import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any

from gradusomr import collection as col
from gradusomr import review as rv

TOKEN = re.compile(r'"[^"]*"|\S+')
DUR = r"(?:/\d+\.{0,2}t?)?[\^'>_~]*"
NOTE_CORE = re.compile(rf"^([a-g])(?:##|#|x|bb|b|n)?(?:\([^)]*\))?\d?{DUR}$")
REST_CORE = re.compile(rf"^r{DUR}$")
HOLD_CORE = re.compile(rf"^-{DUR}$")
BAR_TOKEN = re.compile(r"^:?\|\|?:?(?:\d\.)?$")
VOICE_START = re.compile(r"^(\s*)([A-Za-z][\w .'-]{0,31}?)\s*:\s*")
NOTE_ID = re.compile(r"^(v1-(\d+)-n(\d+))(?:-s\d+)?(?:-t\d+)?(?:-c\d+)?$")
MEI_NS = "{http://www.music-encoding.org/ns/mei}"
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"


# --- the map ---------------------------------------------------------------------------
def _core(tok: str) -> str:
    """A token without the slur brackets around it: `(c4` `e4)` -> c4, e4."""
    core = tok.lstrip("(")
    if core.endswith(")") and not NOTE_CORE.match(core):
        core = core[:-1]
    return core


def code_map(text: str, voices: list[str], inside: dict[int, set[int]] | None = None) -> dict[str, Any]:
    """Where each note, rest and bar of every voice is written in a work file:
    {"notes": {"v1-2-n17": [line, start, end, letter]}, "rests": {"2": {"5": [[line,
    start, end], …]}}, "bars": {"2": {"5": [line, column]}}} -- lines from 0,
    columns in characters, voices numbered from 1 as text2music numbers them.
    A voice line that ends without a barline goes on with its bar on the next
    system; the double bars and repeat signs `inside` a bar (`review.midbars`)
    do not end it."""
    notes: dict[str, list[Any]] = {}
    rests: dict[str, dict[str, list[list[int]]]] = {}
    bars: dict[str, dict[str, list[int]]] = {}
    count: dict[int, int] = {}
    ends: dict[int, int] = {}            # the barlines `| || :| :|:` passed, by voice
    bar: dict[int, int] = {}
    fresh: dict[int, bool] = {}          # the next token begins a bar
    last: tuple[str, int, int] | None = None   # ("voice", voice, indent) or ("lyric", 0, indent)
    chord: list[Any] | None = None             # an open [chord]: [voice, line, start, letter]
    for ln, line in enumerate(text.split("\n")):
        code = line.split("//", 1)[0] if "//" in line else line
        if not code.strip():
            continue
        indent = len(code) - len(code.lstrip())
        m = VOICE_START.match(code)
        start: int
        if m and m.group(2).strip() in voices:
            vi = voices.index(m.group(2).strip()) + 1
            last, start = ("voice", vi, indent), m.end()
            bar.setdefault(vi, 1)
            fresh.setdefault(vi, True)
        elif last is not None and indent > last[2] and not code.lstrip().startswith(">"):
            if last[0] != "voice":
                continue                  # a lyric line goes on
            vi, start = last[1], indent
        else:
            last = ("lyric", 0, indent) if code.lstrip().startswith(">") else None
            continue
        for t in TOKEN.finditer(code, start):
            tok, a, z = t.group(0), t.start(), t.end()
            if chord is not None:         # inside [ … ]: one note, up to the closing bracket
                if "]" in tok:
                    count[vi] = count.get(vi, 0) + 1
                    notes[f"v1-{vi}-n{count[vi]}"] = [chord[1], chord[2], z if chord[1] == ln else chord[2] + 1, chord[3]]
                    chord = None
                continue
            if BAR_TOKEN.match(tok):
                if tok in rv.BAR_END:
                    k = ends[vi] = ends.get(vi, -1) + 1
                    if inside and k in inside.get(vi, ()):
                        continue          # the bar goes on after it
                if not fresh[vi]:
                    bar[vi] += 1
                fresh[vi] = True
                continue
            if tok.startswith('"') or tok.startswith("!"):
                continue
            if fresh[vi]:
                bars.setdefault(str(vi), {}).setdefault(str(bar[vi]), [ln, a])
                fresh[vi] = False
            core = _core(tok)
            if core.startswith("["):
                letter = re.match(r"\[\(?([a-g])?", core)
                chord = [vi, ln, a, letter.group(1) if letter and letter.group(1) else ""]
                if "]" in core:            # [c4]/4 written as one token
                    count[vi] = count.get(vi, 0) + 1
                    notes[f"v1-{vi}-n{count[vi]}"] = [ln, a, z, chord[3]]
                    chord = None
                continue
            n = NOTE_CORE.match(core)
            if n:
                count[vi] = count.get(vi, 0) + 1
                notes[f"v1-{vi}-n{count[vi]}"] = [ln, a, z, n.group(1)]
            elif REST_CORE.match(core):
                rests.setdefault(str(vi), {}).setdefault(str(bar[vi]), []).append([ln, a, z])
    return {"notes": notes, "rests": rests, "bars": bars}


def _key(key: str) -> tuple[str, int]:
    """'v1-2-n17' -> ('2', 17)."""
    _, vi, n = key.split("-")
    return vi, int(n[1:])


def check_map(mapping: dict[str, Any], mei: str) -> list[str]:
    """Each mapped note against the MEI, by letter (a chord is not compared):
    from the first that differs, or that the MEI lacks, a voice is mapped by
    bar only. Returns those first notes, to say so."""
    root = ET.fromstring(mei.encode("utf-8"))
    letters: dict[str, str] = {}
    for el in root.iter(f"{MEI_NS}note"):
        xid = el.get(XML_ID, "")
        m = NOTE_ID.match(xid)
        if m and "-c" not in xid[len(m.group(1)):]:
            letters.setdefault(m.group(1), el.get("pname", ""))
    chords = {m.group(1) for el in root.iter(f"{MEI_NS}chord") if (m := NOTE_ID.match(el.get(XML_ID, "")))}
    notes = mapping["notes"]
    first: dict[str, int] = {}
    for key, entry in notes.items():
        if key in chords:
            continue
        if letters.get(key) != entry[3]:
            vi, k = _key(key)
            first[vi] = min(k, first.get(vi, k))
    for key in list(notes):
        vi, k = _key(key)
        if vi in first and k >= first[vi]:
            del notes[key]
    return [f"v1-{vi}-n{k}" for vi, k in sorted(first.items())]


# --- the engraving ---------------------------------------------------------------------
_TK: list[Any] = []


def engrave(mei: str) -> list[str]:
    """The whole piece as Verovio engraves it, its lines broken only at the
    system breaks (`<sb/>`) `mei` has (`with_breaks` puts the print's in):
    one SVG per page. ValueError if Verovio engraves nothing."""
    with rv._RENDER:
        if not _TK:       # made as the review's is: with the fonts' path set in this thread
            _TK.append(rv.toolkit({"breaks": "encoded", "adjustPageHeight": True, "pageHeight": 60000,
                                   "pageWidth": 2400, "scale": 40, "header": "none", "footer": "none",
                                   "svgViewBox": True, "svgHtml5": True, "pageMarginLeft": 30, "pageMarginRight": 30,
                                   "pageMarginTop": 30, "pageMarginBottom": 30, "spacingSystem": 12}))
        tk = _TK[0]
        rv.load_mei(tk, mei)
        pages = [str(tk.renderToSVG(p)) for p in range(1, tk.getPageCount() + 1)]
    if not pages:
        raise ValueError("Verovio engraved no page (its log in the GUI's window says why)")
    return pages


def _measure_tags(mei: str, bar: int) -> list[re.Match[str]]:
    """The <measure> start tags of bar `bar`, in order: one, or the pieces of
    a bar cut inside (text2music 0.18.0: m4, m4b …, all n="4")."""
    return list(re.finditer(rf'<measure\b[^>]*?\sn="{bar}"[^>]*>', mei))


def with_breaks(text: str, mei: str) -> str:
    """The MEI the editor engraves for the work file `text` (`mei` compiled
    from it): a line for each system of the print, a system break (`<sb/>`)
    before the bar each ## block begins with.

    A bar the print breaks over two systems -- a block whose voices end
    inside a bar (`review.bar_counts`) -- cannot be broken by Verovio, which
    breaks lines between measures only. For it the text is compiled again
    with a double bar where the block ends: text2music cuts the bar there
    (0.18.0) into two measures of one number. That barline is made invisible,
    as the print has none, and the line breaks before the rest of the bar. A
    double bar or repeat sign of the print's inside that bar is counted, so
    the cut found is the one made. When the text does not compile so, the
    line breaks before that bar instead (the bar then begins the next line)."""
    from gradusomr.omr import work as wk  # noqa: PLC0415

    header, blocks = rv.split(text)
    if len(blocks) < 2:
        return mei
    ranges = rv.bar_ranges(blocks)
    inside = [ends for _, ends in rv.bar_counts(header, blocks)]
    torn = [k for k in range(len(blocks) - 1) if inside[k] and ranges[k + 1][0] == ranges[k][1]]
    if torn:
        cut = [rv.Block(b.head, b.body) for b in blocks]
        for k in torn:
            lines = cut[k].body.split("\n")
            for i in rv.voice_ends(lines).values():
                lines[i] = re.sub(r"(\s*(?://.*)?)$", r" ||\1", lines[i], count=1)
            cut[k].body = "\n".join(lines)
        try:
            cut_mei = rv.mei_of(rv.join(header, cut))
            w = wk.parse_work(rv.join(header, [rv.Block(f"## {i}", b.body) for i, b in enumerate(blocks, 1)]))
            items, _ = wk.walk(w)
        except Exception:  # noqa: BLE001 -- the bar not cut: the line breaks before it
            torn = []
        else:
            for k in torn:
                bar = ranges[k][1]
                label = next(iter(w.systems[k].voices))
                before = sum(1 for it in items.get(label, []) if it.system == k and it.kind == "midbar" and it.bar == bar)
                tags = _measure_tags(cut_mei, bar)
                if len(tags) < before + 2:
                    torn = []
                    break
                end, rest = tags[before], tags[before + 1]
                cut_mei = (cut_mei[:end.start()] + end.group(0).replace('right="dbl"', 'right="invis"')
                           + cut_mei[end.end():rest.start()] + "<sb/>" + cut_mei[rest.start():])
            else:
                mei = cut_mei
    for k in range(1, len(blocks)):
        if (k - 1) in torn:
            continue
        tags = _measure_tags(mei, ranges[k][0])
        if tags:
            at = tags[0].start()
            mei = mei[:at] + "<sb/>" + mei[at:]
    return mei


# --- the print -------------------------------------------------------------------------
def _page_source(out: Path, seg: str, sy: dict[str, Any]) -> tuple[Path | None, int]:
    """The page image a system was read from (a cleaned page), or None and
    the PDF page to render. A path that is gone (a print read in another copy
    of the repo, its path absolute) is looked for in the project's own clean/."""
    lay = json.loads((out / "segments" / seg / "layout.json").read_text(encoding="utf-8"))
    sources = lay.get("sources", [])
    src = sources[sy["page"] - 1] if 0 < sy["page"] <= len(sources) else ""
    m = re.search(r"-p(\d+)\.png$", src, re.I)
    if m:
        p = Path(src.replace("\\", "/"))
        p = p if p.is_absolute() else out.parents[2] / p
        if not p.exists() and (out / "clean" / p.name).exists():
            p = out / "clean" / p.name
        return p, int(m.group(1))
    return None, sy["page"]


def _page_size(out: Path, plan: dict[str, Any], png: Path | None, page: int, dpi: float) -> tuple[int, int]:
    if png is not None:
        from PIL import Image  # noqa: PLC0415

        with Image.open(png) as im:
            return im.size
    import fitz  # noqa: PLC0415

    with fitz.open(plan["source"]) as doc:
        r = doc[page - 1].rect
        return round(r.width * dpi / 72), round(r.height * dpi / 72)


def print_systems(out: Path, plan: dict[str, Any], ids: list[str], left_out: list[int] | None = None,
                  staff_map: dict[str, list[int]] | None = None, count: int = 0) -> list[dict[str, Any]]:
    """Each system of a piece on its page: {"id", "page", "box": [l, t, r, b],
    "bars": [[l, r], …], "staves": [[t, b], …]} as fractions of the page. The
    staves are those the piece writes, one per voice: those `left_out` (1 =
    top) are not among them, and a voice a system does not print has None
    (`staff_map`: a system printing fewer staves -> the piece's staves it prints)."""
    where = rv.originals(out, plan)
    found = []
    sizes: dict[int, tuple[int, int]] = {}
    for sid in ids:
        w = where.get(sid)
        if not w:
            continue
        sy = w["sys"]
        png, page = _page_source(out, w["seg"], sy)
        if png is not None and not png.exists():
            continue
        dpi = json.loads((out / "segments" / w["seg"] / "layout.json").read_text(encoding="utf-8")).get("dpi", 200)
        if page not in sizes:
            sizes[page] = _page_size(out, plan, png, page, dpi)
        pw, ph = sizes[page]
        cx, cy = sy["crop"][0], sy["crop"][1]
        st = sy["staves"]
        left, right = min(s["x0"] for s in st), max(s["x1"] for s in st)
        edges = [left, *[x for x in sy.get("barlines", []) if x > left + 1]]
        found.append({
            "id": sid, "page": page,
            "box": [round((cx + left) / pw, 4), round((cy + st[0]["top"] - 2 * st[0]["space"]) / ph, 4),
                    round((cx + right) / pw, 4), round((cy + st[-1]["bottom"] + 2 * st[-1]["space"]) / ph, 4)],
            "bars": [[round((cx + a) / pw, 4), round((cx + b) / pw, 4)] for a, b in zip(edges, edges[1:])],
            "staves": [None if s is None else
                       [round((cy + s["top"] - s["space"]) / ph, 4), round((cy + s["bottom"] + s["space"]) / ph, 4)]
                       for k, s in enumerate(rv.on_staves(st, (staff_map or {}).get(sid), count), 1)
                       if k not in (left_out or [])],
        })
    return found


def page_jpeg(out: Path, plan: dict[str, Any], page: int, width: int = 1600) -> bytes:
    """A page of the print as Lector read it (cleaned, if it was), `width` wide."""
    from PIL import Image  # noqa: PLC0415

    png = None
    dpi = 200.0
    for w in rv.originals(out, plan).values():
        p, pg = _page_source(out, w["seg"], w["sys"])
        if pg == page:
            png = p
            dpi = json.loads((out / "segments" / w["seg"] / "layout.json").read_text(encoding="utf-8")).get("dpi", 200)
            break
    else:
        raise ValueError(f"page {page} holds no system that was read")
    if png is not None:
        im = Image.open(png)
    else:
        import fitz  # noqa: PLC0415

        with fitz.open(plan["source"]) as doc:
            pix = doc[page - 1].get_pixmap(dpi=dpi)
            im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    with im:
        im = im.convert("L")
        if im.width > width:
            im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=82)
        return buf.getvalue()


# --- the piece -------------------------------------------------------------------------
def _piece(out: Path, plan: dict[str, Any], n: int) -> dict[str, Any]:
    piece = next((p for p in rv.pieces_of(out, plan) if p["p"]["n"] == n), None)
    if piece is None:
        raise ValueError(f"no piece {n} in the plan")
    return piece


def problems_of(text: str) -> list[dict[str, Any]]:
    """What Gradus's checks find in a work file, and voices with different
    bars, each with the system and the bar it is in: [{"text", "k", "bar"}]."""
    out: list[dict[str, Any]] = []
    header, blocks = rv.split(text)
    for k, (b, odd) in enumerate(zip(blocks, rv.uneven_in(header, blocks)), 1):
        if odd:
            out.append({"text": f"system {k}: {odd}", "k": k, "bar": rv.bar_ranges([b])[0][0]})
    struct, carry = rv.checks(text)
    for w in struct:
        out.append({"text": w, "k": rv.system_no(w), "bar": None})
    for w in carry:
        m = rv.AT_BAR.match(w)
        out.append({"text": w, "k": None, "bar": int(m.group(1)) if m else None})
    return out


def compile_error(exc: Exception) -> str:
    """text2music's reason, without its line number: that counts the lines of
    the text2music Gradus assembles from the work file, not the work file's."""
    first = str(exc).splitlines()[0][:300] if str(exc) else type(exc).__name__
    return "does not compile: " + re.sub(r"^line \d+:\s*", "", first)


def view(out: Path, plan: dict[str, Any], n: int, text: str | None = None) -> dict[str, Any]:
    """Piece n for the editor, as it stands (its corrections in) or as `text`:
    the work file, its MEI and engraving, the map between them, its systems on
    the print, and what Gradus finds. A text that does not parse or compile
    comes back with its `error` (a parse error names the work file's line)
    and without MEI or engraving; one with another number of systems than the
    print raises ValueError."""
    from gradusomr.omr import work as wk  # noqa: PLC0415

    piece = _piece(out, plan, n)
    p, ids = piece["p"], piece["ids"]
    current, _, _ = rv.apply(piece["text"], ids, [], rv.load(out))
    text = current if text is None else text.replace("\r\n", "\n")
    header, blocks = rv.split(text)
    if len(blocks) != len(ids):
        raise ValueError(f"the piece has {len(ids)} systems (## lines); this text has {len(blocks)}")
    rv.renumber(blocks, header)
    shown = rv.join(header, blocks) if text != current else text
    error, problems, mei = None, [], ""
    try:
        problems = problems_of(shown)
    except wk.WorkError as exc:
        error = str(exc)
    if error is None:
        try:
            mei = rv.mei_of(shown)
        except Exception as exc:  # noqa: BLE001 -- Gradus's reason, shown in the editor
            error = compile_error(exc)
    ranges = rv.bar_ranges(blocks)
    pages: list[str] = []
    if mei:
        try:
            pages = engrave(with_breaks(shown, mei))
        except ValueError as exc:
            error, mei = str(exc), ""
    written = col.work_voices(p, piece["text"])       # as text2music numbers them (a song: every hand's voice)
    mapping = code_map(text, written, rv.midbars(text, written))
    dropped = check_map(mapping, mei) if mei else []
    systems = print_systems(out, plan, ids, p.get("left_out"), p.get("staff_map"), p["staves"])
    for s in systems:
        a, z = ranges[ids.index(s["id"])]
        s["k"], s["first"], s["last"] = ids.index(s["id"]) + 1, a, z
    return {"n": n, "title": p["title"], "voices": written, "lyrics": p.get("lyrics") or "",
            "ids": ids, "text": text, "current": current, "mei": mei, "svg": pages, "map": mapping,
            "approximate": dropped, "ranges": ranges, "systems": systems,
            "pages": sorted({s["page"] for s in systems}), "problems": problems, "error": error}


def save(out: Path, plan: dict[str, Any], n: int, text: str, force: bool = False) -> dict[str, Any]:
    """Keep the systems of piece n that `text` changes as review corrections
    (a system changed back to what Lector read is accepted). The header is
    the plan's but for its meter: a meter changed there becomes the piece's
    (`review.set_meter`; as long to the bar as the one read). The systems stay
    as many as the print has: another number is refused.

    Everything else Gradus finds is said before anything is kept -- what does
    not compile, a voice without its line, voices with different bars, a bar
    that does not add up, a header changed beyond its meter -- and the answer
    is then {"confirm": what it found}, nothing kept. With `force` (the user
    saw it and saves anyway) the systems are kept as they stand: a piece that
    does not compile is built as text2music only, until it is put right."""
    piece = _piece(out, plan, n)
    p, ids = piece["p"], piece["ids"]
    marks = rv.load(out)
    current, _, _ = rv.apply(piece["text"], ids, [], marks)
    head_now, now = rv.split(current)
    _, read = rv.split(piece["text"])
    header, blocks = rv.split(text.replace("\r\n", "\n"))
    if len(blocks) != len(ids):
        raise ValueError(f"the piece has {len(ids)} systems (## lines); this text has {len(blocks)}: "
                         "each ## block is one system of the print, so none can be added or taken away")
    found: list[str] = []
    if _but_meter(header) != _but_meter(head_now):
        found.append("the header (title, clefs …) comes from the plan and is not saved here, but for its meter "
                     "(a voice's octave is set in the review's Clefs, its name under Voices)")
    meter = _meter(header)
    if meter is not None and meter != _meter(head_now):
        try:
            meter = col.meter_name(meter, p["meter"])
        except ValueError as exc:
            found.append(f"meter: {exc} -- it is not saved")
            meter = None
    else:
        meter = None
    changed = {sid: b.body for sid, b, old in zip(ids, blocks, now) if b.body.strip("\n") != old.body.strip("\n")}
    if not changed and meter is None:
        if found and not force:
            return {"confirm": _confirm(found, nothing=True)}
        return {"corrected": [], "accepted": [], "meter": None}
    for k, sid in enumerate(ids, 1):
        if sid in changed:
            try:
                rv._check_voices(changed[sid], col.work_voices(p, piece["text"]))
            except ValueError as exc:
                found.append(f"system {k}: {exc}")
    whole, _, _ = rv.apply(piece["text"], ids, [], marks, changed)
    if meter is not None:
        whole = METER_LINE.sub(f"meter: {meter}", whole, count=1)
    try:
        found += [q["text"] for q in problems_of(whole)]
    except Exception as exc:  # noqa: BLE001 -- a text Gradus cannot parse: its reason
        found.append(str(exc).splitlines()[0][:300] if str(exc) else type(exc).__name__)
    else:
        try:
            rv.mei_of(whole)
        except Exception as exc:  # noqa: BLE001
            found.append("the piece " + compile_error(exc))
    if found and not force:
        return {"confirm": _confirm(found)}
    if meter is not None:
        rv.set_meter(out, plan, [n], meter)
    stamp = datetime.now().isoformat(timespec="seconds")
    done: dict[str, Any] = {"corrected": [], "accepted": [], "meter": meter}
    if found:
        done["kept_anyway"] = found
    for sid, body in changed.items():
        r = read[ids.index(sid)].body
        if body.strip("\n") == r.strip("\n"):
            marks[sid] = {"status": "accepted", "read": r, "at": stamp}
            done["accepted"].append(sid)
        else:
            marks[sid] = {"status": "corrected", "read": r, "text": body.strip("\n"), "at": stamp}
            done["corrected"].append(sid)
    if changed:
        rv.save(out, marks)
    return done


def _confirm(found: list[str], nothing: bool = False) -> str:
    shown = found[:12] + ([f"… and {len(found) - 12} more"] if len(found) > 12 else [])
    lines = "\n".join("• " + f for f in shown)
    if nothing:
        return f"{lines}\n\nNothing else changed. Save anyway?"
    return (f"Gradus finds in this piece:\n\n{lines}\n\nSave anyway? The systems are kept as they stand; "
            "a piece that does not compile is built as text2music only until it is put right.")


def set_lyrics(out: Path, plan: dict[str, Any], n: int, typed: str) -> bool:
    """Piece n's text, as typed in, kept in the plan. Whether it changed."""
    typed = typed.replace("\r\n", "\n").strip()
    plan = {**plan, "pieces": [dict(p) for p in plan["pieces"]]}
    p = next((p for p in plan["pieces"] if p["n"] == n), None)
    if p is None:
        raise ValueError(f"no piece {n} in the plan")
    if (p.get("lyrics") or "") == typed:
        return False
    p["lyrics"] = typed
    col.save_plan(out, plan)
    return True


def correct_lyrics(out: Path, plan: dict[str, Any], n: int, typed: str, text: str | None = None,
                   strict: bool = False) -> dict[str, Any]:
    """Piece n's text typed in, put to the lyrics of `text` (the text being
    edited; else the piece as it stands): that text with the misread words
    respelled and every word cut as it is cut elsewhere, what changed and the
    words left as read (`lyrics.correct`; `strict`: none left as read). A
    word's cut put right by hand in `text` (against the piece as saved) is
    carried to all its places, and kept in the text typed in as its hyphens:
    the `lyrics` that come back."""
    from gradusomr import lyrics as ly  # noqa: PLC0415

    piece = _piece(out, plan, n)
    saved, _, _ = rv.apply(piece["text"], piece["ids"], [], rv.load(out))
    text = saved if text is None else text.replace("\r\n", "\n")
    voices = piece["p"]["voices"]
    res = ly.correct(text, voices, typed, strict=strict, chosen=ly.splits_changed(saved, text, voices),
                     as_read=piece["text"])
    lyrics = typed.replace("\r\n", "\n").strip()
    if res.chosen:
        lyrics = ly.with_splits(lyrics, res.chosen)
        set_lyrics(out, plan, n, lyrics)
    kept: dict[str, str] = {}                 # the cuts now kept in the text typed in, as it writes them
    for w in ly.text_words(lyrics):
        if w.key in res.chosen:
            kept.setdefault(w.key, ly.edges(ly.with_splits(w.text, res.chosen))[1])
    return {"text": res.text, "changed": res.changed, "unmatched": res.unmatched, "words": res.words,
            "matched": res.matched, "recut": res.recut, "lyrics": lyrics, "kept": list(kept.values())}


METER_LINE = re.compile(r"^meter\s*:.*$", re.M)


def _meter(header: str) -> str | None:
    """The meter a header opens in, as written."""
    m = re.search(r"^\s*meter\s*:\s*(.*?)\s*$", header, re.M)
    return m.group(1) if m else None


def _but_meter(header: str) -> list[str]:
    """A header's lines but its meter, as compared."""
    return [x.strip() for x in header.strip().splitlines() if not re.match(r"\s*meter\s*:", x)]


def syntax() -> dict[str, str]:
    """The notation as the Gradus checkout documents it, for the editor's and
    the review's syntax panel: text2music's own ("The notation" on) and the
    work file's additions (its blocks, the ficta)."""
    import text2music  # noqa: PLC0415
    from gradusomr.omr import work as wk  # noqa: PLC0415

    doc = text2music.__doc__ or ""
    at = doc.find("The notation")
    return {"text2music": (doc[at:] if at >= 0 else doc).strip(), "work": (wk.__doc__ or "").strip()}
