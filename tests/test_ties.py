"""Ties over a barline held against the print (gradusomr.ties), on staves drawn here."""
import cv2
import numpy as np
import pytest

from gradusomr import ties

SP = 20
STAFF = {"top": 160.0, "bottom": 240.0, "space": 20.0, "x0": 40, "x1": 760}
BARLINES = [300, 520, 760]


def page(tilt: float = 0.0) -> np.ndarray:
    """An empty staff of three bars; `tilt`: pixels its lines fall over the page."""
    img = np.full((400, 800), 255, np.uint8)
    for i in range(5):
        y = 160 + i * SP
        cv2.line(img, (40, y), (760, int(y + tilt)), 0, 2)
    for x in BARLINES:
        cv2.line(img, (x, 160), (x, 240), 0, 3)
    return img


def arc(img: np.ndarray, x0: int, x1: int, y: float, rise: float) -> None:
    """A tie from x0 to x1: its ends at `y`, its middle `rise` pixels above."""
    xs = np.arange(x0, x1 + 1)
    u = (xs - (x0 + x1) / 2) / ((x1 - x0) / 2)
    pts = np.stack([xs, y - rise * (1 - u * u)], 1).round().astype(np.int32)
    cv2.polylines(img, [pts], False, 0, 3)


def height(pos: int) -> float:
    return 240 - pos * SP / 2


def system(n: int = 1, staves: int = 1) -> dict:
    return {"n": n, "staves": [STAFF] * staves, "barlines": BARLINES, "open_end": False}


SUNG = "clef.G2 key.0 n.5 d.1 ly c.A ly.- bar {0} bar n.2 d.1 ly c.men ly.| bar"


def reading(second: str = "n.5 d.1", tie: bool = False) -> list[str]:
    toks = SUNG.format(second).split()
    return [*toks[:4], "tie", *toks[4:]] if tie else toks


def checked(img: np.ndarray, *staves: list[str], hands: int = 0) -> tuple[list[list[str]], tuple[int, int], list[str]]:
    log: list[str] = []
    read = [list(s) for s in staves]
    n = ties.check([system(staves=len(staves))], [img], [read], log, hands)
    return read, n, log


@pytest.mark.parametrize(("pos", "rise"), [(5, 22), (4, 26), (8, 20), (2, -22), (9, 34)])
def test_a_tie_s_arc_is_a_stroke_through_the_barline(pos: int, rise: float) -> None:
    img = page()
    arc(img, 215, 360, height(pos) - np.sign(rise) * 13, rise)
    assert ties.stroke(img, STAFF, 300, pos).tie


def test_an_arc_on_a_tilted_staff_is_found_and_the_staff_alone_is_none() -> None:
    img = page(tilt=14)
    assert not ties.stroke(img, STAFF, 300, 5).tie
    arc(img, 215, 360, height(5) + 5 - 13, 22)
    assert ties.stroke(img, STAFF, 300, 5).tie


def test_a_line_or_lyrics_above_the_staff_are_no_tie() -> None:
    line = page()
    cv2.line(line, (180, 128), (420, 129), 0, 2)            # the extender of the voice above
    assert not ties.stroke(line, STAFF, 300, 7).tie
    words = page()
    cv2.putText(words, "trion- fan", (215, 135), cv2.FONT_HERSHEY_COMPLEX, 1.1, 0, 2)
    assert not ties.stroke(words, STAFF, 300, 7).tie


def test_a_tie_under_an_extender_line_is_still_found() -> None:
    img = page()
    cv2.line(img, (180, 122), (420, 122), 0, 2)
    arc(img, 215, 360, height(8) - 12, 13)
    assert ties.stroke(img, STAFF, 300, 8).tie


def test_a_missed_tie_is_read_where_text_and_print_agree() -> None:
    img = page()
    arc(img, 215, 360, height(5) - 13, 22)
    (toks,), n, log = checked(img, reading())
    assert toks == reading(tie=True) and n == (1, 0)
    assert "system 1 staff 1 after bar 1" in log[0]


def test_the_text_alone_or_the_print_alone_makes_no_tie() -> None:
    assert checked(page(), reading())[1] == (0, 0)                              # repeated, without its syllable
    img = page()
    arc(img, 215, 360, height(5) - 13, 22)
    for second in ("n.5 d.1 ly c.ve ly.-", "n.4 d.1", "acc.s n.5 d.1", "r d.1", "n.5 n.7 d.1", "clef.F4 n.5 d.1"):
        (toks,), n, log = checked(img, reading(second))
        assert toks == reading(second) and n == (0, 0) and not log


def test_a_tie_into_a_note_with_its_own_syllable_is_taken_back_unless_printed() -> None:
    read = reading("n.5 d.1 ly c.ve ly.-", tie=True)
    (toks,), n, _ = checked(page(), read)
    assert toks == reading("n.5 d.1 ly c.ve ly.-") and n == (0, 1)
    img = page()
    arc(img, 215, 360, height(5) - 13, 22)
    assert checked(img, read)[0] == [read]


def test_a_printed_tie_read_stays_whatever_its_stroke() -> None:
    assert checked(page(), reading(tie=True))[0] == [reading(tie=True)]


def test_the_piano_and_a_voice_without_text_are_left_as_read() -> None:
    img = page()
    arc(img, 215, 360, height(5) - 13, 22)
    untexted = "clef.G2 key.0 n.5 d.1 bar n.5 d.1 bar n.2 d.1 bar".split()
    assert checked(img, untexted)[0] == [untexted]
    (voice, right, left), n, _ = checked(img, reading(), reading(), reading(), hands=2)
    assert n == (1, 0) and voice == reading(tie=True) and right == left == reading()


def test_the_tie_goes_after_the_note_s_value_and_several_keep_their_places() -> None:
    img = page()
    arc(img, 215, 360, height(5) - 13, 22)
    arc(img, 440, 580, height(5) - 13, 22)
    toks = "clef.G2 n.3 d.2 ly c.A ly.- n.5 d.4 dot ly c.ve ly.- bar n.5 d.2 tup3 fb f.6 bar n.5 d.1 bar".split()
    (got,), n, _ = checked(img, toks)
    assert n == (2, 0)
    assert got == ("clef.G2 n.3 d.2 ly c.A ly.- n.5 d.4 dot tie ly c.ve ly.- bar "
                   "n.5 d.2 tup3 tie fb f.6 bar n.5 d.1 bar").split()


def test_a_tie_over_a_system_break_by_its_first_half() -> None:
    img = page()
    arc(img, 690, 754, height(5) - 13, 14)
    one = "clef.G2 n.2 d.1 ly c.A ly.- bar n.3 d.1 ly c.ve ly.| bar n.5 d.1 ly c.Ma ly.- bar".split()
    two = "clef.G2 n.5 d.1 bar n.3 d.1 ly c.ri- ly.| bar n.2 d.1 ly c.a ly.| bar".split()
    log: list[str] = []
    staves = [[list(one)], [list(two)]]
    assert ties.check([system(1), system(2)], [img, page()], staves, log) == (1, 0)
    assert staves == [[[*one[:-4], "tie", *one[-4:]]], [two]] and "system 1 staff 1 after bar 3" in log[0]
    staves = [[list(one)], [list(two)]]
    assert ties.check([system(1), system(2)], [page(), page()], staves, []) == (0, 0) and staves == [[one], [two]]


def test_a_system_read_with_other_bars_than_the_layout_s_is_left_as_read() -> None:
    img = page()
    arc(img, 215, 360, height(5) - 13, 22)
    toks = [*reading(), "n.2", "d.1", "bar"]
    assert checked(img, toks)[0] == [toks]
