"""Piano (v4): voices on one staff, the grand-staff work file, the training mix."""
from __future__ import annotations

import random
from fractions import Fraction

import pytest

from gradusomr.collection import load_reads, save_reads
from gradusomr.decode import Bar, Placed, SystemRead, fit_bar, lined_up, parse_tokens, piano_work_file, with_places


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
    pytest.importorskip("torch")
    from gradusomr.data.dataset import mix_weights

    pieces = ["piano/1", "piano/2"] + [f"synth/{k}" for k in range(6)] + ["jrp/a", "jrp/b"]
    assert mix_weights(pieces, {}) is None
    w = mix_weights(pieces, {"piano": 0.5})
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


def test_triplets_without_their_3_are_found_in_a_bar_too_long() -> None:
    from fractions import Fraction

    from gradusomr.decode import Event, Head, bare_triplets

    def notes(*values: str) -> list[Event]:
        return [Event("note", [Head(3)], v) for v in values]

    ideale = notes(*["8"] * 12)                                  # twelve eighths in 4/4: every beat has three
    assert bare_triplets(ideale, Fraction(2)) and all(e.tup for e in ideale)
    last = notes("4", "4", "4", "8", "8", "8")
    assert bare_triplets(last, Fraction(1, 2)) and [e.tup for e in last] == [False] * 3 + [True] * 3
    which = notes(*["8"] * 9)                                    # nine: any of the four beats could have three
    assert not bare_triplets(which, Fraction(1, 2)) and not any(e.tup for e in which)
    assert not bare_triplets(notes("4", "4", "8", "8"), Fraction(1, 2))
    assert not bare_triplets(notes(*["8"] * 6), Fraction(0))     # 3/4, and its length is right
    # two eighths, a chord three times, two, another three times: only so does every triplet repeat its chord
    repeated = [Event("note", [Head(p)], "8") for p in (6, 6, 7, 7, 7, 6, 6, 5, 5, 5)]
    assert bare_triplets(repeated, Fraction(1)) and [e.tup for e in repeated] == [False, False, *[True] * 3] * 2
    # the silence before a second voice is measured (a third of a beat), its notes are read as printed
    begun = [Event("space", [], "8", tup=True), *notes(*["8"] * 11)]
    assert bare_triplets(begun, Fraction(11, 6)) and all(e.tup for e in begun)
    long_short = notes(*["4", "8"] * 4)                          # a quarter and an eighth in each beat of 4/4
    assert bare_triplets(long_short, Fraction(2)) and all(e.tup for e in long_short)
    assert not bare_triplets(notes("4", "8", "4", "8", "4", "4"), Fraction(1))    # or 4 (8 4) (8 4) 4?
    assert bare_triplets(notes(*["32"] * 24), Fraction(1))       # 32nds in 2/4


def test_marks_nobody_printed_come_off_where_the_bar_then_fills() -> None:
    from fractions import Fraction

    from gradusomr.decode import Event, Head, false_triplets

    def marked(n: int) -> list[Event]:
        return [Event("note", [Head(3)], "8", tup=True) for _ in range(n)]

    twelve = marked(12)                                          # twelve eighths in 12/8, all read as triplets
    assert false_triplets(twelve, Fraction(2)) and not any(e.tup for e in twelve)
    assert not false_triplets(marked(12), Fraction(1))           # the bar would still not be right
    one = marked(3)                                              # a true triplet, and an eighth missed beside it
    assert not false_triplets(one, Fraction(1, 2)) and all(e.tup for e in one)
    rh = "clef.G2 key.0 time.12/8 " + "n.1 d.8 tup3 " * 12 + "bar"
    lh = "clef.F4 key.0 time.12/8 n.2 d.1 dot bar"
    out = piano(rh.split(), lh.split())
    assert "t" not in out["RH"] and out["meter"] == "12/8"


def test_a_piano_whose_triplets_lose_their_3_keeps_the_printed_meter() -> None:
    first = "n.1 d.8 tup3 " * 12 + "bar "
    rest = ("n.1 d.8 " * 12 + "bar ") * 5
    rh, lh = f"clef.G2 key.0 time.C {first}{rest}", f"clef.F4 key.0 time.C {first}{rest}"
    out = piano(rh.split(), lh.split())
    assert out["meter"] == "4/4" and "meter:" not in out["RH"]
    assert out["RH"].count("|") == 6 and "r" not in out["RH"].replace("RH", "")


def test_the_two_hands_get_one_key_signature() -> None:
    def system(first: int, rh: str, lh: str) -> SystemRead:
        return SystemRead(first, [f"clef.G2 {rh} n.4 d.1 bar".split(), f"clef.F4 {lh} n.4 d.1 bar".split()])

    warn: list[str] = []
    text = piano_work_file([system(1, "key.4s", "key.4s"), system(2, "key.7s", "key.7f"), system(3, "key.5f", "key.5f")],
                           warnings=warn)
    assert "signature:5f" in text and "7s" not in text and "7f" not in text
    assert any("key.5f taken" in w for w in warn)
    # back to no signature: one hand reads the change, and one the empty staff after it
    turn = system(4, "key.3s", "key.3s")
    turn.staves[0] += "key.0 n.4 d.1 bar".split()
    turn.staves[1] += "n.4 d.1 bar".split()
    text = piano_work_file([system(1, "key.3s", "key.3s"), turn, system(6, "", "key.0")])
    assert text.count("signature:0") == 2


def test_the_index_gives_back_what_the_shards_say(tmp_path) -> None:
    pytest.importorskip("torch")
    import json
    import pickle

    from gradusomr.data.dataset import Systems, build_index
    from gradusomr.vocab import Vocab

    vocab = Vocab(["<pad>", "<bos>", "<eos>", "<unk>", "bar", "n.1", "d.4"])
    staff = {"top": 10.0, "bottom": 40.0, "x0": 5.0, "x1": 300.0}
    recs = [{"split": "train", "piece": "piano/1", "offset": 0, "length": 7, "shape": [60, 310], "space": 7.5, "staves": [staff, staff],
             "bars": [[5, 100], [100, 300]], "tokens": [[["n.1", "d.4", "bar"], None], [[], ["bar"]]]},
            {"split": "val", "piece": "jrp/x", "offset": 7, "length": 1, "shape": [1, 1], "space": 1.0, "staves": [staff], "bars": [[0, 1]],
             "tokens": [[["bar"]]]},
            {"split": "train", "piece": "jrp/y", "offset": 9, "length": 5, "shape": [30, 200], "space": 8.0, "staves": [staff],
             "bars": [[5, 200]], "tokens": [[["n.1", "bar"]]]}]
    (tmp_path / "w00.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
    assert build_index([tmp_path], "train", vocab, tmp_path / "train.idx") == 2
    systems = pickle.loads(pickle.dumps(Systems(tmp_path / "train.idx")))      # as a worker process gets it
    assert len(systems) == 2 and systems.pieces == ["piano/1", "jrp/y"] and systems.vocab == vocab.tokens
    assert len(pickle.dumps(systems)) < 1000
    want = [recs[0], recs[2]]
    for got, r in zip((systems[0], systems[1]), want):
        assert (got.offset, got.length, list(got.shape), got.space, got.piece) == tuple(r[k] for k in ("offset", "length", "shape", "space", "piece"))
        assert got.bars.tolist() == r["bars"] and got.staves.tolist() == [[10.0, 40.0, 5.0, 300.0]] * len(r["staves"])
        assert [[None if c is None else vocab.decode(c.tolist()) for c in row] for row in got.cells] == r["tokens"]


def _stood(text: str, places: list[float]) -> list[str]:
    """Tokens whose notes and rests stand at `places` (staff spaces)."""
    at = iter(places)
    return [Placed(t, next(at)) if t.startswith("n.") or t == "r" else t for t in text.split()]


def test_unmarked_triplets_are_found_by_the_notes_they_stand_under():
    """Stenhammar, Sonata Op. 12, b. 66: ten eighths in 4/4, no 3 printed. Which six
    are the triplets, the right hand's eight eighths above them show."""
    above = "clef.G2 key.0 time.C n.3 d.8 n.2 d.8 r d.8 n.2 d.8 n.2 d.8 n.1 d.8 r d.8 n.1 d.8 bar"
    below = "clef.F4 key.0 time.C r d.8 n.2 d.8 n.7 d.8 n.11 d.8 r d.8 r d.8 n.1 d.8 n.8 d.8 n.11 d.8 r d.8 bar"
    right = _stood(above, [11.0, 15.4, 18.8, 22.6, 26.6, 31.1, 34.3, 38.4])
    for left, want in (
            ([10.8, 13.6, 16.5, 19.1, 22.5, 26.3, 29.1, 31.8, 34.5, 38.2], "333--333--"),
            ([10.8, 15.2, 18.6, 21.4, 24.0, 26.3, 31.0, 34.5, 36.6, 38.9], "--333--333")):
        warn: list[str] = []
        bars = [parse_tokens(right)[0], parse_tokens(_stood(below, left))[0]]
        found = lined_up([b.events for b in bars], Fraction(4))
        assert found is not None and found[1]
        tups = "".join("3" if e.tup else "-" for e in found[0][1] if e.kind in ("note", "rest"))
        assert tups == want
        piano_work_file([SystemRead(1, [right, _stood(below, left)])], "x", warn)
        assert any("its triplets set by what they stand under" in w for w in warn)
        assert not any("dropped" in w for w in warn)


def test_a_run_over_a_held_chord_keeps_its_notes_and_says_it_is_unsure():
    """Its finale, b. 500: ten sixteenths over a half note, printed as five and five."""
    run = "clef.G2 key.0 time.2/4 " + " ".join(f"n.{p} d.16" for p in range(8, -2, -1)) + " bar"
    chord = "clef.F4 key.0 time.2/4 n.-3 ch n.2 d.2 bar"
    warn: list[str] = []
    piano_work_file([SystemRead(1, [_stood(run, [10 + 2.4 * i for i in range(10)]), _stood(chord, [10.0, 10.0])])], "x", warn)
    assert any("could be read otherwise too" in w for w in warn)
    assert not any("dropped" in w for w in warn)


def test_bars_that_fit_or_agree_with_nothing_stay_as_read():
    fits = parse_tokens(_stood("n.1 d.4 n.2 d.4 bar", [10, 20]))[0].events
    over = parse_tokens(_stood("n.1 d.8 n.2 d.8 n.3 d.8 n.4 d.4 bar", [10, 13, 16, 20]))[0].events
    astray = parse_tokens(_stood("n.1 d.8 n.2 d.8 n.3 d.8 n.4 d.4 bar", [30, 33, 36, 40]))[0].events
    unplaced = parse_tokens("n.1 d.8 n.2 d.8 n.3 d.8 n.4 d.4 bar".split())[0].events
    assert lined_up([fits, fits], Fraction(2)) is None
    assert lined_up([fits, over], Fraction(2)) is not None
    assert lined_up([fits, astray], Fraction(2)) is None
    assert lined_up([fits, unplaced], Fraction(2)) is None


def test_places_are_kept_beside_the_reads(tmp_path):
    reads = {"p1s1": [_stood("n.1 d.4 bar", [10.5]), ["r.bar", "bar"]], "p1s2": [["n.1", "d.4", "bar"]]}
    save_reads(tmp_path, reads)
    again = load_reads(tmp_path)
    assert again == reads
    assert again["p1s1"][0][0].x == 10.5 and not isinstance(again["p1s2"][0][0], Placed)
    (tmp_path / "places.json").unlink()                       # a collection read before places were kept
    assert load_reads(tmp_path) == reads


def test_a_place_is_where_most_heads_look() -> None:
    """Stenhammar b. 109: three heads found the held note, three its neighbours; the
    middle of all six was a spot none of them looked at."""
    import numpy as np  # noqa: PLC0415

    from gradusomr.infer import agreed  # noqa: PLC0415

    assert abs(agreed(np.array([37.3, 37.2, 37.4, 28.3, 22.4, 17.4]), 1.0) - 37.3) < 1e-6
    assert agreed(np.array([10.0, 14.0, 18.0, 22.0, 22.5, 30.0]), 1.0) is None


def test_a_note_of_unknown_place_leaves_the_others_to_decide() -> None:
    right = "n.0 d.8 n.3 d.8 n.2 d.8 n.1 d.8 n.0 d.8 n.-1 d.8 n.-2 d.8 n.1 d.8 n.0 d.8 n.-1 d.16 n.-2 d.16 n.-3 d.16 n.-4 d.16 bar"
    at = iter([18.2, 21.5, 24.7, 27.8, 31.0, 34.3, 37.3, 40.9, 44.0, 47.0, 49.8, 52.5, 55.0])
    r = with_places([right.split()], [[next(at) if t.startswith("n.") else None for t in right.split()]])[0]
    left = "n.8 d.4 n.8 d.4 n.8 d.4 n.8 d.4 bar".split()
    for lost in (None, 3):
        xs = iter([18.5, 27.8, 37.3, 47.0])
        places = [next(xs) if t.startswith("n.") else None for t in left]
        if lost is not None:
            places[2 * lost] = None
        lh = with_places([left], [places])[0]
        found = lined_up([parse_tokens(r)[0].layers[0], parse_tokens(lh)[0].layers[0]], Fraction(4))
        assert found is not None
        assert [e.tup for e in found[0][0]] == [True] * 9 + [False] * 4


def _voice(places: list[float], heads: str = "n.0", dur: str = "8", tup: bool = False) -> list:
    toks, at = [], []
    for x in places:
        toks += [*heads.split(), f"d.{dur}", *(["tup3"] if tup else [])]
        at += [x] * (len(toks) - len(at))
    return parse_tokens(with_places([[*toks, "bar"]], [[*at, None]])[0])[0].layers[0]


def test_a_run_the_other_hand_takes_over() -> None:
    """Mozart, K. 457/1 b. 151: six eighths in the left hand, then six in the right,
    no 3 and no rest under the right hand's."""
    right = parse_tokens(with_places([["r", "d.2", *"n.1 d.8 n.-2 d.8 n.1 d.8 n.3 d.8 n.1 d.8 n.3 d.8 bar".split()]],
                                     [[91.2, None, 98.4, None, 101.4, None, 103.0, None, 105.0, None, 106.8, None, 108.5, None, None]])[0])[0].layers[0]
    found = lined_up([right, _voice([89.4, 90.8, 92.9, 94.6, 96.4, 98.2])], Fraction(4))
    assert found is not None and all(e.tup for e in found[0][1])
    # the same six over the bar's first three beats are what they look like
    plain = _voice([91.0, 94.8, 98.4, 101.4, 105.0, 108.4])
    left = _voice([91.0, 98.4, 105.0, 111.0], dur="4")
    assert lined_up([left, plain], Fraction(4)) is None


def test_a_missed_note_does_not_undo_a_printed_3() -> None:
    run = _voice([69.5, 71.3, 73.2, 74.9, 76.6, 79.3, 80.6, 83.9, 86.8, 91.4, 93.4], tup=True)
    assert lined_up([run, _voice([69.5, 74.0, 80.7, 88.9], dur="4")], Fraction(4)) is None


def test_a_chord_read_twice_and_one_off() -> None:
    from gradusomr.decode import one_off, read_twice  # noqa: PLC0415

    at = [15.7, 17.9, 19.7, 22.0, 24.0, 26.0, 27.2, 29.1, 31.3, 31.7, 32.6, 34.7, 36.0]
    assert len(read_twice(_voice(at), Fraction(4))) == 12                     # 31.3 and 31.7 are one
    assert len(read_twice(_voice(at[:12]), Fraction(4))) == 12                # twelve make four triplets: none too many
    thirteen = _voice([2.0 * i for i in range(13)])
    assert one_off(thirteen, Fraction(4)).endswith("many") and all(e.tup for e in thirteen)
    assert one_off(_voice([2.0 * i for i in range(11)]), Fraction(4)).endswith("few")
    assert not one_off(_voice([2.0 * i for i in range(10)]), Fraction(4))
    bar, short = fit_bar(Bar(_voice([2.0 * i for i in range(13)])), Fraction(4), rests_first=True)
    assert (len(bar.events), short) == (12, 0)
    bar, short = fit_bar(Bar(_voice([2.0 * i for i in range(11)])), Fraction(4), rests_first=True)
    assert (len(bar.events), short) == (11, Fraction(1, 3))
