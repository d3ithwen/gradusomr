"""The review: marks in review.json, written into every build; the original of each system."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from gradusomr import review as rv
from gradusomr.paths import gradus_server

STAFF = ["clef.G2", "key.0", "time.C", "n.4", "d.1", "bar", "n.4", "d.1", "bar"]
SHORT = ["clef.G2", "key.0", "time.C", "n.4", "d.1", "bar", "n.4", "d.2", "bar"]     # bar 2 a half short


def _print(tmp_path: Path) -> dict[str, Any]:
    """One 2-voice piece of three systems on two pages; system 1.2's upper voice reads a bar short."""
    ids, counts = ["1.1", "1.2", "2.1"], [2, 2, 2]
    reads = {i: [list(STAFF) for _ in range(c)] for i, c in zip(ids, counts)}
    reads["1.2"][0] = list(SHORT)
    plan = {
        "source": "x.pdf", "clean": True, "pages": None, "title": "Book", "composer": None, "kind": "collection",
        "front_matter": [], "log": ["system 2.1: 1 of 2 staves found; 1 put back where its five lines are printed"],
        "systems": [{"id": i, "staves": c, "found": c, "groups": [c], "indent": 0.0, "box": [0, 0, 1, 0.1]}
                    for i, c in zip(ids, counts)],
        "pieces": [{"n": 1, "title": "Alpha", "first": "1.1", "last": "2.1", "staves": 2, "voices": ["S", "B"],
                    "sections": [], "include": True, "why": "", "incipit": "", "bars": 6, "meter": "",
                    "clefs": "", "notes": [], "pages": "1-2"}],
    }
    (tmp_path / "reads.json").write_text(json.dumps(reads), encoding="utf-8")
    (tmp_path / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    return plan


def _block(tmp_path: Path, plan: dict[str, Any], sid: str) -> str:
    piece, i = rv.find(tmp_path, plan, sid)
    return rv.split(piece["text"])[1][i - 1].body


def test_a_work_file_splits_into_its_systems_and_joins_back(tmp_path) -> None:
    plan = _print(tmp_path)
    text = rv.pieces_of(tmp_path, plan)[0]["text"]
    header, blocks = rv.split(text)
    assert header.startswith("title: Alpha") and [b.head for b in blocks] == [
        "## 1 (bars 1-2)", "## 2 (bars 3-4)", "## 3 (bars 5-6)"]
    assert rv.join(header, blocks) == text


def test_bars_are_counted_as_gradus_reads_them() -> None:
    body = ("S: c4/1 | d4 | e4 :|   // three bars\n"
            "> la la la\n"
            "B: c3/1 |\n"
            "   d3 | e3 | f3 ||\n"           # an indented line continues the notes
            "> la\n"
            "   la la la")                     # ... or the lyrics
    assert rv.bars_in(body) == 4


def test_a_correction_takes_its_systems_place_and_the_bars_after_are_numbered_again() -> None:
    text = ("title: x\nmeter: 4/4\n\n## 1 (bars 1-2)\nS: c4/1 | d4 |\n\n## 2 (bars 3-4)\nS: e4/1 | f4 |\n\n"
            "## 3 (bars 5-5)\nS: g4/1 |\n")
    warn = ["system 1: S bar 2 read 2 quarters for 4: rest added", "system 3: S bar 5 read 5 quarters for 4: "
            "last events dropped"]
    marks = {"a": {"status": "corrected", "read": "S: c4/1 | d4 |", "text": "S: c4/1 | d4/2 e4 | f4/1 |"},
             "c": {"status": "accepted", "read": "S: g4/1 |"}}
    out, left, info = rv.apply(text, ["a", "b", "c"], warn, marks)
    assert out.splitlines()[3:5] == ["## 1 (bars 1-3)", "S: c4/1 | d4/2 e4 | f4/1 |"]
    assert "## 2 (bars 4-5)" in out and "## 3 (bars 6-6)" in out
    assert left == [] and info == {"systems": 3, "accepted": 1, "corrected": 1, "stale": []}
    # nothing marked: the work file as read, to the byte
    assert rv.apply(text, ["a", "b", "c"], warn, {})[:2] == (text, warn)


def test_a_mark_made_on_another_read_is_left_out_and_said() -> None:
    text = "title: x\n\n## 1 (bars 1-1)\nS: c4/1 |\n"
    marks = {"a": {"status": "corrected", "read": "S: d4/1 |", "text": "S: e4/1 |"}}
    out, left, info = rv.apply(text, ["a"], [], marks)
    assert out == text and info["stale"] == ["a"] and "another read" in left[0]


def test_every_build_writes_the_corrections_in_and_drops_the_reviewed_warnings(tmp_path) -> None:
    from gradusomr.collection import write_works

    plan = _print(tmp_path)
    as_read = rv.pieces_of(tmp_path, plan)[0]
    assert any(w.startswith("system 2:") for w in as_read["warn"])
    assert "b4/2 r/2" in _block(tmp_path, plan, "1.2")           # the rest the decoder added
    fixed = _block(tmp_path, plan, "1.2").replace("b4/2 r/2", "b4/2 c5")
    rv.save(tmp_path, {"1.2": {"status": "corrected", "read": _block(tmp_path, plan, "1.2"), "text": fixed},
                       "1.1": {"status": "accepted", "read": _block(tmp_path, plan, "1.1")}})
    [(p, work, info)] = write_works(tmp_path, plan)
    assert fixed in work.read_text(encoding="utf-8")
    assert not any(w.startswith("system 2:") for w in work.with_name("warnings.txt").read_text(encoding="utf-8").splitlines())
    assert (info["accepted"], info["corrected"], info["systems"]) == (1, 1, 3)


def test_the_queue_flags_the_decoders_warnings_and_the_layouts_notes(tmp_path) -> None:
    if not (gradus_server() / "scripts" / "omr" / "work.py").exists():
        pytest.skip("needs the Gradus checkout (the structure checks)")
    from gradusomr.paths import use_gradus

    use_gradus()
    plan = _print(tmp_path)
    q = rv.queue(tmp_path, plan)
    flags = {s["id"]: [(f["kind"], f["bar"], f["voice"]) for f in s["flags"]] for s in q["pieces"][0]["systems"]}
    assert flags["1.1"] == [] and ("read", 4, "S") in flags["1.2"] and ("layout", None, None) in flags["2.1"]
    assert q["counts"]["flagged"] == 2 and q["counts"]["reviewed"] == 0


def _layout(tmp_path: Path) -> None:
    """segments/seg01 as `render` leaves it: cleaned pages (loaded 1, 2 = print pages 1, 2)."""
    d = tmp_path / "segments" / "seg01"
    d.mkdir(parents=True)
    staff = {"top": 78.0, "bottom": 134.0, "space": 14.0, "x0": 400, "x1": 2000}

    def sy(n: int, page: int, y: int) -> dict[str, Any]:
        return {"n": n, "page": page, "image": f"sys{n:02d}.png", "crop": [0, y, 2400, y + 600],
                "barlines": [1000, 2000], "staves": [staff, {**staff, "top": 260.0, "bottom": 316.0}]}

    layout = {"sources": ["clean/x-p01.png", "clean/x-p02.png"], "dpi": 300,
              "systems": [sy(2, 1, 1500), sy(1, 1, 300), sy(3, 2, 300)]}
    (d / "layout.json").write_text(json.dumps(layout), encoding="utf-8")


def test_each_system_finds_its_original_page_by_page(tmp_path) -> None:
    plan = _print(tmp_path)
    _layout(tmp_path)
    found = rv.originals(tmp_path, plan)
    assert {k: v["sys"]["image"] for k, v in found.items()} == {"1.1": "sys01.png", "1.2": "sys02.png", "2.1": "sys03.png"}
    # a plan that stores where each system was laid out is taken at its word
    for s in plan["systems"]:
        s["laid"] = "seg01/sys03.png" if s["id"] == "1.1" else None
    assert {k: v["sys"]["image"] for k, v in rv.originals(tmp_path, plan).items()} == {"1.1": "sys03.png"}


def test_the_bars_and_staves_of_the_original_are_fractions_of_the_shown_image(tmp_path) -> None:
    plan = _print(tmp_path)
    _layout(tmp_path)
    g = rv.geometry(rv.originals(tmp_path, plan)["1.1"])
    # shown: x 400 - 3 spaces .. 2000 + 2 spaces = 358..2028
    assert g["bars"] == [[round(42 / 1670, 4), round(642 / 1670, 4)], [round(642 / 1670, 4), round(1642 / 1670, 4)]]
    assert g["staves"][0] == [round(50 / 600, 4), round(162 / 600, 4)]


def test_a_mark_on_a_system_that_reads_otherwise_now_is_refused(tmp_path) -> None:
    plan = _print(tmp_path)
    with pytest.raises(ValueError, match="reads differently now"):
        rv.mark(tmp_path, plan, "1.1", "accept", "S: c4/1 |")
    rv.mark(tmp_path, plan, "1.1", "accept", _block(tmp_path, plan, "1.1"))
    assert rv.load(tmp_path)["1.1"]["status"] == "accepted"
    # a "correction" that changes nothing is an acceptance; reopening forgets the mark
    rv.mark(tmp_path, plan, "2.1", "correct", _block(tmp_path, plan, "2.1"), _block(tmp_path, plan, "2.1") + "\n")
    assert rv.load(tmp_path)["2.1"]["status"] == "accepted"
    rv.mark(tmp_path, plan, "2.1", "reopen", _block(tmp_path, plan, "2.1"))
    assert "2.1" not in rv.load(tmp_path)


def test_a_piece_marked_done_stays_done_while_it_reads_the_same(tmp_path) -> None:
    plan = _print(tmp_path)
    assert rv.done(tmp_path, plan) == set()
    rv.mark(tmp_path, plan, "1.1", "accept", _block(tmp_path, plan, "1.1"))
    assert rv.mark_piece(tmp_path, plan, 1, True) is True
    assert rv.done(tmp_path, plan) == {1}
    # a system's mark saved later keeps the piece done, and the other way round
    rv.mark(tmp_path, plan, "2.1", "accept", _block(tmp_path, plan, "2.1"))
    assert rv.done(tmp_path, plan) == {1} and set(rv.load(tmp_path)) == {"1.1", "2.1"}
    # retitled: the same piece; read again: open again
    plan["pieces"][0]["title"] = "Alpha (retitled)"
    assert rv.done(tmp_path, plan) == {1}
    reads = json.loads((tmp_path / "reads.json").read_text(encoding="utf-8"))
    reads["2.1"][1] = list(SHORT)
    assert rv.done(tmp_path, plan, reads) == set()
    # cut short (its last system another piece now): open again
    shorter = {**plan, "pieces": [{**plan["pieces"][0], "last": "1.2"}]}
    assert rv.done(tmp_path, shorter) == set()
    rv.mark_piece(tmp_path, plan, 1, False)
    assert rv.done(tmp_path, plan) == set() and set(rv.load(tmp_path)) == {"1.1", "2.1"}
    with pytest.raises(ValueError, match="no piece 7"):
        rv.mark_piece(tmp_path, plan, 7, True)


def test_the_queue_says_which_pieces_are_done_and_what_is_open(tmp_path) -> None:
    if not (gradus_server() / "scripts" / "omr" / "work.py").exists():
        pytest.skip("needs the Gradus checkout (the structure checks)")
    from gradusomr.paths import use_gradus

    use_gradus()
    plan = _print(tmp_path)
    assert rv.unreviewed(tmp_path, plan, 1) == ["1.2", "2.1"]
    rv.mark_piece(tmp_path, plan, 1, True)
    assert rv.queue(tmp_path, plan)["pieces"][0]["done"] is True


def test_a_correction_is_checked_and_engraved_before_it_is_kept(tmp_path) -> None:
    if not (gradus_server() / "app" / "music" / "text2music.py").exists():
        pytest.skip("needs the Gradus checkout (text2music)")
    pytest.importorskip("verovio")
    from gradusomr.paths import use_gradus

    use_gradus()
    plan = _print(tmp_path)
    read = _block(tmp_path, plan, "1.2")
    # a voice without its line is asked about, and kept when the reviewer says so
    asked = rv.mark(tmp_path, plan, "1.2", "correct", read, read.split("\nB:")[0])
    assert "no line for B" in asked["confirm"] and "1.2" not in rv.load(tmp_path)
    kept = rv.mark(tmp_path, plan, "1.2", "correct", read, read.split("\nB:")[0], force=True)
    assert kept["status"] == "corrected"
    rv.mark(tmp_path, plan, "1.2", "reopen", read)
    # a bar that does not add up is shown to be fixed (or saved anyway), not refused
    long = rv.notation(tmp_path, plan, "1.2", read.replace("b4/2 r/2", "b4/2 r/1"))
    assert long["problems"] == ["S: ends at 10 quarters into the system, 2 bars need 8"]
    fixed = read.replace("b4/2 r/2", "b4/2 c5")
    shown = rv.notation(tmp_path, plan, "1.2", fixed)
    assert shown["bars"] == [3, 4] and shown["problems"] == []
    assert 'data-id="m3"' in shown["svg"] and 'data-id="m4"' in shown["svg"] and 'data-id="m5"' not in shown["svg"]
    rv.mark(tmp_path, plan, "1.2", "correct", read, fixed)
    assert rv.load(tmp_path)["1.2"] | {"at": None} == {"status": "corrected", "read": read, "text": fixed, "at": None}


def test_voices_with_different_bars_are_named_and_saved_only_when_confirmed(tmp_path) -> None:
    assert rv.voice_bars("S: c4/1 | d4 |\n> la la\nB: c3/1 |") == {"S": 2, "B": 1}
    assert rv.uneven("S: c4/1 | d4 |\nB: c3/1 | d3 |") is None
    assert rv.uneven("S: c4/1 | d4 |\nA: e4/1 | f4 |\nB: c3/1 |") == (
        "the voices have different bars: B 1, the others 2 -- every voice needs the bars the print "
        "shows here (count its barlines), or its later bars shift")
    if not (gradus_server() / "app" / "music" / "text2music.py").exists():
        pytest.skip("needs the Gradus checkout (text2music)")
    pytest.importorskip("verovio")
    from gradusomr.paths import use_gradus

    use_gradus()
    plan = _print(tmp_path)
    read = _block(tmp_path, plan, "1.2")
    # S given a third bar: it compiles, and would put S a bar out for the rest of the piece
    more = read.replace("b4/2 r/2 |", "b4/2 r/2 | b4/1 |")
    shown = rv.notation(tmp_path, plan, "1.2", more)
    assert shown["problems"][0].startswith("the voices have different bars: S 3, B 2 -- ")
    assert not any("bars written" in p for p in shown["problems"])     # Gradus's, measured on the longest
    asked = rv.mark(tmp_path, plan, "1.2", "correct", read, more)
    assert "the voices have different bars: S 3, B 2" in asked["confirm"]
    assert "1.2" not in rv.load(tmp_path)
    rv.mark(tmp_path, plan, "1.2", "correct", read, more, force=True)
    assert rv.load(tmp_path)["1.2"]["text"] == more.strip("\n")


def test_a_bar_the_print_breaks_over_two_systems_is_counted_in_both() -> None:
    if not (gradus_server() / "app" / "music" / "text2music.py").exists():
        pytest.skip("needs the Gradus checkout (scripts.omr.work)")
    from gradusomr.paths import use_gradus

    use_gradus()
    from scripts.omr import work as wk

    from gradusomr import editor as ed

    if not hasattr(wk, "_walk_block"):
        pytest.skip("needs a Gradus that walks split bars (text2music 0.18.0)")
    head = "title: x\nmeter: 4/4\nclefs: G2 F4\n"
    _, blocks = rv.split(head + "\n## 1 (bars 1-2)\nS: c5/2 d5 | e5/4 f5\nB: c3/1 | e3/2\n"
                         "\n## 2 (bars 2-4)\nS: g5/4 a5 | b5/1 | c6/2 :| d6/2 |\nB: f3/2 | g3/1 | a3/2 :| b3/2 |\n")
    assert rv.bar_counts(head, blocks) == [({"S": 2, "B": 2}, True), ({"S": 3, "B": 3}, False)]
    assert rv.uneven_in(head, blocks) == [None, None]
    rv.renumber(blocks, head)
    assert [b.head for b in blocks] == ["## 1 (bars 1-2)", "## 2 (bars 2-4)"]
    # the repeat sign inside bar 4 does not end it
    text = rv.join(head, blocks)
    assert rv.midbars(text, ["S", "B"]) == {1: {3}, 2: {3}}
    bars = ed.code_map(text, ["S", "B"], rv.midbars(text, ["S", "B"]))["bars"]["1"]
    assert sorted(bars, key=int) == ["1", "2", "3", "4"]       # g5 goes on with bar 2, d6 stays in 4


def test_a_voice_sung_an_octave_lower_takes_its_clef_and_its_marks_along(tmp_path) -> None:
    import re

    plan = _print(tmp_path)
    ids = ["1.1", "1.2", "2.1"]
    before = rv.pieces_of(tmp_path, plan)[0]["text"]
    rv.mark(tmp_path, plan, "1.1", "accept", _block(tmp_path, plan, "1.1"))
    read = _block(tmp_path, plan, "2.1")
    fixed = read.replace("|", "||", 1)                  # a correction (a double barline), its notes as read
    marks = rv.load(tmp_path)
    marks["2.1"] = {"status": "corrected", "read": read, "text": fixed, "at": "x"}
    rv.save(tmp_path, marks)
    rv.mark_piece(tmp_path, plan, 1, True)

    assert rv.set_octave(tmp_path, plan, [1], "S", -1) == [1]
    moved = json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))
    assert moved["pieces"][0]["octaves"] == {"S": -1}
    after = rv.pieces_of(tmp_path, moved)[0]["text"]
    assert "clefs: G2v G2" in after and "clefs: G2 G2" in before

    def octaves(text: str, voice: str) -> list[int]:
        return [int(o) for line in text.splitlines() if line.startswith(f"{voice}:")
                for o in re.findall(r"(?<![\w(])[a-g](?:##|#|bb|b|n)?(?:\([^)]*\))?(\d)", line[2:])]

    assert octaves(after, "S") == [o - 1 for o in octaves(before, "S")] and octaves(after, "S")
    assert octaves(after, "B") == octaves(before, "B")
    # the marks moved with it: still applied, the correction an octave lower, the piece still done
    text, _, info = rv.apply(after, ids, [], rv.load(tmp_path))
    assert info["stale"] == [] and info["accepted"] == 1 and info["corrected"] == 1
    assert rv.load(tmp_path)["2.1"]["text"] == rv.split(text)[1][2].body
    assert octaves(rv.load(tmp_path)["2.1"]["text"], "S") == [o - 1 for o in octaves(fixed, "S")]
    assert rv.done(tmp_path, moved) == {1}
    # and back: the marks as they were made
    assert rv.set_octave(tmp_path, moved, [1], "S", 0) == [1]
    assert rv.load(tmp_path)["2.1"]["text"] == fixed and rv.load(tmp_path)["1.1"]["read"] == _block(tmp_path, plan, "1.1")
    back = json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))
    assert back["pieces"][0]["octaves"] == {} and rv.pieces_of(tmp_path, back)[0]["text"] == before
    # nothing to do: a voice the piece lacks, or where it already is
    assert rv.set_octave(tmp_path, back, [1], "T", -1) == [] and rv.set_octave(tmp_path, back, [1], "S", 0) == []
    with pytest.raises(ValueError, match="one octave"):
        rv.set_octave(tmp_path, back, [1], "S", -2)


def test_voices_renamed_take_their_marks_and_octave_along_and_go_to_the_pieces_ticked(tmp_path) -> None:
    plan = _print(tmp_path)
    plan["pieces"][0]["octaves"] = {"S": -1}
    second = {**plan["pieces"][0], "n": 2, "title": "Beta", "first": "2.1", "last": "2.1", "octaves": {}}
    plan["pieces"][0]["last"] = "1.2"
    plan["pieces"].append(second)
    rv.mark(tmp_path, plan, "1.1", "accept", _block(tmp_path, plan, "1.1"))
    read = _block(tmp_path, plan, "1.2")
    marks = rv.load(tmp_path)
    marks["1.2"] = {"status": "corrected", "read": read, "text": read.replace("|", "||", 1), "at": "x"}
    rv.save(tmp_path, marks)
    rv.mark_piece(tmp_path, plan, 1, True)

    assert rv.name_voices(tmp_path, plan, 1, ["Dessus", " Basse  contre "]) == [1]
    named = json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))
    assert named["pieces"][0]["voices"] == ["Dessus", "Basse contre"] and named["pieces"][0]["octaves"] == {"Dessus": -1}
    assert named["pieces"][1]["voices"] == ["S", "B"]                   # not ticked: as it was
    text = rv.pieces_of(tmp_path, named)[0]["text"]
    assert "\nDessus: " in text and "\nBasse contre: " in text and "\nS: " not in text
    applied, _, info = rv.apply(text, ["1.1", "1.2"], [], rv.load(tmp_path))
    assert info["stale"] == [] and info["accepted"] == 1 and info["corrected"] == 1
    assert rv.load(tmp_path)["1.2"]["text"].startswith("Dessus: ") and rv.done(tmp_path, named) == {1}

    def plan_now() -> dict[str, Any]:
        return json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))

    # a new name goes to a piece ticked by the old name, where it has it
    assert rv.name_voices(tmp_path, named, 2, ["Dessus", "B"]) == [2]
    assert rv.name_voices(tmp_path, plan_now(), 1, ["Superius", "Basse contre"], [2]) == [1, 2]
    assert [p["voices"] for p in plan_now()["pieces"]] == [["Superius", "Basse contre"], ["Superius", "B"]]
    # two names swapped: the octave stays with its staff, the marks still apply
    assert rv.name_voices(tmp_path, plan_now(), 1, ["Basse contre", "Superius"]) == [1]
    swapped = plan_now()
    assert swapped["pieces"][0]["voices"] == ["Basse contre", "Superius"]
    assert swapped["pieces"][0]["octaves"] == {"Basse contre": -1}
    assert rv.apply(rv.pieces_of(tmp_path, swapped)[0]["text"], ["1.1", "1.2"], [], rv.load(tmp_path))[2]["stale"] == []
    with pytest.raises(ValueError, match="piece 2 would have two voices named Dessus"):
        rv.name_voices(tmp_path, swapped, 2, ["Dessus", "dessus"])
    with pytest.raises(ValueError, match="header word"):
        rv.name_voices(tmp_path, swapped, 2, ["Dessus", "Tempo"])
    with pytest.raises(ValueError, match="piece 2 has 2 voices, not 3"):
        rv.name_voices(tmp_path, swapped, 2, ["a", "b", "c"])
    assert rv.name_voices(tmp_path, swapped, 2, ["Superius", "B"]) == []        # nothing to rename



def test_a_piece_opens_in_the_meter_set_and_its_marks_and_done_stay(tmp_path) -> None:
    plan = _print(tmp_path)
    plan["pieces"][0]["meter"], plan["pieces"][0]["last"] = "4/4", "1.2"
    plan["pieces"].append({**plan["pieces"][0], "n": 2, "title": "Beta", "first": "2.1", "last": "2.1", "meter": "2/1"})
    rv.mark(tmp_path, plan, "1.1", "accept", _block(tmp_path, plan, "1.1"))
    rv.mark_piece(tmp_path, plan, 1, True)

    def plan_now() -> dict[str, Any]:
        return json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))

    assert rv.set_meter(tmp_path, plan, [1], "2/2") == [1]
    now = plan_now()
    assert (now["pieces"][0]["meter"], now["pieces"][0]["meter_set"]) == ("4/4", "2/2")
    piece = rv.pieces_of(tmp_path, now)[0]
    assert "\nmeter: 2/2\n" in piece["text"] and "meter: 4/4" not in piece["text"]
    assert rv.apply(piece["text"], piece["ids"], [], rv.load(tmp_path))[2]["stale"] == []
    assert rv.done(tmp_path, now) == {1}
    assert rv.set_meter(tmp_path, now, [1], "2/2") == []                       # as it is
    # checked for every piece before anything is kept
    with pytest.raises(ValueError, match="piece 2: 2/2 has 4 quarters to the bar, but this piece's bars hold 8"):
        rv.set_meter(tmp_path, now, [1, 2], "2/2")
    with pytest.raises(ValueError, match="piece 1: C has 8 quarters"):
        rv.set_meter(tmp_path, now, [2, 1], "C")
    assert plan_now()["pieces"][1].get("meter_set", "") == ""
    assert rv.set_meter(tmp_path, now, [2], "c|") == [2] and plan_now()["pieces"][1]["meter_set"] == "C|"
    # the meter read, or none: as read
    assert rv.set_meter(tmp_path, plan_now(), [1], "4/4") == [1] and plan_now()["pieces"][0]["meter_set"] == ""
    assert rv.set_meter(tmp_path, plan_now(), [2], "") == [2] and plan_now()["pieces"][1]["meter_set"] == ""
    with pytest.raises(ValueError, match="no piece 7"):
        rv.set_meter(tmp_path, plan_now(), [7], "2/2")

TINY_MEI = """<?xml version="1.0" encoding="UTF-8"?>
<mei xmlns="http://www.music-encoding.org/ns/mei" meiversion="4.0.1"><music><body><mdiv><score>
<scoreDef><staffGrp><staffDef n="1" lines="5" clef.shape="G" clef.line="2"/></staffGrp></scoreDef>
<section><measure n="1" xml:id="m1"><staff n="1"><layer n="1"><note pname="c" oct="5" dur="1"/></layer></staff></measure>
</section></score></mdiv></body></music></mei>"""


def test_a_toolkit_made_in_a_request_thread_finds_its_fonts() -> None:
    """The GUI answers each request in a thread of its own; Verovio keeps its fonts' path per
    thread. A toolkit made in another thread than the one that imported verovio engraved
    nothing, so the review's transcript stayed blank once the editor had engraved first."""
    pytest.importorskip("verovio")
    import threading

    import verovio  # noqa: F401 -- imported here, in this thread, as the GUI's first request does

    pages: list[int] = []

    def make() -> None:
        tk = rv.toolkit({"svgHtml5": True})
        rv.load_mei(tk, TINY_MEI)
        pages.append(tk.getPageCount())

    for _ in range(2):
        t = threading.Thread(target=make)
        t.start()
        t.join()
    assert pages == [1, 1]
    with pytest.raises(ValueError, match="Verovio could not engrave it"):
        rv.load_mei(rv.toolkit({}), "<mei")


def test_an_elision_gets_verovios_narrow_tie() -> None:
    """`do_e`, two syllables on one note: the narrow tie (U+E550), not the regular one, which
    spread the notes around it a third more."""
    pytest.importorskip("verovio")
    mei = TINY_MEI.replace('dur="1"/>', 'dur="1"><verse n="1"><syl>do_e</syl></verse></note>')
    tk = rv.toolkit({"svgHtml5": True})
    rv.load_mei(tk, mei)
    svg = str(tk.renderToSVG(1))
    assert "\ue550" in svg and "\ue551" not in svg
    assert "\ue550" in rv.svg(mei, 1, 1)                 # the review's transcript


def test_a_mark_made_on_a_read_with_the_wide_elision_tie_still_applies(tmp_path) -> None:
    """Until 2026-11-17 the decoder joined two syllables on one note with the tie character,
    which sets twice as wide as `_`; a read has `_` now, and so has every mark made before."""
    tie = chr(0x203F)
    old = f"S: c4/1 |\n> do{tie}e"
    marks = {"1.1": {"status": "corrected", "read": old, "text": old.replace("c4", "d4")}}
    (tmp_path / rv.REVIEW).write_text(json.dumps({"systems": marks}, ensure_ascii=False), encoding="utf-8")
    assert rv.load(tmp_path)["1.1"] == {"status": "corrected", "read": "S: c4/1 |\n> do_e", "text": "S: d4/1 |\n> do_e"}
    text, _, info = rv.apply("title: x\n\n## 1 (bars 1-1)\nS: c4/1 |\n> do_e\n", ["1.1"], [], rv.load(tmp_path))
    assert info["corrected"] == 1 and info["stale"] == [] and "S: d4/1 |\n> do_e" in text
