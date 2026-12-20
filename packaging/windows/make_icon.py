"""Draw gradusomr.ico: Bravura's G clef on staff lines, white on the GUI's accent.

    python packaging/windows/make_icon.py        # with the dev venv (verovio, fonttools, pillow)

Bravura (SIL Open Font License) comes with Verovio; the icon is committed, so a
build does not run this.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from gradusomr.render.engrave import music_font_files

ACCENT = (0x2F, 0x5D, 0x8A, 255)        # --accent in gradusomr/gui/index.html
INK = (255, 255, 255, 255)
G_CLEF = "\ue050"                        # SMuFL gClef
SIZES = (16, 24, 32, 48, 64, 128, 256)


def draw(px: int) -> Image.Image:
    s = 4 * px                                                  # drawn large, then scaled down
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, s - 1, s - 1), radius=s // 5, fill=ACCENT)
    space = s * 0.105                                           # one staff space
    top = s / 2 - 2 * space
    lw = max(4, round(s / 64)) if px >= 32 else max(4, round(s / 40))
    for k in range(5):
        y = round(top + k * space)
        d.line((s * 0.14, y, s * 0.86, y), fill=INK, width=lw)
    bravura = next(f for f in music_font_files() if Path(f).stem == "Bravura")
    font = ImageFont.truetype(bravura, size=round(4 * space))   # SMuFL: the em is four staff spaces
    # the clef's origin sits on its G line, the second line from the bottom
    d.text((s * 0.30, top + 3 * space), G_CLEF, font=font, fill=INK, anchor="ls")
    return im.resize((px, px), Image.LANCZOS)


def main() -> None:
    out = Path(__file__).with_name("gradusomr.ico")
    big = draw(256)
    big.save(out, format="ICO", sizes=[(n, n) for n in SIZES],
             append_images=[draw(n) for n in SIZES if n != 256])
    print(out)


if __name__ == "__main__":
    main()
