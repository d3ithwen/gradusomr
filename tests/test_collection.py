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
