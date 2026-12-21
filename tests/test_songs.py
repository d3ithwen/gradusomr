"""Real songs for training (v6): their words, their verses, what is masked, how
an old print looks, a vocabulary that grows, and how a song's reading is scored."""
from __future__ import annotations

import random
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import pytest

from gradusomr.corpus import lyrics
from gradusomr.decode import SystemRead
from gradusomr.vocab import Vocab, extend, fixed_tokens

M = "{http://www.music-encoding.org/ns/mei}"


def _verse(n: int, text: str, pos: str, con: str = "") -> str:
    return f'<verse n="{n}"><syl wordpos="{pos}"{f""" con="{con}" """ if con else ""}>{text}</syl></verse>'


def song(verses: int = 2, cross: bool = False) -> str:
    """Four bars: a voice with words over a braced piano; with `cross` the right
    hand's second bar goes down into the left hand's staff."""
    bars = []
    for b in range(4):
        voice = "".join(
            f'<note xml:id="v{b}{k}" pname="{p}" oct="4" dur="2">'
            + "".join(_verse(n + 1, t, "i" if k == 0 else "t", "d" if k == 0 else "")
                      for n, t in enumerate(ts[:verses])) + "</note>"
            for k, (p, ts) in enumerate((("g", ("Lie", "Won", "Ta")), ("a", ("der", "ne", "ge")))))
        down = ' staff="3"' if cross and b == 1 else ""
        rh = f'<note xml:id="r{b}0" pname="e" oct="4" dur="2"/><note xml:id="r{b}1" pname="c" oct="4" dur="2"{down}/>'
        lh = f'<note xml:id="l{b}" pname="c" oct="3" dur="1"/>'
        bars.append(f'<measure n="{b + 1}" xml:id="m{b}">' + "".join(
            f'<staff n="{n}"><layer n="1">{x}</layer></staff>' for n, x in ((1, voice), (2, rh), (3, lh))) + "</measure>")
    return ('<?xml version="1.0" encoding="UTF-8"?><mei xmlns="http://www.music-encoding.org/ns/mei" meiversion="5.0">'
            "<meiHead><fileDesc><titleStmt><title>s</title></titleStmt><pubStmt/></fileDesc></meiHead><music><body><mdiv>"
            '<score><scoreDef meter.count="4" meter.unit="4"><staffGrp><staffDef n="1" lines="5" clef.shape="G" '
            'clef.line="2"/><staffGrp symbol="brace"><staffDef n="2" lines="5" clef.shape="G" clef.line="2"/>'
            '<staffDef n="3" lines="5" clef.shape="F" clef.line="4"/></staffGrp></staffGrp></scoreDef><section>'
            + "".join(bars) + "</section></score></mdiv></body></music></mei>")


def _read(seed: int, **kw):
    from gradusomr.render.engrave import engrave

    pages, _, meta = engrave(Path("lieder:x"), random.Random(seed), song(**kw), max_pages=1, piano=True, song=True,
                             real=True)
    rows = [[], [], []]
    for sy in pages[0][1].systems:
        for k, row in enumerate(sy.tokens):
            rows[k] += row
    return rows, meta


def _words(row) -> str:
    return "".join(t[2:] if t.startswith("c.") else "-" if t == "ly.-" else " " if t == "ly.|" else ""
                   for c in row for t in c or [])


def test_a_real_song_keeps_its_own_words_and_the_label_is_the_top_line() -> None:
    printed = set()
    for seed in range(8):
        rows, meta = _read(seed)
        assert meta["lyrics"] and len(rows) == 3
        assert _words(rows[0]) == "Lie-der " * 4
        assert _words(rows[1]) == _words(rows[2]) == ""
        printed.add(meta["verses"])
    assert printed == {1, 2}


def test_a_second_language_under_a_single_verse_is_not_in_the_label(monkeypatch: pytest.MonkeyPatch) -> None:
    from gradusomr.render import engrave as en

    monkeypatch.setattr(en, "SECOND_LINE", 1.0)
    monkeypatch.setattr(lyrics, "song_bank", lambda: {"EN": [[["and", "s"], ["song", "s"]]]})
    rows, meta = _read(1, verses=1)
    assert meta["verses"] == 2 and _words(rows[0]) == "Lie-der " * 4


def test_a_cross_staff_bar_masks_the_two_hands_and_not_the_voice() -> None:
    rows, _ = _read(2, cross=True)
    assert [c is None for c in rows[0]] == [False] * 4
    for hand in rows[1:]:
        assert [c is None for c in hand] == [False, True, False, False]


def test_only_a_triplet_whose_3_is_printed_is_marked(monkeypatch: pytest.MonkeyPatch) -> None:
    whole = '<note xml:id="l{b}" pname="c" oct="3" dur="1"/>'
    plain = song()
    for b, shown in ((0, "true"), (1, "false")):
        three = "".join(f'<note xml:id="t{b}{k}" pname="c" oct="3" dur="2"/>' for k in range(3))
        plain = plain.replace(whole.format(b=b), f'<tuplet xml:id="t{b}" num="3" numbase="2" num.visible="{shown}" '
                                                 f'bracket.visible="false">{three}</tuplet>')
    monkeypatch.setitem(globals(), "song", lambda: plain)
    rows, _ = _read(3)
    assert [c.count("tup3") for c in rows[2][:3]] == [3, 0, 0]
    assert [sum(t.startswith("n.") for t in c) for c in rows[2][:3]] == [3, 3, 1]


def test_a_song_without_a_piano_is_refused() -> None:
    from gradusomr.render.engrave import engrave

    text = song().replace('<staffDef n="3" lines="5" clef.shape="F" clef.line="4"/>', "")
    root = ET.fromstring(text)
    for m in root.iter(f"{M}measure"):
        m.remove(m.findall(f"{M}staff")[2])
    with pytest.raises(ValueError, match="no piano"):
        engrave(Path("lieder:y"), random.Random(0), ET.tostring(root, encoding="unicode"), max_pages=1, piano=True,
                song=True, real=True)


def test_a_piano_in_a_group_within_a_group_is_barred_through() -> None:
    from gradusomr.corpus.piano import piano_mei
    from gradusomr.render.engrave import mutate

    nested = piano_mei(3).replace("<staffGrp ", '<staffGrp><staffGrp ', 1).replace("</staffGrp>", "</staffGrp></staffGrp>", 1)
    through = 0
    for seed in range(20):
        root = ET.fromstring(mutate(nested, random.Random(seed), "", piano=True)[0])
        inner = next(g for g in root.iter(f"{M}staffGrp") if g.find(f"{M}staffDef") is not None)
        through += inner.get("bar.thru") == "true"
    assert through >= 15


def test_a_syllable_cut_by_its_typeface_or_an_elision_is_one_again() -> None:
    assert lyrics.syllable_text(["h", "ätt", "’s"], ["", "", ""]) == "hätt’s"
    assert lyrics.syllable_text(["se", "un"], ["b", ""]) == "se‿un"
    assert lyrics.syllable_text(["se", "\ue551", "un"], ["", "", ""]) == "se‿un"
    assert lyrics.syllable_text(["- ait"], [""]) == "ait" and lyrics.syllable_text(["-"], [""]) == ""
    assert lyrics.syllable_text(["Tal –"], [""]) == "Tal –"                  # a dash of the poem is printed


@pytest.mark.parametrize("word,syllables", [
    ("canzone,", "can-zo-ne,"), ("bella", "bel-la"), ("questo", "que-sto"), ("occhi", "oc-chi"), ("sogno", "so-gno"),
    ("piacere", "pia-ce-re"), ("paese", "pa-e-se"), ("quando", "quan-do"), ("l’amore", "l’a-mo-re"), ("più", "più")])
def test_italian_words_are_divided_as_they_are_sung(word: str, syllables: str) -> None:
    assert "-".join(lyrics._it_word(word)) == syllables


def test_the_bundled_italian_verse_gives_streams_of_whole_words() -> None:
    text = (Path(lyrics.__file__).parent / "texts" / "italian.txt").read_text(encoding="utf-8")
    streams = lyrics.italian(text, random.Random(0))
    assert len(streams) > 20
    for seq in streams:
        inside = False
        for _, pos in seq:                               # i m* t, or s
            assert (pos in ("m", "t")) == inside
            inside = pos in ("i", "m")
        assert not inside


# --- the picture ----------------------------------------------------------------
def _staff():
    np = pytest.importorskip("numpy")
    im = np.full((224, 700), 255, np.uint8)
    for k in range(5):
        im[80 + 14 * k: 82 + 14 * k, 10:690] = 0
    return im


def test_a_worn_plate_and_a_coarse_scan_keep_the_staff_readable() -> None:
    np = pytest.importorskip("numpy")
    from gradusomr.data.dataset import coarse, wear

    im = _staff()
    for f in (wear, coarse):
        share = []
        for seed in range(20):
            out = f(im, random.Random(seed))
            assert out.shape == im.shape and out.dtype == np.uint8
            assert (out == f(im, random.Random(seed))).all()                # the same seed, the same print
            rows = [(out[78 + 14 * k: 84 + 14 * k, 10:690] < 128).any(0).mean() for k in range(5)]
            share.append(sum(rows) / 5)
        assert min(share) > 0.35 and sum(share) / len(share) > 0.7


# --- the vocabulary ---------------------------------------------------------------
def test_a_new_run_adds_the_letters_and_time_signs_its_shards_print() -> None:
    old = Vocab([*fixed_tokens(), "time.3/2", "c.a"])
    new = extend(old, Counter({"time.3/4": 500, "time.7/8": 3, "c.w": 900, "c.ß": 2, "c.a": 50}))
    assert new.tokens == [*old.tokens, "time.3/4", "c.w"]


def test_a_grown_reader_knows_the_blank_and_starts_new_signs_from_the_unknown_ones() -> None:
    torch = pytest.importorskip("torch")
    from gradusomr.model.lector import Lector, LectorConfig
    from gradusomr.train import load_grown

    small = dict(d_model=32, heads=2, enc_layers=1, dec_layers=1, ff=64, cnn=(8, 8, 8, 8, 8))
    was = ["<pad>", "time.?", "c.?", "n.1"]
    now = [*was, "time.3/4", "c.w"]
    old, new = (Lector(LectorConfig(vocab_size=len(v), **small), n) for v, n in ((was, 3), (now, 4)))
    fresh = new.tok.weight.detach().clone()
    load_grown(new, old.state_dict(), was, now)
    assert torch.equal(new.ctc_head.weight[-1], old.ctc_head.weight[-1])         # the blank stays the last row
    assert torch.equal(new.ctc_head.weight[:3], old.ctc_head.weight[:3])
    assert torch.allclose(new.tok.weight[4], old.tok.weight[1] + 0.1 * fresh[4])
    assert torch.allclose(new.tok.weight[5], old.tok.weight[2] + 0.1 * fresh[5])


# --- the scoring ------------------------------------------------------------------
def test_a_song_s_reading_is_scored_by_voice_piano_and_letters() -> None:
    pytest.importorskip("torch")
    from gradusomr.evaluate import score_tokens

    voice = [["clef.G2", "n.1", "d.4", "ly", "c.w", "c.e", "ly.|", "bar"]]
    gold = [[voice, [["n.2", "d.4", "bar"]], [["n.3", "d.4", "bar"]]]]
    read = SystemRead(1, [["clef.G2", "n.1", "d.4", "ly", "c.e", "ly.|", "bar"], ["n.2", "d.8", "bar"], ["n.3", "d.4", "bar"]])
    got = score_tokens(gold, [read])
    assert (got["voice_err"], got["piano_err"], got["letters_err"]) == (0, 1, 1)
    assert (got["piano"], got["letters"]) == (6, 3)
    masked = [[voice, [None], [["n.3", "d.4", "bar"]]]]
    assert score_tokens(masked, [read])["piano"] == 3                     # a staff the labels cannot say is left out
