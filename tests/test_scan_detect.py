"""A scan is told from an engraved PDF by what its pages are made of."""
from __future__ import annotations

from pathlib import Path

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
