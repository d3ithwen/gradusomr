"""Clean a scanned page before Gradus's layout sees it.

Gradus's `layout.py` takes a pixel as ink below grey 128 and a staff line as a
pixel row inked over 40 % of the page width. A clean digital print meets that;
a scan of an old edition often does not: grey ink on grey paper (the darkest
pixels of the DDT Hassler scan are ~110 on a 223 background), a dark book
edge, a slight tilt. So, per page:

1. flatten the paper: divide by the background (a closing that wipes out
   thin ink) -- uneven lighting and the grey paper become white;
2. binarize (Otsu) -- staff lines and glyphs become black;
3. drop solid dark blobs touching the border (book edge, scanner lid),
   and large ones lying along the edges -- not a system that a stroke the
   scan drew in from the border touches: the stroke is cut instead;
4. deskew: the angle whose rows are most sharply inked (staff lines);
5. dewarp: a page that did not lie flat bows its staff lines (the Hassler
   scan drifts ~6 px across the width, so no pixel row is inked over 40 %);
   the drift is measured from the staff lines strip by strip and band by
   band, and the page resampled to straighten them;
6. drop the scan's thin marks along the edges (`drop_edge_marks`) -- last:
   a line along the page's top edge is what straightens a top staff where
   no other line is near (Hammerschmidt), so 4 and 5 see the page as it is.

Lector trains with binarized and blurred augmentations, so a clean
black-and-white page is well within what it reads.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

DPI = 300


def page_images(source: Path, pages: list[int] | None, dpi: int = DPI) -> list[tuple[int, np.ndarray]]:
    """(page number, grey image) of a PDF's pages or of one image file."""
    if source.suffix.lower() != ".pdf":
        return [(1, cv2.imread(str(source), cv2.IMREAD_GRAYSCALE))]
    import pymupdf  # noqa: PLC0415

    doc = pymupdf.open(source)
    out = []
    for no in pages or range(1, doc.page_count + 1):
        pix = doc[no - 1].get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
        out.append((no, np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w).copy()))
    return out


def flatten(img: np.ndarray) -> np.ndarray:
    k = max(15, (img.shape[1] // 120) | 1)               # wider than a stroke, narrower than a blob
    bg = cv2.morphologyEx(img, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
    return np.clip(img.astype(np.float32) / np.maximum(bg.astype(np.float32), 1) * 255, 0, 255).astype(np.uint8)


def binarize(img: np.ndarray) -> np.ndarray:
    _, bw = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return bw


BLOB_AREA = 0.02       # of the page: a dark blob touching the border this large is the scan's...
BLOB_EDGE = 0.10       # ... when most of its ink lies this near the page's edges (of its width or height)
STROKE = 24            # px: a line the scan drew in from the border is one run of ink this thin, across it


def drop_border_blobs(bw: np.ndarray) -> np.ndarray:
    """Solid dark blobs touching the border (book edge, scanner lid) and
    large ones lying mostly along the edges. Not a system the scan's stroke
    from the border touches: its ink lies inside the page (Tosti, Malìa
    p. 4: a stroke from the left edge into the last system made the whole
    system one blob of 2.07 % of the page, and it was wiped out). Such a
    stroke is cut where it runs in from the border (`_cut_strokes`)."""
    ink = (bw == 0).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    h, w = bw.shape
    bh, bv = int(BLOB_EDGE * h), int(BLOB_EDGE * w)
    edges = np.zeros((h, w), dtype=bool)
    edges[:bh], edges[h - bh:], edges[:, :bv], edges[:, w - bv:] = True, True, True, True
    along = np.bincount(lab[edges], minlength=n)
    out = bw.copy()
    for i in range(1, n):
        x, y, cw, ch, area = stats[i]
        touches = x == 0 or y == 0 or x + cw >= w or y + ch >= h
        if not touches:
            continue
        solid = cw > 20 and ch > 20 and area > 0.5 * cw * ch
        if area > BLOB_AREA * h * w and not solid and along[i] < 0.5 * area:
            _cut_strokes(out, lab, i, stats[i])
        elif solid or area > BLOB_AREA * h * w:
            out[lab == i] = 255
    return out


def _cut_strokes(out: np.ndarray, lab: np.ndarray, i: int, box: np.ndarray) -> None:
    """Erase component `i`'s thin strokes running in from the page's border:
    from each edge it touches, the columns (rows) where it is one run of ink
    at most `STROKE` px across, up to the first where it is not -- a brace
    or a system line is taller, a staff five runs (Malìa p. 4: the stroke is
    10-16 px, the system's brace 150 px and more)."""
    h, w = lab.shape
    x, y, cw, ch, _ = box
    comp = lab[y:y + ch, x:x + cw] == i
    view = out[y:y + ch, x:x + cw]
    for axis, at_start, at_end in ((0, x == 0, x + cw >= w), (1, y == 0, y + ch >= h)):
        thick = comp.sum(axis=axis)                      # per column (axis 0) or row (axis 1)
        starts = np.take(comp, [0], axis=axis).sum(axis=axis) + (
            np.diff(comp.astype(np.int8), axis=axis) == 1).sum(axis=axis)
        n = len(thick)
        for touching, order in ((at_start, range(n)), (at_end, range(n - 1, -1, -1))):
            if not touching:
                continue
            for k in order:
                if thick[k] > STROKE or starts[k] > 1:
                    break
                if axis == 0:
                    view[:, k][comp[:, k]] = 255
                else:
                    view[k, :][comp[k, :]] = 255


EDGE_BAND = 0.02        # a mark wholly this near an edge (of the page's width or height) is the scan's,
EDGE_LINE_BAND = 0.04   # and so is a line this near it,
EDGE_LINE_LONG = 0.10   # this long (of the page's height or width),
EDGE_LINE_SHARE = 0.8   # with at least this share of its ink in that band


def drop_edge_marks(bw: np.ndarray) -> np.ndarray:
    """The scan's own marks along the page's edges: the shadow of the book's
    edge or of the scanner's lid, often a thin dotted line a few pixels in
    from the border, and its scraps. A print sets nothing there, and its
    system lines and brackets are joined to their staves, so are never a
    mark of their own. Gradus takes a staff to start at the first column
    where all five of its lines are inked: such a line made every staff start
    at the page's edge, and the system line it then looked for at the edge
    ran through every gap, joining a page's systems into one (Schein, Diletti
    pastorali, Bärenreiter 1969).

    A line is the scan's when most of its ink lies along the edges: the book's
    edge often runs down the side and on along the top as one stroke (its box
    is then the whole page), or wanders a little further in. Along the top it
    hid the piece's title, the heading stopping at it as at a staff line."""
    ink = (bw == 0).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    h, w = bw.shape
    x, y, cw, ch = (stats[1:, k].astype(np.float64) for k in range(4))

    def near(band: float) -> np.ndarray:
        return (x + cw <= band * w) | (x >= (1 - band) * w) | (y + ch <= band * h) | (y >= (1 - band) * h)

    bh, bv = int(EDGE_LINE_BAND * h), int(EDGE_LINE_BAND * w)
    edges = np.zeros((h, w), dtype=bool)
    edges[:bh], edges[h - bh:], edges[:, :bv], edges[:, w - bv:] = True, True, True, True
    along = np.bincount(lab[edges], minlength=n)[1:]
    lines = ((cw >= EDGE_LINE_LONG * w) | (ch >= EDGE_LINE_LONG * h)) & \
            (along >= EDGE_LINE_SHARE * stats[1:, cv2.CC_STAT_AREA])
    drop = np.flatnonzero(near(EDGE_BAND) | lines) + 1
    out = bw.copy()
    out[np.isin(lab, drop)] = 255
    return out


def skew_angle(bw: np.ndarray, span: float = 2.0, step: float = 0.05) -> float:
    ink = (bw == 0).astype(np.float32)
    small = cv2.resize(ink, (ink.shape[1] // 2, ink.shape[0] // 2), interpolation=cv2.INTER_AREA)
    c = (small.shape[1] / 2, small.shape[0] / 2)
    best, best_a = -1.0, 0.0
    for a in np.arange(-span, span + step / 2, step):
        r = cv2.warpAffine(small, cv2.getRotationMatrix2D(c, float(a), 1), (small.shape[1], small.shape[0]))
        score = float((r.sum(1) ** 2).sum())
        if score > best:
            best, best_a = score, float(a)
    return best_a


STRIPS = 24       # vertical strips the drift of the lines is measured in
BAND = 240        # rows per band (the drift changes down the page too)
MAX_STEP = 4      # px a line may move from one strip to the next


def _peak(scores: np.ndarray) -> float:
    """Sub-pixel position of the maximum (parabola through its neighbours)."""
    k = int(np.argmax(scores))
    if 0 < k < len(scores) - 1:
        a, b, c = scores[k - 1], scores[k], scores[k + 1]
        den = a - 2 * b + c
        if den < 0:
            return k + 0.5 * (a - c) / den
    return float(k)


def line_drift(bw: np.ndarray) -> np.ndarray:
    """Per band (rows) and strip (columns): how far the staff lines there sit
    below where they sit in the middle strip, in px."""
    ink = (bw == 0).astype(np.uint8)
    lines = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (31, 1)))
    h, w = lines.shape
    xs = np.linspace(0, w, STRIPS + 1).astype(int)
    prof = np.stack([lines[:, xs[i]:xs[i + 1]].mean(1) for i in range(STRIPS)])
    nb = max(1, (h + BAND - 1) // BAND)
    rel = np.zeros((nb, STRIPS))
    shifts = np.arange(-MAX_STEP, MAX_STEP + 1)
    for b in range(nb):
        y0, y1 = b * BAND + MAX_STEP, min(h - MAX_STEP, (b + 1) * BAND + MAX_STEP)
        if y1 - y0 < 8:
            continue
        for i in range(1, STRIPS):
            ref = prof[i - 1, y0:y1]
            if ref.max() < 0.3:                          # no staff line here to go by
                continue
            sc = np.array([float((ref * prof[i, y0 + s:y1 + s]).sum()) for s in shifts])
            if sc.max() <= 1.2 * max(float(np.median(sc)), 1e-6):
                continue
            rel[b, i] = _peak(sc) - MAX_STEP
    mid = STRIPS // 2
    drift = np.zeros_like(rel)
    for i in range(mid + 1, STRIPS):
        drift[:, i] = drift[:, i - 1] + rel[:, i]
    for i in range(mid - 1, -1, -1):
        drift[:, i] = drift[:, i + 1] - rel[:, i + 1]
    if nb >= 3:                                          # one band's misjudgement must not bend a page
        drift = cv2.medianBlur(drift.astype(np.float32), 3)
    return drift


def dewarp(bw: np.ndarray) -> tuple[np.ndarray, float]:
    """Straighten bowed staff lines (a book page that did not lie flat); -> (image, largest drift px)."""
    drift = line_drift(bw)
    h, w = bw.shape
    dy = cv2.resize(drift.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
    gx, gy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    out = cv2.remap(bw, gx, gy + dy, cv2.INTER_LINEAR, borderValue=255)
    return np.where(out < 128, 0, 255).astype(np.uint8), float(np.abs(drift).max())


def clean_page(img: np.ndarray) -> tuple[np.ndarray, float, float]:
    bw = drop_border_blobs(binarize(flatten(img)))
    a = skew_angle(bw)
    if abs(a) >= 0.05:
        c = (bw.shape[1] / 2, bw.shape[0] / 2)
        bw = cv2.warpAffine(bw, cv2.getRotationMatrix2D(c, a, 1), (bw.shape[1], bw.shape[0]),
                            flags=cv2.INTER_LINEAR, borderValue=255)
        bw = np.where(bw < 128, 0, 255).astype(np.uint8)
    bw, bow = dewarp(bw)
    return drop_edge_marks(bw), a, bow


FEW_DRAWINGS = 50     # an engraved PDF draws its staves: hundreds of paths on a page


def is_scan(source: Path, sample: int = 6) -> bool:
    """A print that is pictures of pages (a scan, or a scan printed to PDF):
    every page sampled is mostly one image, with (next to) nothing drawn. A
    hidden OCR text layer does not count: an engraved PDF is told by its
    drawn staff lines, not by text."""
    if source.suffix.lower() != ".pdf":
        return True
    import pymupdf  # noqa: PLC0415

    doc = pymupdf.open(source)
    n = doc.page_count
    for i in sorted({round(k * (n - 1) / max(1, sample - 1)) for k in range(min(sample, n))}):
        page = doc[i]
        area = page.rect.width * page.rect.height
        big = any(pymupdf.Rect(im["bbox"]).get_area() >= 0.5 * area for im in page.get_image_info())
        if not big or len(page.get_drawings()) >= FEW_DRAWINGS:
            return False
    return n > 0


def clean(sources: list[Path], pages: list[int] | None, out_dir: Path, log: list[str]) -> list[Path]:
    """Cleaned page images (PNG at DPI) for `layout.render`, in page order."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for src in sources:
        for no, img in page_images(src, pages):
            bw, a, bow = clean_page(img)
            p = out_dir / f"{src.stem}-p{no:02d}.png"
            cv2.imwrite(str(p), bw)
            paths.append(p)
            log.append(f"{src.name} page {no}: cleaned, deskewed {a:+.2f} deg, lines straightened by up to {bow:.1f} px")
    return paths
