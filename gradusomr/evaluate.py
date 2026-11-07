"""End to end on held-out pieces, scored the way the omr skill's blind test was.

    python -m gradusomr.evaluate --ckpt <run>/best.pt --source seils [--limit 6] [--variants 1]

Per piece and variant: engrave it (untransposed, so the reference compares
directly), save the PAGES as images, and from there on use only what a real
scan would give: Gradus's layout detection on the pixels, Lector, the
decoder. The work file then goes through Gradus's own `check` (structure,
carried accidentals) and `compare` against the source MEI -- the
"exact N of M notes" figure of the skill's track record.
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

from gradusomr.decode import work_file
from gradusomr.infer import load_model, transcribe
from gradusomr.paths import corpus_dir, use_gradus
from gradusomr.render.engrave import engrave, load_mei

TOTAL_RE = re.compile(r"TOTAL: reference (\d+) notes; exact (\d+)")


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
    a = ap.parse_args(argv)

    use_gradus()
    from scripts.omr import compare as cmp  # noqa: PLC0415
    from scripts.omr import layout as lay  # noqa: PLC0415
    from scripts.omr import work as wk  # noqa: PLC0415

    device = torch.device(a.device)
    model, vocab = load_model(a.ckpt, device)
    files = sorted(p for p in (corpus_dir() / a.source).rglob("*") if p.suffix in (".mei", ".krn") and a.match in str(p))
    if a.limit:
        files = files[: a.limit]
    def one(src: Path, mei: str, v: int) -> dict:
        tag = f"{src.stem}-v{v}"
        out = a.out / tag
        (out / "pages").mkdir(parents=True, exist_ok=True)
        rng = random.Random(f"eval#{src.name}#{v}")
        pages, variant, meta = engrave(src, rng, mei, max_pages=50, transpose="",
                                       barlines=None if a.any_barlines else "single")
        paths = []
        gold_bars = []
        for k, (img, page, _) in enumerate(pages, 1):
            p = out / "pages" / f"page{k:02d}.png"
            cv2.imwrite(str(p), img)
            paths.append(p)
            gold_bars += [len(s.measures) for s in page.systems]
        layout = lay.render(paths, out, None, None, lay.DPI, 1)
        got_bars = [s["bars"] for s in layout["systems"]]
        log: list[str] = []
        blocks = transcribe(out, model, vocab, device, log)
        warn: list[str] = []
        text = work_file(blocks, None, src.stem, warn)
        wpath = out / "work.txt"
        wpath.write_text(text, encoding="utf-8", newline="\n")
        res = {"piece": src.stem, "variant": v, "font": variant.options["font"], "face": variant.text_face,
               "clefs": meta.get("clefs"), "barlines": meta.get("barlines", "single"),
               "layout_ok": got_bars == gold_bars, "systems": len(got_bars), "rereads": len(log)}
        try:
            work = wk.read_work(wpath)
            res["structure_problems"] = len(wk.check_structure(work, [(s["first_bar"], s["bars"]) for s in layout["systems"]]))
            res["carry_problems"] = len(wk.check_carry(work))
            mine = cmp.mei_of(wpath, keep_ficta=False)
            report = cmp.compare(mine, src.read_text(encoding="utf-8"), None, Fraction(4))
            (out / "compare.txt").write_text("\n".join(report), encoding="utf-8")
            m = next((TOTAL_RE.search(line) for line in report if TOTAL_RE.search(line)), None)
            if m:
                res["ref_notes"], res["exact"] = int(m.group(1)), int(m.group(2))
        except Exception as e:  # noqa: BLE001 - a broken transcription is a result too
            res["error"] = f"{type(e).__name__}: {e}"[:300]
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
    summary = {"pieces": len(results), "ref_notes": ref, "exact": ex, "exact_pct": round(100 * ex / max(1, ref), 2),
               "layout_ok": sum(r["layout_ok"] for r in results), "errors": sum("error" in r for r in results)}
    print("SUMMARY " + json.dumps(summary))
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "summary.json").write_text(json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=1),
                                        encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
