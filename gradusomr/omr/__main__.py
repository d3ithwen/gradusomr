"""The OMR toolkit from the command line (Gradus's `scripts.omr`, without its catalogue commands).

    python -m gradusomr.omr render   SCORE.pdf --out DIR [--pages 5-10] [--staves 5]
    python -m gradusomr.omr zoom     DIR --bars 19-20 [--staves 2-3]
    python -m gradusomr.omr check    WORK.txt [--layout DIR]
    python -m gradusomr.omr assemble WORK.txt OUT.txt [--ficta drop|keep]     # + OUT.mei
    python -m gradusomr.omr transpose WORK.txt OUT.txt --interval P4 [--down] --signature 1f
    python -m gradusomr.omr compare  WORK.txt REF.mei [--transpose P4]
"""
from __future__ import annotations

import argparse
import sys
from fractions import Fraction
from pathlib import Path

from text2music import compile_text

from . import compare as cmp
from . import layout as lay
from . import plausibility
from . import work as wk


def _range(text: str) -> tuple[int, int]:
    a, _, b = text.partition("-")
    return int(a), int(b or a)


def _frange(text: str) -> tuple[float, float]:
    a, _, b = text.partition("-")
    return float(a), float(b)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m gradusomr.omr", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("render", help="PDF/page images -> system images + layout.json")
    p.add_argument("sources", nargs="+", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--pages", help="1-based, e.g. 5-10 or 3,5-7 (a PDF's pages)")
    p.add_argument("--staves", type=int, help="staves per system (default: from the system lines)")
    p.add_argument("--dpi", type=int, default=lay.DPI)
    p.add_argument("--first-bar", type=int, default=1, help="0 when the piece opens with a pickup bar")

    p = sub.add_parser("zoom", help="magnify bars (or an x range) of some staves")
    p.add_argument("folder", type=Path)
    p.add_argument("--bars", type=_range, help="absolute bars, e.g. 19 or 19-20")
    p.add_argument("--system", type=int)
    p.add_argument("--x", type=_frange, help="fractions of the width, e.g. 0.4-0.6 (with --system)")
    p.add_argument("--staves", type=_range, help="e.g. 2 or 2-3 (1 = top)")
    p.add_argument("--scale", type=float, default=2.0)

    p = sub.add_parser("check", help="structure, carried accidentals, plausibility, ficta")
    p.add_argument("work", type=Path)
    p.add_argument("--layout", type=Path, help="the render folder: hold bar counts against the print")
    p.add_argument("--no-flags", action="store_true", help="structure and carry only")

    p = sub.add_parser("assemble", help="work file -> text2music score (+ .mei)")
    p.add_argument("work", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--ficta", choices=("drop", "keep"), default="drop")

    p = sub.add_parser("transpose", help="work file -> work file at another pitch")
    p.add_argument("work", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--interval", required=True, help="music21 name: P4, M2, m3 …")
    p.add_argument("--down", action="store_true")
    p.add_argument("--signature", required=True, help="the result's signature: 0, 1f, 2s …")

    p = sub.add_parser("compare", help="transcription vs a reference MEI")
    p.add_argument("mine", type=Path, help="work file, text2music file or .mei")
    p.add_argument("ref", type=Path)
    p.add_argument("--transpose", help="move the transcription by this interval first (e.g. P4)")
    p.add_argument("--down", action="store_true")
    p.add_argument("--ficta", choices=("drop", "keep"), default="drop")
    p.add_argument("--bar", default="4", help="quarters per bar, for the m/b positions")

    a = ap.parse_args(argv)
    if a.cmd == "render":
        layout = lay.render(a.sources, a.out, lay.parse_pages(a.pages), a.staves, a.dpi, a.first_bar)
        print(lay.summary(layout))
        return 0
    if a.cmd == "zoom":
        for path in lay.zoom(a.folder, bars=a.bars, system_no=a.system, xfrac=a.x, staves=a.staves, scale=a.scale):
            print(path)
        return 0
    if a.cmd == "check":
        work = wk.read_work(a.work)
        layout_bars = None
        if a.layout:
            layout_bars = [(s["first_bar"], s["bars"]) for s in lay.load_layout(a.layout)["systems"]]
        problems = wk.check_structure(work, layout_bars)
        print(f"STRUCTURE ({len(problems)})" + (": clean" if not problems else ""))
        for line in problems:
            print("  " + line)
        carry = wk.check_carry(work)
        print(f"CARRIED ACCIDENTALS ({len(carry)})")
        for line in carry:
            print("  " + line)
        if not a.no_flags:
            compiled = compile_text(wk.assemble(work, keep_ficta=True))
            for w in compiled.warnings:
                print(f"  text2music: {w}")
            found = plausibility.report(compiled, wk.timeline(work))
            print(f"LOOK AGAIN ({len(found)})")
            for line in found:
                print("  " + line)
        fic = wk.ficta(work)
        if fic:
            print(f"EDITORIAL ACCIDENTALS ({len(fic)})")
            for line in fic:
                print("  " + line)
        return 1 if problems else 0
    if a.cmd == "assemble":
        work = wk.read_work(a.work)
        text = wk.assemble(work, keep_ficta=a.ficta == "keep")
        compiled = compile_text(text)
        a.out.write_text(text + "\n", encoding="utf-8")
        mei_path = a.out.with_name(a.out.name.removesuffix(".txt").removesuffix(".t2m") + ".mei")
        mei_path.write_text(compiled.mei, encoding="utf-8")
        voices = len(compiled.variants[0].voices)
        print(f"wrote {a.out} and {mei_path}: {compiled.n_measures} bars, {voices} voices, "
              f"{len(compiled.events)} notes, ficta {a.ficta}")
        for w in compiled.warnings:
            print(f"warning: {w}")
        return 1 if compiled.warnings else 0
    if a.cmd == "transpose":
        out = wk.transpose(wk.read_work(a.work), a.interval, a.down, a.signature)
        a.out.write_text(wk.write_work(out), encoding="utf-8")
        print(f"wrote {a.out}")
        return 0
    if a.cmd == "compare":
        from music21 import interval as m21interval  # noqa: PLC0415

        iv = None
        if a.transpose:
            iv = m21interval.Interval(a.transpose)
            if a.down:
                iv = iv.reverse()  # type: ignore[no-untyped-call]
        mine = cmp.mei_of(a.mine, keep_ficta=a.ficta == "keep")
        ref = a.ref.read_text(encoding="utf-8")
        print("\n".join(cmp.compare(mine, ref, iv, Fraction(a.bar))))
        return 0
    return 2


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
