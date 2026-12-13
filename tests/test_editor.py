"""The piece editor: the work file linked to its engraving note by note, the print's systems on
their pages, and saving the changed systems as review corrections."""
from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest

from gradusomr import editor as ed
from gradusomr import review as rv
from tests.test_review import _print

TRICKY = """title: x
meter: 4/4
clefs: G2 F4

## 1 (bars 1-2)
S: (c4/2 d4) [e4 g4]/2 r/4 | f#4/1 |   // a comment: c4 d4
> la la la _
B: c3/1 |
   d3/2 "text" !p e3 |
> la
   la la
"""


def _at(text: str, line: str, token: str) -> list[int]:
    """[line, start, end] of the first `token` on the first line that starts with `line`."""
    lines = text.split("\n")
    ln = next(i for i, x in enumerate(lines) if x.startswith(line))
    a = lines[ln].index(token)
    return [ln, a, a + len(token)]


def test_the_map_finds_every_note_rest_and_bar_where_the_work_file_writes_it() -> None:
    m = ed.code_map(TRICKY, ["S", "B"])
    s, b = "S: (c4", "   d3/2"
    assert m["notes"] == {
        "v1-1-n1": [*_at(TRICKY, s, "(c4/2"), "c"],          # a slur's bracket is the note's
        "v1-1-n2": [*_at(TRICKY, s, "d4)"), "d"],
        "v1-1-n3": [_at(TRICKY, s, "[e4")[0], _at(TRICKY, s, "[e4")[1], _at(TRICKY, s, "g4]/2")[2], "e"],   # a chord: one
        "v1-1-n4": [*_at(TRICKY, s, "f#4/1"), "f"],
        "v1-2-n1": [*_at(TRICKY, "B: c3", "c3/1"), "c"],
        "v1-2-n2": [*_at(TRICKY, b, "d3/2"), "d"],            # an indented line goes on with the voice
        "v1-2-n3": [*_at(TRICKY, b, "e3"), "e"],              # words and dynamics are not notes
    }                                                          # nor a comment's, nor the lyrics'
    assert m["rests"] == {"1": {"1": [_at(TRICKY, s, "r/4")]}}
    assert m["bars"] == {"1": {"1": _at(TRICKY, s, "(c4/2")[:2], "2": _at(TRICKY, s, "f#4/1")[:2]},
                         "2": {"1": _at(TRICKY, "B: c3", "c3/1")[:2], "2": _at(TRICKY, b, "d3/2")[:2]}}


MEI = """<mei xmlns="http://www.music-encoding.org/ns/mei"><music><body><mdiv><score><section>
<measure n="1" xml:id="m1">
  <staff n="1"><layer n="1">
    <note xml:id="v1-1-n1" pname="c"/><note xml:id="v1-1-n2" pname="d"/>
    <chord xml:id="v1-1-n3"><note xml:id="v1-1-n3-c0" pname="e"/><note xml:id="v1-1-n3-c1" pname="g"/></chord>
    <rest xml:id="m1-s1-r1"/></layer></staff>
  <staff n="2"><layer n="1"><note xml:id="v1-2-n1" pname="c"/></layer></staff>
</measure>
<measure n="2" xml:id="m2">
  <staff n="1"><layer n="1"><note xml:id="v1-1-n4" pname="f"/></layer></staff>
  <staff n="2"><layer n="1"><note xml:id="v1-2-n2" pname="e"/><note xml:id="v1-2-n3-t2" pname="e"/></layer></staff>
</measure></section></score></mdiv></body></music></mei>"""


def test_from_the_first_note_the_engraving_reads_otherwise_a_voice_is_linked_by_bar_only() -> None:
    m = ed.code_map(TRICKY, ["S", "B"])
    assert ed.check_map(m, MEI) == ["v1-2-n2"]                 # B's d3 is an e in the MEI
    assert sorted(m["notes"]) == ["v1-1-n1", "v1-1-n2", "v1-1-n3", "v1-1-n4", "v1-2-n1"]
    assert m["bars"]["2"] == {"1": [7, 3], "2": [8, 3]}       # its bars are still found


def _layout(tmp_path: Path) -> None:
    """Two systems on cleaned page 1 (2400 x 3200), one on page 2."""
    from PIL import Image

    (tmp_path / "clean").mkdir()
    for p in (1, 2):
        Image.new("L", (2400, 3200), 255).save(tmp_path / "clean" / f"x-p0{p}.png")
    d = tmp_path / "segments" / "seg01"
    d.mkdir(parents=True)
    staff = {"top": 78.0, "bottom": 134.0, "space": 14.0, "x0": 400, "x1": 2000}

    def sy(n: int, page: int, y: int) -> dict[str, Any]:
        return {"n": n, "page": page, "image": f"sys{n:02d}.png", "crop": [0, y, 2400, y + 600],
                "barlines": [1000, 2000], "staves": [staff, {**staff, "top": 260.0, "bottom": 316.0}]}

    layout = {"sources": [str(tmp_path / "clean" / "x-p01.png"), str(tmp_path / "clean" / "x-p02.png")], "dpi": 300,
              "systems": [sy(1, 1, 300), sy(2, 1, 1500), sy(3, 2, 300)]}
    (d / "layout.json").write_text(json.dumps(layout), encoding="utf-8")


def test_each_system_of_a_piece_is_found_on_its_page_with_its_bars_and_staves(tmp_path) -> None:
    pytest.importorskip("PIL")
    plan = _print(tmp_path)
    _layout(tmp_path)
    found = ed.print_systems(tmp_path, plan, ["1.1", "1.2", "2.1"])
    assert [(s["id"], s["page"]) for s in found] == [("1.1", 1), ("1.2", 1), ("2.1", 2)]
    s = found[0]          # crop at y 300; staves from x 400 to 2000, a barline at 1000
    assert s["box"] == [round(400 / 2400, 4), round(350 / 3200, 4), round(2000 / 2400, 4), round(644 / 3200, 4)]
    assert s["bars"] == [[round(400 / 2400, 4), round(1000 / 2400, 4)], [round(1000 / 2400, 4), round(2000 / 2400, 4)]]
    assert s["staves"] == [[round(364 / 3200, 4), round(448 / 3200, 4)], [round(546 / 3200, 4), round(630 / 3200, 4)]]
    from PIL import Image

    with Image.open(io.BytesIO(ed.page_jpeg(tmp_path, plan, 2, width=600))) as im:
        assert im.format == "JPEG" and im.size == (600, 800)
    with pytest.raises(ValueError, match="page 3 holds no system"):
        ed.page_jpeg(tmp_path, plan, 3)


def test_a_page_read_in_another_copy_of_the_repo_is_found_in_the_projects_clean_folder(tmp_path) -> None:
    pytest.importorskip("PIL")
    plan = _print(tmp_path)
    _layout(tmp_path)
    lay = tmp_path / "segments" / "seg01" / "layout.json"
    gone = "G:\\Meine Ablage\\coding\\gradusomr\\scans\\out\\x\\clean"
    lay.write_text(json.dumps({**json.loads(lay.read_text(encoding="utf-8")),
                               "sources": [gone + "\\x-p01.png", gone + "\\x-p02.png"]}), encoding="utf-8")
    found = ed.print_systems(tmp_path, plan, ["1.1", "1.2", "2.1"])
    assert [(s["id"], s["page"]) for s in found] == [("1.1", 1), ("1.2", 1), ("2.1", 2)]


def test_saving_keeps_the_systems_the_text_changes_as_corrections(tmp_path) -> None:
    plan = _print(tmp_path)
    text = rv.pieces_of(tmp_path, plan)[0]["text"]
    header, blocks = rv.split(text)
    read = blocks[1].body
    fixed = text.replace(read, read.replace("b4/2 r/2", "b4/2 c5"))
    assert ed.save(tmp_path, plan, 1, text) == {"corrected": [], "accepted": [], "meter": None}
    assert ed.save(tmp_path, plan, 1, fixed) == {"corrected": ["1.2"], "accepted": [], "meter": None}
    mark = rv.load(tmp_path)["1.2"]
    assert mark["status"] == "corrected" and mark["read"] == read and "b4/2 c5" in mark["text"]
    # what the editor shows next is the piece with its correction in
    assert rv.apply(text, ["1.1", "1.2", "2.1"], [], rv.load(tmp_path))[0] == fixed
    asked = ed.save(tmp_path, plan, 1, fixed.replace("title: Alpha", "title: Beta"))
    assert "the header (title, clefs …) comes from the plan" in asked["confirm"]
    assert "Nothing else changed" in asked["confirm"]
    with pytest.raises(ValueError, match="the piece has 3 systems .* this text has 2"):
        ed.save(tmp_path, plan, 1, header + "\n" + "\n".join(f"{b.head}\n{b.body}\n" for b in blocks[:2]))
    longer = fixed.replace("b4/2 c5 |", "b4/2 c5 | b4/1 |")
    asked = ed.save(tmp_path, plan, 1, longer)
    assert "system 2: the voices have different bars: S 3, B 2" in asked["confirm"]
    assert rv.load(tmp_path)["1.2"]["text"] == mark["text"]          # asked first: nothing kept yet
    kept = ed.save(tmp_path, plan, 1, longer, force=True)           # the user saves anyway
    assert kept["corrected"] == ["1.2"] and any("different bars" in f for f in kept["kept_anyway"])
    assert "b4/1 |" in rv.load(tmp_path)["1.2"]["text"]
    # written back as it was read: accepted
    assert ed.save(tmp_path, plan, 1, text) == {"corrected": [], "accepted": ["1.2"], "meter": None}
    assert rv.load(tmp_path)["1.2"]["status"] == "accepted"



def test_a_cut_put_right_by_hand_goes_to_every_voice_and_into_the_text_typed_in(tmp_path) -> None:
    plan = _print(tmp_path)
    text = rv.pieces_of(tmp_path, plan)[0]["text"]
    sung = (text.replace("S: b4/1 | b4 |\nB:", "S: b4/1 | b4 |\n> Amar- illi\nB:", 1)
                .replace("B: b4/1 | b4 |\n\n## 2", "B: b4/1 | b4 |\n> Amar- illi\n\n## 2", 1))
    assert ed.save(tmp_path, plan, 1, sung)["corrected"] == ["1.1"]
    edited = sung.replace("> Amar- illi", "> Ama- rilli", 1)          # S's cut put right, not yet saved
    r = ed.correct_lyrics(tmp_path, plan, 1, "Amarilli", edited)
    assert [x for x in r["text"].split("\n") if x.startswith(">")] == ["> Ama- rilli", "> Ama- rilli"]
    assert r["recut"] == 1 and r["kept"] == ["Ama-rilli"] and r["lyrics"] == "Amarilli".replace("Ama", "Ama-", 1)
    assert json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))["pieces"][0]["lyrics"] == "Ama-rilli"
    # strict: none left as read
    odd = sung.replace("> Amar- illi", "> Ana- rixxu", 1)              # too unlike to be put right ...
    assert "> Ana- rixxu" in ed.correct_lyrics(tmp_path, plan, 1, "Amarilli", odd)["text"]
    # ... but for strict, and then cut as B, whose read is the print's
    assert "> Amar- illi\nB" in ed.correct_lyrics(tmp_path, plan, 1, "Amarilli", odd, strict=True)["text"]
    gone = sung.replace("> Amar- illi", "> Qx- zz", 1)                 # like no word of the text: held
    assert "> _ _\nB" in ed.correct_lyrics(tmp_path, plan, 1, "Amarilli", gone, strict=True)["text"]


def test_the_meter_changed_in_the_header_is_the_pieces_once_saved(tmp_path) -> None:
    plan = _print(tmp_path)
    plan["pieces"][0]["meter"] = "4/4"
    text = rv.pieces_of(tmp_path, plan)[0]["text"]
    assert "\nmeter: 4/4\n" in text
    assert "meter: 3/2 has 6 quarters to the bar" in ed.save(tmp_path, plan, 1, text.replace("meter: 4/4", "meter: 3/2"))["confirm"]
    asked = ed.save(tmp_path, plan, 1, text.replace("meter: 4/4", "meter: 2/2").replace("title: Alpha", "title: Beta"))
    assert "the header (title, clefs …) comes from the plan and is not saved here, but for its meter" in asked["confirm"]
    assert "meter_set" not in json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))["pieces"][0]
    # the meter and a correction at once
    read = rv.split(text)[1][1].body
    both = text.replace("meter: 4/4", "meter:  2/2").replace(read, read.replace("b4/2 r/2", "b4/2 c5"))
    assert ed.save(tmp_path, plan, 1, both) == {"corrected": ["1.2"], "accepted": [], "meter": "2/2"}
    now = json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))
    assert now["pieces"][0]["meter_set"] == "2/2"
    shown = ed.view(tmp_path, now, 1)
    assert "\nmeter: 2/2\n" in shown["text"] and "b4/2 c5" in shown["text"] and shown["error"] is None
    assert 'meter.count="2"' in shown["mei"] and 'meter.unit="2"' in shown["mei"]


def test_the_view_links_every_note_of_the_piece_to_its_engraving(tmp_path) -> None:
    pytest.importorskip("verovio")
    plan = _print(tmp_path)
    v = ed.view(tmp_path, plan, 1)
    assert v["error"] is None and v["approximate"] == [] and v["ranges"] == [(1, 2), (3, 4), (5, 6)]
    svg = "".join(v["svg"])
    assert v["map"]["notes"] and all(f'data-id="{k}"' in svg for k in v["map"]["notes"])
    assert all(f'data-id="m{n}"' in svg for n in range(1, 7))
    # a token text2music cannot read: the error, no engraving -- and the piece still opens
    bad = ed.view(tmp_path, plan, 1, v["text"].replace("S: ", "S: qq4/1 ", 1))
    assert bad["error"] and "qq4/1" in bad["error"] and bad["svg"] == [] and bad["mei"] == ""
    with pytest.raises(ValueError, match="the piece has 3 systems"):
        ed.view(tmp_path, plan, 1, v["text"].split("## 3")[0])


def test_the_syntax_panel_reads_the_notation_from_the_gradus_checkout() -> None:
    s = ed.syntax()
    assert s["text2music"].startswith("The notation") and "MENSURATION SIGNS" in s["text2music"]
    assert "EDITORIAL accidental" in s["work"] and "f(#)4" in s["work"]


SPLIT = ("meter: 4/4\nstaves: voices\nclefs: G2 F4\n\n"
         "## 1 (bars 1-2)\nS: c5/2 d5 | e5/4 f5\nB: c3/1 | e3/2\n\n"
         "## 2 (bars 2-4)\nS: g5/4 a5 | b5/2 c6 | d6/1 ||\nB: f3/2 | g3/1 | b3/1 ||\n\n"
         "## 3 (bars 5-5)\nS: e6/1 ||\nB: c3/1 ||\n")


def _lines(svg: str) -> list[list[str]]:
    """The measures' ids on each line of an engraving, in order."""
    import re
    parts = re.split(r'<g [^>]*class="system"', svg)[1:]
    return [re.findall(r'data-id="(m-?\d+[a-z]?)"', p) for p in parts]


def test_the_engraving_breaks_its_lines_where_the_print_breaks_its_systems() -> None:
    pytest.importorskip("verovio")
    text, _, _ = rv.apply(SPLIT, ["a", "b", "c"], [], {})
    mei = rv.mei_of(text)
    shown = ed.with_breaks(text, mei)
    # the bar broken over systems 1 and 2 is cut for the engraving alone, its barline unseen
    assert '<measure n="2"' in shown and 'right="invis"' in shown and 'right="invis"' not in mei
    lines = _lines("".join(ed.engrave(shown)))
    assert lines == [["m1", "m2"], ["m2b", "m3", "m4"], ["m5"]]
    # the same notes as the MEI the map is made from and Gradus is given
    import re
    ids = lambda m: re.findall(r'<(?:note|chord|rest)\b[^>]*xml:id="([^"]+)"', m)  # noqa: E731
    assert sorted(ids(shown)) == sorted(ids(mei))   # in another order: a cut bar is two measures


def test_a_piece_ends_with_a_single_barline_not_the_double_lector_reads() -> None:
    text, _, _ = rv.apply(SPLIT, ["a", "b", "c"], [], {})
    assert text.rstrip().endswith("S: e6/1 |\nB: c3/1 |")
    assert "d6/1 ||" in text                       # a double bar inside the piece stays
    assert 'right="end"' in rv.mei_of(text)
    rpt = SPLIT.replace("e6/1 ||", "e6/1 :|").replace("c3/1 ||\n", "c3/1 :|\n")
    assert rv.apply(rpt, ["a", "b", "c"], [], {})[0] == rpt   # a repeat at the end stays
    # a mark on the last system is made on the read text (with its ||) and still applies
    marks = {"c": {"status": "corrected", "read": "S: e6/1 ||\nB: c3/1 ||", "text": "S: f6/1 ||\nB: c3/1 ||"}}
    done, _, info = rv.apply(SPLIT, ["a", "b", "c"], [], marks)
    assert info["corrected"] == 1 and done.rstrip().endswith("S: f6/1 |\nB: c3/1 |")
