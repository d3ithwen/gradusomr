"""Render the corpora into training shards: system images + per-bar labels.

    python -m gradusomr.render.build --name v1 --variants 2 --workers 12
    python -m gradusomr.render.build --name seils_test --sources seils --variants 4 --split test
    python -m gradusomr.render.build --name v3 --sources jrp crim palestrina synth --synth-count 5000 \\
        --synth-offset 6000 --variant-offset 3 --figures 0.7
    python -m gradusomr.render.build --name p1 --sources piano --synth-count 6000
    python -m gradusomr.render.build --name s1 --sources song --synth-count 3000
    python -m gradusomr.render.build --name mozart --sources mozart --variants 8
    python -m gradusomr.render.build --name l1 --sources lieder --variants 4 --max-pages 3
    python -m gradusomr.render.build --name mozart_test --sources mozart_test --variants 2 --split test

Each worker owns one shard (`<shards>/<name>/w<k>.bin` + `.jsonl`): the
system images are PNGs concatenated in the .bin, the .jsonl has one line
per system with its byte range and everything the sampler needs -- the
staves (top/bottom line, x extent, in pixels of the stored image), the bars
(x range), and the tokens of every (staff, bar) cell (null where the
vocabulary cannot say what is printed: such cells are never trained on).

Pieces are split by a hash of their path: 2% validation, the rest train;
SEILS (the Marenzio blind test) and the held-out Mozart movements are only
ever rendered as `--split test`.

Piano sources (`piano`, procedural grand staves made from their number like
`synth`, and the `mozart` sonatas) are engraved as piano scores: clefs as
written, no lyrics, a brace and barlines through the system. `song` is a
procedural voice with words over a grand staff, engraved the same way;
`lieder` are real songs with their own words (`lieder_test` the held-out ones).
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import multiprocessing as mp
import random
import sys
import time
import traceback
from pathlib import Path

import numpy as np
from PIL import Image

from gradusomr.paths import corpus_dir, shards_dir

ABOVE, BELOW, LEFT = 6.0, 10.5, 2.0      # crop margins, in staff spaces (the window reaches 9.7 below; 9.5 to v2)
SUFFIXES = {".krn", ".mei", ".xml", ".musicxml", ".mxl"}
SOURCES = ["jrp", "crim", "palestrina"]
REAL_SONGS = {"lieder", "lieder_test"}
PIANO_SOURCES = {"piano", "song", "mozart", "mozart_test"} | REAL_SONGS


def split_of(rel: str) -> str:
    h = int(hashlib.sha1(rel.encode()).hexdigest()[:8], 16)
    return "val" if h % 50 == 0 else "train"


def list_sources(sources: list[str], synth_count: int = 0, synth_offset: int = 0) -> list[tuple[str, Path]]:
    out = []
    for s in sources:
        if s in ("synth", "piano", "song"):  # procedural scores, made on the fly from their number
            out += [(f"{s}/{k:06d}", Path(f"{s}:{k}")) for k in range(synth_offset, synth_offset + synth_count)]
            continue
        root = corpus_dir() / s
        for p in sorted(root.rglob("*")):
            if p.suffix.lower() in SUFFIXES and p.is_file():
                out.append((f"{s}/{p.relative_to(root).as_posix()}", p))
    return out


def system_records(img: np.ndarray, page, k: float, page_no: int) -> list[tuple[np.ndarray, dict]]:
    """Cut a rendered page into systems; geometry in pixels of the crop."""
    H, W = img.shape
    out = []
    for si, s in enumerate(page.systems):
        sp = float(np.median([st.space for st in s.staves])) * k
        _, ytop = page.to_px(0, s.top, W)
        _, ybot = page.to_px(0, s.bottom, W)
        x_first, _ = page.to_px(min(st.x0 for st in s.staves), 0, W)
        x_last, _ = page.to_px(max(st.x1 for st in s.staves), 0, W)
        y0, y1 = max(0, int(ytop - ABOVE * sp)), min(H, int(ybot + BELOW * sp))
        x0, x1 = max(0, int(x_first - LEFT * sp)), min(W, int(x_last + sp))
        crop = img[y0:y1, x0:x1]
        staves = []
        for st in s.staves:
            ax, ay = page.to_px(st.x0, st.top, W)
            bx, by = page.to_px(st.x1, st.bottom, W)
            staves.append({"top": ay - y0, "bottom": by - y0, "x0": ax - x0, "x1": bx - x0})
        bars = []
        for m in s.measures:
            ax, _ = page.to_px(m.x0, 0, W)
            bx, _ = page.to_px(m.x1, 0, W)
            bars.append([ax - x0, bx - x0])
        rec = {"page": page_no, "sys": si, "space": sp, "staves": staves, "bars": bars,
               "tokens": s.tokens, "labels": s.labels}
        out.append((crop, rec))
    return out


def _work(args: tuple[int, list[tuple[str, str, int]], str, str, int, float]) -> dict:
    from gradusomr.render.engrave import engrave, load_mei  # noqa: PLC0415 - per process

    wid, jobs, out_dir, split_override, max_pages, figures = args
    out = Path(out_dir)
    bin_path, idx_path = out / f"w{wid:02d}.bin", out / f"w{wid:02d}.jsonl"
    stats = {"pieces": 0, "systems": 0, "failed": 0, "cells": 0, "masked": 0}
    with open(bin_path, "ab") as fb, open(idx_path, "a", encoding="utf-8", newline="\n") as fi:
        cache: dict[str, str] = {}
        for rel, path, variant in jobs:
            rng = random.Random(f"{rel}#{variant}")
            try:
                piano = rel.split("/", 1)[0] in PIANO_SOURCES
                real = rel.split("/", 1)[0] in REAL_SONGS
                if path.startswith("synth:"):
                    from gradusomr.corpus.synth import synth_mei  # noqa: PLC0415

                    mei = synth_mei(int(path.split(":", 1)[1]), figures)
                elif path.startswith("piano:"):
                    from gradusomr.corpus.piano import piano_mei  # noqa: PLC0415

                    mei = piano_mei(int(path.split(":", 1)[1]))
                elif path.startswith("song:"):
                    from gradusomr.corpus.piano import song_mei  # noqa: PLC0415

                    mei = song_mei(int(path.split(":", 1)[1]))
                else:
                    mei = cache.get(rel) or load_mei(Path(path))
                cache = {rel: mei}
                pages, var, meta = engrave(Path(path), rng, mei, max_pages, figures=0.0 if piano else figures,
                                           piano=piano, song=real or path.startswith("song:"), real=real)
            except Exception as e:  # noqa: BLE001 - a piece verovio cannot do is skipped
                stats["failed"] += 1
                print(f"[w{wid}] {rel}#{variant}: {type(e).__name__}: {e}", file=sys.stderr)
                continue
            split = split_override or split_of(rel)
            for img, page, k in pages:
                for crop, rec in system_records(img, page, k, 0):
                    buf = io.BytesIO()
                    Image.fromarray(crop).save(buf, format="PNG", compress_level=3)
                    data = buf.getvalue()
                    off = fb.tell()
                    fb.write(data)
                    cells = [c for row in rec["tokens"] for c in row]
                    stats["cells"] += len(cells)
                    stats["masked"] += sum(c is None for c in cells)
                    rec.update({"id": f"{rel}#{variant}/{stats['systems']}", "piece": rel,
                                "variant": variant, "split": split, "offset": off, "length": len(data),
                                "shape": list(crop.shape), "font": var.options["font"],
                                "face": var.text_face, "transpose": var.transpose, "meta": meta})
                    fi.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    stats["systems"] += 1
            stats["pieces"] += 1
            fb.flush()
            fi.flush()
    return stats


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", required=True)
    ap.add_argument("--sources", nargs="+", default=SOURCES)
    ap.add_argument("--variants", type=int, default=1)
    ap.add_argument("--variant-offset", type=int, default=0, help="seed offset (add more variants later)")
    ap.add_argument("--workers", type=int, default=max(1, mp.cpu_count() - 4))
    ap.add_argument("--split", default="", help="force a split (test for SEILS)")
    ap.add_argument("--max-pages", type=int, default=6)
    ap.add_argument("--limit", type=int, default=0, help="first N pieces only (smoke)")
    ap.add_argument("--synth-count", type=int, default=0, help="procedural scores when --sources has synth, piano or song")
    ap.add_argument("--synth-offset", type=int, default=0, help="first synth score number (fresh scores)")
    ap.add_argument("--figures", type=float, default=0.0, help="share of pieces given a figured bass")
    a = ap.parse_args(argv)

    srcs = list_sources(a.sources, a.synth_count, a.synth_offset)
    if a.limit:
        srcs = srcs[: a.limit]
    jobs = [(rel, str(p), a.variant_offset + v) for v in range(a.variants) for rel, p in srcs]
    random.Random(0).shuffle(jobs)
    out = shards_dir() / a.name
    out.mkdir(parents=True, exist_ok=True)
    per = [jobs[k:: a.workers] for k in range(a.workers)]
    base = len(list(out.glob("w*.jsonl")))
    print(f"{len(srcs)} pieces x {a.variants} variants = {len(jobs)} jobs on {a.workers} workers -> {out}")
    t = time.time()
    with mp.Pool(a.workers) as pool:
        totals: dict[str, int] = {}
        for st in pool.imap_unordered(_work, [(base + k, per[k], str(out), a.split, a.max_pages, a.figures)
                                               for k in range(a.workers)]):
            for key, v in st.items():
                totals[key] = totals.get(key, 0) + v
    totals["seconds"] = int(time.time() - t)
    print(json.dumps(totals))
    (out / f"build-{int(t)}.json").write_text(json.dumps({"args": vars(a), **totals}, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc()
        raise
