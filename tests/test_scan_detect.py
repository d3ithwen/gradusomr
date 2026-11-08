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
