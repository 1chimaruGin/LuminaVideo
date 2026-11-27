"""How long a caption needs, judged on what is actually shown."""

from __future__ import annotations

from lumina.execution import timing
from lumina.transcript.lines import seen


def test_latin_text_inside_another_script_is_read_at_latin_speed() -> None:
    """A brand name in a Burmese line reads as fast as it does in English: counting it at
    Burmese speed made the line look twice as long as it reads, and it could never be fixed."""
    brand = "Total War: Three Kingdoms"
    assert timing.needed_ms(brand, "my") == timing.needed_ms(brand, "en"), "read alike"
    line = f"{brand} က ပံ့ပိုးထားပါတယ်"
    at_burmese_speed = round(seen(line) / 9.0 * 1000)
    assert timing.needed_ms(line, "my") < at_burmese_speed


def test_burmese_is_read_by_the_syllable() -> None:
    """A letter an asat closes ends the syllable before it, a "။" is not read, and a space
    between phrases is a break: each was counted as a letter, and 290 of a drama's 526 lines
    were flagged too fast that a Burmese reader read comfortably."""
    assert timing.reading_units("ငိုလည်း အလကားပဲ။") == (6, 0), "six syllables"
    assert timing.reading_units("နင်က ဒီဒေသခံ မဟုတ်ဘူးလား။") == (10, 0)
    #: Read at twelve syllables a second: the most a reader manages, not the comfortable ten
    #: that flagged whole lines with no time left to give them (27 November).
    assert timing.needed_ms("နင်က ဒီဒေသခံ မဟုတ်ဘူးလား။", "my") == round(10 / 12 * 1000)
    #: English keeps its spaces and its punctuation: its rate is measured with them.
    assert timing.reading_units("Hello there, world.") == (0, 19)


def test_a_rewrite_is_asked_for_the_share_of_its_letters_that_fits() -> None:
    """The budget is in the letters the rewriter sees, not reading units: for Burmese the two
    differ by half, and a budget of the window times `cps` cut lines to two thirds of what fits."""
    line = "ဆေးဆရာ အဘွားဆီမြန်မြန် သွားပြလိုက်ပါဦး။"
    cue = timing.Cue(id="a", text=line, start_ms=0, duration_ms=650)
    verdict = timing.check([cue], "my")[0]
    assert verdict.tight
    assert verdict.budget == int(seen(line) * 650 / verdict.needed_ms)


def test_a_line_trimmed_by_a_cut_is_judged_on_what_is_shown() -> None:
    """Its window in the upload says 4s; the clip it plays in ends 1s in. Viewers get 1s."""
    cue = timing.Cue(
        id="a", text="a longer line that needs real time", start_ms=0, duration_ms=4000, hi_ms=1000
    )
    assert cue.visible_ms == 1000
    assert timing.check([cue], "en")[0].tight


def test_a_line_trimmed_by_a_cut_grows_back_into_the_pause_before_it_not_into_the_cut() -> None:
    before = timing.Cue(id="a", text="hi", start_ms=0, duration_ms=800)
    trimmed = timing.Cue(
        id="b", text="a line that needs time", start_ms=5000, duration_ms=2000, lo_ms=0, hi_ms=5600
    )
    fitted = {c.id: c for c in timing.fit([before, trimmed], "en")}
    b = fitted["b"]
    assert b.end_ms <= 5600, "never into the part that was cut"
    assert b.start_ms < 5000, "the pause before it is borrowed instead"
    assert not timing.check([b], "en")[0].tight
