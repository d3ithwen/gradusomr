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


def test_recut_refuses_a_piece_of_two_staff_counts(tmp_path) -> None:
    import pytest

    from gradusomr.collection import edit, recut

    plan = _plan_dir(tmp_path)
    with pytest.raises(ValueError, match="one number"):
        recut(tmp_path, plan, ["1.1", "2.1"])
    with pytest.raises(ValueError, match="not systems"):
        recut(tmp_path, plan, ["1.1", "9.9"])
    with pytest.raises(ValueError, match="needs a title"):
        edit(plan, {"pieces": [{"n": 1, "title": "  "}]})


def test_every_build_is_kept_with_its_text2music_and_mei(tmp_path) -> None:
    import json

    import pytest

    from gradusomr.paths import gradus_server

    if not (gradus_server() / "app" / "music" / "text2music.py").exists():
        pytest.skip("needs the Gradus checkout (text2music)")
    from gradusomr.collection import build, edit

    plan = edit(_plan_dir(tmp_path), {"pieces": [{"n": 3, "include": False}]})
    (tmp_path / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    first, second = build(tmp_path), build(tmp_path)
    assert first != second and first.parent == second.parent == tmp_path / "builds"
    for run in (first, second):
        assert sorted(f.name for f in (run / "text2music").iterdir()) == ["01-alpha.txt", "02-beta.txt", "03-gamma.txt"]
        assert sorted(f.name for f in (run / "mei").iterdir()) == ["01-alpha.mei", "02-beta.mei", "03-gamma.mei"]
        record = json.loads((run / "build.json").read_text(encoding="utf-8"))
        assert [r["include"] for r in record["pieces"]] == [True, True, False]
    # the import gets the included pieces only
    assert sorted(f.name for f in (tmp_path / "import").glob("*.mei")) == ["01-alpha.mei", "02-beta.mei"]
