"""Figured bass: printed figures -> tokens -> text2music braces."""
from __future__ import annotations

import random
import re
from fractions import Fraction

import pytest

from gradusomr.decode import SystemRead, figure_grid, figure_places, figure_text, parse_tokens, work_file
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


AMARILLI = """<?xml version="1.0" encoding="UTF-8"?><mei xmlns="http://www.music-encoding.org/ns/mei" meiversion="5.0">
<meiHead><fileDesc><titleStmt><title>t</title></titleStmt><pubStmt/></fileDesc></meiHead><music><body><mdiv><score>
<scoreDef meter.count="4" meter.unit="2" key.sig="1f"><staffGrp>
<staffDef n="1" lines="5" clef.shape="G" clef.line="2" clef.dis="8" clef.dis.place="below"/>
<staffDef n="2" lines="5" clef.shape="F" clef.line="4"/></staffGrp></scoreDef><section>
<measure n="1" right="end"><staff n="1"><layer n="1">
<rest dur="8"/><beam><note pname="a" oct="3" dur="8"/><note pname="a" oct="3" dur="8"/><note pname="a" oct="3" dur="8"/></beam>
<note pname="b" oct="3" dur="2" dots="1"/><beam><note pname="a" oct="3" dur="8"/><note pname="g" oct="3" dur="8"/></beam>
<note pname="a" oct="3" dur="4"/><note pname="f" oct="3" dur="4"/></layer></staff>
<staff n="2"><layer n="1"><note xml:id="F1" pname="f" oct="3" dur="2" dots="1"/><note pname="f" oct="3" dur="4"/>
<note pname="f" oct="3" dur="2" dots="1"/><note xml:id="A" pname="a" oct="2" dur="4"/></layer></staff>
<harm xml:id="h1" staff="2" startid="#F1" place="below"><fb><f>5</f><f>3</f></fb></harm>
<harm xml:id="h2" staff="2" tstamp="2" place="below"><fb><f>6</f><f>4</f></fb></harm>
<harm xml:id="h3" staff="2" tstamp="4" place="below"><fb><f>5</f><f>3</f></fb></harm>
<harm xml:id="h4" staff="2" startid="#A" place="below"><fb><f>6</f></fb></harm>
</measure></section></score></mdiv></body></music></mei>"""


def test_a_figure_inside_a_held_note_is_labelled_at_its_place() -> None:
    # Schein, Diletti pastorali no. 1, bar 1: a 6/4 two quarters into the first
    # held F (under the tenor's B-flat), a 5/3 two quarters into the second
    pytest.importorskip("verovio")
    from gradusomr.render.engrave import random_variant, render_pages
    from gradusomr.render.svglabels import parse_page

    variant = random_variant(random.Random(3))
    variant.options.update({"font": "Leipzig", "breaks": "none"})
    svgs, idx = render_pages(AMARILLI, variant, 1)
    assert idx.harm_at == {"h1": 0, "h2": 2, "h3": 6, "h4": 7}        # quarters; tstamp in the half-note unit
    tenor, bass = (parse_page(svgs[0], idx).systems[0].tokens[k][0] for k in range(2))
    assert tenor is not None and bass is not None
    assert bass[bass.index("n.6"):] == ["n.6", "d.2", "dot", "fb", "f.5", "f./", "f.3", "fb._", "fb", "f.6", "f./", "f.4",
                                        "n.6", "d.4",
                                        "n.6", "d.2", "dot", "fb._", "fb._", "fb", "f.5", "f./", "f.3",
                                        "n.1", "d.4", "fb", "f.6", "bar.end"]
    assert bass_line(work_file([SystemRead(1, [tenor, bass])], ["Tenor", "Bassus"])) == \
        "Bassus: f3/2.{5/3 _ 6/4} f3/4 f3/2.{_ _ 5/3} a2/4{6} ||"


def test_the_timeline_reads_tuplets_chords_and_grace_notes() -> None:
    from lxml import etree

    from gradusomr.render.svglabels import timeline

    mei = """<mei xmlns="http://www.music-encoding.org/ns/mei"><music><body><mdiv><score>
<scoreDef meter.count="3" meter.unit="4"/><section><measure xml:id="m1"><staff n="1"><layer n="1">
<graceGrp><note xml:id="g" dur="8"/></graceGrp><tuplet num="3" numbase="2"><note xml:id="t1" dur="8"/>
<note xml:id="t2" dur="8"/><note xml:id="t3" dur="8"/></tuplet><chord xml:id="c" dur="4" dots="1"><note xml:id="c1"/></chord>
<rest xml:id="r" dur="8"/></layer></staff><harm xml:id="h" tstamp="2.5"/><harm xml:id="hs" startid="#c"/></measure>
<scoreDef meter.unit="2"/><measure xml:id="m2"><staff n="1"><layer n="1"><choice><sic><note dur="2"/></sic></choice>
<note xml:id="lost" dur="2"/></layer></staff><harm xml:id="h2" tstamp="2"/></measure></section></score></mdiv></body></music></mei>"""
    tl = timeline(etree.fromstring(mei.encode()))
    assert (tl.onset["g"], tl.length["g"]) == (0, 0)
    assert [tl.onset[i] for i in ("t1", "t2", "t3", "c", "c1", "r")] == [0, Fraction(1, 3), Fraction(2, 3), 1, 1, Fraction(5, 2)]
    assert tl.length["c"] == Fraction(3, 2)
    assert tl.harm_at == {"h": Fraction(3, 2), "hs": 1, "h2": 2}       # a tstamp in the meter's unit: quarter, then half
    assert "lost" not in tl.onset                                        # after a value not read, no times


def test_figure_places_and_their_fewest_grid() -> None:
    assert figure_places(["5/3", "_", "6/4"]) == [(0, "5/3"), (Fraction(2, 3), "6/4")]
    assert figure_grid([(Fraction(2, 3), "5/3")]) == ["_", "_", "5/3"]
    assert figure_grid(figure_places(["7", "_", "6", "_"])) == ["7", "6"]
    assert figure_grid(figure_places(["7", "_"])) == ["7"] and figure_grid(figure_places(["_", "_"])) == []


def test_a_place_without_a_figure_reads_as_text2music_writes_it() -> None:
    soprano = "clef.G2 key.0 time.4/4 n.4 d.1 bar".split()
    bass = ("clef.F4 key.0 time.4/4 n.2 d.2 dot fb f.5 f./ f.3 fb._ fb f.6 f./ f.4 "
            "n.2 d.4 fb._ fb._ fb._ bar").split()                     # empty places alone write nothing
    assert bass_line(work_file([SystemRead(1, [soprano, bass])], ["Cantus", "Bassus"])) == \
        "Bassus: b2/2.{5/3 _ 6/4} b2/4 |"
    # a column with nothing readable keeps its place: the 6 after it stays halfway
    bars = parse_tokens("clef.F4 key.0 time.4/4 n.2 d.1 fb f.1 f.2 f.3 fb f.6 n.2 d.1 fb._ fb f.7 fb._ "
                        "n.2 d.1 fb._ fb._ fb f.7 fb._ bar".split())
    assert [e.figs for e in bars[0].events if e.kind == "note"] == [["_", "6"], ["_", "7", "_"], ["_", "7"]]


def test_an_accidental_over_a_note_takes_its_empty_first_place() -> None:
    soprano = "clef.G2 key.0 time.4/4 n.4 d.1 bar n.4 d.1 bar n.4 d.1 bar".split()
    bass = ("clef.F4 key.0 time.4/4 fic.s n.2 d.2 dot fb._ fb._ fb f.6 n.1 d.4 fb f.6 bar "
            "n.2 d.1 fb f.6 bar n.2 d.1 fb f.4 bar").split()
    assert bass_line(work_file([SystemRead(1, [soprano, bass])], ["Cantus", "Bassus"])) == \
        "Bassus: b2/2.{# _ 6} a2/4{6} | b2/1{6} | b2{4} |"


def test_figures_are_scored_by_text_and_by_place() -> None:
    from gradusomr.evaluate import bar_figures, score_figures

    gold_cells = ["n.6 d.2 dot fb f.5 f./ f.3 fb._ fb f.6 f./ f.4 n.6 d.4 n.6 d.2 dot fb._ fb._ fb f.5 f./ f.3 bar".split()]
    gold = [bar_figures(gold_cells)]
    assert gold == [[["5/3@0", "6/4@2/3", "5/3@2/3"]]]
    read = "clef.F4 key.1f time.4/2 n.6 d.2 dot fb f.5 f./ f.3 fb f.6 f./ f.4 n.6 d.4 n.6 d.2 dot fb._ fb._ fb f.5 f./ f.3 bar"
    sc = score_figures(gold, [SystemRead(1, [read.split()])])
    # all three read; the 6/4 halfway instead of two thirds in
    assert sc == {"gold": 3, "read": 3, "matched": 3, "placed": 2, "inner": 2, "inner_placed": 1}


def test_gradus_compiles_a_figure_inside_a_held_note() -> None:
    if not (gradus_server() / "scripts" / "omr" / "work.py").exists():
        pytest.skip("needs the Gradus checkout (scripts.omr.work, text2music)")
    from gradusomr.paths import use_gradus

    use_gradus()
    from app.music import text2music
    from scripts.omr import work as wk

    if not hasattr(text2music, "_FIGURE_GAP"):
        pytest.skip("needs text2music 0.19.0 (Gradus feat/figures-in-time; set GRADUS_SERVER)")
    soprano = "clef.G2 key.1f time.4/2 n.4 d.1 dot n.3 d.2 bar".split()
    bass = "clef.F4 key.1f time.4/2 n.6 d.2 dot fb f.5 f./ f.3 fb._ fb f.6 f./ f.4 n.6 d.4 n.6 d.2 dot fb._ fb._ fb f.5 f./ f.3 n.1 d.4 bar".split()
    text = work_file([SystemRead(1, [soprano, bass])], ["Cantus", "Bassus"])
    w = wk.parse_work(text)
    assert wk.check_structure(w, []) == [] and wk.check_carry(w) == []
    mei = str(getattr(text2music.compile_text(wk.assemble(wk.parse_work(text))), "mei", ""))
    assert mei.count("<harm ") == 3


def test_a_held_note_gets_figures_where_another_voice_moves() -> None:
    from gradusomr.corpus import figures as fig

    st = fig.Style("below", False, "plus", 0.0, 0.5, 0.0, inner=1.0)
    rng = random.Random(1)
    seen = set()
    for _ in range(200):
        ts = fig.inner_times(rng, st, Fraction(4), Fraction(3), {Fraction(4), Fraction(5), Fraction(6), Fraction(13, 2),
                                                                 Fraction(14, 3), Fraction(7)})
        assert ts and all(4 < t < 7 and (t - 4).denominator <= 2 for t in ts)     # inside, on an eighth grid
        seen.update(ts)
    assert seen == {Fraction(5), Fraction(6), Fraction(13, 2)}
    assert fig.inner_times(rng, st, Fraction(0), Fraction(1, 2), {Fraction(1, 4)}) == []   # too short to hold one


def test_synth_scores_figure_inside_held_notes() -> None:
    from lxml import etree

    from gradusomr.corpus.synth import synth_mei
    from gradusomr.render.svglabels import MEI, timeline

    inner = 0
    for k in range(20000, 20010):
        root = etree.fromstring(synth_mei(k, figures=1.0).encode())
        tl = timeline(root)
        low = str(max(int(sd.get("n")) for sd in root.iter(f"{MEI}staffDef")))
        for m in root.iter(f"{MEI}measure"):
            notes = [e.get("{http://www.w3.org/XML/1998/namespace}id") for s in m.findall(f"{MEI}staff")
                     if s.get("n") == low for e in s.iter(f"{MEI}note", f"{MEI}chord")]
            for h in m.findall(f"{MEI}harm"):
                t = tl.harm_at[h.get("{http://www.w3.org/XML/1998/namespace}id")]
                held = [i for i in notes if i in tl.length and tl.onset[i] <= t < tl.onset[i] + tl.length[i]]
                if held and (t - tl.onset[held[0]]) / tl.length[held[0]] not in (0, Fraction(1, 2)):
                    inner += 1                       # neither on its note nor halfway, as pairs stand
    assert inner > 0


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
