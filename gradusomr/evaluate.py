"""End to end on held-out pieces, scored the way the omr skill's blind test was.

    python -m gradusomr.evaluate --ckpt <run>/best.pt --source seils [--limit 6] [--variants 1]
    python -m gradusomr.evaluate --ckpt <run>/best.pt --source seils --figures 1 --out scratch/eval-fig
    python -m gradusomr.evaluate --ckpt <run>/best.pt --source mozart_test --piano --out scratch/eval-piano

Per piece and variant: engrave it (untransposed, so the reference compares
directly), save the PAGES as images, and from there on use only what a real
scan would give: Gradus's layout detection on the pixels, Lector, the
decoder. The work file then goes through Gradus's own `check` (structure,
carried accidentals) and `compare` against the source MEI -- the
"exact N of M notes" figure of the skill's track record. A piece whose work
file does not compile counts 0 exact of all its reference notes.

Lector's reading is kept per piece (tokens.json), so a decoder change can be
scored again without the GPU: `--from-tokens` reuses it.

`--figures P` gives that share of the pieces a figured bass under (or over)
the lowest staff, drawn as for training (`corpus/figures.py`). The figures
are scored against the engraving's own labels, bar by bar in systems whose
bars the layout found as printed: a column is right when its whole text is
(`6/4`, `#`), matched in order within the bar (`matched`), and placed when it
also stands where it is printed in its note (`placed`: `{5/3 _ 6/4}` puts the
6/4 two thirds in). `inner` counts the columns printed inside a note, not on
it, and `inner_placed` those read there.

`--piano` reads grand staves (`infer --piano`) and scores every note of the
whole score against the source (`notematch`: measures aligned in order, a
note right by its offset in the bar and MIDI pitch, `exact` also by its
length) -- Gradus's `compare` pairs voices, which a piano reading splits
otherwise than the edition does. `matched` / `ref_notes` is the recall,
`matched` / `read_notes` the precision.
"""
from __future__ import annotations

import argparse
import json
import random
import re
from fractions import Fraction
from pathlib import Path

import cv2
import torch

from gradusomr import layout_fit, notematch
from gradusomr.decode import Event, SystemRead, figure_places, parse_tokens, work_file
from gradusomr.infer import PIANO_READ_WIDTH, READ_WIDTH, load_model, piano_text, transcribe
from gradusomr.paths import corpus_dir
from gradusomr.render.engrave import engrave, load_mei

TOTAL_RE = re.compile(r"TOTAL: reference (\d+) notes; exact (\d+)")


def tolerate_tuplet_rests() -> None:
    """music21's MEI import beams a tuplet's members and fails when the last one
    is a rest -- which text2music writes for a triplet ending in a rest. Beams
    do not matter to `compare`; let such a tuplet through unbeamed."""
    import music21.mei.base as m21mei  # noqa: PLC0415

    orig = m21mei.beamTogether
    if getattr(orig, "_tolerant", False):
        return

    def beam_together(things):  # type: ignore[no-untyped-def]
        try:
            return orig(things)
        except AttributeError:
            return things

    beam_together._tolerant = True  # type: ignore[attr-defined]
    m21mei.beamTogether = beam_together


def placed_figures(events: list[Event]) -> list[str]:
    """A bar's figure columns in order, each with its place in its note: '6/4@2/3'."""
    return [f"{f}@{r}" for e in events for r, f in figure_places(e.figs)]


def bar_figures(cells: list[list[str] | None]) -> list[list[str] | None]:
    """A staff's cells (one bar each) -> each bar's placed figure columns in order."""
    out: list[list[str] | None] = []
    for cell in cells:
        if cell is None:
            out.append(None)
            continue
        bars = parse_tokens(list(cell))
        out.append([f for b in bars for f in placed_figures(b.events)])
    return out


def read_figures(staff_tokens: list[str]) -> list[list[str]]:
    return [placed_figures(b.events) for b in parse_tokens(staff_tokens)]


def _text(f: str) -> str:
    return f.split("@", 1)[0]


def _inner(fs: list[str]) -> list[str]:
    """The columns standing inside their note, not on it (none known in a gold saved without places)."""
    return [f for f in fs if "@" in f and not f.endswith("@0")]


def _lcs(a: list[str], b: list[str]) -> int:
    row = [0] * (len(b) + 1)
    for x in a:
        prev = 0
        for j, y in enumerate(b, 1):
            cur = row[j]
            row[j] = prev + 1 if x == y else max(row[j], row[j - 1])
            prev = cur
    return row[-1]


FIGURE_COUNTS = ("gold", "read", "matched", "placed", "inner", "inner_placed")


def score_figures(gold: list[list[list[str] | None]], blocks: list[SystemRead]) -> dict[str, int]:
    """Figure columns of the lowest staff, over systems whose bar count was read
    as printed: gold, read, matched by text and placed by text and place (in
    order per bar), inner (gold columns inside a note) and inner_placed. A gold
    saved without places (an older tokens.json) is matched by text."""
    c = dict.fromkeys(FIGURE_COUNTS, 0)
    for gsys, block in zip(gold, blocks):
        if not block.staves:
            continue
        mine = read_figures(block.staves[-1])
        if len(mine) != len(gsys):
            continue
        for gb, rb in zip(gsys, mine):
            if gb is None:
                continue
            c["gold"] += len(gb)
            c["read"] += len(rb)
            c["matched"] += _lcs([_text(f) for f in gb], [_text(f) for f in rb])
            c["placed"] += _lcs(gb, rb)
            c["inner"] += len(_inner(gb))
            c["inner_placed"] += _lcs(_inner(gb), _inner(rb))
    return c


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ckpt", type=Path, required=True)
    ap.add_argument("--source", default="seils")
    ap.add_argument("--match", default="", help="only files whose path contains this")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--variants", type=int, default=1)
    ap.add_argument("--device", default="cuda", help="cpu leaves the GPU to a training run")
    ap.add_argument("--any-barlines", action="store_true",
                    help="allow dashed barlines / Mensurstriche (Gradus layout misses dashed ones)")
    ap.add_argument("--out", type=Path, default=Path("scratch/eval"))
    ap.add_argument("--space-px", type=float, default=20.0,
                    help="raster scale of the pages: px per staff space (20 ~ a 300-dpi scan)")
    ap.add_argument("--from-tokens", action="store_true", help="reuse each piece's saved reading (no GPU)")
    ap.add_argument("--figures", type=float, default=0.0, help="share of pieces engraved with a figured bass")
    ap.add_argument("--piano", action="store_true", help="piano scores: grand staves, scored note by note")
    a = ap.parse_args(argv)

    from gradusomr.omr import compare as cmp  # noqa: PLC0415
    from gradusomr.omr import layout as lay  # noqa: PLC0415
    from gradusomr.omr import work as wk  # noqa: PLC0415

    tolerate_tuplet_rests()
    device = torch.device(a.device)
    model, vocab = (None, None) if a.from_tokens else load_model(a.ckpt, device)
    suffixes = (".mei", ".krn", ".mxl", ".xml", ".musicxml") if a.piano else (".mei", ".krn")
    files = sorted(p for p in (corpus_dir() / a.source).rglob("*") if p.suffix in suffixes and a.match in str(p))
    if a.limit:
        files = files[: a.limit]
    def one(src: Path, mei: str, v: int) -> dict:
        tag = f"{src.stem}-v{v}"
        out = a.out / tag
        saved = out / "tokens.json"
        ref_text = mei if a.piano else src.read_text(encoding="utf-8")
        if a.from_tokens and saved.exists():
            d = json.loads(saved.read_text(encoding="utf-8"))
            blocks = [SystemRead(b["first_bar"], b["staves"]) for b in d["blocks"]]
            layout = json.loads((out / "layout.json").read_text(encoding="utf-8"))
            gold_bars, info, rereads = d["gold_bars"], d["info"], d["rereads"]
            gold_figs = d.get("gold_figs", [])
        else:
            (out / "pages").mkdir(parents=True, exist_ok=True)
            rng = random.Random(f"eval#{src.name}#{v}")
            pages, variant, meta = engrave(src, rng, mei, max_pages=50, transpose="",
                                           barlines=None if a.any_barlines else "single", space_px=a.space_px,
                                           figures=0.0 if a.piano else a.figures, piano=a.piano)
            paths = []
            gold_bars = []
            gold_figs = []
            for k, (img, page, _) in enumerate(pages, 1):
                p = out / "pages" / f"page{k:02d}.png"
                cv2.imwrite(str(p), img)
                paths.append(p)
                gold_bars += [len(s.measures) for s in page.systems]
                gold_figs += [bar_figures(s.tokens[-1]) for s in page.systems]
            log: list[str] = []
            if a.piano:              # as `infer` reads: staves fitted to the grand staff's pattern
                layout = layout_fit.render(lay, paths, out, None, 2, 1, log)
            else:                    # Gradus's own grouping, as every SEILS figure so far
                layout = lay.render(paths, out, None, None, lay.DPI, 1)
            blocks = transcribe(out, model, vocab, device, log, PIANO_READ_WIDTH if a.piano else READ_WIDTH,
                                hands=2 if a.piano else 0)
            info = {"font": variant.options["font"], "face": variant.text_face,
                    "clefs": meta.get("clefs"), "barlines": meta.get("barlines", "single"),
                    "figured": bool(meta.get("figures"))}
            rereads = sum(not x.startswith("ties ") for x in log)
            saved.write_text(json.dumps({"blocks": [{"first_bar": b.first_bar, "staves": b.staves} for b in blocks],
                                         "gold_bars": gold_bars, "gold_figs": gold_figs, "info": info,
                                         "rereads": rereads}),
                             encoding="utf-8")
        got_bars = [s["bars"] for s in layout["systems"]]
        warn: list[str] = []
        text = piano_text(blocks, src.stem, warn) if a.piano else work_file(blocks, None, src.stem, warn)
        wpath = out / "work.txt"
        wpath.write_text(text, encoding="utf-8", newline="\n")
        (out / "decode-warnings.txt").write_text("\n".join(warn), encoding="utf-8")
        res = {"piece": src.stem, "variant": v, **info, "layout_ok": got_bars == gold_bars,
               "systems": len(got_bars), "rereads": rereads, "decode_warnings": len(warn),
               "ref_notes": 0 if a.piano else sum(len(evs) for _, evs in cmp.parts(ref_text, None)), "exact": 0}
        if a.piano:
            res["matched"] = res["read_notes"] = 0
        if got_bars != gold_bars:
            res["bars_gold"], res["bars_layout"] = gold_bars, got_bars
        if any(c for s in gold_figs for c in s if c):
            res["figures"] = score_figures(gold_figs, blocks) if len(got_bars) == len(gold_bars) else \
                {**dict.fromkeys(FIGURE_COUNTS, 0), "gold": sum(len(c) for s in gold_figs for c in s if c),
                 "inner": sum(len(_inner(c)) for s in gold_figs for c in s if c)}
        try:
            work = wk.read_work(wpath)
            res["structure_problems"] = len(wk.check_structure(work, [(s["first_bar"], s["bars"]) for s in layout["systems"]]))
            res["carry_problems"] = len(wk.check_carry(work))
            mine = cmp.mei_of(wpath, keep_ficta=False)
            if a.piano:
                sc = notematch.score(mine, ref_text)
                (out / "compare.json").write_text(json.dumps(sc), encoding="utf-8")
                res.update(ref_notes=sc["ref"], exact=sc["exact"], matched=sc["matched"], read_notes=sc["mine"])
                return res
            report = cmp.compare(mine, ref_text, None, Fraction(4))
            (out / "compare.txt").write_text("\n".join(report), encoding="utf-8")
            m = next((TOTAL_RE.search(line) for line in report if TOTAL_RE.search(line)), None)
            if m:
                res["ref_notes"], res["exact"] = int(m.group(1)), int(m.group(2))
        except Exception as e:  # noqa: BLE001 - a broken transcription is a result too
            res["error"] = f"{type(e).__name__}: {e}"[:300]
            if a.piano:                  # still count the reference notes it missed
                res["ref_notes"] = sum(len(m) for m in notematch.measures(ref_text))
        return res

    results = []
    for src in files:
        try:
            mei = load_mei(src)
        except Exception as e:  # noqa: BLE001
            print(f"{src.stem}: cannot load ({e})", flush=True)
            continue
        for v in range(a.variants):
            try:
                res = one(src, mei, v)
            except Exception as e:  # noqa: BLE001 - one piece failing must not end the evaluation
                res = {"piece": src.stem, "variant": v, "layout_ok": False, "error": f"{type(e).__name__}: {e}"[:300]}
            results.append(res)
            print(json.dumps(res, ensure_ascii=False), flush=True)
    ref = sum(r.get("ref_notes", 0) for r in results)
    ex = sum(r.get("exact", 0) for r in results)
    ok = [r for r in results if "error" not in r]
    summary = {"pieces": len(results), "ref_notes": ref, "exact": ex, "exact_pct": round(100 * ex / max(1, ref), 2),
               "layout_ok": sum(r["layout_ok"] for r in results), "errors": len(results) - len(ok),
               "exact_pct_compiled": round(100 * sum(r["exact"] for r in ok) / max(1, sum(r["ref_notes"] for r in ok)), 2)}
    if a.piano:
        m, rd = sum(r.get("matched", 0) for r in results), sum(r.get("read_notes", 0) for r in results)
        summary.update(matched=m, read_notes=rd, recall_pct=round(100 * m / max(1, ref), 2),
                       precision_pct=round(100 * m / max(1, rd), 2))
    figs = [r["figures"] for r in results if "figures" in r]
    if figs:
        g, rd, m, pl, inn, ip = (sum(f.get(k, 0) for f in figs) for k in FIGURE_COUNTS)
        summary["figures"] = {"pieces": len(figs), "gold": g, "read": rd, "matched": m,
                              "recall_pct": round(100 * m / max(1, g), 2), "precision_pct": round(100 * m / max(1, rd), 2),
                              "placed": pl, "placed_pct": round(100 * pl / max(1, g), 2),
                              "inner": inn, "inner_placed": ip, "inner_pct": round(100 * ip / max(1, inn), 2)}
    print("SUMMARY " + json.dumps(summary))
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "summary.json").write_text(json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=1),
                                        encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
