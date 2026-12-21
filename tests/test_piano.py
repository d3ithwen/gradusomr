"""Piano (v4): voices on one staff, the grand-staff work file, the training mix."""
from __future__ import annotations

import random

import pytest

from gradusomr.decode import SystemRead, parse_tokens, piano_work_file


def piano(rh: list[str], lh: list[str], warn: list[str] | None = None) -> dict[str, str]:
    text = piano_work_file([SystemRead(1, [rh, lh])], "t", warn if warn is not None else [])
    lines = {}
    for line in text.splitlines():
        name, sep, rest = line.partition(": ")
        if sep:
            lines[name] = rest
    return lines


def test_lay_starts_the_next_voice_and_sp_is_its_silence() -> None:
    bar = parse_tokens(["n.9", "d.2", "lay", "sp", "d.4", "n.4", "d.4", "o.8vb", "bar"])[0]
    assert [[e.kind for e in ly] for ly in bar.layers] == [["note"], ["space", "note"]]
    assert bar.layers[1][1].ottava == -1


def test_two_voices_on_the_treble_staff_are_rh_and_rh2() -> None:
    rh = "clef.G2 key.0 time.C n.9 d.2 n.8 d.2 lay sp d.4 n.4 d.4 n.3 d.2 bar".split()
    lh = "clef.F4 key.0 time.C n.2 ch n.4 d.1 bar".split()
    out = piano(rh, lh)
    assert out["staves"] == "piano" and out["clefs"] == "G2 F4"
    assert out["RH"] == "g5/2 f5 |"
    assert out["RH2"] == "r/4 b4 a4/2 |"            # the invisible space is a rest text2music hides
    assert out["LH"] == "[b2 d3]/1 |"


def test_a_note_under_an_8va_line_sounds_an_octave_higher() -> None:
    rh = "clef.G2 key.0 time.C n.8 d.2 o.8va n.8 d.2 bar".split()
    lh = "clef.F4 key.0 time.C r.bar bar".split()
    assert piano(rh, lh)["RH"] == "f6/2 f5 |"


def test_a_printed_accidental_holds_in_every_voice_of_its_staff() -> None:
    rh = ("clef.G2 key.0 time.C acc.s n.1 d.2 n.4 d.2 lay sp d.4 n.1 d.4 n.0 d.2 bar "
          "n.1 d.1 lay n.-1 d.1 bar").split()
    lh = "clef.F4 key.0 time.C r.bar bar r.bar bar".split()
    out = piano(rh, lh)
    assert out["RH"] == "f#4/2 b4 | f4/1 |"
    assert out["RH2"] == "r/4 f#4 e4/2 | d4/1 |"     # the sharp in voice 1 holds for voice 2's f


def test_a_courtesy_sign_read_after_the_bar_changes_the_next_bar() -> None:
    rh = "clef.G2 key.1s time.C n.1 d.1 key.2s bar n.-1 d.1 bar".split()
    lh = "clef.F4 key.1s time.C r.bar key.2s bar r.bar bar".split()   # after a whole-bar rest too
    out = piano(rh, lh)
    assert out["RH"] == "f4/1 | signature:2s d4 |"
    assert out["LH"] == "r/1 | signature:2s r/1 |"
    rh = "clef.G2 key.0 time.C n.1 d.1 bar n.1 d.1 bar".split()
    lh = "clef.F4 key.0 time.C n.2 d.1 clef.G2 bar n.2 d.1 bar".split()
    assert piano(rh, lh)["LH"] == "b2/1 | clef:G2 g4 |"


def test_64ths_become_32nds_and_the_bar_still_fills() -> None:
    rh = "clef.G2 key.0 time.2/4 n.1 d.4 n.2 d.16 dot n.3 d.64 n.4 d.64 n.5 d.8 bar".split()
    lh = "clef.F4 key.0 time.2/4 n.2 d.2 bar".split()
    warn: list[str] = []
    out = piano(rh, lh, warn)
    assert out["meter"] == "2/4"
    assert out["RH"] == "f4/4 g4/16 a4/32 b4 c5/8 |"   # the dotted 16th gives the time
    assert any("64th" in w for w in warn)


def test_a_tie_into_a_repeat_writes_the_note_again() -> None:
    rh = "clef.G2 key.0 time.C n.1 d.1 tie bar bar.rptstart n.1 d.1 bar.rptend".split()
    lh = "clef.F4 key.0 time.C r.bar bar bar.rptstart r.bar bar.rptend".split()
    out = piano(rh, lh)
    assert out["RH"] == "f4/1 | |: f4 :|"
    assert out["LH"] == "r/1 | |: r/1 :|"


def test_ctc_reads_the_first_voice_and_one_head_per_chord() -> None:
    pytest.importorskip("numpy")
    from gradusomr.data.dataset import ctc_target

    toks = "clef.G2 n.2 ch n.4 d.4 r d.4 lay n.0 d.2 bar n.3 d.4 sp d.4 bar".split()
    assert ctc_target(toks) == ["clef.G2", "n.2", "r", "bar", "n.3", "bar"]


def test_the_mix_gives_named_sources_their_share_and_the_rest_by_size() -> None:
    np = pytest.importorskip("numpy")
    from gradusomr.data.dataset import SystemRec, mix_weights

    def rec(piece: str) -> SystemRec:
        z = np.zeros((1, 4))
        return SystemRec(0, 0, 0, (1, 1), 1.0, z, z, [], piece)

    systems = [rec("piano/1"), rec("piano/2")] + [rec(f"synth/{k}") for k in range(6)] + [rec("jrp/a"), rec("jrp/b")]
    assert mix_weights(systems, {}) is None
    w = mix_weights(systems, {"piano": 0.5})
    assert w is not None and sum(w) == pytest.approx(1.0)
    assert sum(w[:2]) == pytest.approx(0.5)
    assert sum(w[2:8]) == pytest.approx(0.375) and sum(w[8:]) == pytest.approx(0.125)


def test_gold_labels_of_a_generated_score_read_back_to_its_notes() -> None:
    """The oracle round trip: what the reader should print -> work file ->
    text2music -> the same notes as the source, scored note by note."""
    pytest.importorskip("verovio")
    from pathlib import Path

    from gradusomr import notematch
    from gradusomr.corpus.piano import piano_mei
    from gradusomr.render.engrave import engrave

    from text2music import compile_text
    from gradusomr.omr import work as wk

    mei = piano_mei(3)
    pages, _, _ = engrave(Path("piano:3"), random.Random(3), mei, max_pages=50, transpose="", piano=True)
    blocks, bar = [], 1
    for _, page, _ in pages:
        for s in page.systems:
            staves = [[t for c in row for t in (c if c is not None else ["r.bar", "bar"])] for row in s.tokens]
            blocks.append(SystemRead(bar, staves))
            bar += len(s.measures)
    text = piano_work_file(blocks, "piano3", [])
    w = wk.parse_work(text)
    assert wk.check_structure(w) == []
    sc = notematch.score(compile_text(wk.assemble(w)).mei, mei)
    assert sc["ref"] > 50 and sc["exact"] >= 0.9 * sc["ref"] and sc["matched"] <= sc["mine"]


def test_a_voice_never_sounding_is_left_out_and_clef_changes_can_be() -> None:
    rh = "clef.G2 key.0 time.C n.4 d.1 lay sp d.1 bar n.4 d.1 bar".split()
    lh = "clef.F4 key.0 time.C n.2 d.1 clef.G2 bar n.2 d.1 bar".split()
    warn: list[str] = []
    out = piano(rh, lh, warn)
    assert "RH2" not in out and any("RH2" in w and "left out" in w for w in warn)
    assert out["LH"] == "b2/1 | clef:G2 g4 |"
    text = piano_work_file([SystemRead(1, [rh, lh])], "t", [], clef_changes=False)
    assert "LH: b2/1 | g4 |" in text            # the same pitches, drawn in the header's clef


def test_a_staff_joined_by_a_beam_is_still_found() -> None:
    np = pytest.importorskip("numpy")
    from gradusomr.layout_fit import find_staves
    from gradusomr.omr import layout as lay

    ink = np.zeros((500, 1000), dtype=bool)
    for top in (100, 320):
        for k in range(5):
            ink[top + 20 * k, 50:950] = True
    ink[200:203, 100:600] = True                    # a flat beam half a space under the first staff
    assert len(lay.find_staves(ink)[0]) == 1        # Gradus refuses six lines
    staves, notes = find_staves(lay, ink)
    assert [(s.top, s.bottom) for s in staves] == [(100, 180), (320, 400)]
    assert any("taken" in n for n in notes)


def test_a_bar_short_by_a_32nd_gets_a_32nd_rest_and_the_time_sign_breaks_a_tie() -> None:
    rh = "clef.G2 key.0 time.2/4 n.1 d.4 n.2 d.8 n.3 d.16 n.4 d.32 bar".split()
    lh = "clef.F4 key.0 time.2/4 n.2 d.2 bar".split()
    out = piano(rh, lh)
    assert out["meter"] == "2/4"                      # one voice-bar each way: the sign decides
    assert out["RH"] == "f4/4 g4/8 a4/16 b4/32 r/32 |" and out["LH"] == "b2/2 |"


def test_a_triplet_read_short_is_cut_back_to_what_rests_can_fill() -> None:
    # two triplet 16ths and a plain 32nd: dropping only the overflow would leave
    # 1/24 of a quarter, which no text2music rest says (the bar would end early)
    rh = "clef.G2 key.0 time.2/4 n.1 d.4 n.2 d.16 tup3 n.3 d.16 tup3 n.4 d.32 n.5 d.16 n.6 d.16 n.7 d.16 bar".split()
    lh = "clef.F4 key.0 time.2/4 n.2 d.2 bar".split()
    assert piano(rh, lh)["RH"] == "f4/4 g4/16t a4 b4/32 c5/16 r/16t r/32 |"


# --- a song: voices over a piano (collection.py SONG) ------------------------------------
def _lines(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        name, sep, rest = line.partition(": ")
        if line.startswith("> "):
            out.setdefault(">", line[2:])
        elif sep and name not in out:
            out[name] = rest
    return out


def test_a_song_writes_its_voice_with_lyrics_over_the_piano_s_hands() -> None:
    from text2music import compile_text

    from gradusomr.decode import song_work_file
    from gradusomr.omr import work as wk

    voice = "clef.G2 key.0 time.3/4 r.bar bar n.4 d.2 ly c.Ma ly.- n.3 d.4 ly c.lì ly.| bar".split()
    rh = "clef.G2 key.0 time.3/4 n.9 d.2 dot lay sp d.4 n.4 d.4 n.4 d.4 bar n.8 d.2 dot bar".split()
    lh = "clef.F4 key.0 time.3/4 n.2 d.2 dot lay n.-2 d.2 dot bar n.2 d.2 dot bar".split()
    warn: list[str] = []
    text = song_work_file([SystemRead(1, [voice, rh, lh])], ["Canto"], "Malìa", warn)
    out = _lines(text)
    assert out["staves"] == "voices" and out["clefs"] == "G2 G2 G2 F4 F4" and out["meter"] == "3/4"
    assert out["Canto"] == "r/2. | b4/2 a4/4 |" and out[">"] == "Ma- lì"
    assert out["RH"] == "g5/2. | f5 |" and out["RH2"] == "r/4 b4 b4 | r/2. |"
    assert out["LH"] == "b2/2. | b2 |" and out["LH2"] == "e2/2. | r/2. |"
    model = compile_text(wk.assemble(wk.parse_work(text)))
    assert [(v.label, v.staff, v.layer) for v in model.variants[0].voices] == [
        ("Canto", 1, 1), ("RH", 2, 1), ("RH2", 2, 2), ("LH", 3, 1), ("LH2", 3, 2)]
    assert '<label>Piano</label>' in model.mei


def test_a_song_s_bars_and_meter_are_those_of_all_its_staves() -> None:
    from gradusomr.decode import song_work_file

    # the right hand reads a barline too many: joined where the voice and the left hand have none
    voice = "clef.G2 key.0 time.C n.4 d.1 bar n.4 d.1 bar".split()
    rh = "clef.G2 key.0 time.C n.9 d.2 bar n.9 d.2 bar n.9 d.1 bar".split()
    lh = "clef.F4 key.0 time.C n.2 d.1 bar n.2 d.1 bar".split()
    warn: list[str] = []
    out = _lines(song_work_file([SystemRead(1, [voice, rh, lh])], ["Canto"], "t", warn))
    assert out["RH"] == "g5/2 g5 | g5/1 |"
    assert any("RH has 3 bars, others 2" in w for w in warn)
    # a time sign: said once, by the voice, never again by the piano
    voice = "clef.G2 key.0 time.C n.4 d.1 bar time.3/4 n.4 d.2 dot bar".split()
    rh = "clef.G2 key.0 time.C n.9 d.1 bar time.3/4 n.9 d.2 dot bar".split()
    lh = "clef.F4 key.0 time.C n.2 d.1 bar time.3/4 n.2 d.2 dot bar".split()
    text = song_work_file([SystemRead(1, [voice, rh, lh])], ["Canto"], "t", [])
    assert text.count("meter:3/4") == 1 and "Canto: b4/1 | meter:3/4 b4/2. |" in text


def test_a_piano_alone_is_a_braced_staff_of_its_hands() -> None:
    from text2music import compile_text

    from gradusomr.decode import song_work_file
    from gradusomr.omr import work as wk

    rh = "clef.G2 key.1s time.C n.9 d.1 bar".split()
    lh = "clef.F4 key.1s time.C n.2 d.1 bar".split()
    text = song_work_file([SystemRead(1, [rh, lh])], [], "prelude", [])
    out = _lines(text)
    assert (out["clefs"], out["signature"], out["RH"], out["LH"]) == ("G2 F4", "1s", "g5/1 |", "b2/1 |")
    model = compile_text(wk.assemble(wk.parse_work(text)))
    assert [(v.staff, v.layer) for v in model.variants[0].voices] == [(1, 1), (2, 1)]


# --- a bar read too long: its rest, not its last notes ----------------------------------
def test_an_off_beat_figure_read_with_a_quarter_rest_keeps_its_closing_chord() -> None:
    # Tosti, Malìa: r8 [chord]4 [chord]4 [chord]8 under the melody, its rest read a
    # quarter -- the bar half a quarter long, its closing chord was cut
    rh = "clef.G2 key.0 time.3/4 r d.4 n.4 ch n.6 d.4 n.4 ch n.6 d.4 n.4 ch n.6 d.8 bar".split()
    lh = "clef.F4 key.0 time.3/4 n.2 d.2 dot bar".split()
    warn: list[str] = []
    out = piano(rh, lh, warn)
    assert out["RH"] == "r/8 [b4 d5]/4 [b4 d5] [b4 d5]/8 |"
    assert warn == ["system 1: RH bar 1 read 7/2 quarters for 3: a rest read too long shortened"]


def test_a_whole_bar_rest_among_a_voice_s_notes_is_left_out() -> None:
    # Tosti, Lamento d'amore b. 78: a dotted quarter chord, "r.bar", the bar's last chords
    rh = "clef.G2 key.0 time.3/4 n.4 d.4 dot r.bar n.3 d.8 n.2 d.4 bar".split()
    lh = "clef.F4 key.0 time.3/4 n.2 d.2 dot bar".split()
    assert piano(rh, lh)["RH"] == "b4/4. a4/8 g4/4 |"


def test_naturals_then_the_new_key_are_one_signature() -> None:
    # Tosti, L'ultima canzone: four sharps cancelled by naturals, then two sharps
    from gradusomr.decode import work_file

    staff = "clef.G2 key.4s time.C n.4 d.1 bar key.0 key.2s n.4 d.1 bar".split()
    text = work_file([SystemRead(1, [staff, staff])], ["A", "B"], "t", [])
    line = next(x for x in text.splitlines() if x.startswith("A:"))
    assert "signature:2s" in line and "signature:0" not in line
