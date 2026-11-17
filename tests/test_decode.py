"""The deterministic half: printed tokens -> text2music, the music theory the network is spared."""
from __future__ import annotations

from gradusomr.decode import SystemRead, clef_bottom, parse_tokens, work_file


def voice_line(text: str, name: str) -> str:
    return next(line for line in text.splitlines() if line.startswith(f"{name}:"))


def test_clef_bottom_lines() -> None:
    assert clef_bottom("clef.G2") == 30        # e4
    assert clef_bottom("clef.G2v") == 23       # e3, sounding
    assert clef_bottom("clef.F4") == 18        # g2
    assert clef_bottom("clef.C1") == 28        # c4
    assert clef_bottom("clef.C3") == 24        # f3
    assert clef_bottom("clef.C4") == 22        # d3


def test_positions_read_through_clef_and_signature() -> None:
    toks = ["clef.F4", "key.1f", "time.C", "n.4", "d.2", "n.9", "d.2", "bar"]   # d3, b-flat 3 (top line = a3)
    text = work_file([SystemRead(1, [toks])], ["Bassus"])
    assert "clefs: F4" in text and "signature: 1f" in text and "meter: 4/4" in text
    assert voice_line(text, "Bassus") == "Bassus: d3/2 b3 |"            # unmarked b = B-flat under 1f


def test_accidental_carries_to_the_barline_and_is_written_each_time() -> None:
    # pos -1 under G2 is d4: sharpened, then e4, then d4 again (still sharp), next bar natural
    toks = ["clef.G2", "key.0", "acc.s", "n.-1", "d.4", "n.0", "d.4", "n.-1", "d.2", "bar", "n.-1", "d.1", "bar"]
    line = voice_line(work_file([SystemRead(1, [toks])], ["S"]), "S")
    assert line == "S: d#4/4 e4 d#4/2 | d4/1 |"


def test_ficta_stays_editorial_and_does_not_carry() -> None:
    toks = ["clef.G2", "key.0", "fic.s", "n.1", "d.2", "n.1", "d.2", "bar"]
    line = voice_line(work_file([SystemRead(1, [toks])], ["S"]), "S")
    assert line == "S: f(#)4/2 f4 |"


def test_tie_becomes_a_hold_and_takes_no_syllable() -> None:
    toks = ["clef.G2", "key.0", "n.3", "d.2", "ly", "c.A", "ly.-", "n.2", "d.2", "tie", "ly", "c.ve", "ly.|",
            "bar", "n.2", "d.2", "n.1", "d.2", "ly", "c.Ma", "ly.-", "bar"]
    text = work_file([SystemRead(1, [toks])], ["S"])
    assert voice_line(text, "S") == "S: a4/2 g4 | - f4 |"
    assert "> A- ve Ma-" in text


def test_tied_accidental_survives_the_barline() -> None:
    toks = ["clef.G2", "key.0", "acc.s", "n.1", "d.2", "n.1", "d.2", "tie", "bar", "n.1", "d.2", "n.1", "d.2", "bar"]
    line = voice_line(work_file([SystemRead(1, [toks])], ["S"]), "S")
    assert line == "S: f#4/2 f#4 | - f4 |"


def test_whole_bar_rest_takes_the_length_of_the_other_voices() -> None:
    up = ["clef.G2", "key.0", "n.3", "d.1", "n.3", "d.1", "bar"]          # a breve bar: 8 quarters
    low = ["clef.F4", "key.0", "r.bar", "bar"]
    text = work_file([SystemRead(1, [up, low])], ["S", "B"])
    assert voice_line(text, "B") == "B: r/0 |"
    assert "meter: 2/1" in text


def test_system_block_numbers_and_state_across_systems() -> None:
    s1 = SystemRead(1, [["clef.G2v", "key.0", "time.C", "n.4", "d.1", "bar"]])
    s2 = SystemRead(2, [["clef.G2v", "key.0", "n.5", "d.1", "bar"]])
    text = work_file([s1, s2], ["Tenor"])
    assert "## 1 (bars 1-1)" in text and "## 2 (bars 2-2)" in text
    assert "Tenor: b3/1 |" in text and "Tenor: c4/1 |" in text      # treble-8: sounding an octave low


def test_parse_tokens_chord_and_marks() -> None:
    bars = parse_tokens(["n.0", "ch", "acc.s", "n.2", "d.4", "dot", "ferm", "r", "d.8", "bar"])
    e = bars[0].events[0]
    assert [h.pos for h in e.heads] == [0, 2] and e.heads[1].acc == "s" and e.dots == 1 and e.ferm
    assert bars[0].quarters == 2


def test_empty_bar_becomes_rest():
    from gradusomr.decode import SystemRead, work_file

    toks = [["clef.G2", "key.0", "time.C", "n.4", "d.1", "bar", "n.5", "d.1", "bar"],
            ["clef.G2", "key.0", "time.C", "bar"]]
    warn: list[str] = []
    text = work_file([SystemRead(1, toks)], ["A", "B"], "t", warn)
    line = next(x for x in text.splitlines() if x.startswith("B:"))
    assert line.count("r/1") == 2, line
    assert any("read empty" in w for w in warn)


def test_overlong_bar_is_trimmed_and_short_bar_padded():
    from gradusomr.decode import SystemRead, work_file

    toks = [["clef.G2", "key.0", "time.C", "n.4", "d.1", "bar", "n.4", "d.1", "bar"],
            ["clef.G2", "key.0", "time.C", "n.4", "d.1", "bar", "n.4", "d.1", "bar"],
            ["clef.G2", "key.0", "time.C", "n.4", "d.1", "n.5", "d.2", "bar", "n.4", "d.2", "bar"]]
    warn: list[str] = []
    text = work_file([SystemRead(1, toks)], ["A", "B", "C"], "t", warn)
    line = next(x for x in text.splitlines() if x.startswith("C:"))
    assert line.split() == ["C:", "b4/1", "|", "b4/2", "r/2", "|"], line
    assert any("dropped" in w for w in warn) and any("rest added" in w for w in warn)


def test_fill_rests_completes_a_short_triplet_exactly():
    from fractions import Fraction

    from gradusomr.decode import fill_rests

    assert fill_rests(Fraction(2, 3)) == ["/4t"]
    assert fill_rests(Fraction(5, 3)) == ["/4t", "/4"]
    assert fill_rests(Fraction(2)) == ["/2"]


def test_mid_bar_clef_change_waits_for_the_barline():
    from gradusomr.decode import SystemRead, work_file

    toks = [["clef.G2", "key.0", "time.C", "n.4", "d.2", "clef.F4", "n.4", "d.2", "bar", "n.4", "d.1", "bar"]]
    text = work_file([SystemRead(1, toks)], ["A"], "t", [])
    line = next(x for x in text.splitlines() if x.startswith("A:"))
    assert line.split() == ["A:", "b4/2", "d3", "|", "clef:F4", "d3/1", "|"], line


def test_a_bar_all_voices_misread_alike_is_still_held_to_the_meter():
    from gradusomr.decode import SystemRead, work_file

    ok = ["n.4", "d.1", "bar"]
    bad = ["n.4", "d.4", "n.4", "d.4", "tup3", "n.4", "d.4", "tup3", "n.4", "d.2", "tup3", "n.3", "d.4", "tup3", "bar"]
    toks = [["clef.G2", "key.0", "time.C", *ok, *bad, *ok], ["clef.G2", "key.0", "time.C", *ok, *bad, *ok]]
    warn: list[str] = []
    text = work_file([SystemRead(1, toks)], ["A", "B"], "t", warn)
    line = next(x for x in text.splitlines() if x.startswith("A:"))
    assert line.split() == ["A:", "b4/1", "|", "b4/4", "b4/4t", "b4", "b4/2t", "r/8t", "|", "b4/1", "|"], line
    assert "meter: 4/4" in text and "meter:" not in line


def test_a_read_time_sign_changes_the_meter_at_its_barline():
    from gradusomr.decode import SystemRead, work_file

    two = ["n.4", "d.1", "bar"]
    three = ["n.4", "d.1", "dot", "bar"]
    toks = [["clef.G2", "key.0", "time.4/4", *two, *two, "time.3/2", *three, *three],
            ["clef.G2", "key.0", "time.4/4", *two, *two, "time.3/2", *three, *three]]
    text = work_file([SystemRead(1, toks)], ["A", "B"], "t", [])
    assert next(x for x in text.splitlines() if x.startswith("A:")).split() == \
        ["A:", "b4/1", "|", "b4", "|", "meter:3/2", "b4/1.", "|", "b4", "|"]
    assert "meter:" not in next(x for x in text.splitlines() if x.startswith("B:"))


def test_a_missed_meter_change_is_found_from_bars_all_voices_agree_on():
    from gradusomr.decode import SystemRead, work_file

    two = ["n.4", "d.1", "bar"]
    three = ["n.4", "d.1", "dot", "bar"]
    staff = ["clef.G2", "key.0", "time.4/4", *two, *two, *two, *two, *three, *three, *three]
    text = work_file([SystemRead(1, [staff, staff])], ["A", "B"], "t", [])
    line = next(x for x in text.splitlines() if x.startswith("A:")).split()
    assert line == ["A:", "b4/1", "|", "b4", "|", "b4", "|", "b4", "|", "meter:3/2", "b4/1.", "|", "b4", "|", "b4", "|"]


def test_a_note_crossing_the_barline_is_held_to_it_not_dropped():
    from gradusomr.decode import SystemRead, work_file

    toks = [["clef.G2", "key.0", "time.C", "n.4", "d.2", "n.4", "d.2", "bar", "n.4", "d.2", "n.5", "d.1", "bar"],
            ["clef.G2", "key.0", "time.C", "n.4", "d.1", "bar", "n.4", "d.1", "bar"]]
    warn: list[str] = []
    text = work_file([SystemRead(1, toks)], ["A", "B"], "t", warn)
    assert next(x for x in text.splitlines() if x.startswith("A:")).split() == ["A:", "b4/2", "b4", "|", "b4", "c5", "|"]
    assert any("held to the barline" in w for w in warn)


def test_a_printed_natural_cancelling_the_bar_s_sharp_is_written():
    from gradusomr.decode import SystemRead, work_file

    toks = [["clef.G2", "key.0", "acc.s", "n.-1", "d.4", "acc.n", "n.-1", "d.4", "n.0", "d.2", "bar"]]
    line = next(x for x in work_file([SystemRead(1, toks)], ["S"]).splitlines() if x.startswith("S:"))
    assert line == "S: d#4/4 dn4 e4/2 |"


def test_a_lone_whole_note_in_a_breve_bar_is_a_breve():
    from gradusomr.decode import SystemRead, work_file

    # 2/1 bars (8 quarters): the final |o| breve read as a whole note
    toks = [["clef.G2", "key.0", "time.2/1", "n.4", "d.1", "n.5", "d.1", "bar", "n.4", "d.1", "bar.end"],
            ["clef.G2", "key.0", "time.2/1", "n.2", "d.1", "r", "d.1", "bar", "n.2", "d.1", "r", "d.1", "bar.end"]]
    warn: list[str] = []
    text = work_file([SystemRead(1, toks)], ["A", "B"], "t", warn)
    assert next(x for x in text.splitlines() if x.startswith("A:")).split()[-2:] == ["b4/0", "||"]
    # a whole note with its rest read is left as printed
    assert next(x for x in text.splitlines() if x.startswith("B:")).split()[-3:] == ["g4", "r", "||"]
    assert any("read as a breve" in w for w in warn)


def test_two_syllables_under_one_note_are_an_elision():
    from gradusomr.decode import SystemRead, work_file

    toks = [["clef.G2", "key.0", "time.C", "n.4", "d.2", "ly", "c.ri", "ly.-", "n.4", "d.2",
             "ly", "c.e", "c. ", "c.e", "ly.-", "bar"]]
    def lyrics(toks: list[list[str]]) -> str:
        text = work_file([SystemRead(1, toks)], ["S"], "t", [])
        return text.splitlines()[text.splitlines().index(next(x for x in text.splitlines() if x.startswith("S:"))) + 1]

    assert lyrics(toks) == "> ri- e_e-"            # `_`, as text2music and Gradus read it
    toks[0][11:14] = ["c.e", "c.‿", "c.e"]    # Lector's own tie (twice as wide): `_` too
    assert lyrics(toks) == "> ri- e_e-"


def test_a_barline_too_many_in_one_voice_is_dropped_not_an_empty_bar_given_to_the_others():
    # three voices read two breve bars; the lowest read a stroke across its staff
    # (a watermark) as a barline inside its second bar: 2 + 6 quarters, not two bars
    full = ["n.4", "d.B", "bar", "n.3", "d.B", "bar"]
    toks = [["clef.G2", "key.0", "time.2/1", *full] for _ in range(3)]
    toks.append(["clef.G2", "key.0", "time.2/1", "n.4", "d.B", "bar", "n.3", "d.2", "bar",
                 "n.3", "d.2", "dot", "n.3", "d.4", "n.3", "d.2", "bar"])
    warn: list[str] = []
    text = work_file([SystemRead(10, toks)], ["A", "B", "C", "D"], "t", warn)
    assert "## 1 (bars 10-11)" in text
    assert voice_line(text, "A").split() == ["A:", "b4/0", "|", "a4", "|"]
    assert voice_line(text, "D").split() == ["D:", "b4/0", "|", "a4/2", "a4/2.", "a4/4", "a4/2", "|"]
    assert warn == ["system 1: D has 3 bars, others 2: a barline too many, bar 11 read on into the next"]


def test_the_barline_dropped_is_the_one_after_a_short_bar():
    # 8 | 8 | 4 | 8 for three full bars: the stroke came after the short bar (and
    # a dot of it read as a note) -- the full bar before it keeps its barline
    full = ["n.4", "d.B", "bar"] * 3
    toks = [["clef.G2", "key.0", "time.2/1", *full] for _ in range(2)]
    toks.append(["clef.G2", "key.0", "time.2/1", "n.4", "d.B", "bar", "n.5", "d.B", "bar",
                 "n.3", "d.1", "bar", "n.2", "d.1", "n.6", "d.1", "bar"])
    warn: list[str] = []
    text = work_file([SystemRead(1, toks)], ["A", "B", "C"], "t", warn)
    assert voice_line(text, "C").split() == ["C:", "b4/0", "|", "c5", "|", "a4/1", "g4", "|"]
    assert warn[0].endswith("bar 3 read on into the next")


def test_a_tie_in_bar_counts_keeps_the_longer_voices():
    toks = [["clef.G2", "key.0", "time.C", "n.4", "d.1", "bar", "n.4", "d.1", "bar"],
            ["clef.G2", "key.0", "time.C", "n.4", "d.1", "bar"]]
    warn: list[str] = []
    text = work_file([SystemRead(1, toks)], ["A", "B"], "t", warn)
    assert voice_line(text, "B").split() == ["B:", "b4/1", "|", "r/1", "|"]
    assert "system 1: B has 1 bars, others 2" in warn


def test_voices_that_read_different_barlines_get_the_one_most_read():
    # a `:||:` read as a repeat by two voices and as a double bar by one
    rep = ["clef.G2", "key.0", "time.C", "n.4", "d.1", "bar.rptend", "n.4", "d.1", "bar"]
    dbl = ["clef.G2", "key.0", "time.C", "n.4", "d.1", "bar.dbl", "n.4", "d.1", "bar"]
    warn: list[str] = []
    text = work_file([SystemRead(1, [rep, rep, dbl])], ["A", "B", "C"], "t", warn)
    assert voice_line(text, "C").split() == ["C:", "b4/1", ":|", "b4", "|"]
    assert warn == ["system 1: bar 1 ends with :| in 2 voices, || in 1: all :|"]


def test_a_key_one_voice_reads_for_one_system_only_is_a_misread():
    def staff(key: str) -> list[str]:
        return ["clef.G2", key, "n.4", "d.1", "bar"]

    blocks = [SystemRead(1, [staff("key.0"), staff("key.0")]),
              SystemRead(2, [staff("key.0"), staff("key.1f")]),     # a tie's arc by the clef, read as a flat
              SystemRead(3, [staff("key.0"), staff("key.0")])]
    warn: list[str] = []
    text = work_file(blocks, ["A", "B"], "t", warn)
    assert "signature" not in text
    assert warn == ["system 2: B read key.1f for one system only, others kept theirs: key.0 kept"]


def test_a_key_change_one_voice_keeps_is_a_partial_signature_and_stays():
    def staff(key: str) -> list[str]:
        return ["clef.G2", key, "n.4", "d.1", "bar"]

    blocks = [SystemRead(1, [staff("key.0"), staff("key.0")]),
              SystemRead(2, [staff("key.0"), staff("key.1f")]),
              SystemRead(3, [staff("key.0"), staff("key.1f")])]
    text = work_file(blocks, ["A", "B"], "t", [])
    assert "B: signature:1f b4/1 |" in text.splitlines()
