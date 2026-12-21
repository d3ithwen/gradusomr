"""Train the Lector staff reader on rendered shards.

    python -m gradusomr.train --run lector-v1 --shards v1 [--steps 200000]
    python -m gradusomr.train --run lector-v1 --resume          # continue a run
    python -m gradusomr.train --run lector-v4 --shards v3 p1 mozart --init <v3>/best.pt         --vocab <v3>/vocab.json --mix piano=0.45 mozart=0.2           # a share of the windows per source

The run folder (`<data>/runs/<run>/`) holds the vocabulary, the compact
indices, `metrics.jsonl`, `last.pt` and `best.pt` (lowest music SER on the
fixed validation windows).

Metrics, all on greedy decoding of whole windows: SER = token edit distance /
reference length over every token; music SER over the non-lyric tokens;
lyric CER over the lyric characters; exact = windows read without one error.
With several sources, music SER is also given per source (`groups`), so a
run that learns a new kind of staff can be watched for forgetting the old.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import time
from dataclasses import asdict
from functools import partial
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from rapidfuzz.distance import Levenshtein
from torch.utils.data import DataLoader

from gradusomr.data.dataset import (
    CTC_PREFIX,
    HEIGHT,
    WindowDataset,
    WindowSampler,
    build_index,
    collate,
    count_tokens,
    fixed_windows,
    group_of,
    make_vocab,
    mix_weights,
    read_records,
)
from gradusomr.model.lector import Lector, LectorConfig
from gradusomr.paths import runs_dir, shards_dir
from gradusomr.vocab import Vocab, extend


def prepare(run: Path, shards: list[str], vocab_from: Path | None = None) -> None:
    dirs = [shards_dir() / s for s in shards]
    if not (run / "vocab.json").exists() and vocab_from:
        # token ids kept across runs, new tokens added: the fixed ones, and the letters
        # and time signs the new shards print (v5 had no w, ü, ò or 3/4)
        old = Vocab.load(vocab_from)
        vocab = extend(old, count_tokens(read_records(dirs, "train")))
        vocab.save(run / "vocab.json")
        print(f"vocab: {len(old)} tokens grown to {len(vocab)}: {' '.join(vocab.tokens[len(old):])}")
    if not (run / "vocab.json").exists():
        vocab = make_vocab(dirs)
        vocab.save(run / "vocab.json")
        print(f"vocab: {len(vocab)} tokens")
    vocab = Vocab.load(run / "vocab.json")
    for split in ("train", "val"):
        p = run / f"{split}.idx"
        if not p.exists():
            n = build_index(dirs, split, vocab, p)
            print(f"{split}: {n} systems")


def load_grown(model: Lector, state: dict, old: list[str] | None = None, new: list[str] | None = None) -> list[str]:
    """Load a checkpoint whose vocabulary is a prefix of the model's: the token
    embedding and output rows it has are copied, the new tokens' rows keep their
    fresh initialisation (the output layer shares the embedding's weights, so
    both get the same rows) -- or, with the two vocabularies (`old`, `new`), start
    from the row of `time.?` or `c.?`, what the old reader wrote for such a sign.
    The CTC head's last row is its blank: it stays the last (v6 is the first to
    add time signs, which that head reads). Returns the tensors that grew."""
    own = model.state_dict()
    grown = []
    for k, v in state.items():
        if k in own and own[k].shape != v.shape:
            if own[k].shape[1:] != v.shape[1:] or own[k].shape[0] < v.shape[0]:
                raise ValueError(f"{k}: {tuple(v.shape)} does not fit {tuple(own[k].shape)}")
            rows = own[k].clone()
            rows[: v.shape[0]] = v
            if k.startswith("ctc_head."):
                rows[v.shape[0] - 1:] = own[k][v.shape[0] - 1:]
                rows[-1] = v[-1]
            elif old and new and len(old) == v.shape[0]:
                for i in range(len(old), len(new)):
                    like = {"time": "time.?", "c": "c.?"}.get(new[i].split(".")[0])
                    if like in old:
                        rows[i] = v[old.index(like)] + 0.1 * own[k][i]
            state = {**state, k: rows}
            grown.append(k)
    model.load_state_dict(state)
    return grown


def ctc_map(vocab: Vocab) -> tuple[list[int], dict[int, int]]:
    ids = [i for i, t in enumerate(vocab.tokens) if t.startswith(CTC_PREFIX)]
    return ids, {v: k for k, v in enumerate(ids)}


def split_lyrics(toks: list[str]) -> tuple[list[str], list[str]]:
    music, chars = [], []
    for t in toks:
        (chars if t.startswith("c.") else music).append(t)
    return music, chars


def evaluate(model: Lector, ds: WindowDataset, windows: list, device: torch.device, bs: int = 24) -> dict:
    model.eval()
    v = ds.vocab
    err = ref = merr = mref = cerr = cref = exact = 0
    samples = []
    per: dict[str, list[int]] = {}            # source -> [music errors, music reference]
    order = list(range(len(windows)))
    with torch.no_grad(), torch.autocast("cuda", dtype=torch.float16):
        for k in range(0, len(order), bs):
            items = [ds.get(windows[i]) for i in order[k:k + bs]]
            b = collate(items, v.pad)
            out = model.greedy(b["images"].to(device), b["widths"].to(device), v.bos, v.eos)
            for it, row in zip(items, out.tolist()):
                hyp = v.decode(row)
                gold = v.decode(it["tokens"])
                e = Levenshtein.distance(hyp, gold)
                err += e
                ref += len(gold)
                hm, hc = split_lyrics(hyp)
                gm, gc = split_lyrics(gold)
                merr += Levenshtein.distance(hm, gm)
                mref += len(gm)
                cerr += Levenshtein.distance(hc, gc)
                cref += len(gc)
                exact += e == 0
                g = per.setdefault(group_of(ds.systems[it["window"].sys].piece), [0, 0])
                g[0] += Levenshtein.distance(hm, gm)
                g[1] += len(gm)
                if len(samples) < 3 and e:
                    samples.append({"gold": " ".join(gold[:60]), "hyp": " ".join(hyp[:60])})
    model.train()
    out = {"ser": err / max(1, ref), "music_ser": merr / max(1, mref), "lyric_cer": cerr / max(1, cref),
           "exact": exact / max(1, len(windows)), "samples": samples}
    if len(per) > 1:
        out["groups"] = {g: round(e / max(1, r), 4) for g, (e, r) in sorted(per.items())}
    return out


def parse_mix(items: list[str]) -> dict[str, float]:
    """['piano=0.45', 'mozart=0.2'] -> {'piano': 0.45, 'mozart': 0.2}"""
    out = {}
    for it in items:
        g, _, w = it.partition("=")
        out[g] = float(w)
    if sum(out.values()) > 1.0 + 1e-9:
        raise SystemExit(f"--mix shares add up to {sum(out.values())}, more than 1")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True)
    ap.add_argument("--shards", nargs="+", default=["v1"])
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--init", help="start from this checkpoint's weights (new optimizer)")
    ap.add_argument("--vocab", type=Path, help="reuse this vocab.json (needed with --init)")
    ap.add_argument("--steps", type=int, default=200_000)
    ap.add_argument("--lr", type=float, default=4e-4)
    ap.add_argument("--warmup", type=int, default=3000)
    ap.add_argument("--budget", type=int, default=192 * 28000, help="pixels per batch")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--ctc", type=float, default=0.2)
    ap.add_argument("--smoothing", type=float, default=0.05)
    ap.add_argument("--eval-every", type=int, default=3000)
    ap.add_argument("--eval-windows", type=int, default=600)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--mix", nargs="*", default=[],
                    help="share of the windows per source, e.g. piano=0.45 mozart=0.2 (the rest share what is left)")
    a = ap.parse_args(argv)
    mix = parse_mix(a.mix)

    run = runs_dir() / a.run
    run.mkdir(parents=True, exist_ok=True)
    prepare(run, a.shards, a.vocab)
    torch.manual_seed(a.seed)
    random.seed(a.seed)
    device = torch.device("cuda")
    torch.backends.cudnn.benchmark = False      # window shapes vary: benchmarking every shape stalls training

    train_ds = WindowDataset(run / "train.idx", train=True)
    val_ds = WindowDataset(run / "val.idx", train=False)
    vocab = train_ds.vocab
    ctc_ids, ctc_index = ctc_map(vocab)
    lut = torch.full((len(vocab),), -1, dtype=torch.long)
    for vid, cid in ctc_index.items():
        lut[vid] = cid
    lut = lut.to(device)

    cfg = LectorConfig(vocab_size=len(vocab), height=HEIGHT)
    model = Lector(cfg, len(ctc_ids)).to(device)
    print(f"params: {sum(p.numel() for p in model.parameters()) / 1e6:.1f}M; train systems {len(train_ds)}, val {len(val_ds)}")
    decay = [p for n, p in model.named_parameters() if p.ndim >= 2 and "emb" not in n]
    other = [p for n, p in model.named_parameters() if not (p.ndim >= 2 and "emb" not in n)]
    opt = torch.optim.AdamW([{"params": decay, "weight_decay": 0.02}, {"params": other, "weight_decay": 0.0}],
                            lr=a.lr, betas=(0.9, 0.98), eps=1e-8)
    scaler = torch.amp.GradScaler("cuda")
    step, best = 0, float("inf")
    if a.resume and (run / "last.pt").exists():
        ck = torch.load(run / "last.pt", map_location=device, weights_only=False)
        model.load_state_dict(ck["model"])
        opt.load_state_dict(ck["opt"])
        scaler.load_state_dict(ck["scaler"])
        step, best = ck["step"], ck.get("best", best)
        print(f"resumed at step {step}")
    elif a.init:
        ck = torch.load(a.init, map_location=device, weights_only=False)
        grown = load_grown(model, ck["model"], ck.get("vocab"), vocab.tokens)
        print(f"initialized from {a.init}" + (f" ({', '.join(grown)} grown to {len(vocab)} tokens)" if grown else ""))

    def lr_at(s: int) -> float:
        if s < a.warmup:
            return a.lr * (s + 1) / a.warmup
        p = (s - a.warmup) / max(1, a.steps - a.warmup)
        return a.lr * (0.02 + 0.98 * 0.5 * (1 + math.cos(math.pi * min(1.0, p))))

    val_windows = fixed_windows(val_ds.systems, a.eval_windows, seed=7,
                                weights=mix_weights(val_ds.systems.pieces, mix)) if len(val_ds.systems) else []
    (run / "config.json").write_text(json.dumps({"args": vars(a), "model": asdict(cfg)}, indent=1, default=str), encoding="utf-8")
    log = open(run / "metrics.jsonl", "a", encoding="utf-8")
    model.train()
    epoch = step // 1000
    t0, seen, tok_seen = time.time(), 0, 0
    run_loss = run_ctc = 0.0
    # one endless sampler and one set of workers for the whole run (re-spawning
    # Windows workers costs a while per epoch)
    weights = mix_weights(train_ds.systems.pieces, mix)
    if weights:
        share: dict[str, float] = {}
        for p, w in zip(train_ds.systems.pieces, weights):
            share[group_of(p)] = share.get(group_of(p), 0.0) + w
        print("mix: " + ", ".join(f"{g} {v:.0%}" for g, v in sorted(share.items())))
    sampler = WindowSampler(train_ds.systems, a.budget, epoch_windows=20000, seed=a.seed, endless=True, epoch=epoch,
                            weights=weights)
    dl = DataLoader(train_ds, batch_sampler=None, sampler=sampler, batch_size=None,
                    collate_fn=partial(collate, pad=vocab.pad), num_workers=a.workers,
                    persistent_workers=False, prefetch_factor=4 if a.workers else None, pin_memory=True)
    while step < a.steps:
        for b in dl:
            for g in opt.param_groups:
                g["lr"] = lr_at(step)
            imgs = b["images"].to(device, non_blocking=True)
            widths = b["widths"].to(device)
            toks = b["tokens"].to(device)
            with torch.autocast("cuda", dtype=torch.float16):
                logits, ctc_logits, col_mask = model(imgs, widths, toks)
                ce = F.cross_entropy(logits.float().reshape(-1, logits.shape[-1]), toks[:, 1:].reshape(-1),
                                     ignore_index=vocab.pad, label_smoothing=a.smoothing)
            loss = ce
            if a.ctc > 0:
                lp = F.log_softmax(ctc_logits.float(), -1).transpose(0, 1)       # T, B, C
                in_lens = (~col_mask).sum(1)
                tgt = lut[b["ctc"].to(device)]
                ctc = F.ctc_loss(lp, tgt, in_lens, b["ctc_lens"].to(device), blank=model.ctc_blank,
                                 reduction="mean", zero_infinity=True)
                loss = loss + a.ctc * ctc
                run_ctc += float(ctc.detach())
            opt.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(opt)
            scaler.update()
            step += 1
            seen += imgs.shape[0]
            tok_seen += int((toks != vocab.pad).sum())
            run_loss += float(ce.detach())
            if step % 200 == 0:
                dt = time.time() - t0
                rec = {"step": step, "ce": run_loss / 200, "ctc": run_ctc / 200, "lr": lr_at(step),
                       "win_per_s": seen / dt, "tok_per_s": tok_seen / dt, "mem_gb": torch.cuda.max_memory_allocated() / 1e9}
                print(json.dumps({k: (round(v, 4) if isinstance(v, float) else v) for k, v in rec.items()}), flush=True)
                log.write(json.dumps(rec) + "\n")
                log.flush()
                t0, seen, tok_seen, run_loss, run_ctc = time.time(), 0, 0, 0.0, 0.0
            if val_windows and (step % a.eval_every == 0 or step == a.steps):
                m = evaluate(model, val_ds, val_windows, device)
                m["step"] = step
                print("EVAL " + json.dumps(m, ensure_ascii=False), flush=True)
                log.write(json.dumps(m, ensure_ascii=False) + "\n")
                log.flush()
                ck = {"model": model.state_dict(), "opt": opt.state_dict(), "scaler": scaler.state_dict(),
                      "step": step, "best": best, "config": asdict(cfg), "vocab": vocab.tokens,
                      "ctc_ids": ctc_ids}
                if m["music_ser"] < best:
                    best = ck["best"] = m["music_ser"]
                    torch.save(ck, run / "best.pt")
                torch.save(ck, run / "last.pt")
            if step >= a.steps:
                break
        epoch += 1
    return 0


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    raise SystemExit(main())
