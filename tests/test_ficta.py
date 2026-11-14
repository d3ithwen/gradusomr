"""Editorial ficta: written `f(#)4` in a work file, marked above its note in the MEI the
transcript engraves and the build sends to Gradus."""
from __future__ import annotations

import re

import pytest

from gradusomr import ficta
from gradusomr import review as rv
from tests.test_editor import _gradus
from tests.test_review import _block, _print

TEXT = """title: x
meter: 4/4
staves: voices
clefs: G2 F4

## 1 (bars 1-2)
S: [c4 e(b)4 g4]/2 (f(#)4/4 bb(n)4) | b(b)4/2 f(#)4/2 - |
> la la la la la
B: c3/1 | f3/2 b(b)3/2 |
"""
ABOVE = '<supplied reason="edit"><accid accid="{}" func="edit" place="above"/></supplied>'


def _note(mei: str, xid: str) -> str:
    m = re.search(rf'<note xml:id="{xid}"[^>]*?(?:/>|>.*?</note>)', mei, re.S)
    assert m, xid
    return m.group(0)


def test_each_ficta_is_marked_above_its_note_which_stays_as_printed() -> None:
    _gradus()
    mei = rv.mei_of(TEXT)
    assert ficta.placed(TEXT, mei) == {"v1-1-n1-c2": "f", "v1-1-n2": "s", "v1-1-n3": "n", "v1-1-n4": "f",
                                       "v1-1-n5": "s", "v1-2-n3": "f"}
    assert mei.count("<supplied") == 6
    assert ABOVE.format("f") in _note(mei, "v1-1-n1-c2")                 # a chord's member, by its letter
    assert "supplied" not in _note(mei, "v1-1-n1-c1") + _note(mei, "v1-1-n1-c3")
    sharp = _note(mei, "v1-1-n2")                                         # in a slur
    assert ABOVE.format("s") in sharp and "accid" not in sharp.split(">")[0]
    # printed flat, a natural above: the flat stays written, what sounds is left to Gradus,
    # which hears the natural only on a note without a sounding accidental of its own
    flat = _note(mei, "v1-1-n3")
    assert 'accid="f"' in flat and "accid.ges" not in flat and ABOVE.format("n") in flat
    # tied on: marked once, on the note that begins (Gradus holds it across the tie)
    assert ABOVE.format("s") in _note(mei, "v1-1-n5") and "supplied" not in _note(mei, "v1-1-n5-t2")
    assert ficta.mark(TEXT.replace("(", "").replace("#)", "").replace("b)", "").replace("n)", ""),
                      mei) == mei                                       # nothing written: nothing marked


def test_from_where_a_voice_is_linked_by_bar_only_its_ficta_are_not_marked() -> None:
    _gradus()
    other = rv.mei_of(TEXT.replace("(f(#)4/4", "(g4/4"))     # S's second note is a g in this MEI
    assert ficta.placed(TEXT, other) == {"v1-1-n1-c2": "f", "v1-2-n3": "f"}


def test_the_transcript_engraves_the_ficta_above_its_note() -> None:
    _gradus()
    pytest.importorskip("verovio")
    svg = rv.svg(rv.mei_of(TEXT), 1, 2)
    at = [m.start() for m in re.finditer('data-class="supplied"', svg)]
    assert len(at) == 6
    for i in at:          # each inside its note's group, after the note's head
        head = re.findall(r'class="notehead">\s*<use [^>]*translate\(\d+, (\d+)\)', svg[:i])[-1]
        sign = re.search(r'translate\(\d+, (\d+)\)', svg[i:]).group(1)
        assert int(sign) < int(head)


def test_the_build_sends_the_ficta_to_gradus(tmp_path) -> None:
    _gradus()
    from gradusomr.collection import build

    plan = _print(tmp_path)
    read = _block(tmp_path, plan, "1.1")
    assert read.startswith("S: b4/1 ")
    rv.save(tmp_path, {"1.1": {"status": "corrected", "read": read, "text": read.replace("b4/1", "b(b)4/1", 1)}})
    rv.mark_piece(tmp_path, plan, 1, True)
    run = build(tmp_path)
    assert "S: b(b)4/1 " in (run / "text2music" / "01-alpha.txt").read_text(encoding="utf-8")
    sent = (tmp_path / "import" / "01-alpha.mei").read_text(encoding="utf-8")
    assert ABOVE.format("f") in _note(sent, "v1-1-n1")
    assert sent == (run / "mei" / "01-alpha.mei").read_text(encoding="utf-8")
