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
        cells = [c for sy in page.systems for row in sy.tokens for c in row]
        # a synthetic score is sayable, but for a note transposed above the reading
        # window (5 spaces over the staff), whose bar is masked
        assert sum(c is None for c in cells) <= 0.05 * len(cells)
        for sy in page.systems:
            assert all(len(row) == len(sy.measures) for row in sy.tokens)
            for row in sy.tokens:
                for cell in row:
                    if cell is None:
                        continue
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


def test_song_pages_have_words_under_the_voice_only_and_label_completely() -> None:
    from pathlib import Path

    from gradusomr.corpus.lyrics import bank
    from gradusomr.corpus.piano import song_mei
    from gradusomr.render.engrave import engrave

    fixed = set(fixed_tokens())
    words = [0, 0, 0]
    cells = masked = 0
    for seed in range(3):
        pages, _, meta = engrave(Path(f"song:{seed}"), random.Random(seed), song_mei(seed), max_pages=1,
                                 piano=True, song=True)
        assert meta["song"]
        for sy in pages[0][1].systems:
            assert len(sy.tokens) == 3                    # the voice over the two hands
            for k, row in enumerate(sy.tokens):
                for cell in row:
                    cells += 1
                    if cell is None:                      # a note transposed above the reading window
                        masked += 1
                        continue
                    assert all(t in fixed or t.startswith(("time.", "c.")) for t in cell)
                    words[k] += cell.count("ly")
    assert masked <= 0.05 * cells
    assert words[1] == words[2] == 0
    assert words[0] > 0 or not bank()


def test_generated_ties_and_slurs_reach_lower_voices_and_cross_barlines() -> None:
    from lxml import etree

    from gradusomr.corpus.piano import piano_mei, song_mei

    m = "{http://www.music-encoding.org/ns/mei}"
    xid = "{http://www.w3.org/XML/1998/namespace}id"
    seen: set[str] = set()
    for fn in (piano_mei, song_mei):
        for seed in range(12):
            root = etree.fromstring(fn(seed).encode())
            where = {}
            for bi, meas in enumerate(root.iter(f"{m}measure")):
                for layer in meas.iter(f"{m}layer"):
                    for el in layer.iter(f"{m}note", f"{m}chord"):
                        where[el.get(xid)] = (bi, layer.get("n"))
            for kind in ("tie", "slur"):
                for el in root.iter(f"{m}{kind}"):
                    a, z = where[el.get("startid")[1:]], where[el.get("endid")[1:]]
                    seen.add(f"{kind} {'over' if a[0] != z[0] else 'in'} bar")
                    if a[1] != "1":
                        seen.add(f"{kind} in a lower voice")
                    if kind == "tie":                     # a tie joins the same notes
                        s = root.find(f".//*[@{xid}='{el.get('startid')[1:]}']")
                        e = root.find(f".//*[@{xid}='{el.get('endid')[1:]}']")
                        pitches = [sorted((n.get("pname"), n.get("oct")) for n in x.iter(f"{m}note")) for x in (s, e)]
                        assert pitches[0] == pitches[1]
    assert {"tie over bar", "tie in bar", "tie in a lower voice", "slur over bar", "slur in bar",
            "slur in a lower voice"} <= seen


def test_the_old_quarter_rest_is_still_a_quarter_rest() -> None:
    from lxml import etree

    from gradusomr.render.engrave import MEI, old_rests

    mei = ('<mei xmlns="http://www.music-encoding.org/ns/mei" meiversion="5.0"><music><body><mdiv><score>'
           '<scoreDef meter.count="4" meter.unit="4"><staffGrp><staffDef n="1" lines="5" clef.shape="G" '
           'clef.line="2"/></staffGrp></scoreDef><section><measure n="1"><staff n="1"><layer n="1">'
           '<rest dur="4"/><rest dur="8"/><note pname="c" oct="5" dur="8"/><note pname="d" oct="5" dur="2"/>'
           '</layer></staff></measure></section></score></mdiv></body></music></mei>')
    root = etree.fromstring(mei.encode())
    assert old_rests(root) == 1
    assert next(root.iter(f"{MEI}rest")).get("glyph.num") == "U+E4F2"
    v = random_variant(random.Random(5))
    v.options.pop("transpose", None)
    svgs, idx = render_pages(etree.tostring(root, encoding="unicode"), v, max_pages=1)
    assert "E4F2" in svgs[0]                              # drawn in the old form
    cell = parse_page(svgs[0], idx).systems[0].tokens[0][0]
    assert cell is not None and cell[cell.index("r"):cell.index("r") + 2] == ["r", "d.4"]


def test_words_are_laid_whole_and_a_repeated_note_gets_its_own_syllable() -> None:
    from gradusomr.corpus.lyrics import Words, place

    seq = [["Ky", "i"], ["ri", "m"], ["e", "t"], ["e", "i"], ["lei", "m"], ["son", "t"], ["Chri", "i"],
           ["ste", "t"], ["et", "s"]]
    keys = ["c", "c", "d", "e", "e", "d", "f", "g"]
    for seed in range(20):
        rng = random.Random(seed)
        out = place(keys, Words(seq, rng.randrange(len(seq))), rng, rng.uniform(0.4, 0.9), even=seed % 2 == 0)
        assert out[0] is not None                     # the phrase's first note
        for i in range(1, len(keys)):
            if keys[i] == keys[i - 1]:
                assert out[i] is not None             # sung on one syllable it would be one note
        got = [o for o in out if o is not None]
        assert got[0][1] in ("s", "i") and got[-1][1] in ("s", "t")      # whole words only
        for i, o in enumerate(out):
            if o is not None:                         # "a melisma follows" says what comes next
                assert o[2] == (i + 1 < len(out) and out[i + 1] is None)


def test_a_phrase_takes_the_next_words_that_fit() -> None:
    from gradusomr.corpus.lyrics import Words

    ws = Words([["Ky", "i"], ["ri", "m"], ["e", "t"], ["Chri", "i"], ["ste", "t"], ["et", "s"]], 0)
    assert ws.fit(2, 2, 2) == [[("Chri", "i"), ("ste", "t")]]          # Kyrie is too long for two notes
    assert ws.fit(1, 1, 1) == [[("et", "s")]]


def test_a_song_s_voice_never_runs_a_word_over_a_rest_nor_repeats_a_note_silently() -> None:
    from lxml import etree

    from gradusomr.corpus.lyrics import bank
    from gradusomr.corpus.piano import song_mei
    from gradusomr.render.engrave import MEI

    if not bank():
        return
    xid = "{http://www.w3.org/XML/1998/namespace}id"
    for seed in range(6):
        rng = random.Random(seed)
        root = etree.fromstring(mutate(song_mei(seed), rng, "", piano=True, song=True)[0].encode())
        if next(root.iter(f"{MEI}syl"), None) is None:
            continue                                  # an edition without words
        tie_end = {(t.get("endid") or "").lstrip("#") for t in root.iter(f"{MEI}tie")}
        prev, open_word = None, False
        for staff in (s for s in root.iter(f"{MEI}staff") if s.get("n") == "1"):
            for el in staff.iter(f"{MEI}note", f"{MEI}rest", f"{MEI}mRest"):
                if el.tag != f"{MEI}note":
                    assert not open_word
                    prev = None
                    continue
                if el.get(xid) in tie_end or el.get("grace"):
                    continue
                syl = next(el.iter(f"{MEI}syl"), None)
                key = (el.get("pname"), el.get("oct"))
                assert syl is not None or key != prev
                if syl is not None:
                    open_word = syl.get("wordpos") in ("i", "m")
                prev = key
