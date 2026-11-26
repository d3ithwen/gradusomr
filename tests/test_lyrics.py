"""A piece's lyrics typed in once, matched to every voice's read lyrics."""
from gradusomr import lyrics as ly

WORK = """title: Que je porte
meter: C|
staves: voices
clefs: G2 F4

## 1 (bars 1-3)
Cantus: a4/2 d4 f4/1 | e4/2 f4/2. g4/4 a4/2 | g4 a4 f4/4 g4 a4 b4 |
> Que je por- te den- _ _ vie à mon _ _ _
Bassus: r/0 | a3/2 d3 f3/1 | e3/2 f3/2. e3/4 d3/2 |
> Que je por _ te d’en- _ _
>> I V

## 2 (bars 4-7)
Cantus: c5/2 d5 g4 a4 | -/4 g4 f4/2. e4/4 d4/2 | - c#4 d4/4 e4 f4 g4 | a4/2 g4 c5 b4 |
> _ beu- reux pen- _ _ _ _ set, A _ _ _ _ mon heu- reux
Bassus: c3/2 g2 g2 d3 | a2/1 bb2 | a2 r/2 d3 | a2/4 b2 c3 d3 e3/2 g3 |
> vie à mon heu- reux pen- se?, Hé- las mon _ _ _ _ heu-
"""
VOICES = ["Cantus", "Bassus"]
POEM = "Que je porte d'envie à mon heureux penser,\nqui voit"


def lyric_lines(text):
    return [line for line in text.split("\n") if line.startswith("> ")]


def test_text_words_join_hyphens_part_underscores_and_mark_phrases():
    words = ly.text_words("Ky-ri-e e-lei-son,\nChri-ste comme_il « fut »")
    assert [w.text for w in words] == ["Kyrie", "eleison,", "Christe", "comme", "il", "fut"]
    assert [w.phrase for w in words] == [True, False, True, False, False, False]
    assert [w.split for w in words] == [(2, 2, 1), (1, 3, 3), (4, 3), (), (), ()]   # cut where typed


def test_streams_take_each_voice_verse_by_verse_and_skip_the_label_line():
    st = ly.streams(WORK + "Cantus: a4\n> Kyrie\n> Christe\n  e- lei- son\n", VOICES)
    assert [s.tok for s in st[("Bassus", 1)]][:3] == ["Que", "je", "por"]
    assert not any(s.tok in ("I", "V") for s in st[("Bassus", 1)])       # `>>` is the label line
    assert [s.tok for s in st[("Cantus", 2)]] == ["Christe", "e-", "lei-", "son"]


def test_respell_cuts_the_text_where_the_read_was_cut():
    assert ly.respell(["pen", "set,"], ["penser,"]) == ["pen-", "ser,"]
    assert ly.respell(["por", "te"], ["porte"]) == ["por-", "te"]                 # a hyphen lost
    assert ly.respell(["d’en", "vie"], ["d’envie"]) == ["d’en-", "vie"]
    assert ly.respell(["tour", "nen", "te"], ["tourmente"]) == ["tour-", "men-", "te"]
    assert ly.respell(["commmmme"], ["comme"]) == ["comme"]
    assert ly.respell(["meil"], ["me", "il"]) == ["me_il"]                         # an elision
    assert ly.respell(["a", "b", "c"], ["ab"]) is None                             # fewer letters than notes


def test_correct_respells_misreads_and_keeps_every_note_its_syllable():
    res = ly.correct(WORK, VOICES, POEM)
    before, after = lyric_lines(WORK), lyric_lines(res.text)
    assert [len(x.split()) for x in after] == [len(x.split()) for x in before]   # no syllable moves
    for x, y in zip(before, after):                                               # `_` stays `_`
        assert [t == "_" for t in x.split()] == [t == "_" for t in y.split()]
    cantus1, bassus1, cantus2, bassus2 = after
    assert cantus1 == "> Que je por- te d’en- _ _ vie à mon _ _ _"       # the print's apostrophe
    assert bassus1 == "> Que je por- _ te d’en- _ _"                      # the hyphen put back
    # the print's capital and punctuation stay: `A`, `ser,`
    assert cantus2 == "> _ heu- reux pen- _ _ _ _ ser, À _ _ _ _ mon heu- reux"
    assert "pen- ser," in bassus2                                         # `?`: a letter not read
    assert bassus2.split()[8:10] == ["Hé-", "las"]                        # not in the text: as read
    words = {u["word"] for u in res.unmatched}
    assert {"Hé-", "las"} <= words
    changed = {(c["voice"], c["old"], c["new"]) for c in res.changed}
    assert ("Cantus", "beu-", "heu-") in changed and ("Bassus", "por", "por-") in changed
    assert all(res.text.split("\n")[c["ln"]][c["a"]:c["z"]] == c["new"] for c in res.changed)
    assert all(res.text.split("\n")[u["ln"]][u["a"]:u["z"]] == u["word"] for u in res.unmatched)


def test_correct_follows_a_voice_that_sings_a_phrase_again():
    work = "## 1 (bars 1-2)\nTenor: c4 d4 e4 f4 g4 a4 b4 c5 d5 e5\n> a mon beu- reux pen- set, a mon heu- reuz\n"
    res = ly.correct(work, ["Tenor"], "à mon heureux penser, qui voit")
    assert lyric_lines(res.text) == ["> à mon heu- reux pen- ser, à mon heu- reux"]


def test_a_merge_does_not_swallow_a_word_that_is_not_in_the_text():
    work = "## 1 (bars 1-2)\nTenor: c4 d4 e4 f4 g4 a4 b4\n> qui me tour- nen- te: Il\n"
    res = ly.correct(work, ["Tenor"], "Qui me tourmente,")
    assert lyric_lines(res.text) == ["> qui me tour- men- te: Il"]
    assert [u["word"] for u in res.unmatched] == ["Il"]


def test_a_misread_first_letter_takes_the_texts_case():
    work = "## 1 (bars 1-2)\nTenor: c4 d4 e4 f4\n> blais il n’en- du- re\n"
    res = ly.correct(work, ["Tenor"], "Mais il n'endure point")
    assert lyric_lines(res.text) == ["> Mais il n’en- du- re"]


def test_strict_leaves_no_syllable_as_read():
    work = "## 1 (bars 1-2)\nTenor: c4 d4 e4 f4 g4 a4 b4\n> qui me tour- nen- te: Il\n"
    res = ly.correct(work, ["Tenor"], "Qui me tourmente,", strict=True)
    assert lyric_lines(res.text) == ["> qui me tour- men- te: _"]   # a syllable not in the text: held
    assert res.unmatched == []
    work = "## 1\nT: c4 d4 e4 f4 g4 a4\n> O- o A- ma- ril- li\nB: c4 d4 e4 f4 g4 a4 b4\n> A- ma- ril- lix li Zier\n"
    assert lyric_lines(ly.correct(work, ["T", "B"], "O Amarilli, Zier").text) == [
        "> O- o A- ma- ril- li", "> A- ma- ril- li li Zier"]            # not strict: as read, and listed
    assert lyric_lines(ly.correct(work, ["T", "B"], "O Amarilli, Zier", strict=True).text) == [
        "> O _ A- ma- ril- li", "> A- ma- ril- li _ Zier"]              # every note keeps its place


def test_a_word_typed_with_its_hyphens_is_cut_so_in_every_voice():
    assert ly.cut("«Amarilli,", (1, 2, 3, 2)) == ["«A-", "ma-", "ril-", "li,"]
    res = ly.correct(AMARILLI, ["S", "A", "T", "B"], "O A-ma-ril-li,")
    assert lyric_lines(res.text) == ["> A- ma- ril- li,"] * 3 + ["> O A- ma- ril- li"]
    # strict, sung on more notes than it has syllables: the note left over holds it
    work = "## 1 (bars 1-2)\nTenor: c4 d4 e4 f4 g4 a4 b4\n> qui me tour- nen- te: Il\n"
    res = ly.correct(work, ["Tenor"], "Qui me tour-men-te,", strict=True)
    assert lyric_lines(res.text) == ["> qui me tour- men- te: _"]


AMARILLI = ("## 1 (bars 1-2)\nS: c4 d4 e4 f4\n> A- mar- il- li,\nA: c4 d4 e4 f4\n> A- ma- ril- li,\n"
            "T: c4 d4 e4 f4\n> A- ma- ril- li,\nB: c4 d4 e4 f4 g4\n> O A- mar- il- li\n")


def test_every_word_is_cut_the_same_way_wherever_it_is_sung_on_as_many_notes():
    res = ly.correct(AMARILLI, ["S", "A", "T", "B"], "O Amarilli,")
    assert lyric_lines(res.text) == ["> A- mar- il- li,"] * 3 + ["> O A- mar- il- li"]   # a tie: the first
    assert res.recut == 2 and res.chosen == {}
    # a cut put right by hand in one place goes to all the others, and is kept as typed hyphens
    edited = AMARILLI.replace("> A- mar- il- li,\nA:", "> Am- a- ril- li,\nA:")
    chosen = ly.splits_changed(AMARILLI, edited, ["S", "A", "T", "B"])
    assert chosen == {"amarilli": (2, 1, 3, 2)}
    res = ly.correct(edited, ["S", "A", "T", "B"], "O Amarilli,", chosen=chosen)
    assert lyric_lines(res.text) == ["> Am- a- ril- li,"] * 3 + ["> O Am- a- ril- li"]
    assert res.recut == 3 and res.chosen == chosen
    assert ly.with_splits("O Amarilli, schönste Zier", {"amarilli": (2, 1, 3, 2)}) == "O Am-a-ril-li, schönste Zier"
    # once kept, the typed hyphens hold
    res = ly.correct(AMARILLI, ["S", "A", "T", "B"], "O Am-a-ril-li,")
    assert lyric_lines(res.text) == ["> Am- a- ril- li,"] * 3 + ["> O Am- a- ril- li"]
    # a word sung on another number of notes is not cut as the others
    other = AMARILLI.replace("B: c4 d4 e4 f4 g4\n> O A- mar- il- li", "B: c4 d4 e4\n> O Ama- rilli")
    assert lyric_lines(ly.correct(other, ["S", "A", "T", "B"], "O Am-a-ril-li,").text)[3] == "> O Ama- rilli"


def test_no_lyrics_typed_in_changes_nothing():
    res = ly.correct(WORK, VOICES, "  \n ")
    assert res.text == WORK and not res.changed and res.words == 0
