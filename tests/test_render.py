"""Rendering + labelling round trip: what verovio prints is what the labels say."""
from __future__ import annotations

import random

from gradusomr.corpus.synth import synth_mei
from gradusomr.decode import SystemRead, parse_tokens
from gradusomr.render.engrave import mutate, random_variant, render_pages
from gradusomr.render.svglabels import parse_page
from gradusomr.vocab import fixed_tokens


def test_synth_scores_label_completely() -> None:
    fixed = set(fixed_tokens())
    for seed in range(4):
        rng = random.Random(seed)
        v = random_variant(rng)
        m, _, _ = mutate(synth_mei(seed), rng, v.transpose)
        svgs, idx = render_pages(m, v, max_pages=1)
        page = parse_page(svgs[0], idx)
        assert page.systems
        for sy in page.systems:
            assert all(len(row) == len(sy.measures) for row in sy.tokens)
            for row in sy.tokens:
                for cell in row:
                    assert cell is not None, "a synthetic score should be fully sayable"
                    assert cell[-1].startswith("bar")
                    for t in cell:
                        assert t in fixed or t.startswith(("time.", "c."))


def test_bar_sums_of_gold_labels_fill_the_meter() -> None:
    rng = random.Random(11)
    v = random_variant(rng)
    m, _, _ = mutate(synth_mei(11), rng, "")
    svgs, idx = render_pages(m, v, max_pages=1)
    sy = parse_page(svgs[0], idx).systems[0]
    sums = set()
    for row in sy.tokens:
        for cell in row:
            for bar in parse_tokens(cell or []):
                if not bar.whole_rest:
                    sums.add(bar.quarters)
    assert len(sums) == 1, sums
    assert SystemRead(1, [[]]).first_bar == 1
