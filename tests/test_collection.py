"""A print's pieces: where they start, what they are called, how they are filed."""
from __future__ import annotations

from typing import Any

from gradusomr.collection import (
    Sys,
    boundaries,
    incipit,
    ordinary,
    segments_of,
    signals,
    voice_names,
)


def _sys(page: int, k: int, count: int, x0: float = 313.0, groups: list[int] | None = None) -> Sys:
    return Sys(page, k, [object()] * count, groups or [count], x0, 13.4, count)


WORK = """title: x
meter: 4/4
staves: voices
clefs: G2 F4

## 1 (bars 1-2)
Cantus: r/1 | r/1 |
Bassus: d3/2 f3 | g3/1 |
> Ky- ri- e _
## 2 (bars 3-4)
Cantus: a4/1 | a4/1 |
> Chri- ste
Bassus: g3/2 a3 | d3/1 |
> e- lei- son *
"""


def test_the_incipit_is_the_first_voice_that_sings_followed_on() -> None:
    assert incipit(WORK) == "Kyrie eleison"


def test_the_ordinary_is_named_by_its_choir_incipits() -> None:
    assert ordinary("Kyrie eleison") == ("Kyrie", "Kyrie")
    assert ordinary("Et in terra pax hominibus") == ("Gloria", "Gloria")
    assert ordinary("Patrem omnipotentem factorem") == ("Credo", "Credo")
    assert ordinary("Pleni sunt cæli et terra") == ("Sanctus", "Pleni sunt caeli")
    assert ordinary("Hosanna in excelsis") == ("Sanctus", "Osanna")
    assert ordinary("Se'l lauro è sempre verde") is None


def test_a_double_choir_is_named_by_choir() -> None:
    assert voice_names([4, 4], 8) == ["Cantus I", "Altus I", "Tenor I", "Bassus I",
                                      "Cantus II", "Altus II", "Tenor II", "Bassus II"]
    assert voice_names([5], 5) == ["Cantus", "Altus", "Quintus", "Tenor", "Bassus"]
    assert voice_names([12], 12)[:2] == ["V1", "V2"]


def test_segments_cut_where_the_staves_change() -> None:
    systems = [_sys(7, 1, 8), _sys(8, 1, 8), _sys(52, 1, 6), _sys(55, 1, 8)]
    assert [(s.count, len(s.systems)) for s in segments_of(systems)] == [(8, 2), (6, 1), (8, 1)]


def _no_signals(n: int) -> list[dict[str, Any]]:
    return [{"indent": 0.0, "deep": False, "shallow": False, "count_change": False,
             "time_at_start": False, "final_before": False, "double_before": False} for _ in range(n)]


def test_pieces_start_at_deep_indents_and_new_staves_sections_at_shallow_ones() -> None:
    systems = [_sys(7, 1, 8, 516), _sys(8, 1, 8), _sys(9, 2, 8, 419), _sys(15, 1, 8, 516),
               _sys(52, 1, 6, 430), _sys(55, 1, 8, 431)]
    sig = _no_signals(6)
    sig[2]["shallow"] = True
    sig[3]["deep"] = True
    sig[4]["count_change"] = True
    sig[5]["count_change"] = True
    sig[5]["shallow"] = True
    pieces, sections = boundaries(systems, sig)
    assert [i for i, _ in pieces] == [0, 3, 4, 5]
    assert [i for i, _ in sections] == [2]
    assert "8 staves before, 6 here" in pieces[2][1]


def test_a_final_barline_then_a_new_time_signature_is_a_section() -> None:
    systems = [_sys(7, 1, 4), _sys(7, 2, 4)]
    reads = {
        "7.1": [["clef.G2", "key.0", "time.C", "n.0", "d.1", "bar.end"]] * 4,
        "7.2": [["clef.G2", "key.0", "time.3/1", "n.0", "d.B", "n.1", "d.1", "bar"]] * 4,
    }
    sig = signals(systems, reads)
    assert sig[1]["final_before"] and sig[1]["time_at_start"]
    assert not sig[0]["final_before"]
    pieces, sections = boundaries(systems, sig)
    assert [i for i, _ in pieces] == [0] and [i for i, _ in sections] == [1]


def test_indents_are_deep_against_the_deepest_and_shallow_below_it() -> None:
    systems = [_sys(7, 1, 8, 516), _sys(8, 1, 8), _sys(8, 2, 8), _sys(9, 1, 8, 419), _sys(9, 2, 8)]
    sig = signals(systems, {})
    assert [g["deep"] for g in sig] == [True, False, False, False, False]
    assert [g["shallow"] for g in sig] == [False, False, False, True, False]


def _plan_dir(tmp_path):
    """A print of 6 systems: two 4-voice pieces (the second with a section at 2.1), then a 3-voice one."""
    import json

    sys_ids = ["1.1", "1.2", "2.1", "2.2", "3.1", "3.2"]
    counts = [4, 4, 4, 4, 3, 3]
    staff = ["clef.G2", "key.0", "time.C", "n.4", "d.1", "bar"]
    reads = {i: [list(staff) for _ in range(c)] for i, c in zip(sys_ids, counts)}
    piece = {"include": True, "why": "", "incipit": "", "bars": 0, "meter": "", "clefs": "", "notes": [], "pages": ""}
    plan = {
        "source": "x.pdf", "clean": False, "pages": None, "title": "Book", "composer": None, "kind": "collection",
        "front_matter": [],
        "systems": [{"id": i, "staves": c, "found": c, "groups": [c], "indent": 0.0, "box": [0, 0, 1, 0.1]}
                    for i, c in zip(sys_ids, counts)],
        "pieces": [
            {**piece, "n": 1, "title": "Alpha", "first": "1.1", "last": "1.2", "staves": 4, "voices": ["S", "A", "T", "B"],
             "sections": []},
            {**piece, "n": 2, "title": "Beta", "first": "2.1", "last": "2.2", "staves": 4, "voices": ["S", "A", "T", "B"],
             "sections": [{"at": "2.2", "why": "indented 4.0 spaces", "name": "Secunda pars"}]},
            {**piece, "n": 3, "title": "Gamma", "first": "3.1", "last": "3.2", "staves": 3, "voices": ["S", "T", "B"],
             "sections": []},
        ],
    }
    (tmp_path / "reads.json").write_text(json.dumps(reads), encoding="utf-8")
    return plan


def test_recut_splits_at_a_section_and_joins_it_back(tmp_path) -> None:
    from gradusomr.collection import recut

    plan = _plan_dir(tmp_path)
    split = recut(tmp_path, plan, ["1.1", "2.1", "2.2", "3.1"])
    assert [(p["n"], p["first"], p["last"]) for p in split["pieces"]] == [(1, "1.1", "1.2"), (2, "2.1", "2.1"),
                                                                         (3, "2.2", "2.2"), (4, "3.1", "3.2")]
    assert split["pieces"][1]["title"] == "Beta" and split["pieces"][1]["sections"] == []
    assert split["pieces"][2]["title"] == "Secunda pars" and split["pieces"][2]["why"] == "set by hand"
    assert split["pieces"][3]["title"] == "Gamma" and split["pieces"][3]["bars"] == 2
    back = recut(tmp_path, split, ["1.1", "2.1", "3.1"])
    assert back["pieces"][1]["sections"] == plan["pieces"][1]["sections"]      # the section it was


def test_recut_joins_a_piece_and_keeps_what_the_user_set(tmp_path) -> None:
    from gradusomr.collection import edit, recut

    plan = edit(_plan_dir(tmp_path), {"pieces": [{"n": 1, "title": "Alpha (edited)", "include": False}]})
    joined = recut(tmp_path, plan, ["1.1", "3.1"])
    assert [p["title"] for p in joined["pieces"]] == ["Alpha (edited)", "Gamma"]
    assert joined["pieces"][0]["include"] is False and joined["pieces"][0]["last"] == "2.2"
    assert joined["pieces"][0]["sections"][0] == {"at": "2.1", "why": "joined to the piece before by hand",
                                                  "name": "Beta", "title": "Beta"}
    assert recut(tmp_path, joined, ["1.1", "2.1", "3.1"])["pieces"][1]["title"] == "Beta"


def test_recut_joins_a_piece_whose_later_systems_print_fewer_staves(tmp_path) -> None:
    from gradusomr.collection import piece_works, recut

    plan = _plan_dir(tmp_path)
    joined = recut(tmp_path, plan, ["1.1", "2.1"])          # Beta (4 staves) and Gamma (3) are one piece now
    beta = joined["pieces"][1]
    assert (beta["first"], beta["last"], beta["staves"], beta["voices"]) == ("2.1", "3.2", 4, ["S", "A", "T", "B"])
    # the clefs all alike: its top staff on the top voice, its lowest on the lowest
    assert beta["staff_map"] == {"3.1": [1, 2, 4], "3.2": [1, 2, 4]} and beta["bars"] == 4
    assert beta["sections"][-1]["at"] == "3.1" and beta["sections"][-1]["name"] == "Gamma"
    _, ids, text, _ = piece_works(tmp_path, joined)[1]
    assert ids == ["2.1", "2.2", "3.1", "3.2"]
    block3 = text.split("## 3 (bars 3-3)\n")[1].split("\n## ")[0]
    assert "T: r/1 |" in block3 and "A: b4/1 |" in block3 and "B: b4/1 |" in block3


def test_a_system_of_fewer_staves_is_given_to_the_voices_its_clefs_name(tmp_path) -> None:
    import json

    import pytest

    from gradusomr.collection import guess_staff_map, piece_works, recut, set_staff_map

    # Knüpfer's "Meer, Erd' und Sonne trinken" (A-R): two violins, CATB and the continuo,
    # then a system of the Sonata printing only Vn. 1, Vn. 2 and B.c., ending on a double bar
    full = ["clef.G2", "clef.G2", "clef.G2", "clef.G2", "clef.G2v", "clef.F4", "clef.F4"]
    assert guess_staff_map(["clef.G2", "clef.G2", "clef.F4"], full) == [1, 2, 7]
    assert guess_staff_map(["clef.G2", "clef.G2v", "clef.F4"], full) == [1, 5, 7]
    rest = ["key.2s", "r.bar", "bar"]
    reads = {"1.1": [[c, *rest] for c in full],
             "1.2": [[c, "key.2s", "n.4", "d.1", "bar", "n.4", "d.1", "bar.dbl"] for c in ("clef.G2", "clef.G2", "clef.F4")]}
    piece = {"include": True, "why": "", "incipit": "", "bars": 0, "meter": "", "clefs": "", "notes": [], "pages": "",
             "sections": []}
    voices = ["Vn1", "Vn2", "C", "A", "T", "B", "Bc"]
    plan = {"source": "x.pdf", "clean": False, "pages": None, "title": "Madrigale", "composer": None,
            "kind": "collection", "front_matter": [],
            "systems": [{"id": i, "staves": c, "found": c, "groups": [c], "indent": 0.0, "box": [0, 0, 1, 0.1]}
                        for i, c in (("1.1", 7), ("1.2", 3))],
            "pieces": [{**piece, "n": 1, "title": "Sonata", "first": "1.1", "last": "1.1", "staves": 7, "voices": voices},
                       {**piece, "n": 2, "title": "Piece 2", "first": "1.2", "last": "1.2", "staves": 3,
                        "voices": ["Cantus", "Tenor", "Bassus"]}]}
    (tmp_path / "reads.json").write_text(json.dumps(reads), encoding="utf-8")
    one = recut(tmp_path, plan, ["1.1"])
    p = one["pieces"][0]
    assert len(one["pieces"]) == 1 and p["voices"] == voices and p["staff_map"] == {"1.2": [1, 2, 7]}
    text = piece_works(tmp_path, one)[0][2]
    block = text.split("## 2 (bars 2-3)\n")[1]
    # the voices not printed rest, and end where the printed ones do: on the double bar
    assert "C: r/1 | r/1 ||" in block and "Vn2: b4/1 | b4 ||" in block and "Bc: d3/1 | d3 ||" in block
    # set by hand: kept through a recut, and back to the guess
    hand = set_staff_map(tmp_path, one, "1.2", [1, 3, 7])
    assert hand["staff_maps"] == {"1.2": [1, 3, 7]} and hand["pieces"][0]["staff_map"] == {"1.2": [1, 3, 7]}
    assert "C: b4/1 | b4 ||" in piece_works(tmp_path, hand)[0][2]
    assert recut(tmp_path, hand, ["1.1"])["pieces"][0]["staff_map"] == {"1.2": [1, 3, 7]}
    assert set_staff_map(tmp_path, hand, "1.2", None)["pieces"][0]["staff_map"] == {"1.2": [1, 2, 7]}
    for staves, words in [([3, 1, 7], "top to bottom"), ([1, 2], "prints 3 staves"), ([1, 2, 8], "none twice")]:
        with pytest.raises(ValueError, match=words):
            set_staff_map(tmp_path, one, "1.2", staves)
    with pytest.raises(ValueError, match="nothing to map"):
        set_staff_map(tmp_path, one, "1.1", [1, 2, 3])


def test_a_songs_piano_prelude_is_given_to_the_piano_not_the_voice() -> None:
    from gradusomr.collection import guess_staff_map

    # Tosti, Malìa: the voice (G2) over the piano (G2 F4, barred together); the
    # prelude prints the piano alone. By clefs alone it is the voice and the left hand.
    full, short = ["clef.G2", "clef.G2", "clef.F4"], ["clef.G2", "clef.F4"]
    assert guess_staff_map(short, full) == [1, 3]
    assert guess_staff_map(short, full, [1], [2]) == [2, 3]
    # barlines not seen through either gap: as before
    assert guess_staff_map(short, full, [], []) == [1, 3]
    # a madrigal print's staves are never barred together: Knüpfer's map stands
    knuepfer = ["clef.G2", "clef.G2", "clef.G2", "clef.G2", "clef.G2v", "clef.F4", "clef.F4"]
    assert guess_staff_map(["clef.G2", "clef.G2", "clef.F4"], knuepfer, [], []) == [1, 2, 7]


def test_a_lone_staff_as_wide_as_the_systems_gets_its_system_back_an_incipit_does_not() -> None:
    import numpy as np

    from gradusomr.collection import missed_beside
    from gradusomr.omr import layout as lay

    sp = 14
    ink = np.zeros((1400, 2000), dtype=bool)
    full = [100, 260, 380]                            # a system: voice, right hand, left hand
    for t in [*full, 700, 860, 980]:
        _staff(ink, t, sp, 100, 1900)
    _staff(ink, 1200, sp, 400, 1900)                  # an incipit: set in from the systems
    _staff(ink, 1320, sp, 400, 1900)                  # and one more below it, unseen
    staff = {t: lay.Staff(t, t + 4 * sp, sp, 100, 1900) for t in [*full, 980]}
    incipit = lay.Staff(1200, 1200 + 4 * sp, sp, 400, 1900)
    groups = [[staff[t] for t in full], [staff[980]], [incipit]]
    # the second system's voice and right hand went unseen: its left hand stands alone and
    # gets its right hand back (the voice follows from the system's staff count, `_put_back`);
    # the incipit gets nothing, though five lines are printed below it too
    more = missed_beside(lay, ink, [*staff.values(), incipit], groups)
    assert len(more) == 1 and abs(more[0].top - 860) <= 2


def test_two_systems_whose_bars_happen_to_line_up_stay_two() -> None:
    import numpy as np

    from gradusomr.layout_fit import find_staves, systems_of
    from gradusomr.omr import layout as lay

    sp, x0, x1 = 14, 100, 1900
    ink = np.zeros((2200, 2000), dtype=bool)
    # Malìa p. 4: four systems of three staves; the first two have their barlines at the same x
    bars = [[500, 900, 1300], [500, 900, 1300], [450, 870, 1350], [530, 940, 1280]]
    for k, xs in enumerate(bars):
        tops = [100 + 520 * k + 150 * j for j in range(3)]
        for t in tops:
            _staff(ink, t, sp, x0, x1)
            for x in xs:
                ink[t:t + 4 * sp + 2, x:x + 3] = True
        ink[tops[0]:tops[-1] + 4 * sp + 2, x0:x0 + 3] = True     # the system line joins its staves
    staves, _ = find_staves(lay, ink)
    assert [len(g) for g in systems_of(lay, ink, staves)] == [3, 3, 3, 3]


def test_two_song_systems_whose_bars_line_up_stay_two() -> None:
    import numpy as np

    from gradusomr.layout_fit import find_staves, systems_of
    from gradusomr.omr import layout as lay

    sp, x0, x1 = 14, 100, 1900
    ink = np.zeros((1300, 2000), dtype=bool)
    # Tosti, La mia canzone p. 2: two systems of a voice over a piano, their bars at the
    # same x, and no system standing alone on the page to measure them by (`_apart`)
    for k in range(2):
        voice, rh, lh = (100 + 560 * k + d for d in (0, 220, 360))
        for t in (voice, rh, lh):
            _staff(ink, t, sp, x0, x1)
        for x in (500, 900, 1300):
            ink[voice:voice + 4 * sp + 2, x:x + 3] = True      # the voice's barline: its own lines
            ink[rh:lh + 4 * sp + 2, x:x + 3] = True            # the piano's: through both hands
        ink[voice:lh + 4 * sp + 2, x0:x0 + 3] = True            # the system line
    staves, _ = find_staves(lay, ink)
    assert [len(g) for g in systems_of(lay, ink, staves)] == [3, 3]


def test_barred_finds_the_staves_a_barline_runs_through() -> None:
    import numpy as np

    from gradusomr.collection import barred
    from gradusomr.omr import layout as lay

    sp, x0, x1 = 14, 100, 1900
    ink = np.zeros((700, 2000), dtype=bool)
    tops = [100, 300, 420]                            # a voice; the piano's right and left hand
    for t in tops:
        _staff(ink, t, sp, x0, x1)
    staves = [lay.Staff(t, t + 4 * sp, sp, x0, x1) for t in tops]
    for x in (500, 900, 1300, 1700):
        ink[100:100 + 4 * sp + 2, x:x + 3] = True     # the voice's barline: its own lines only
        ink[300:420 + 4 * sp + 2, x:x + 3] = True     # the piano's: through the gap between its staves
    ink[100:420 + 4 * sp + 2, x1 - 3:x1] = True       # the closing line, drawn through all: not counted
    assert barred(lay, ink, staves) == [2]


def test_recut_refuses_systems_not_of_the_print(tmp_path) -> None:
    import pytest

    from gradusomr.collection import edit, recut

    plan = _plan_dir(tmp_path)
    with pytest.raises(ValueError, match="not systems"):
        recut(tmp_path, plan, ["1.1", "9.9"])
    with pytest.raises(ValueError, match="needs a title"):
        edit(plan, {"pieces": [{"n": 1, "title": "  "}]})


def test_every_build_is_kept_with_its_text2music_and_mei(tmp_path) -> None:
    import json

    from gradusomr import review
    from gradusomr.collection import build, edit

    plan = edit(_plan_dir(tmp_path), {"pieces": [{"n": 3, "include": False}]})
    (tmp_path / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    for n in (2, 3):                     # 3 is done but left out of the collection
        review.mark_piece(tmp_path, plan, n, True)
    first, second = build(tmp_path), build(tmp_path)
    assert first != second and first.parent == second.parent == tmp_path / "builds"
    for run in (first, second):
        assert sorted(f.name for f in (run / "text2music").iterdir()) == ["01-alpha.txt", "02-beta.txt", "03-gamma.txt"]
        assert sorted(f.name for f in (run / "mei").iterdir()) == ["01-alpha.mei", "02-beta.mei", "03-gamma.mei"]
        record = json.loads((run / "build.json").read_text(encoding="utf-8"))
        assert [r["include"] for r in record["pieces"]] == [True, True, False]
        assert [(r["done"], r["imported"]) for r in record["pieces"]] == [(False, False), (True, True), (True, False)]
    # the import gets the included pieces marked done, each file named by its piece
    assert sorted(f.name for f in (tmp_path / "import").glob("*.mei")) == ["02-beta.mei"]
    spec = json.loads((tmp_path / "import" / "collection.json").read_text(encoding="utf-8"))
    assert [p["file"] for p in spec["pieces"]] == ["02-beta.mei"]
    assert spec["description"].endswith("(0 of 2 systems corrected); 1 of its 2 pieces so far.")
    # one more done: both go in, in the print's order, the first under the same name as before
    review.mark_piece(tmp_path, plan, 1, True)
    build(tmp_path)
    spec = json.loads((tmp_path / "import" / "collection.json").read_text(encoding="utf-8"))
    assert [p["file"] for p in spec["pieces"]] == ["01-alpha.mei", "02-beta.mei"]
    assert spec["description"].endswith("(0 of 4 systems corrected).")
    # retitled since, and parts of a work with the piece after it: the same file, the work said
    saved = json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))
    assert [p.get("file") for p in saved["pieces"]] == ["01-alpha", "02-beta", None]
    saved = edit(saved, {"pieces": [{"n": 2, "title": "Beta, prima pars", "work": "Beta"}, {"n": 3, "work": "Beta"},
                                    {"n": 3, "include": True}]})
    (tmp_path / "plan.json").write_text(json.dumps(saved), encoding="utf-8")
    build(tmp_path)
    spec = json.loads((tmp_path / "import" / "collection.json").read_text(encoding="utf-8"))
    assert [(p["file"], p["title"], p.get("work")) for p in spec["pieces"]] == [
        ("01-alpha.mei", "Alpha", None), ("02-beta.mei", "Beta, prima pars", {"key": "beta", "title": "Beta"}),
        ("03-gamma.mei", "Gamma", {"key": "beta", "title": "Beta"})]


# --- a modern edition of a scanned print: incipits, parts, lost staves ---------------------------
def _staff(ink, top: int, sp: int, x0: int, x1: int, tilt: float = 0.0) -> None:
    """Five lines one space apart, 2 px thick, falling `tilt` px across their width."""
    for k in range(5):
        for x in range(x0, x1):
            y = int(round(top + k * sp + tilt * (x - x0) / (x1 - x0)))
            ink[y:y + 2, x] = True


def test_lines_at_sees_tilted_lines_that_no_pixel_row_runs_through() -> None:
    import numpy as np

    from gradusomr.layout_fit import lines_at

    ink = np.zeros((400, 2000), dtype=bool)
    _staff(ink, 100, 14, 100, 1900, tilt=12.0)        # ~0.4 deg: every row holds a short piece of a line
    ink[300:330, 400:1500:9] = True                   # text: inked here and there, never as five lines
    assert ink.sum(axis=1).max() < 0.4 * ink.shape[1]  # Gradus's staff-line test fails on every row
    score, y = lines_at(ink, 104, 14, 100, 1900)
    assert score > 0.9 and abs(y - 106) <= 5
    assert lines_at(ink, 290, 14, 100, 1900)[0] < 0.2


def test_heading_weighs_display_type_and_stops_at_a_staff() -> None:
    import numpy as np

    from gradusomr.collection import heading

    sp = 14
    ink = np.zeros((900, 2000), dtype=bool)
    ink[20:40, 900:1100:3] = True                     # a page number: small
    ink[100:150, 600:1400:4] = True                   # the piece's number: 3.6 spaces tall
    ink[220:260, 500:1500:4] = True                   # its title: 2.9 spaces
    ink[330:356, 700:1300:4] = True                   # "Premiere partie": 1.9 spaces, small
    _staff(ink, 500, sp, 300, 1000)                   # an incipit the layout missed: not a heading
    _staff(ink, 500, sp, 1100, 1800)
    ink[560:640, 400:1600:5] = True
    w = heading(ink, 0, 800, sp)
    assert abs(w - (50 + 40) / sp) < 0.3
    assert heading(ink, 300, 800, sp) == 0.0         # below the title: only small type and the incipit


def _sig(n: int) -> list[dict[str, Any]]:
    return [{**g, "incipit": False, "heading": 0.0} for g in _no_signals(n)]


def test_a_start_under_a_smaller_heading_is_a_part_of_the_piece_before() -> None:
    # I (4 voices) | its seconde partie | II | III | its part for 3 voices | IV
    systems = [_sys(3, 1, 4), _sys(4, 1, 4), _sys(10, 1, 4), _sys(11, 1, 4), _sys(13, 1, 4),
               _sys(16, 1, 3), _sys(17, 1, 3), _sys(23, 1, 4)]
    sig = _sig(len(systems))
    for i, w in [(0, 13.5), (2, 0.0), (3, 9.0), (4, 8.9), (5, 2.2), (7, 6.4)]:
        sig[i]["incipit"], sig[i]["heading"] = True, w
    sig[5]["count_change"] = sig[7]["count_change"] = True
    pieces, sections = boundaries(systems, sig)
    assert [i for i, _ in pieces] == [0, 3, 4, 5, 7]
    assert [i for i, _ in sections] == [2]
    assert sections[0][1].startswith("a part,") and pieces[3][1].startswith("a part for 3 voices")
    assert pieces[1][1] == "below an incipit in the original notation"


def test_without_titles_every_start_is_a_piece() -> None:
    systems = [_sys(3, 1, 4), _sys(10, 1, 4), _sys(13, 1, 4)]
    sig = _sig(3)
    sig[1]["incipit"] = sig[2]["incipit"] = True
    sig[2]["heading"] = 6.0                            # one title is no measure of the print's titles
    pieces, sections = boundaries(systems, sig)
    assert [i for i, _ in pieces] == [0, 1, 2] and sections == []


def test_a_lone_system_short_of_staff_is_a_lost_staff_not_new_voices() -> None:
    from gradusomr.collection import _fill_dips

    systems = [_sys(5, 1, 4), _sys(5, 2, 3), _sys(5, 3, 4),      # a dip between two systems
               _sys(6, 1, 2), _sys(6, 2, 4),                     # a start that lost two staves
               _sys(7, 1, 3), _sys(7, 2, 3), _sys(8, 1, 4)]      # a part for 3 voices: two systems
    log: list[str] = []
    _fill_dips(systems, {3, 5}, log)
    assert [s.count for s in systems] == [4, 4, 4, 4, 4, 3, 3, 4]
    assert len(log) == 2


def _song_sys(page: int, k: int, count: int, barred: list[int], indent: float = 0.0, head: float = 0.0) -> Sys:
    s = _sys(page, k, count, x0=313.0 + indent * 13.4)
    s.barred, s.heading = barred, head
    return s


def test_a_song_s_piano_alone_keeps_its_two_staves() -> None:
    from gradusomr.collection import _fill_dips

    # Lamento d'amore p. 15: an interlude for the piano between the voice's systems;
    # L'ultima canzone p. 19: its prelude, a piece's first system
    systems = [_song_sys(14, 4, 3, [2]), _song_sys(15, 1, 2, [1]), _song_sys(15, 2, 3, [2]),
               _song_sys(19, 1, 2, [1]), _song_sys(19, 2, 3, [2])]
    log: list[str] = []
    _fill_dips(systems, {3}, log)
    assert [s.count for s in systems] == [3, 2, 3, 2, 3] and log == []
    systems[1].barred = []                             # two staves not barred together: a staff lost
    _fill_dips(systems, {3}, log)
    assert systems[1].count == 3 and len(log) == 1


def test_a_song_starts_under_its_title_and_keeps_its_piano_alone() -> None:
    from gradusomr.collection import signals

    # Tosti: Mattinata (its first system deep, its postlude the piano alone) | the
    # Petite Valse: its prelude the piano alone, indented less than a first system
    # with voice names but under a title | Sleep: deep, under a title
    systems = [_song_sys(24, 1, 3, [2], indent=20.0, head=10.0), _song_sys(24, 2, 3, [2], indent=8.0),
               _song_sys(28, 3, 2, [1]),
               _song_sys(29, 1, 2, [1], indent=13.7, head=12.9), _song_sys(29, 2, 3, [2]), _song_sys(29, 3, 3, [2]),
               _song_sys(34, 1, 3, [2], indent=17.0, head=10.4), _song_sys(34, 2, 3, [2])]
    sig = signals(systems, {})
    pieces, sections = boundaries(systems, sig)
    assert [i for i, _ in pieces] == [0, 3, 6] and [i for i, _ in sections] == [1]
    assert "under a title" in pieces[1][1]
    assert not sig[2]["count_change"] and not sig[4]["count_change"]


def test_a_proposed_song_keeps_its_piano_prelude(tmp_path) -> None:
    import json

    from gradusomr.collection import _systems_from_plan, propose

    plan = _song_dir(tmp_path)
    reads = json.loads((tmp_path / "reads.json").read_text(encoding="utf-8"))
    pieces, _ = propose(_systems_from_plan(plan), reads, "Songs")
    assert len(pieces) == 1
    song = pieces[0]
    assert (song.staves, song.piano, song.voices, song.staff_map) == (3, True, ["Cantus", "RH", "LH"], {"1.1": [2, 3]})


def test_an_incipit_is_left_out_and_marks_the_system_below(tmp_path) -> None:
    import numpy as np
    from PIL import Image

    from gradusomr.collection import Print, find_systems
    from gradusomr.omr import layout as lay

    sp, x0, x1 = 14, 300, 2200
    ink = np.zeros((3300, 2480), dtype=bool)
    _staff(ink, 400, sp, 300, 1150)                  # the incipit: two short staves side by side
    _staff(ink, 400, sp, 1400, 2200)
    for top in (900, 2000):                           # two systems of four, a system line at the left
        tops = [top + k * 190 for k in range(4)]
        for t in tops:
            _staff(ink, t, sp, x0, x1)
        ink[tops[0]:tops[-1] + 4 * sp, x0:x0 + 4] = True
        ink[tops[0]:tops[-1] + 4 * sp, x1 - 4:x1] = True
    page = tmp_path / "p1.png"
    Image.fromarray(np.where(ink, 0, 255).astype(np.uint8)).save(page)
    pr = Print(page, [1], cleaned={1: page})
    systems, empty, _ = find_systems(lay, pr)
    assert [(s.id, s.count) for s in systems] == [("1.1", 4), ("1.2", 4)]
    assert [s.incipit for s in systems] == [True, False]
    assert len(pr.drop[1]) == 1 and abs(pr.drop[1][0] - 400) < 3


def test_a_system_spaced_unlike_the_pattern_gets_its_staff_back_by_its_own_spacing() -> None:
    from types import SimpleNamespace as St

    from gradusomr.layout_fit import _own_spacing

    # Le Jeune p. 23: the first system is spaced 134-145 px, the others 191; its third staff was lost
    run = [St(top=t, space=14.0) for t in (876.0, 1010.0, 1296.0)]
    offs = [0.0, 13.6, 27.3, 41.0]
    assert [round(t) for t in _own_spacing(run, 4, offs, [])] == [1153]
    # nothing in a gap: below the last staff, or above the first where the next system is
    run = [St(top=t, space=14.0) for t in (500.0, 690.0, 880.0)]
    assert [round(t) for t in _own_spacing(run, 4, offs, [])] == [1070]
    assert [round(t) for t in _own_spacing(run, 4, offs, [St(top=1075.0, space=14.0)])] == [310]


def test_a_system_counts_the_bars_most_voices_read_so_later_systems_keep_their_numbers() -> None:
    from gradusomr.collection import system_bars

    two = ["clef.G2", "n.4", "d.B", "bar", "n.4", "d.B", "bar"]
    three = ["clef.G2", "n.4", "d.B", "bar", "n.4", "d.2", "bar", "n.4", "d.2", "dot", "n.4", "d.4", "n.4", "d.2", "bar"]
    assert system_bars([two, two, two, three]) == 2       # a barline too many in one voice
    assert system_bars([two, three]) == 3                  # no majority: the longer, as before
    assert system_bars([]) == 0


def test_a_voice_moves_an_octave_its_notes_and_clef_but_not_its_words() -> None:
    from gradusomr.collection import shift_tokens, shift_voice

    assert shift_tokens("a4/2 bb4 c(#)5/4. r/1 - f#5/8t g4^ clef:G2 | e5/1~ || bbb3", -1) == \
        "a3/2 bb3 c(#)4/4. r/1 - f#4/8t g3^ clef:G2v | e4/1~ || bbb2"
    assert shift_tokens("d4/2 clef:F4 e4", 1) == "d5/2 clef:F4 e5"      # F4 has no octave form: the notes move
    assert shift_tokens("d3 clef:G2v", 1) == "d4 clef:G2"
    work = WORK.replace("Cantus: a4/1 | a4/1 |", "Cantus: a5/1 | a5/1 |")
    moved = shift_voice(work, ["Cantus", "Bassus"], "Cantus", -1)
    assert "clefs: G2v F4" in moved and "Cantus: a4/1 | a4/1 |" in moved
    assert "Bassus: g3/2 a3 | d3/1 |" in moved and "> Chri- ste" in moved and "> e- lei- son *" in moved


def test_recut_keeps_a_voice_sung_an_octave_lower(tmp_path) -> None:
    from gradusomr.collection import recut

    plan = _plan_dir(tmp_path)
    plan["pieces"][0]["octaves"] = {"A": -1}
    joined = recut(tmp_path, plan, ["1.1", "3.1"])
    assert joined["pieces"][0]["octaves"] == {"A": -1} and joined["pieces"][1]["octaves"] == {}
    assert joined["pieces"][0]["clefs"].split()[1] == "G2v"


def test_a_voice_takes_a_name_the_work_file_and_text2music_can_read() -> None:
    import pytest

    from gradusomr.collection import voice_name

    assert voice_name("  Haute-Contre ") == "Haute-Contre"
    assert voice_name("Basse  contre") == "Basse contre" and voice_name("Sup. II") == "Sup. II"
    for bad, why in [("", "needs a name"), ("2nd Tenor", "begins with a letter"), ("Taille: haute", "begins with a letter"),
                     ("X" * 33, "at most 32"), ("Meter", "header word"), ("Bass clef", "header word")]:
        with pytest.raises(ValueError, match=why):
            voice_name(bad)


def test_voices_renamed_their_lines_only_and_two_names_can_swap() -> None:
    from gradusomr.collection import rename_voices

    out = rename_voices(WORK, {"Cantus": "Bassus", "Bassus": "Cantus"})
    assert "Bassus: r/1 | r/1 |" in out and "Cantus: d3/2 f3 | g3/1 |" in out and "> Ky- ri- e _" in out
    assert out.splitlines()[:4] == WORK.splitlines()[:4]          # the header as it was
    assert rename_voices(WORK, {"Cantus": "Dessus"}).count("Dessus:") == 2


def test_a_meter_set_by_hand_keeps_the_bars_as_long_as_they_were_read() -> None:
    import pytest

    from gradusomr.collection import meter_name, meter_quarters, meters_like, set_meter

    assert meter_quarters("3/2") == 6 and meter_quarters("C|") == 8 and meter_quarters("o.") == 18
    assert meter_quarters("3/3") is None and meter_quarters("4/4/4") is None and meter_quarters("") is None
    assert meters_like("2/1") == ["2/1", "4/2", "8/4", "C", "C|"] and meters_like("4/4") == ["4/4", "2/2"]
    assert meter_name(" c| ", "2/1") == "C|" and meter_name("4 / 2", "2/1") == "4/2"
    with pytest.raises(ValueError, match=r"C\| has 8 quarters to the bar \(in text2music C\| is a mensuration sign, "
                                         r"a bar of 2/1\), but this piece's bars hold 4 quarters, as 4/4 does: "
                                         r"another length would move every barline. These fit: 4/4, 2/2"):
        meter_name("C|", "4/4")
    with pytest.raises(ValueError, match="a meter is a time signature such as 4/4"):
        meter_name("common", "4/4")
    assert set_meter(WORK, "2/2") == WORK.replace("meter: 4/4", "meter: 2/2")
    assert set_meter(WORK, "3/2") == WORK and set_meter(WORK, "") == WORK    # another length (read again): as read


def test_recut_keeps_the_meter_set_by_hand_where_it_still_fits(tmp_path) -> None:
    from gradusomr.collection import recut

    plan = _plan_dir(tmp_path)
    plan["pieces"][0]["meter_set"] = "2/2"
    plan["pieces"][1]["meter_set"] = "3/2"           # read again in 4/4 since: it no longer fits
    cut = recut(tmp_path, plan, ["1.1", "2.1", "3.1"])
    assert [(p["meter"], p["meter_set"]) for p in cut["pieces"]] == [("4/4", "2/2"), ("4/4", "3/2"), ("4/4", "")]
    assert any("does not fit the bars read" in x for x in cut["pieces"][1]["notes"])
    assert not any("does not fit" in x for x in cut["pieces"][0]["notes"])


def test_parts_with_other_voices_are_a_work_of_their_own(tmp_path) -> None:
    from gradusomr.collection import edit, pagemap_md, recut, works_of

    plan = edit(_plan_dir(tmp_path), {"pieces": [{"n": 2, "work": " Beta  "}, {"n": 3, "work": "Beta"}]})
    assert works_of(plan) == {"Beta": [2, 3]} and plan["pieces"][0].get("work", "") == ""
    assert "- Beta: pieces 2, 3" in pagemap_md(plan)
    plan = edit(plan, {"pieces": [{"n": 2, "work": "Beta, a work"}, {"n": 3, "work": "Beta, a work"}]})
    assert works_of(plan) == {"Beta, a work": [2, 3]}
    assert works_of(edit(plan, {"pieces": [{"n": 3, "work": ""}]})) == {}         # a work of one part is none
    # a re-cut keeps it where its parts still start; a part joined to a piece leaves it
    assert works_of(recut(tmp_path, plan, ["1.1", "2.1", "2.2", "3.1"])) == {"Beta, a work": [2, 4]}
    joined = recut(tmp_path, plan, ["1.1", "3.1"])
    assert works_of(joined) == {} and [p["work"] for p in joined["pieces"]] == ["", ""]


def test_a_piece_keeps_the_name_it_went_to_gradus_under(tmp_path) -> None:
    import json

    from gradusomr.collection import import_names

    plan = _plan_dir(tmp_path)
    # a build before names were kept imported piece 1 under its title then
    old = tmp_path / "builds" / "2026-01-01_000000"
    old.mkdir(parents=True)
    (old / "build.json").write_text(json.dumps({"imported_files": ["01-old-alpha.mei", "02-beta.mei"]}), encoding="utf-8")
    (old / "plan.json").write_text(json.dumps({"pieces": [{"n": 1, "first": "1.1"}, {"n": 2, "first": "1.2"}]}),
                                   encoding="utf-8")
    names, named = import_names(tmp_path, plan, {1, 2})
    assert names == {1: "01-old-alpha", 2: "02-beta", 3: "03-gamma"} and named
    assert [p.get("file") for p in plan["pieces"]] == ["01-old-alpha", "02-beta", None]   # 3 is not imported yet
    assert import_names(tmp_path, plan, {1, 2}) == (names, False)
    # kept whatever the title or number since; a new name never takes one kept
    plan["pieces"][1]["title"] = "Beta, new title"
    plan["pieces"][2]["n"], plan["pieces"][2]["title"] = 2, "Beta"
    plan["pieces"][1]["n"] = 3
    names, _ = import_names(tmp_path, plan, set())
    assert names == {1: "01-old-alpha", 3: "02-beta", 2: "02-beta-2"}


# --- SONG: a voice over a piano --------------------------------------------------------
def _song_dir(tmp_path):
    """A song of 3 systems: the piano alone (2 staves, barred together), then
    the voice over it (3 staves, the piano barred apart from the voice)."""
    import json

    voice = ["clef.G2", "key.0", "time.C", "n.4", "d.1", "ly", "c.Ah", "ly.|", "bar"]
    rh = ["clef.G2", "key.0", "time.C", "n.9", "d.2", "lay", "sp", "d.4", "n.4", "d.4", "n.4", "d.2", "bar"]
    lh = ["clef.F4", "key.0", "time.C", "n.2", "d.1", "bar"]
    reads = {"1.1": [rh, lh], "1.2": [voice, rh, lh], "1.3": [voice, rh, lh]}
    systems = [{"id": "1.1", "staves": 2, "found": 2, "groups": [2], "barred": [1], "indent": 0.0, "box": [0, 0, 1, 0.1]}]
    systems += [{"id": f"1.{k}", "staves": 3, "found": 3, "groups": [3], "barred": [2], "indent": 0.0,
                 "box": [0, 0, 1, 0.1]} for k in (2, 3)]
    piece = {"include": True, "why": "", "incipit": "", "bars": 0, "meter": "", "clefs": "", "notes": [], "pages": "",
             "sections": []}
    plan = {"source": "x.pdf", "clean": False, "pages": None, "title": "Songs", "composer": None, "kind": "collection",
            "front_matter": [], "systems": systems,
            "pieces": [{**piece, "n": 1, "title": "Prelude", "first": "1.1", "last": "1.1", "staves": 2,
                        "voices": ["Cantus", "Bassus"]},
                       {**piece, "n": 2, "title": "Malìa", "first": "1.2", "last": "1.3", "staves": 3,
                        "voices": ["Cantus", "Tenor", "Bassus"]}]}
    (tmp_path / "reads.json").write_text(json.dumps(reads), encoding="utf-8")
    return plan


def test_a_piece_whose_lowest_two_staves_are_barred_apart_is_a_song() -> None:
    from gradusomr.collection import is_song, piano_below

    def sys_(count: int, barred: list[int], small: list[int] | None = None) -> Sys:
        s = _sys(1, 1, count)
        s.barred, s.small = barred, small or []
        return s

    assert piano_below(sys_(3, [2])) and piano_below(sys_(2, [1]))
    assert not piano_below(sys_(4, [1, 2, 3]))              # a modern choral edition, barred through
    assert not piano_below(sys_(7, [6], small=[6]))         # Schein: a continuo's realization over its bass
    assert is_song([sys_(3, [2]), sys_(3, [2]), sys_(3, [])])
    assert not is_song([sys_(3, [2]), sys_(3, []), sys_(3, [])])
    assert not is_song([sys_(3, [2])], left_out=[2])        # the pair is a realization left out
    # two staves barred: a piano alone, unless they carry lyrics (a duet barred through)
    reads = {"1.1": [["n.4", "d.1", "ly", "c.Ah", "ly.|", "n.4", "ly", "c.men", "ly.|", "bar"], []]}
    assert is_song([sys_(2, [1])], reads={}) and not is_song([sys_(2, [1])], reads=reads)


def test_a_song_s_lowest_two_staves_are_its_piano_written_as_its_hands(tmp_path) -> None:
    from gradusomr.collection import piece_works, recut, staff_clef_list, work_voices

    plan = recut(tmp_path, _song_dir(tmp_path), ["1.1", "1.2"])
    prelude, song = plan["pieces"]
    assert (prelude["piano"], prelude["voices"]) == (True, ["RH", "LH"])
    assert (song["piano"], song["voices"]) == (True, ["Cantus", "RH", "LH"])
    assert song["clefs"] == "G2 G2 F4" and "a song" in song["notes"][0]
    _, _, text, _ = piece_works(tmp_path, plan)[1]
    assert "clefs: G2 G2 G2 F4" in text and "Cantus: b4/1 |" in text and "> Ah" in text
    assert "RH: g5/2 r/2 |" in text and "RH2: r/4 b4 b4/2 |" in text and "LH: b2/1 |" in text
    assert work_voices(song, text) == ["Cantus", "RH", "RH2", "LH"]
    assert staff_clef_list(song, text) == ["G2", "G2", "F4"]
    # joined, the prelude is the piano's (FEWER STAVES) and the piece is still a song
    one = recut(tmp_path, plan, ["1.1"])["pieces"][0]
    assert (one["piano"], one["voices"], one["staff_map"]) == (True, ["Cantus", "RH", "LH"], {"1.1": [2, 3]})


def test_a_piece_is_made_a_song_or_not_with_its_voices(tmp_path) -> None:
    import json

    import pytest

    from gradusomr import review
    from gradusomr.collection import recut, save_plan

    plan = recut(tmp_path, _song_dir(tmp_path), ["1.1", "1.2"])
    save_plan(tmp_path, plan)
    with pytest.raises(ValueError, match="RH… and LH… name the piano's hands"):
        review.name_voices(tmp_path, plan, 2, ["Canto", "RH", "LH"], piano=False)
    assert review.name_voices(tmp_path, plan, 2, ["Canto", "Tenor", "Bassus"], piano=False) == [2]
    plan = json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))
    assert (plan["pieces"][1]["piano"], plan["pieces"][1]["voices"]) == (False, ["Canto", "Tenor", "Bassus"])
    assert plan["pieces"][1]["clefs"] == "G2 G2 F4" and not plan["pieces"][1]["notes"][0].startswith("a song")
    # made a song again, whatever the piano's staves were called
    assert review.name_voices(tmp_path, plan, 2, ["Canto", "x", "y"], piano=True) == [2]
    plan = json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))
    assert (plan["pieces"][1]["piano"], plan["pieces"][1]["voices"]) == (True, ["Canto", "RH", "LH"])
    with pytest.raises(ValueError, match="RH is a hand of the piano"):
        review.set_octave(tmp_path, plan, [2], "RH", -1)
