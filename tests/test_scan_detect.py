"""A scan is told from an engraved PDF by what its pages are made of."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

pymupdf = pytest.importorskip("pymupdf")


def test_pictures_of_pages_are_a_scan_drawn_staves_are_not(tmp_path: Path) -> None:
    from gradusomr.scan import is_scan

    pix = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 200, 280), False)
    pix.set_rect(pix.irect, (255,))
    scan = pymupdf.open()
    for _ in range(3):
        scan.new_page(width=595, height=842).insert_image(pymupdf.Rect(0, 0, 595, 842), pixmap=pix)
    scan.save(tmp_path / "scan.pdf")
    engraved = pymupdf.open()
    for _ in range(3):
        page = engraved.new_page(width=595, height=842)
        for staff in range(10):
            for line in range(5):
                y = 80 + staff * 70 + line * 6
                page.draw_line((50, y), (545, y))
    engraved.save(tmp_path / "engraved.pdf")
    assert is_scan(tmp_path / "scan.pdf")
    assert not is_scan(tmp_path / "engraved.pdf")
    assert is_scan(tmp_path / "page.png")


def test_a_system_the_scans_stroke_touches_is_kept_the_stroke_cut() -> None:
    import numpy as np

    from gradusomr.scan import drop_border_blobs

    h, w = 1000, 800
    bw = np.full((h, w), 255, dtype=np.uint8)
    # a system well inside the page: three staves, a system line and barlines joining them
    for top in (300, 420, 540):
        for k in range(5):
            bw[top + 12 * k: top + 12 * k + 3, 100:760] = 0
    bw[300:591, 96:102] = 0
    for x in range(160, 760, 40):
        bw[300:591, x:x + 3] = 0
    bw[500:504, 0:100] = 0                            # the scanner's stroke from the left edge into it
    bw[0:200, 770:800] = 0                            # a dark book edge: solid, at the border
    assert (bw == 0).sum() > 0.02 * h * w             # the system is as large as a book edge
    out = drop_border_blobs(bw)
    assert (out[300:591, 96:760] == 0).sum() == (bw[300:591, 96:760] == 0).sum()   # the system stands
    assert (out[500:504, 0:96] == 255).all()          # the stroke is cut up to the system line
    assert (out[0:200, 770:800] == 255).all()         # the book edge goes


def _barred_page(gaps: int, words_over: bool = False):
    """Staves of a system barred together at x = 300, 600 and 880, with stems in
    line in every staff at x = 200, 400 and 700."""
    from gradusomr.omr import layout as lay

    ink = np.zeros((200 * (gaps + 1) + 100, 1000), dtype=bool)
    staves = []
    for k in range(gaps + 1):
        top = 60 + 200 * k
        for line in range(5):
            ink[top + 14 * line: top + 14 * line + 2, 40:882] = True
        for x in (200, 400, 700):
            ink[top - 6: top + 75, x: x + 3] = True
        staves.append(lay.Staff(float(top), float(top + 57), 14.0, 40, 881))
    for x in (300, 600, 880):
        ink[60: 60 + 200 * gaps + 58, x: x + 3] = True
    if words_over:                                              # a word printed over the barline in the first gap
        ink[125:255, 590:615] = False
    return lay, ink, staves


def test_a_staff_of_pale_lines_is_put_back_onto_them_not_onto_a_beam(tmp_path: Path) -> None:
    """Three piano systems; the second's upper staff has lines too pale to count
    as ink and a beam a space below them, which the staff pattern alone took
    for its lowest line."""
    from PIL import Image

    from gradusomr import layout_fit
    from gradusomr.omr import layout as lay

    page = np.full((1500, 1000), 255, dtype=np.uint8)
    tops = [100, 260, 560, 720, 1020, 1180]
    for k, top in enumerate(tops):
        for line in range(5):
            page[top + 14 * line: top + 14 * line + 2, 60:942] = 160 if k == 2 else 0
    for upper, lower in zip(tops[::2], tops[1::2]):
        for x in (60, 500, 938):
            page[upper: lower + 58, x: x + 3] = 0
    page[560 + 14 * 4 - 1: 560 + 14 * 4 + 1, 60:942] = 0            # its lowest line prints dark
    page[560 + 14 * 5: 560 + 14 * 5 + 6, 100:480] = 0               # and beams stand close below
    page[560 + 14 * 5: 560 + 14 * 5 + 6, 520:900] = 0
    Image.fromarray(page).save(tmp_path / "page.png")
    out = layout_fit.render(lay, [tmp_path / "page.png"], tmp_path / "out", None, 2, 1, [])
    assert [s["bars"] for s in out["systems"]] == [2, 2, 2]
    second = out["systems"][1]
    assert abs(second["staves"][0]["top"] + second["crop"][1] - 560) <= 2


def test_stems_in_line_in_both_hands_are_no_barlines() -> None:
    from gradusomr import layout_fit

    lay, ink, staves = _barred_page(1)
    assert len(lay.find_barlines(ink, staves)[0]) == 6
    gaps = layout_fit.barred_gaps(lay, [(ink, staves)])
    assert gaps == [1]
    assert [round(x, -1) for x in layout_fit.system_barlines(lay, ink, staves, gaps)[0]] == [300, 600, 880]


def test_a_barline_under_a_word_in_one_gap_of_a_choir_stays() -> None:
    from gradusomr import layout_fit

    lay, ink, staves = _barred_page(3, words_over=True)
    gaps = layout_fit.barred_gaps(lay, [(ink, staves)])
    assert [round(x, -1) for x in layout_fit.system_barlines(lay, ink, staves, gaps)[0]] == [300, 600, 880]


def test_staves_not_barred_together_keep_every_line_found() -> None:
    from gradusomr import layout_fit

    lay, ink, staves = _barred_page(1)
    ink[120:258] = False                                        # nothing between the staves
    assert layout_fit.barred_gaps(lay, [(ink, staves)]) == []
    assert layout_fit.system_barlines(lay, ink, staves, [])[0] == lay.find_barlines(ink, staves)[0]


@pytest.mark.parametrize(("raw", "cleaned", "clean"), [
    (73, 86, True),                                  # Stenhammar's sonata: ten systems lost uncleaned
    (29, 90, True), (80, 85, False), (59, 61, False), (56, 56, False)])
def test_a_scan_is_cleaned_when_that_shows_clearly_more_staves(
        raw: int, cleaned: int, clean: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from gradusomr import collection, scan

    page = np.full((4, 4), 255, np.uint8)
    monkeypatch.setattr(scan, "is_scan", lambda pdf: True)
    monkeypatch.setattr(scan, "page_images", lambda pdf, pages: [(1, page)])
    monkeypatch.setattr(scan, "clean_page", lambda grey: (np.zeros((4, 4), np.uint8), None))
    lay = SimpleNamespace(DPI=300, INK=128, load_pages=lambda *a: [(1, page)],
                          find_staves=lambda ink: ([None] * (cleaned if ink.all() else raw), None))
    assert collection.auto_clean(lay, Path("print.pdf"), [1], []) is clean


def test_the_newest_reader_present_is_the_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from gradusomr import paths

    monkeypatch.setattr(paths, "runs_dir", lambda: tmp_path)
    monkeypatch.setattr(paths, "REPO", tmp_path)
    assert paths.checkpoint() == tmp_path / paths.READERS[0] / "best.pt"   # none here: the one to fetch
    for run in reversed(paths.READERS):
        (tmp_path / run).mkdir()
        (tmp_path / run / "best.pt").touch()
        assert paths.checkpoint() == tmp_path / run / "best.pt"
    assert paths.checkpoint(paths.READERS[-1]) == tmp_path / paths.READERS[-1] / "best.pt"


def test_every_reader_can_be_fetched() -> None:
    from gradusomr import paths
    from gradusomr.model import fetch

    assert set(paths.READERS) == set(fetch.RELEASES)
    for run, (url, sha) in fetch.RELEASES.items():
        assert url.endswith(f"/{run}/{run}.pt") and len(sha) == 64
