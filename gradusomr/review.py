"""Proofreading a read print system by system: each printed system beside its
transcript, accepted as read or corrected.

A system is one block of a piece's work file (`## n (bars a-b)` and its voice
and lyric lines). The marks are kept in the print's folder, `review.json`:

    {"systems": {"13.2": {"status": "accepted", "read": "<the block as read>", "at": "…"},
                 "13.3": {"status": "corrected", "read": "…", "text": "<the block corrected>", "at": "…"}},
     "pieces": {"3.1": {"done": true, "last": "5.3", "reads": "<digest>", "at": "…"}}}

A mark holds the block as it was read when it was made. A print read again,
or a piece re-cut so that a block reads otherwise, leaves its mark stale: not
applied, and the system back in the queue. Every build (`collection.write_works`)
writes the corrected blocks in place of the read ones and numbers the bars
after them again; a reviewed system's decoder warnings are dropped (its
reviewer has seen them).

A piece is marked DONE when its reviewer has finished it: the review leaves it
out, and only done pieces go into Gradus (`collection.build`). The mark is
known by the piece's first system and holds its last and a digest of what
Lector read in its systems, so a piece re-cut or read again is open again.

The flags that put a system in the queue: the decoder's warnings (a bar read
too long or short), Gradus's structure check and carried accidentals on the
work file as it stands, the layout's notes (a staff put back), nothing read.
The original is the system's image as Lector read it (segments/segNN/sysNN.png).
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

REVIEW = "review.json"
BAR_END = {"|", "||", ":|", ":|:"}                   # the barlines that end a bar (Gradus's work file)
VOICE = re.compile(r"^([A-Za-z][\w .'-]{0,31}?)\s*:\s*(.*)$")
SYSTEM_NO = re.compile(r"^system (\d+)[: ]\s*")
AT_BAR = re.compile(r"^m(-?\d+) b[\d.]+ ")
WRITTEN_BARS = re.compile(r"\d+ bars written, the system has \d+")   # Gradus's check_structure
STATUSES = ("accepted", "corrected")


# --- the marks -------------------------------------------------------------------
def _data(out: Path) -> dict[str, Any]:
    """review.json. A mark made while the decoder joined an elision with `‿`
    (before 2026-11-17) reads `_` as the read does now, so it still applies."""
    try:
        data = json.loads((out / REVIEW).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    for m in (data.get("systems") or {}).values():
        for key in ("read", "text") if isinstance(m, dict) else ():
            if isinstance(m.get(key), str):
                m[key] = m[key].replace("‿", "_")
    return data


def _write(out: Path, data: dict[str, Any]) -> None:
    tmp = out / (REVIEW + ".tmp")
    tmp.write_text(json.dumps({"systems": data.get("systems", {}), "pieces": data.get("pieces", {})},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(out / REVIEW)


def load(out: Path) -> dict[str, dict[str, Any]]:
    return dict(_data(out).get("systems", {}))


def save(out: Path, marks: dict[str, dict[str, Any]]) -> None:
    """The systems' marks (the pieces' done marks kept as they are)."""
    data = _data(out)
    data["systems"] = marks
    _write(out, data)


# --- pieces done ---------------------------------------------------------------------
def _runs(plan: dict[str, Any]) -> dict[int, list[str]]:
    """{piece number: its system ids}."""
    ids = [s["id"] for s in plan["systems"]]
    return {p["n"]: ids[ids.index(p["first"]): ids.index(p["last"]) + 1] for p in plan["pieces"]
            if p["first"] in ids and p["last"] in ids}


def _digest(reads: dict[str, Any], ids: list[str]) -> str:
    """What Lector read in these systems, in short."""
    raw = json.dumps([[i, reads.get(i)] for i in ids], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _reads(out: Path) -> dict[str, Any]:
    from gradusomr.collection import load_reads  # noqa: PLC0415

    return dict(load_reads(out))


def done(out: Path, plan: dict[str, Any], reads: dict[str, Any] | None = None) -> set[int]:
    """The numbers of the plan's pieces marked done whose systems read as
    they did when they were marked."""
    marks = _data(out).get("pieces", {})
    if not marks:
        return set()
    reads = reads if reads is not None else _reads(out)
    runs = _runs(plan)
    found = set()
    for p in plan["pieces"]:
        m = marks.get(p["first"])
        ids = runs.get(p["n"])
        if m and m.get("done") and ids and m.get("last") == p["last"] and m.get("reads") == _digest(reads, ids):
            found.add(p["n"])
    return found


def unreviewed(out: Path, plan: dict[str, Any], n: int) -> list[str]:
    """Piece n's flagged systems not reviewed yet (and reviewed ones whose
    voices still differ in bars): what the review shows as open."""
    q = queue(out, plan, n)
    return [s["id"] for pc in q["pieces"] for s in pc["systems"]
            if (s["flags"] and not s["status"]) or s["uneven"]]


def mark_piece(out: Path, plan: dict[str, Any], n: int, is_done: bool) -> bool:
    """Mark piece n done, or open it again. Returns whether it is done now."""
    p = next((x for x in plan["pieces"] if x["n"] == n), None)
    ids = _runs(plan).get(n) if p else None
    if p is None or not ids:
        raise ValueError(f"no piece {n} in the plan")
    data = _data(out)
    pieces = dict(data.get("pieces", {}))
    if is_done:
        pieces[p["first"]] = {"done": True, "last": p["last"], "reads": _digest(_reads(out), ids),
                              "at": datetime.now().isoformat(timespec="seconds")}
    else:
        pieces.pop(p["first"], None)
    data["pieces"] = pieces
    _write(out, data)
    return is_done


def set_octave(out: Path, plan: dict[str, Any], ns: list[int], voice: str, octave: int) -> list[int]:
    """Sing `voice` `octave` octaves from where it was read (-1: the treble clef
    an octave down) in pieces `ns` that have it, and save the plan. The review
    marks of their systems move with it, so they stay applied, and a piece done
    stays done (what Lector read is the same). Returns the pieces changed."""
    from gradusomr import collection as col  # noqa: PLC0415

    if octave not in (-1, 0, 1):
        raise ValueError("a voice moves at most one octave down or up")
    if voice in col.HANDS and any(p.get("piano") and p["n"] in ns for p in plan["pieces"]):
        raise ValueError(f"{voice} is a hand of the piano: it is read where it is printed")
    plan = {**plan, "pieces": [dict(p) for p in plan["pieces"]]}
    runs = _runs(plan)
    data = _data(out)
    marks = data.get("systems", {})
    changed = []
    for p in plan["pieces"]:
        if p["n"] not in ns or voice not in p["voices"]:
            continue
        octaves = dict(p.get("octaves") or {})
        by = octave - octaves.get(voice, 0)
        if not by:
            continue
        for sid in runs.get(p["n"], []):
            m = marks.get(sid)
            for key in ("read", "text") if m else ():
                if key in m:
                    m[key] = col.shift_voice(str(m[key]), p["voices"], voice, by)
        if octave:
            octaves[voice] = octave
        else:
            octaves.pop(voice, None)
        p["octaves"] = octaves
        p["clefs"] = col.shift_voice(f"clefs: {p.get('clefs', '')}", p["voices"], voice, by)[len("clefs: "):]
        changed.append(p["n"])
    if not changed:
        return []
    col.save_plan(out, plan)          # first: marks moved without it would not match what is read
    data["systems"] = marks
    _write(out, data)
    return changed


def _by_staff(q: dict[str, Any], left_out: list[int] | None = None) -> dict[int, str]:
    """{staff (1 = top): the voice written from it} of a plan piece."""
    left = (q.get("left_out") or []) if left_out is None else left_out
    return dict(zip([k for k in range(1, q["staves"] + 1) if k not in left], q["voices"]))


def name_voices(out: Path, plan: dict[str, Any], n: int, names: list[str], also: list[int] | tuple[int, ...] = (),
                left_out: list[int] | None = None, piano: bool | None = None) -> list[int]:
    """Name piece n's voices `names`, top staff first, and save the plan. The
    pieces `also` take the same new names for the voices they have of the old
    ones (by name: Altus -> Haute-Contre wherever an Altus is). Their review
    marks are renamed along, so they stay applied; a piece done stays done; a
    voice's octave stays with it. Checked whole before anything is saved.

    `left_out` (1 = top; None: as it is) are the staves piece n does not
    write (REALIZATION in collection.py), and `names` name the others. The
    pieces `also` with as many staves, leaving out what piece n did, leave
    out the same. A voice left out leaves the review marks with its lines;
    one written again joins them as read, so a mark still applies where
    nothing else changed.

    `piano` (None: as it is) makes piece n a song or not (SONG in
    collection.py): its lowest two staves written are the piano, named RH
    and LH whatever `names` gives them. A sung voice may not be named so --
    text2music would engrave it as a hand. Returns the pieces changed."""
    from gradusomr import collection as col  # noqa: PLC0415

    plan = {**plan, "pieces": [dict(p) for p in plan["pieces"]]}
    by_n = {p["n"]: p for p in plan["pieces"]}
    p = by_n.get(n)
    if p is None:
        raise ValueError(f"no piece {n} in the plan")
    was = sorted(p.get("left_out") or [])
    left = was if left_out is None else sorted({int(k) for k in left_out})
    if any(not 1 <= k <= p["staves"] for k in left):
        raise ValueError(f"piece {n} has staves 1 to {p['staves']}")
    if len(left) >= p["staves"]:
        raise ValueError(f"piece {n} must write at least one of its staves")
    if len(names) != p["staves"] - len(left):
        raise ValueError(f"piece {n} has {p['staves'] - len(left)} voices, not {len(names)}")
    names = [col.voice_name(x) for x in names]
    was_song = bool(p.get("piano"))
    song = was_song if piano is None else bool(piano)
    if song and len(names) < 2:
        raise ValueError(f"piece {n} writes {len(names)} staff: a piano needs two")
    if song:
        names = [*names[:-2], *col.HANDS]
    hands = [x for x in (names[:-2] if song else names) if col.HAND.match(x)]
    if hands:
        raise ValueError(f"{', '.join(hands)}: RH… and LH… name the piano's hands -- a voice sung needs another name")
    old, new_n = _by_staff(p), _by_staff({**p, "voices": names}, left)
    renamed = {old[k]: new_n[k] for k in old if k in new_n and old[k] != new_n[k]}
    runs = _runs(plan)
    data = _data(out)
    marks = data.get("systems", {})
    changed, regrown = [], []
    for q in [p, *(by_n[k] for k in dict.fromkeys(also) if k in by_n and k != n)]:
        q_was = sorted(q.get("left_out") or [])
        q_left = left if q is p or (q["staves"] == p["staves"] and q_was == was) else q_was
        q_old = _by_staff(q)
        q_new = new_n if q is p else {k: renamed.get(q_old[k], q_old[k]) if k in q_old else new_n[k]
                                     for k in range(1, q["staves"] + 1) if k not in q_left}
        new = [q_new[k] for k in sorted(q_new)]
        twice = sorted({v for v in new if [x.lower() for x in new].count(v.lower()) > 1})
        if twice:
            raise ValueError(f"piece {q['n']} would have two voices named {', '.join(twice)}")
        q_song = song if q is p else bool(q.get("piano"))
        bad = [v for v in (new[:-2] if q_song else new) if col.HAND.match(v)]
        if bad:
            raise ValueError(f"piece {q['n']}: {', '.join(bad)} would name a sung voice as a hand of the piano")
        here = {q_old[k]: q_new[k] for k in q_old if k in q_new and q_old[k] != q_new[k]}
        gone = {q_old[k] for k in q_old if k not in q_new}
        if not here and q_left == q_was and not (q is p and song != was_song):
            continue
        for sid in runs.get(q["n"], []):
            m = marks.get(sid)
            for key in ("read", "text") if m else ():
                if key in m:
                    m[key] = col.rename_voices(col.without_voices(str(m[key]), gone), here)
        q["octaves"] = {here.get(v, v): by for v, by in (q.get("octaves") or {}).items() if v not in gone}
        q["voices"] = new
        if q_left != q_was:
            q["left_out"] = q_left
            regrown.append((q, [k for k in q_new if k not in q_old], q_new))
        if q is p and song != was_song:
            q["piano"] = song
            if q_left == q_was:
                regrown.append((q, [], q_new))      # its piano read again: counted again, no voice to join
        changed.append(q["n"])
    if not changed:
        return []
    if regrown:
        _recount(out, plan, [q for q, _, _ in regrown])
        _regrow(out, plan, marks, regrown)
    col.save_plan(out, plan)          # first: marks renamed without it would not match what is read
    data["systems"] = marks
    _write(out, data)
    return changed


def _recount(out: Path, plan: dict[str, Any], pieces: list[dict[str, Any]]) -> None:
    """What these plan pieces hold (clefs, bars, notes …), counted again: they write other staves now."""
    from gradusomr import collection as col  # noqa: PLC0415

    systems = col._systems_from_plan(plan)
    ids = [s.id for s in systems]
    reads = _reads(out)
    for q in pieces:
        piece = col.Piece(**{k: v for k, v in q.items() if k in col.Piece.__dataclass_fields__})
        col._count(piece, systems[ids.index(q["first"]): ids.index(q["last"]) + 1], reads)
        q.update(pages=piece.pages, incipit=piece.incipit, meter=piece.meter, clefs=piece.clefs, bars=piece.bars,
                 notes=piece.notes)


def _regrow(out: Path, plan: dict[str, Any], marks: dict[str, Any],
            regrown: list[tuple[dict[str, Any], list[int], dict[int, str]]]) -> None:
    """The voices written again join their systems' review marks as Lector read them."""
    from gradusomr import collection as col  # noqa: PLC0415

    for q, staves, names in regrown:
        if not staves:
            continue
        (_, ids, text, _), = col.piece_works(out, {**plan, "pieces": [q]})
        _, blocks = split(text)
        for sid, b in zip(ids, blocks):
            m = marks.get(sid)
            if not m:
                continue
            for k in sorted(staves):
                before = [names[j] for j in sorted(names) if j < k]
                part = col.voice_part(b.body, names[k])
                for key in ("read", "text"):
                    if key in m:
                        m[key] = col.with_part(str(m[key]), part, before[-1] if before else None)


def set_meter(out: Path, plan: dict[str, Any], ns: list[int] | tuple[int, ...], meter: str) -> list[int]:
    """Pieces `ns` open in `meter` ("": as Lector read it), and the plan is
    saved. Only the header changes: the review marks stay applied and a piece
    done stays done. A meter whose bars are longer or shorter than the ones
    read is refused (it would move every barline), checked for every piece
    before anything is saved. Returns the pieces changed."""
    from gradusomr import collection as col  # noqa: PLC0415

    plan = {**plan, "pieces": [dict(p) for p in plan["pieces"]]}
    by_n = {p["n"]: p for p in plan["pieces"]}
    missing = [n for n in ns if n not in by_n]
    if missing or not ns:
        raise ValueError(f"no piece {missing[0]} in the plan" if missing else "which pieces?")
    new = {}
    for n in dict.fromkeys(ns):
        p = by_n[n]
        try:
            m = col.meter_name(meter, p["meter"]) if str(meter).strip() else ""
        except ValueError as exc:
            raise ValueError(f"piece {n}: {exc}") from None
        new[n] = "" if m == p["meter"] else m
    changed = [n for n, m in new.items() if m != (by_n[n].get("meter_set") or "")]
    if not changed:
        return []
    for n in changed:
        by_n[n]["meter_set"] = new[n]
    col.save_plan(out, plan)
    return changed

# --- a work file's blocks ----------------------------------------------------------
@dataclass
class Block:
    head: str          # "## 3 (bars 12-17)"
    body: str          # its voice and lyric lines


def split(text: str) -> tuple[str, list[Block]]:
    header: list[str] = []
    blocks: list[tuple[str, list[str]]] = []
    for line in text.split("\n"):
        if line.startswith("##"):
            blocks.append((line, []))
        elif blocks:
            blocks[-1][1].append(line)
        else:
            header.append(line)
    return "\n".join(header), [Block(h, "\n".join(b).strip("\n")) for h, b in blocks]


def join(header: str, blocks: list[Block]) -> str:
    return header.rstrip("\n") + "\n\n" + "\n\n".join(f"{b.head}\n{b.body}" for b in blocks) + "\n"


def bars_in(body: str) -> int:
    """Bars a block writes, counted by its barlines: the most any voice line has."""
    return max(voice_bars(body).values(), default=0)


def voice_bars(body: str) -> dict[str, int]:
    """Barlines that end a bar per voice line of a block, counted as tokens
    (as Gradus reads the lines: an indented line continues the line above,
    `//` comments; `|:` opens a bar and ends none). `bar_counts` counts them
    in time, as Gradus walks them."""
    notes: dict[str, str] = {}
    cur, lyrics = None, False
    for raw in body.splitlines():
        line = re.sub(r"\s//.*$|^//.*$", "", raw.rstrip())
        if not line.strip():
            continue
        if line[:1].isspace() and cur is not None:
            if not lyrics:
                notes[cur] += " " + line
            continue
        if line.lstrip().startswith(">"):
            lyrics = True
            continue
        m = VOICE.match(line)
        if m:
            cur, lyrics = m.group(1).strip(), False
            notes[cur] = m.group(2)
    return {v: sum(1 for t in n.split() if t in BAR_END) for v, n in notes.items()}


def bar_counts(header: str, blocks: list[Block]) -> list[tuple[dict[str, int], bool]]:
    """Per system: the bars each voice writes and whether the system ends
    inside a bar. Counted as Gradus walks the piece in time (`scripts.omr.work`):
    a voice line that ends without a barline ends inside its last bar -- the
    print breaks the bar over two systems, and the next system goes on with
    it, so the bar is counted in both -- and a double bar or repeat sign
    inside a bar (a repeat that begins on the upbeat) does not end it. A
    system ends inside a bar when most of its voices do. A text Gradus cannot
    walk (a token it cannot time) is counted by its barlines (`voice_bars`)."""
    try:
        from gradusomr.omr import work as wk  # noqa: PLC0415

        w = wk.parse_work(join(header, [Block(f"## {i}", b.body) for i, b in enumerate(blocks, 1)]))
        if len(w.systems) != len(blocks):
            raise ValueError("a block without voices")
        items, _ = wk.walk(w, wk.timeline(w))
    except Exception:  # noqa: BLE001 -- the barlines then, as before
        return [(voice_bars(b.body), False) for b in blocks]
    out: list[tuple[dict[str, int], bool]] = []
    for si, sy in enumerate(w.systems):
        counts: dict[str, int] = {}
        ends_inside = 0
        for label in sy.voices:
            mine = [it for it in items.get(label, []) if it.system == si]
            closing = [k for k, it in enumerate(mine) if it.kind == "bar"]
            inside = any(it.dur for it in mine[(closing[-1] + 1) if closing else 0:])
            counts[label] = len(closing) + inside
            ends_inside += inside
        out.append((counts, 2 * ends_inside > len(sy.voices)))
    return out


def midbars(text: str, voices: list[str]) -> dict[int, set[int]]:
    """The double bars and repeat signs that stand inside a bar (a repeat
    that begins on the upbeat), as Gradus walks the piece: by voice number
    (from 1, as text2music numbers them), their places among that voice's
    barlines `| || :| :|:` (from 0). Nothing when Gradus cannot walk it."""
    try:
        from gradusomr.omr import work as wk  # noqa: PLC0415

        header, blocks = split(text)
        w = wk.parse_work(join(header, [Block(f"## {i}", b.body) for i, b in enumerate(blocks, 1)]))
        items, _ = wk.walk(w, wk.timeline(w))
    except Exception:  # noqa: BLE001 -- every barline then ends its bar
        return {}
    out: dict[int, set[int]] = {}
    for label, its in items.items():
        ends = [it for it in its if it.kind in ("bar", "midbar")]
        inside = {k for k, it in enumerate(ends) if it.kind == "midbar"}
        if inside and label in voices:
            out[voices.index(label) + 1] = inside
    return out


def _differ(counts: dict[str, int]) -> str | None:
    if len(set(counts.values())) < 2:
        return None
    (common, most), *rest = Counter(counts.values()).most_common()
    if rest[0][1] == most:      # no count most voices share: name them all
        said = ", ".join(f"{v} {n}" for v, n in counts.items())
    else:
        said = ", ".join(f"{v} {n}" for v, n in counts.items() if n != common) + f", the others {common}"
    return (f"the voices have different bars: {said} -- every voice needs "
            "the bars the print shows here (count its barlines), or its later bars shift")


def uneven(body: str) -> str | None:
    """Why a block's voices cannot stand as written, when they do not all have
    the same bars: barlines run through the system, so a voice with a bar more
    or less puts every later bar of it out against the others. Says which
    voices differ, not which are wrong -- that is for the print's barlines.
    Counted by the barlines alone; `uneven_in` counts them in the piece."""
    return _differ(voice_bars(body))


def uneven_in(header: str, blocks: list[Block]) -> list[str | None]:
    """`uneven` for every system of a piece, its bars counted in time
    (`bar_counts`): a bar going on into the next system and a repeat sign
    inside a bar are no bar more or less."""
    return [_differ(counts) for counts, _ in bar_counts(header, blocks)]


def renumber(blocks: list[Block], header: str = "") -> None:
    """Each block's head `## k (bars a-b)` from the bars it writes. A block
    that ends inside a bar shares that bar with the next one (`bar_counts`;
    without the piece's header, counted by the barlines)."""
    counts = bar_counts(header, blocks) if header.strip() else [(voice_bars(b.body), False) for b in blocks]
    bar = 1
    for i, (b, (per_voice, inside)) in enumerate(zip(blocks, counts), 1):
        n = max(per_voice.values(), default=0)
        b.head = f"## {i} (bars {bar}-{bar + n - 1})"
        bar += n - 1 if inside and n else n


def bar_ranges(blocks: list[Block]) -> list[tuple[int, int]]:
    out = []
    for b in blocks:
        m = re.search(r"bars?\s+(-?\d+)\s*[-–]\s*(-?\d+)", b.head)
        out.append((int(m.group(1)), int(m.group(2))) if m else (0, -1))
    return out


def system_no(warning: str) -> int | None:
    m = SYSTEM_NO.match(warning)
    return int(m.group(1)) if m else None


_LAST_DOUBLE = re.compile(r"(?<!\S)\|\|(?=\s*(?://.*)?$)")


def voice_ends(lines: list[str]) -> dict[str, int]:
    """{voice: the index of its line in `lines` (a block's) that ends its
    notes}: the voice line, or the last indented line continuing it."""
    last: dict[str, int] = {}
    cur, lyrics = None, False
    for i, raw in enumerate(lines):
        line = re.sub(r"\s//.*$|^//.*$", "", raw.rstrip())
        if not line.strip():
            continue
        if line[:1].isspace() and cur is not None:
            if not lyrics:
                last[cur] = i
            continue
        if line.lstrip().startswith(">"):
            lyrics = True
            continue
        m = VOICE.match(line)
        if m:
            cur, lyrics = m.group(1).strip(), False
            last[cur] = i
    return last


def end_single(block: Block) -> bool:
    """The piece's last block (`block`) with each voice's last barline a
    plain `|` where it is a `||`: Lector reads the print's final barline as
    `||`, right where it ends a part inside a piece, but at the very end
    text2music writes the final barline itself and engraves a `||` there as
    a double bar. A repeat sign at the end stays. Whether it changed any."""
    lines = block.body.split("\n")
    changed = False
    for i in voice_ends(lines).values():
        ended = _LAST_DOUBLE.sub("|", lines[i])
        changed |= ended != lines[i]
        lines[i] = ended
    if changed:
        block.body = "\n".join(lines)
    return changed


def apply(text: str, ids: list[str], warn: list[str], marks: dict[str, dict[str, Any]],
          override: dict[str, str] | None = None) -> tuple[str, list[str], dict[str, Any]]:
    """A piece's work file with its marks applied: (text, the warnings left,
    {"systems", "accepted", "corrected", "stale"}). `override` = {system id:
    block body} written in place of whatever is marked (a correction checked
    before it is saved). Its last bar ends with a plain barline (`end_single`):
    marks are kept against the block as read, so the read is not changed."""
    header, blocks = split(text)
    info: dict[str, Any] = {"systems": len(blocks), "accepted": 0, "corrected": 0, "stale": []}
    done: set[int] = set()
    changed = False
    for i, (sid, b) in enumerate(zip(ids, blocks), 1):
        if override and sid in override:
            b.body, changed = override[sid].strip("\n"), True
            continue
        m = marks.get(sid)
        if not m or m.get("status") not in STATUSES:
            continue
        if m.get("read") != b.body:
            info["stale"].append(sid)
            continue
        done.add(i)
        if m["status"] == "corrected":
            b.body, changed = str(m["text"]).strip("\n"), True
            info["corrected"] += 1
        else:
            info["accepted"] += 1
    ended = bool(blocks) and end_single(blocks[-1])
    if changed:
        renumber(blocks, header)
    if changed or ended:
        text = join(header, blocks)
    left = [w for w in warn if system_no(w) not in done]
    left += [f"system {ids.index(s) + 1}: its review mark ({s}) was made on another read -- not applied, "
             "review it again" for s in info["stale"]]
    return text, left, info


# --- the originals -------------------------------------------------------------------
def _to_print(sources: list[str]) -> dict[int, int]:
    """Loaded page number -> the print's page, from a segment's sources: one
    cleaned image per page (`<stem>-pNN.png`), or the PDF (the same numbers)."""
    out: dict[int, int] = {}
    for k, s in enumerate(sources, 1):
        m = re.search(r"-p(\d+)\.png$", s)
        if m:
            out[k] = int(m.group(1))
    return out


def originals(out: Path, plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """{system id: {"seg": "segNN", "sys": its layout entry}}: what Lector read
    for each system. A plan stores it (`laid`); for one made before, the
    segments are matched to the plan's systems again, page by page in order."""
    from gradusomr.collection import _systems_from_plan, segments_of  # noqa: PLC0415

    layouts: dict[str, dict[str, Any]] = {}

    def layout(seg: str) -> dict[str, Any] | None:
        if seg not in layouts:
            try:
                layouts[seg] = json.loads((out / "segments" / seg / "layout.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                layouts[seg] = {}
        return layouts[seg] or None

    found: dict[str, dict[str, Any]] = {}
    stored = {s["id"]: s["laid"] for s in plan["systems"] if s.get("laid")}
    if stored:
        for sid, where in stored.items():
            seg, _, image = where.partition("/")
            lay = layout(seg)
            sy = next((x for x in (lay or {}).get("systems", []) if x["image"] == image), None)
            if sy:
                found[sid] = {"seg": seg, "sys": sy}
        return found
    for n, seg in enumerate(segments_of(_systems_from_plan(plan)), 1):
        name = f"seg{n:02d}"
        lay = layout(name)
        if lay is None:
            continue
        to_print = _to_print(lay.get("sources", [])) or None
        by_page: dict[int, list[dict[str, Any]]] = {}
        for x in lay["systems"]:
            by_page.setdefault(to_print.get(x["page"], 0) if to_print else x["page"], []).append(x)
        mine: dict[int, list[str]] = {}
        for s in seg.systems:
            mine.setdefault(s.page, []).append(s.id)
        for page, ids in mine.items():
            laid = sorted(by_page.get(page, []), key=lambda x: x["crop"][1] + x["staves"][0]["top"])
            if len(laid) == len(ids):                     # else no telling which is which
                for sid, x in zip(ids, laid):
                    found[sid] = {"seg": name, "sys": x}
    return found


def crop_box(sy: dict[str, Any], width: int) -> tuple[int, int]:
    """The system image's columns worth showing: its staves, a little either side."""
    st = sy["staves"]
    sp = st[0]["space"]
    return max(0, int(min(s["x0"] for s in st) - 3 * sp)), min(width, int(max(s["x1"] for s in st) + 2 * sp))


def original_png(out: Path, where: dict[str, Any]) -> bytes:
    import io  # noqa: PLC0415

    from PIL import Image  # noqa: PLC0415

    with Image.open(out / "segments" / where["seg"] / where["sys"]["image"]) as im:
        x0, x1 = crop_box(where["sys"], im.size[0])
        buf = io.BytesIO()
        im.crop((x0, 0, x1, im.size[1])).convert("L").save(buf, "PNG", optimize=True)
        return buf.getvalue()


def on_staves(printed: list[Any], staves: list[int] | None, count: int) -> list[Any]:
    """A system's staves as printed, laid out on its piece's `count` staves
    (1 = top): at the places `staves` gives them (a system printing fewer,
    collection's FEWER STAVES), None at the others; as printed without a map."""
    if not staves or len(staves) != len(printed):
        return list(printed)
    out: list[Any] = [None] * max(count, max(staves))
    for k, s in zip(staves, printed):
        out[k - 1] = s
    return out


def geometry(where: dict[str, Any], left_out: list[int] | None = None, staves: list[int] | None = None,
             count: int = 0) -> dict[str, list[list[float]] | list[Any]]:
    """Where the layout found each bar and each staff in the shown image, as
    fractions of it ([left, right] and [top, bottom]): to point at a flagged
    bar of a voice in the original. One staff per voice: those `left_out`
    (1 = top) are not among them, and a voice a system does not print has
    None (`staves`: the piece's staves it prints, `on_staves`)."""
    sy = where["sys"]
    c = sy["crop"]
    w, h = c[2] - c[0], c[3] - c[1]
    x0, x1 = crop_box(sy, w)
    st = sy["staves"]
    left = min(s["x0"] for s in st)
    bars = []
    for x in sy.get("barlines", []):
        bars.append([round((left - x0) / (x1 - x0), 4), round((x - x0) / (x1 - x0), 4)])
        left = x
    staves = [None if s is None else
              [round(max(0.0, s["top"] - 2 * s["space"]) / h, 4), round(min(h, s["bottom"] + 2 * s["space"]) / h, 4)]
              for k, s in enumerate(on_staves(st, staves, count), 1) if k not in (left_out or [])]
    return {"bars": bars, "staves": staves}


# --- the queue -------------------------------------------------------------------------
def _flag(text: str, kind: str, voices: list[str]) -> dict[str, Any]:
    """A flag with the bar and voice it names, if any (to point at them)."""
    bar = voice = None
    m = re.search(r"\bbar (-?\d+)\b", text) or re.search(r"\bm(-?\d+)\b", text)
    if m:
        bar = int(m.group(1))
    for v in voices:
        if re.search(rf"(^|\s){re.escape(v)}(\s|:|$)", text):
            voice = v
            break
    return {"text": text, "kind": kind, "bar": bar, "voice": voice}


_PIECES: dict[str, list[dict[str, Any]]] = {}


def pieces_of(out: Path, plan: dict[str, Any]) -> list[dict[str, Any]]:
    """Every piece as read: {"p": plan piece, "ids": its systems, "text": the
    work file as read, "warn": the decoder's warnings}. Kept while the plan's
    pieces and the reads are the same."""
    from gradusomr import collection as col  # noqa: PLC0415

    reads = out / "reads.json"
    key = hashlib.sha256(json.dumps([str(out.resolve()), reads.stat().st_mtime_ns, plan["title"], plan["kind"],
                                     plan["pieces"], [(s["id"], s["staves"], s["groups"]) for s in plan["systems"]]],
                                    sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    if key not in _PIECES:
        if len(_PIECES) > 8:
            _PIECES.clear()
        _PIECES[key] = [{"p": p, "ids": ids, "text": text, "warn": warn}
                        for p, ids, text, warn in col.piece_works(out, plan)]
    return _PIECES[key]


def checks(text: str) -> tuple[list[str], list[str]]:
    """Gradus's structure problems and carried accidentals of a work file."""
    from gradusomr.omr import work as wk  # noqa: PLC0415

    w = wk.parse_work(text)
    return wk.check_structure(w, []), wk.check_carry(w)


def queue(out: Path, plan: dict[str, Any], only: int | None = None) -> dict[str, Any]:
    """Every system of every piece (or of piece `only`) with its flags, its
    review status and where its bars and staves are in the original."""
    from gradusomr import collection as col  # noqa: PLC0415

    marks = load(out)
    layout_notes: dict[str, list[str]] = {}
    for line in plan.get("log", []):
        m = re.match(r"^system (\d+\.\d+): (.*)$", line)
        if m:
            layout_notes.setdefault(m.group(1), []).append(m.group(2))
    read_all = _reads(out)
    reads = set(read_all)
    finished = done(out, plan, read_all)
    shown = originals(out, plan)
    pieces = []
    for piece in pieces_of(out, plan):
        p, ids = piece["p"], piece["ids"]
        if only is not None and p["n"] != only:
            continue
        written = col.work_voices(p, piece["text"])
        _, read_blocks = split(piece["text"])
        text, _, _ = apply(piece["text"], ids, [], marks)
        head, blocks = split(text)
        ranges = bar_ranges(blocks)
        odds = uneven_in(head, blocks)
        try:
            struct, carry = checks(text)
            broken = None
        except Exception as exc:  # noqa: BLE001 -- shown, not fatal
            struct, carry, broken = [], [], str(exc).splitlines()[0][:300] if str(exc) else type(exc).__name__
        systems = []
        for i, (sid, rb, b, (a, z), odd) in enumerate(zip(ids, read_blocks, blocks, ranges, odds), 1):
            m = marks.get(sid) or {}
            status = m.get("status") if m.get("read") == rb.body else None
            stale = bool(m) and status is None
            flags = []
            if status != "corrected":
                flags += [_flag(SYSTEM_NO.sub("", w), "read", written) for w in piece["warn"]
                          if system_no(w) == i]
            if odd:
                flags.append(_flag(odd, "check", written))
            flags += [_flag(SYSTEM_NO.sub("", w), "check", written) for w in struct
                      if system_no(w) == i and not (odd and WRITTEN_BARS.search(w))]
            for w in carry:
                bm = AT_BAR.match(w)
                if bm and a <= int(bm.group(1)) <= z:
                    flags.append(_flag(w, "accidental", written))
            flags += [_flag(x, "layout", written) for x in layout_notes.get(sid, [])]
            if sid not in reads:
                flags.append(_flag("nothing was read here (the system was not laid out)", "layout", []))
            if stale:
                flags.append(_flag("reviewed on another read -- look again", "layout", []))
            where = shown.get(sid)
            systems.append({"id": sid, "k": i, "page": int(sid.split(".")[0]), "bars": [a, z],
                            "status": status, "uneven": bool(odd), "flags": flags, "read": rb.body, "text": b.body,
                            "original": geometry(where, p.get("left_out"), (p.get("staff_map") or {}).get(sid),
                                                 p["staves"]) if where else None})
        clefs = col.staff_clef_list(p, piece["text"])
        octaves = p.get("octaves") or {}
        middle = {v: m - 7 * octaves.get(v, 0) for v in p["voices"]           # where each voice lies, as read
                  if (m := col.voice_middle(piece["text"], v)) is not None}
        pieces.append({"n": p["n"], "title": p["title"], "voices": p["voices"], "include": p["include"],
                       "piano": bool(p.get("piano")),
                       "clefs": clefs, "octaves": octaves, "middle": middle,
                       "done": p["n"] in finished, "pages": p["pages"], "broken": broken, "systems": systems})
    every = [s for pc in pieces for s in pc["systems"]]
    flagged = [s for s in every if s["flags"]]
    return {"pieces": pieces, "counts": {
        "systems": len(every), "reviewed": sum(1 for s in every if s["status"]),
        "corrected": sum(1 for s in every if s["status"] == "corrected"),
        "flagged": len(flagged), "flagged_open": sum(1 for s in flagged if not s["status"] or s["uneven"])}}


def find(out: Path, plan: dict[str, Any], sid: str) -> tuple[dict[str, Any], int]:
    """The piece (as `pieces_of` gives it) holding system `sid`, and its block number."""
    for piece in pieces_of(out, plan):
        if sid in piece["ids"]:
            return piece, piece["ids"].index(sid) + 1
    raise ValueError(f"no system {sid} in the plan's pieces")


# --- notation ------------------------------------------------------------------------
_MEI: dict[str, str] = {}
_RENDER = threading.Lock()


def mei_of(text: str) -> str:
    """A work file compiled to MEI by Gradus, kept by content: each note as
    printed, its ficta marked above it (`ficta.mark`)."""
    import tempfile  # noqa: PLC0415

    from gradusomr import ficta  # noqa: PLC0415
    from gradusomr.omr import compare as cmp  # noqa: PLC0415

    key = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if key not in _MEI:
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "work.txt"
            f.write_text(text, encoding="utf-8")
            mei = ficta.mark(text, cmp.mei_of(f, keep_ficta=False))
        if len(_MEI) > 40:
            _MEI.clear()
        _MEI[key] = mei
    return _MEI[key]


_TK: list[Any] = []       # one Verovio toolkit, used under the lock: toolkits made and dropped
                          # in several threads at once engrave nothing
ELISION = {"lyricElision": "narrow"}   # the tie of `do_e`: Verovio's narrowest


def toolkit(options: dict[str, Any]) -> Any:
    """A Verovio toolkit with `options`. Verovio keeps the path to its fonts
    per thread, set in the thread that imported it, and this GUI answers each
    request in a thread of its own: a toolkit made in another thread found no
    fonts and engraved nothing (the review's transcript stayed blank once the
    editor had engraved first). So the path is set in the thread that makes
    the toolkit; made, it engraves in any thread.

    An elision (`do_e`, two syllables on one note) gets Verovio's narrow tie,
    which spreads the notes around it a third less than its regular one."""
    from importlib.resources import files  # noqa: PLC0415

    import verovio  # noqa: PLC0415

    verovio.setDefaultResourcePath(str(files("verovio") / "data"))
    tk = verovio.toolkit()
    tk.setOptions({**ELISION, **options})
    return tk


def load_mei(tk: Any, mei: str) -> None:
    """The MEI into a toolkit, or ValueError: a page left blank says nothing."""
    if not tk.loadData(mei):
        raise ValueError("Verovio could not engrave it (its log in the GUI's window says why)")


def svg(mei: str, first: int, last: int) -> str:
    """Bars first..last of an MEI on one line, as Verovio engraves them."""
    with _RENDER:
        if not _TK:
            _TK.append(toolkit({"breaks": "none", "adjustPageHeight": True, "scale": 40, "header": "none",
                                "footer": "none", "svgViewBox": True, "pageMarginLeft": 20, "pageMarginRight": 20,
                                "pageMarginTop": 20, "pageMarginBottom": 20, "svgHtml5": True}))
        tk = _TK[0]
        load_mei(tk, mei)
        tk.select({"measureRange": f"{first}-{last}"})
        tk.redoLayout()
        return str(tk.renderToSVG(1))


def notation(out: Path, plan: dict[str, Any], sid: str, body: str | None = None) -> dict[str, Any]:
    """System `sid` engraved from its piece as it stands (marks applied), or
    with `body` in its place: {"svg", "bars", "problems"}. A body that does not
    parse or compile raises ValueError with Gradus's reason."""
    from gradusomr import collection as col  # noqa: PLC0415
    from gradusomr.omr import work as wk  # noqa: PLC0415

    piece, i = find(out, plan, sid)
    override = {sid: body} if body is not None else None
    text, _, _ = apply(piece["text"], piece["ids"], [], load(out), override)
    if body is not None:
        _check_voices(body, col.work_voices(piece["p"], piece["text"]))
    try:
        struct, carry = checks(text)
    except wk.WorkError as exc:
        raise ValueError(_line_of(str(exc), text, i)) from None
    a, z = bar_ranges(split(text)[1])[i - 1]
    if z < a:
        raise ValueError("no bars: every voice line ends its bars with |")
    problems = [SYSTEM_NO.sub("", w) for w in struct if system_no(w) == i]
    odd = uneven_in(*split(text))[i - 1]
    if odd:      # Gradus measures them against the longest voice, which may be the wrong one
        problems = [odd, *(p for p in problems if not WRITTEN_BARS.search(p))]
    problems += [w for w in carry if (bm := AT_BAR.match(w)) and a <= int(bm.group(1)) <= z]
    try:
        mei = mei_of(text)
    except Exception as exc:  # noqa: BLE001 -- Gradus's reason, shown to the reviewer
        if problems:            # the cause is here; text2music only trips on it later in the piece
            raise ValueError("; ".join(problems) + " -- so the piece does not compile") from None
        raise ValueError(f"does not compile: {str(exc).splitlines()[0][:300] if str(exc) else type(exc).__name__}") from None
    return {"svg": svg(mei, a, z), "bars": [a, z], "problems": problems}


def _check_voices(body: str, voices: list[str]) -> None:
    named = [m.group(1).strip() for line in body.splitlines()
             if not line[:1].isspace() and not line.lstrip().startswith(">") and (m := VOICE.match(line.strip()))]
    missing = [v for v in voices if v not in named]
    unknown = [v for v in named if v not in voices]
    if missing:
        raise ValueError(f"no line for {', '.join(missing)} (write its rests)")
    if unknown:
        raise ValueError(f"not a voice of this piece: {', '.join(unknown)} (its voices: {', '.join(voices)})")


def _line_of(err: str, text: str, i: int) -> str:
    """Gradus counts lines in the whole work file; say which line of the system it is."""
    m = re.match(r"line (\d+): (.*)", err)
    if not m:
        return err
    start = next((n for n, line in enumerate(text.splitlines(), 1) if line.startswith(f"## {i} ")), 0)
    return f"line {int(m.group(1)) - start} of the system: {m.group(2)}" if start else err


# --- marking -----------------------------------------------------------------------------
def mark(out: Path, plan: dict[str, Any], sid: str, action: str, read: str, body: str | None = None,
         force: bool = False) -> dict[str, Any]:
    """Accept system `sid` as read, correct it (`body`), or reopen it. `read` is
    the block the reviewer saw: a print read again since is refused. A
    correction Gradus finds wrong (voices with different bars, a voice without
    its line, a piece that no longer compiles) is not kept but answered with
    {"confirm": why}; with `force` the reviewer keeps it anyway."""
    piece, i = find(out, plan, sid)
    current = split(piece["text"])[1][i - 1].body
    if read.strip("\n") != current:
        raise ValueError("this system reads differently now (the print was read again or re-cut): reload")
    marks = load(out)
    stamp = datetime.now().isoformat(timespec="seconds")
    if action == "accept":
        marks[sid] = {"status": "accepted", "read": current, "at": stamp}
    elif action == "correct":
        if body is None or not body.strip():
            raise ValueError("write the corrected system")
        if body.strip("\n") == current:
            marks[sid] = {"status": "accepted", "read": current, "at": stamp}
        else:
            if not force:
                text, _, _ = apply(piece["text"], piece["ids"], [], marks, {sid: body})
                why = uneven_in(*split(text))[i - 1]
                if why is None:
                    try:
                        notation(out, plan, sid, body)       # parses, has every voice, compiles -- or says why not
                    except ValueError as exc:
                        why = str(exc)
                if why:
                    return {"confirm": f"Gradus finds in this system:\n\n• {why}\n\nSave the correction anyway? "
                                       "A piece that does not compile is built as text2music only until it is put right."}
            marks[sid] = {"status": "corrected", "read": current, "text": body.strip("\n"), "at": stamp}
    elif action == "reopen":
        marks.pop(sid, None)
    else:
        raise ValueError("accept, correct or reopen")
    save(out, marks)
    return marks.get(sid, {})
