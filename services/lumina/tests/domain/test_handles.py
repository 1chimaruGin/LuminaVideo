"""A character's @name: made from their name, any script, one per channel."""

from lumina.domain import handles


def test_a_name_runs_together_in_one_case():
    assert handles.from_name("The Boss") == "theboss"
    assert handles.from_name("  Kichi-chan! ") == "kichichan"


def test_burmese_keeps_its_marks():
    name = "မောင်မောင်"
    assert handles.from_name(name) == name
    assert handles.valid(handles.clean("@" + name))


def test_nothing_usable_is_a_character():
    assert handles.from_name("!!!") == "character"


def test_a_taken_one_gets_a_number():
    assert handles.free("Kichi", {"kichi"}) == "kichi2"
    assert handles.free("Kichi", {"kichi", "kichi2"}) == "kichi3"
    long = "a" * 40
    got = handles.free(long, {"a" * 30})
    assert got == "a" * 29 + "2" and len(got) == handles.MAX


def test_what_is_typed_is_checked():
    assert handles.clean(" @Kichi ") == "kichi"
    assert not handles.valid("ki chi")
    assert not handles.valid("kichi,")
    assert not handles.valid("")
    assert not handles.valid("a" * 31)
