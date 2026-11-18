"""A continuo print: its systems found whole on a scan, its realization left out."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from gradusomr import collection as col
from gradusomr import layout_fit as lf
from gradusomr import review as rv
from gradusomr import scan
from gradusomr.paths import use_gradus


@pytest.fixture(scope="module")
def lay() -> Any:
    use_gradus()
    from scripts.omr import layout  # noqa: PLC0415

    return layout


def _staff(ink: np.ndarray, top: int, space: int, x0: int, x1: int, drop: float = 0.0) -> None:
    """Five lines from x0 to x1, `drop` px lower at x1 than at x0."""
    for k in range(5):
        for x in range(x0, x1):
            ink[int(round(top + k * space + drop * (x - x0) / (x1 - x0))), x] = True


def test_a_staff_starts_where_its_lines_run_not_at_a_brace_beside_it(lay) -> None:
    ink = np.zeros((200, 400), dtype=bool)
    _staff(ink, 50, 10, 100, 380)
    ink[40:100, 88:91] = True                       # a brace's stroke, a space's width short of the staff
    ink[45:95, 10:12] = True                        # a scan's dotted line at the edge
    assert lay._extent(ink, [50, 60, 70, 80, 90])[0] == 10
    assert lf.staff_extent(ink, 50, 10) == (100, 379)


def test_lector_reads_a_staff_from_its_bracket_but_not_from_a_stray_mark(lay) -> None:
    ink = np.zeros((200, 400), dtype=bool)
    _staff(ink, 50, 10, 100, 380)
    ink[45:95, 88:91] = True                        # a bracket a space left of the staff: read with it, as before
    staff = lf.trimmed(lay, ink, [lay.Staff(50.0, 90.0, 10.0, 88, 379)])[0]
    assert staff.x0 == 100 and lf.reading_start(lay, ink, staff) == 88
    ink[45:95, 88:91] = False
    ink[45:95, 10:12] = True                        # a scan's line at the page's edge: not
    assert lf.reading_start(lay, ink, staff) == 100


def test_a_tilted_staff_is_followed_to_its_start(lay) -> None:
    ink = np.zeros((420, 900), dtype=bool)
    _staff(ink, 295, 19, 160, 880, drop=10)          # 5 px above, at its start, where it lies mid-page
    ink[280:390, 160:162] = True                      # the system line it starts at
    start, end = lf.staff_extent(ink, 300, 19)
    assert start <= 162 and end >= 870


def test_a_system_line_that_leans_or_breaks_still_joins_its_staves(lay) -> None:
    a = SimpleNamespace(top=50.0, bottom=90.0, space=10.0, x0=100, x1=380)
    b = SimpleNamespace(top=230.0, bottom=270.0, space=10.0, x0=100, x1=380)
    ink = np.zeros((300, 400), dtype=bool)
    for y in range(90, 231):                          # 8 px of lean over the gap: no column is inked through it
        ink[y, 100 + (y - 90) * 8 // 140] = True
    assert not lay._connected(ink, a, b) and lf.connected(lay, ink, a, b)
    dotted = np.zeros_like(ink)
    dotted[90:231:4, 99:101] = True                   # a scan's dotted line is not a stroke
    assert not lf.connected(lay, dotted, a, b)
    broken = np.zeros_like(ink)
    broken[90:231, 100] = True
    broken[150:160, 100] = False                      # a break of 10 rows in 140: still joined
    assert lf.connected(lay, broken, a, b)
    assert not lf.connected(lay, np.zeros_like(ink), a, b)


def test_the_scan_marks_along_the_edges_are_dropped_and_the_music_kept() -> None:
    bw = np.full((1000, 800), 255, dtype=np.uint8)
    bw[100:900, 10:13] = 0                            # a thin line by the left edge
    bw[3:6, 400:405] = 0                              # a speck in the top margin
    bw[300:302, 100:700] = 0                          # a staff line
    bw[280:340, 100:103] = 0                          # and its system line, joined to it
    out = scan.drop_edge_marks(bw)
    assert (out[100:900, 10:13] == 255).all() and (out[3:6, 400:405] == 255).all()
    assert (out[300:302, 100:700] == 0).all() and (out[280:340, 100:103] == 0).all()


def test_the_book_edge_round_a_corner_is_dropped_and_the_title_below_it_kept() -> None:
    bw = np.full((1000, 800), 255, dtype=np.uint8)
    bw[5:9, 10:790] = 0                               # the book's edge along the top
    bw[5:950, 10:14] = 0                              # and on down the side: one stroke, its box the whole page
    bw[500:560, 14:40] = 0                            # wandering a little further in
    bw[60:100, 300:500] = 0                           # the title
    bw[300:302, 100:700] = 0                          # a staff line
    out = scan.drop_edge_marks(bw)
    assert (out[5:9, 10:790] == 255).all() and (out[5:950, 10:14] == 255).all() and (out[500:560, 14:40] == 255).all()
    assert (out[60:100, 300:500] == 0).all() and (out[300:302, 100:700] == 0).all()


def test_a_long_title_is_measured_and_a_staff_line_still_stops_the_heading() -> None:
    ink = np.zeros((400, 1000), dtype=bool)
    for x in range(120, 880, 12):                     # a long title: its letters ink 2/3 of their rows, 8 px at a time
        ink[100:140, x:x + 8] = True
    assert col.heading(ink, 0, 400, 10) == pytest.approx(4.0)
    ink[50:53, 100:900] = True                        # a staff line above it (an incipit the layout missed)
    assert col.heading(ink, 0, 400, 10) == 0.0


def _at(page: int, k: int, x0: float, x1: float) -> col.Sys:
    return col.Sys(page, k, [object()] * 7, [7], x0, 15.0, 7, x1=x1)


def test_indents_are_measured_from_the_right_margin_when_the_scan_moves_the_pages() -> None:
    systems = [_at(14, 1, 330, 2010), _at(14, 2, 150, 2010),                     # a verso: a piece's first system
               _at(15, 1, 300, 2160), _at(15, 2, 300, 2160), _at(15, 3, 305, 2165),   # a recto, 10 spaces right
               _at(16, 1, 150, 2010), _at(16, 2, 150, 1500),                     # the piece's last system ends short
               _at(17, 1, 480, 2160), _at(17, 2, 300, 2160),                     # the next piece's first, on a recto
               _at(18, 1, 150, 1200)]                                            # a page with one short system
    assert [round(x) for x in col.indents(systems)] == [12, 0, 0, 0, 0, 0, 0, 12, 0, 0]
    pieces, sections = col.boundaries(systems, col.signals(systems, {}))
    assert [systems[i].id for i, _ in pieces] == ["14.1", "17.1"] and sections == []
    from_left = [col.Sys(s.page, s.k, s.staves, s.groups, s.x0, s.sp, s.count) for s in systems]
    assert [round(x) for x in col.indents(from_left)][:3] == [2, 0, 0]  # with no ends known: from the usual start


def test_a_top_staff_with_rests_and_a_small_staff_are_put_back_where_their_lines_are() -> None:
    ink = np.zeros((1000, 600), dtype=bool)
    tops = {100: 10, 190: 10, 280: 10, 400: 10, 520: 10, 680: 8, 770: 10}   # Schein p. 71, 1:1.5
    for top, space in tops.items():
        _staff(ink, top, space, 100, 580)

    def at(page: int, found: list[int]) -> col.Sys:
        staves = [SimpleNamespace(top=float(t), bottom=float(t + 4 * tops[t]), space=float(tops[t]), x0=100, x1=579)
                  for t in found]
        return col.Sys(page, 1, staves, [len(found)], 100.0, 10.0, len(found))

    # canto I (rests, no lyrics: 90 above canto II where the median distance is 120) and the realization are lost
    short = at(1, [190, 280, 400, 520, 770])
    systems = [at(p, list(tops)) for p in (2, 3)] + [short] + [at(p, list(tops)) for p in (4, 5)]
    log: list[str] = []
    col._put_back(systems, {1: ink}, {}, log)
    assert short.count == 7 and np.allclose(sorted(short.extra), [100, 680], atol=1)


def _system(page: int, k: int, spaces: list[float]) -> col.Sys:
    staves = [SimpleNamespace(top=100.0 + 150 * i, bottom=100.0 + 150 * i + 4 * sp, space=sp)
              for i, sp in enumerate(spaces)]
    return col.Sys(page, k, staves, [len(spaces)], 100.0, 15.0, len(spaces))


def test_a_small_staff_above_the_lowest_is_a_realization_left_out() -> None:
    run = [_system(1, 1, [15.0, 15.2, 12.6, 15.1]), _system(1, 2, [15.0, 14.9, 12.4, 15.0]),
           _system(2, 1, [15.1, 15.0, 15.0, 15.2])]          # one whose small staff was not seen as small
    for s in run:
        s.small = col.small_staves(s)
    assert [s.small for s in run] == [[3], [3], []]
    assert col.realization(run) == [3]
    assert col.piece_voices([4], 4, [3]) == ["Cantus", "Tenor", col.CONTINUO]
    assert col.piece_voices([4], 4, [1]) == ["Altus", "Tenor", "Bassus"]
    lowest = [_system(1, 1, [15.0, 15.0, 15.0, 12.5])]       # small, but no bass below it: an ossia, say
    lowest[0].small = col.small_staves(lowest[0])
    assert col.realization(lowest) == []
    assert col.realization([_system(1, 1, [15.0, 12.5])]) == []


def test_a_staff_left_out_is_not_written(tmp_path) -> None:
    staff = ["clef.G2", "key.0", "time.C", "n.4", "d.1", "bar"]
    chord = ["clef.G2", "key.0", "time.C", "n.6", "d.1", "bar"]
    reads = {"1.1": [list(staff), list(chord), ["clef.F4", "key.0", "time.C", "n.0", "d.1", "bar"]]}
    p = col.Piece(1, "x", "1.1", "1.1", 3, ["Cantus", col.CONTINUO], left_out=[2])
    text, _ = col.write_piece(p, [_system(1, 1, [15.0, 12.5, 15.0])], reads, "x")
    body = rv.split(text)[1][0].body
    assert [v for v, _ in col._voice_parts(body) if v] == ["Cantus", col.CONTINUO]
    assert "clefs: G2 F4" in text


def _continuo(tmp_path: Path) -> dict[str, Any]:
    """One piece of two systems of three staves: a voice, a realization (left out), the bass."""
    voice = ["clef.G2", "key.0", "time.C", "n.4", "d.1", "bar", "n.4", "d.1", "bar"]
    upper = ["clef.G2", "key.0", "time.C", "n.6", "d.1", "bar", "n.6", "d.1", "bar"]
    bass = ["clef.F4", "key.0", "time.C", "n.0", "d.1", "bar", "n.0", "d.1", "bar"]
    ids = ["1.1", "1.2"]
    (tmp_path / "reads.json").write_text(json.dumps({i: [voice, upper, bass] for i in ids}), encoding="utf-8")
    plan = {
        "source": "x.pdf", "clean": True, "pages": None, "title": "Book", "composer": None, "kind": "collection",
        "front_matter": [], "log": [],
        "systems": [{"id": i, "staves": 3, "found": 3, "groups": [3], "small": [2], "indent": 0.0,
                     "box": [0, 0, 1, 0.1]} for i in ids],
        "pieces": [{"n": 1, "title": "Alpha", "first": "1.1", "last": "1.2", "staves": 3, "left_out": [2],
                    "voices": ["Canto", "Continuo"], "sections": [], "include": True, "why": "", "incipit": "",
                    "bars": 4, "meter": "", "clefs": "", "notes": [], "pages": "1", "octaves": {"Canto": -1}}],
    }
    (tmp_path / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    return plan


def _plan(tmp_path: Path) -> dict[str, Any]:
    return json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))


def test_a_staff_taken_back_joins_the_marks_and_left_out_again_leaves_them(tmp_path) -> None:
    plan = _continuo(tmp_path)
    text = rv.pieces_of(tmp_path, plan)[0]["text"]
    assert "\nCanto: " in text and "\nContinuo: " in text and "\nStaff 2: " not in text
    _, blocks = rv.split(text)
    rv.mark(tmp_path, plan, "1.1", "accept", blocks[0].body)
    rv.save(tmp_path, {**rv.load(tmp_path), "1.2": {"status": "corrected", "read": blocks[1].body,
                                                    "text": blocks[1].body.replace("|", "||", 1), "at": "x"}})
    rv.mark_piece(tmp_path, plan, 1, True)

    assert rv.name_voices(tmp_path, plan, 1, ["Canto", "Organo", "Basso"], left_out=[]) == [1]
    now = _plan(tmp_path)
    p = now["pieces"][0]
    assert p["left_out"] == [] and p["voices"] == ["Canto", "Organo", "Basso"] and p["octaves"] == {"Canto": -1}
    assert len(p["clefs"].split()) == 3 and not any("left out" in n for n in p["notes"])
    text = rv.pieces_of(tmp_path, now)[0]["text"]
    _, info_marks, info = rv.apply(text, ["1.1", "1.2"], [], rv.load(tmp_path))
    assert info["stale"] == [] and info["accepted"] == 1 and info["corrected"] == 1
    assert rv.load(tmp_path)["1.2"]["text"].index("Organo: ") < rv.load(tmp_path)["1.2"]["text"].index("Basso: ")
    assert rv.done(tmp_path, now) == {1}                      # what Lector read is the same

    assert rv.name_voices(tmp_path, now, 1, ["Canto", "Continuo"], left_out=[2]) == [1]
    back = _plan(tmp_path)
    assert back["pieces"][0]["left_out"] == [2] and back["pieces"][0]["voices"] == ["Canto", "Continuo"]
    assert any("realization" in n for n in back["pieces"][0]["notes"])
    _, _, info = rv.apply(rv.pieces_of(tmp_path, back)[0]["text"], ["1.1", "1.2"], [], rv.load(tmp_path))
    assert info["stale"] == [] and info["corrected"] == 1
    assert "Organo" not in rv.load(tmp_path)["1.2"]["text"]
    with pytest.raises(ValueError, match="at least one"):
        rv.name_voices(tmp_path, back, 1, [], left_out=[1, 2, 3])
    with pytest.raises(ValueError, match="staves 1 to 3"):
        rv.name_voices(tmp_path, back, 1, ["a", "b"], left_out=[4])
    with pytest.raises(ValueError, match="has 2 voices, not 3"):
        rv.name_voices(tmp_path, back, 1, ["a", "b", "c"], left_out=[1])


def test_the_original_points_at_the_staves_written_only() -> None:
    sy = {"crop": [0, 0, 1000, 600], "barlines": [500.0],
          "staves": [{"top": 100.0 + 150 * k, "bottom": 160.0 + 150 * k, "space": 15.0, "x0": 50, "x1": 950}
                     for k in range(3)]}
    assert len(rv.geometry({"sys": sy})["staves"]) == 3
    two = rv.geometry({"sys": sy}, [2])["staves"]
    assert len(two) == 2 and two[1][0] > 0.6                  # the bass, not the realization above it
