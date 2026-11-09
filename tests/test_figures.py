"""Figured bass: printed figures -> tokens -> text2music braces."""
from __future__ import annotations

import random
import re

import pytest

from gradusomr.decode import SystemRead, figure_text, parse_tokens, work_file
from gradusomr.paths import gradus_server
from gradusomr.vocab import FIGURES, Vocab, extend, fixed_tokens


def bass_line(text: str) -> str:
    return next(line for line in text.splitlines() if line.startswith("Bassus:"))


def test_a_column_reads_as_text2music_writes_it() -> None:
    assert figure_text([["6"], ["4"]]) == "6/4"
    assert figure_text([["s", "6"]]) == "#6"
    assert figure_text([["6", "s"]]) == "#6"              # an accidental printed after its number
    assert figure_text([["6", "+"]]) == "6+"              # a plus, or the stroke through a raised 6
    assert figure_text([["f"]]) == "b"                    # a flat third
    assert figure_text([["+"]]) == "#"                    # a plus alone: a raised third
    assert figure_text([["1", "0"]]) == "10"
    assert figure_text([["1", "2", "3"], ["4"]]) == "4"   # no figure has three digits: that row is dropped
    assert figure_text([[]]) is None


def test_figures_stand_after_their_note_in_succession_and_on_a_hold() -> None:
    soprano = "clef.G2 key.0 time.4/4 n.4 d.1 bar n.4 d.1 bar".split()
    bass = ("clef.F4 key.0 time.4/4 n.2 d.2 fb f.6 f./ f.4 fb f.5 f./ f.3 n.0 ch n.4 d.4 fb f.n n.1 d.4 tie bar "
            "n.1 d.2 fb f.4 n.-1 d.2 fb f.s f.6 bar").split()
    bars = parse_tokens(bass)
    assert [e.figs for e in bars[0].events if e.kind == "note"] == [["6/4", "5/3"], ["n"], []]
    text = work_file([SystemRead(1, [soprano, bass])], ["Cantus", "Bassus"])
    assert bass_line(text) == "Bassus: b2/2{6/4 5/3} [g2 d3]/4{n} a2 | -/2{4} f2{#6} |"


def test_a_figure_under_a_rest_is_dropped_with_a_warning() -> None:
    bass = "clef.F4 key.0 time.4/4 r d.2 fb f.6 n.2 d.2 fb f.7 bar".split()
    warn: list[str] = []
    text = work_file([SystemRead(1, [bass])], ["Bassus"], warnings=warn)
    assert bass_line(text) == "Bassus: r/2 b2{7} |"
    assert any("figures 6 under a rest, dropped" in w for w in warn)


def test_gradus_compiles_the_figures_and_its_checks_find_nothing() -> None:
    if not (gradus_server() / "scripts" / "omr" / "work.py").exists():
        pytest.skip("needs the Gradus checkout (scripts.omr.work, text2music)")
    from gradusomr.paths import use_gradus

    use_gradus()
    from app.music.text2music import compile_text
    from scripts.omr import work as wk

    soprano = "clef.G2 key.0 time.4/4 n.4 d.2 ly c.l c.a ly.| n.3 d.2 ly c.l c.a ly.| bar".split()
    bass = "clef.F4 key.0 time.4/4 n.2 d.2 ly c.l c.o ly.| fb f.7 fb f.6 n.1 d.2 ly c.l c.o ly.| fb f.s bar".split()
    text = work_file([SystemRead(1, [soprano, bass])], ["Cantus", "Bassus"])
    w = wk.parse_work(text)
    assert wk.check_structure(w, []) == [] and wk.check_carry(w) == []
    mei = str(getattr(compile_text(wk.assemble(wk.parse_work(text))), "mei", ""))
    assert mei.count("<harm ") == 3 and "<f>7</f>" in mei and "<f>6</f>" in mei


def test_a_new_run_keeps_every_old_token_id_and_adds_the_figures() -> None:
    old = Vocab([t for t in fixed_tokens() if t not in FIGURES] + ["time.3/2", "c.a"])
    new = extend(old)
    assert new.tokens[: len(old.tokens)] == old.tokens
    assert set(FIGURES) <= set(new.tokens[len(old.tokens):])


def test_a_checkpoint_with_fewer_tokens_grows_into_the_model() -> None:
    torch = pytest.importorskip("torch")
    from gradusomr.model.lector import Lector, LectorConfig
    from gradusomr.train import load_grown

    small = dict(d_model=32, heads=2, enc_layers=1, dec_layers=1, ff=64, cnn=(8, 8, 8, 8, 8))
    old = Lector(LectorConfig(vocab_size=20, **small), 5)
    new = Lector(LectorConfig(vocab_size=26, **small), 5)
    grown = load_grown(new, old.state_dict())
    assert "tok.weight" in grown
    assert torch.equal(new.tok.weight[:20], old.tok.weight) and new.out.weight is new.tok.weight


def test_the_window_follows_the_model_s_height() -> None:
    np = pytest.importorskip("numpy")
    from gradusomr.infer import window_image

    img = np.full((600, 900), 255, dtype=np.uint8)
    staff = {"top": 200.0, "bottom": 256.0, "space": 14.0, "x0": 50.0, "x1": 850.0}
    spans = [(50.0, 450.0), (450.0, 850.0)]
    assert window_image(img, staff, spans, 0, 1, 192).shape[0] == 192          # lector-v1/v2
    assert window_image(img, staff, spans, 0, 1, 224).shape[0] == 224          # from v3


def test_synth_scores_are_unchanged_without_figures_and_figured_on_the_lowest_staff() -> None:
    from gradusomr.corpus.synth import synth_mei

    assert synth_mei(5) == synth_mei(5, figures=0.0) and "<harm" not in synth_mei(5)
    figured = synth_mei(5, figures=1.0)
    staves = figured.count("<staffDef ")
    assert set(re.findall(r'<harm [^>]*staff="(\d+)"', figured)) == {str(staves)}


def test_printed_figures_are_labelled_glyph_by_glyph_after_their_note() -> None:
    pytest.importorskip("verovio")
    from gradusomr.render.engrave import render_pages, random_variant
    from gradusomr.render.svglabels import parse_page

    def f(*rows: str) -> str:
        return "<fb>" + "".join(f"<f>{r}</f>" for r in rows) + "</fb>"

    mei = f'''<?xml version="1.0" encoding="UTF-8"?><mei xmlns="http://www.music-encoding.org/ns/mei" meiversion="5.0">
<meiHead><fileDesc><titleStmt><title>t</title></titleStmt><pubStmt/></fileDesc></meiHead><music><body><mdiv><score>
<scoreDef meter.count="4" meter.unit="4" key.sig="0"><staffGrp><staffDef n="1" lines="5" clef.shape="F" clef.line="4"/>
</staffGrp></scoreDef><section><measure n="1" right="end"><staff n="1"><layer n="1">
<note xml:id="a" pname="c" oct="3" dur="2"/><note xml:id="b" pname="d" oct="3" dur="4"/><note xml:id="c" pname="b" oct="2" dur="4"/>
</layer></staff>
<harm xml:id="h1" staff="1" startid="#a" place="below">{f("6", "4")}</harm>
<harm xml:id="h2" staff="1" tstamp="2" place="below">{f("5", "3")}</harm>
<harm xml:id="h3" staff="1" startid="#b" place="below">{f("&#x266F;6")}</harm>
<harm xml:id="h4" staff="1" startid="#c" place="below">{f("&#xEA5C;", "4+")}</harm>
</measure></section></score></mdiv></body></music></mei>'''
    variant = random_variant(random.Random(3))
    variant.options.update({"font": "Leipzig", "breaks": "none"})
    svgs, idx = render_pages(mei, variant, 1)
    cell = parse_page(svgs[0], idx).systems[0].tokens[0][0]
    assert cell is not None
    # on an F4 clef c3 is n.3, d3 n.4, b2 n.2; the slashed 6 (figbass6Raised) is a raised 6
    assert cell[cell.index("n.3"):] == ["n.3", "d.2", "fb", "f.6", "f./", "f.4", "fb", "f.5", "f./", "f.3",
                                        "n.4", "d.4", "fb", "f.s", "f.6",
                                        "n.2", "d.4", "fb", "f.6", "f.+", "f./", "f.4", "f.+", "bar.end"]


def test_on_a_continuo_part_an_accidental_over_a_note_is_a_figure_not_ficta() -> None:
    soprano = "clef.G2 key.0 time.4/4 n.4 d.1 bar n.4 d.1 bar n.4 d.1 bar".split()
    # Knüpfer (A-R): a sharp printed over the continuo read as ficta, alone or beside the figure
    bass = ("clef.F4 key.0 time.4/4 n.2 d.2 fb f.6 fic.s n.1 d.2 bar "
            "n.2 d.2 fb f.4 fic.s n.1 d.2 fb f.s bar fic.n n.3 d.2 fb f.6 n.1 d.2 fb f.7 bar").split()
    warn: list[str] = []
    text = work_file([SystemRead(1, [soprano, bass])], ["Cantus", "Bassus"], warnings=warn)
    assert bass_line(text) == "Bassus: b2/2{6} a2{#} | b2{4} a2{#} | c3{n 6} a2{7} |"
    assert "Bassus: a continuo part, 3 accidental(s) over notes read as figures, not ficta" in warn


def test_ficta_stays_ficta_on_a_part_without_figures() -> None:
    bass = "clef.F4 key.0 time.4/4 fic.s n.1 d.1 bar n.2 d.1 bar n.2 d.1 bar".split()
    assert bass_line(work_file([SystemRead(1, [bass])], ["Bassus"])) == "Bassus: a(#)2/1 | b2 | b2 |"


def test_a_reading_that_stops_at_a_final_barline_inside_its_window_stopped_early() -> None:
    from gradusomr.infer import Job, stopped_early

    job = Job(0, 0, 0, 5, None)
    job.tokens = "n.4 d.1 bar n.4 d.1 bar n.4 d.1 bar.end".split()
    assert stopped_early(job)                              # 3 bars of 6, ended at `bar.end`
    job.tokens = "n.4 d.1 bar n.4 d.1 bar n.4 d.1 bar".split()
    assert not stopped_early(job)                          # a missed barline is something else
    job.b = 2
    job.tokens = "n.4 d.1 bar n.4 d.1 bar n.4 d.1 bar.end".split()
    assert not stopped_early(job)                          # the piece ends with the window
