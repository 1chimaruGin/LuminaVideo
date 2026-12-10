"""Terms that must survive translation.

"Computer" in a Burmese sentence stays "Computer" — that is how the word is said, and the
dictionary equivalent reads as stilted or plain wrong. Same for product names, brands,
acronyms and most technical vocabulary. A dropped term is invisible to anyone who cannot read
the target language, which is exactly why it is checked rather than hoped for.
"""

from __future__ import annotations

import pytest

from lumina.intelligence.translate import ModelTranslator, _glossary, _holds
from lumina.platform.ai.vendors.anthropic import Claude


def _translator() -> ModelTranslator:
    """A translator over one engine. Which does not matter: the glossary is the translator's,
    checked on whatever the engine said — and `_ask`, the engine's part, is replaced."""
    return ModelTranslator(Claude())


@pytest.mark.parametrize(
    ("text", "term", "kept"),
    [
        ("Computer ကို သုံးပါ။", "Computer", True),
        ("ကွန်ပျူတာကို သုံးပါ။", "Computer", False),
        # A word boundary, not a substring: the plural is a different word, and a translation
        # that produced it has not kept the term.
        ("computers are fast", "Computer", False),
        ("A Computer, and a phone", "computer", True),
        ("Use the API today", "API", True),
        # The failure a naive substring check makes: "API" inside "RAPIDLY".
        ("RAPIDLY changing", "API", False),
        ("", "Computer", False),
        ("anything", "", False),
    ],
)
def test_a_term_survives_only_as_a_whole_word(text: str, term: str, kept: bool) -> None:
    assert _holds(text, term) is kept


def test_a_non_latin_term_matches_as_a_substring() -> None:
    """Burmese and Thai have no word boundaries, so there is nothing to anchor against. The
    terms that matter in those languages are Latin loanwords anyway, which do."""
    assert _holds("မြန်မာနိုင်ငံ", "မြန်မာ") is True


def test_the_prompt_names_the_terms_and_what_not_to_do_with_them() -> None:
    block = _glossary(("Computer", "API"), None)
    assert '"Computer"' in block and '"API"' in block
    # Naming the failure modes matters: "do not translate" alone still lets a model decline
    # a loanword into the target's grammar, which is the common way a term half-survives.
    assert "transliterate" in block and "inflect" in block


def test_a_retry_names_only_what_actually_went_missing() -> None:
    block = _glossary(("Computer", "API", "GPU"), ["Computer"])
    assert 'dropped "Computer"' in block
    assert '"API"' in block, "the full list is still there"
    assert 'dropped "API"' not in block


async def test_a_dropped_term_is_re_asked_rather_than_shipped(monkeypatch) -> None:
    """The whole point of checking. A model that translates "Computer" into the target on the
    first pass gets one more chance, with the term named."""
    tries: list[list[str]] = []

    async def flaky(self, lines, *, source, target, keep, insist, whole=False, names=None, **_):
        tries.append(list(lines))
        if insist is None:
            # First pass: translates the term, which is the mistake.
            return [line.replace("Computer", "ကွန်ပျူတာ") for line in lines]
        return [line.replace("Computer", "Computer") for line in lines]

    monkeypatch.setattr(ModelTranslator, "_ask", flaky)

    out = await _translator().translate(
        ["Use a Computer.", "No term here."],
        source="en",
        target="my",
        keep=("Computer",),
    )
    assert len(tries) == 2, "one retry"
    assert tries[1] == ["Use a Computer."], "only the line that lost the term is re-asked"
    assert out == ["Use a Computer.", "No term here."]


async def test_nothing_is_re_asked_when_every_term_survived(monkeypatch) -> None:
    tries: list[object] = []

    async def clean(self, lines, *, source, target, keep, insist, whole=False, names=None, **_):
        tries.append(insist)
        return list(lines)

    monkeypatch.setattr(ModelTranslator, "_ask", clean)
    await _translator().translate(["Use a Computer."], source="en", target="my", keep=("Computer",))
    assert tries == [None], "one call, no retry"


async def test_a_term_the_source_never_used_is_not_demanded_of_the_output(monkeypatch) -> None:
    """Otherwise every line would be re-asked for every term in a long glossary."""
    tries: list[object] = []

    async def clean(self, lines, *, source, target, keep, insist, whole=False, names=None, **_):
        tries.append(insist)
        return ["ဘာသာပြန်ထားသည်။"]

    monkeypatch.setattr(ModelTranslator, "_ask", clean)
    await _translator().translate(
        ["A line with no terms in it."], source="en", target="my", keep=("Computer", "GPU")
    )
    assert tries == [None]


def test_a_name_is_given_its_saved_spelling_in_the_prompt() -> None:
    block = _glossary((), None, {"Kyaw Kyaw": "ကျော်ကျော်"})
    assert '"Kyaw Kyaw" -> "ကျော်ကျော်"' in block
    assert "Leave these exactly as written" not in block, "a name is not a kept term"


async def test_a_name_spelled_another_way_is_re_asked(monkeypatch) -> None:
    """The episode-two problem: the model transliterates the name again, differently. The
    saved spelling is checked for, not the source term, and only that line is asked again."""
    tries: list[tuple[list[str], object, object]] = []

    async def drifting(self, lines, *, source, target, keep, insist, whole=False, names=None, **_):
        tries.append((list(lines), insist, names))
        if insist is None:
            return [line.replace("Kyaw Kyaw", "ချော့ချော့") for line in lines]
        return [line.replace("Kyaw Kyaw", "ကျော်ကျော်") for line in lines]

    monkeypatch.setattr(ModelTranslator, "_ask", drifting)
    out = await _translator().translate(
        ["Kyaw Kyaw is here.", "Nobody named."],
        source="en",
        target="my",
        names={"Kyaw Kyaw": "ကျော်ကျော်", "Mandalay": "မန္တလေး"},
    )
    assert out == ["ကျော်ကျော် is here.", "Nobody named."]
    assert len(tries) == 2
    assert tries[1][0] == ["Kyaw Kyaw is here."] and tries[1][1] == ["Kyaw Kyaw"]


async def test_a_name_in_its_saved_spelling_is_not_re_asked(monkeypatch) -> None:
    tries: list[object] = []

    async def right(self, lines, *, source, target, keep, insist, whole=False, names=None, **_):
        tries.append(insist)
        return ["ကျော်ကျော် ရောက်ပြီ။"]

    monkeypatch.setattr(ModelTranslator, "_ask", right)
    await _translator().translate(
        ["Kyaw Kyaw is here."], source="en", target="my", names={"Kyaw Kyaw": "ကျော်ကျော်"}
    )
    assert tries == [None]


def test_the_channel_glossary_splits_into_kept_terms_and_names() -> None:
    from types import SimpleNamespace

    from lumina.state.channels import glossary_of as _glossary_of
    from lumina.state.channels import names_of as _names_of

    channel = SimpleNamespace(
        identity={
            "glossary": [
                "Computer",
                {"term": "Kyaw Kyaw", "as": {"my": "ကျော်ကျော်", "ja": "チョーチョー"}},
                {"term": "Mandalay", "as": {"ja": "マンダレー"}},
                {"term": "", "as": {"my": "x"}},
            ]
        }
    )
    # A name is never kept as-is: in a language it has no spelling for, the model decides.
    assert _glossary_of(channel) == ["Computer"]
    assert _names_of(channel, "my") == {"Kyaw Kyaw": "ကျော်ကျော်"}
    assert _names_of(channel, "ja") == {"Kyaw Kyaw": "チョーチョー", "Mandalay": "マンダレー"}
    assert _names_of(channel, "th") == {}


def _answering(monkeypatch, term: str) -> None:
    """A Gemini that answers `source_of` with `term`."""
    from types import SimpleNamespace

    from lumina.config import get_settings
    from lumina.intelligence import translate
    from lumina.platform.ai.vendors import google

    monkeypatch.setattr(get_settings(), "gemini_api_key", "g")

    async def generate_content(**_):
        return SimpleNamespace(parsed=translate._Found(term=term))

    fake = SimpleNamespace(
        aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    )
    monkeypatch.setattr(google, "client", lambda: fake)


@pytest.mark.parametrize(
    ("answer", "found"),
    [
        ("雷军", "雷军"),
        # Not in the original: the model paraphrased or invented it.
        ("雷先生", None),
        # The translation handed straight back — the Burmese-to-Burmese entry this exists to stop.
        ("ကျော်ကျော်", None),
        ("", None),
    ],
)
async def test_a_name_is_traced_back_only_to_words_the_original_has(
    monkeypatch, answer: str, found: str | None
) -> None:
    from lumina.intelligence.translate import source_of

    _answering(monkeypatch, answer)
    got = await source_of("ကျော်ကျော်", original="雷军说了算。", translated="ကျော်ကျော် ပြောတာ မှန်တယ်။")
    assert got == found


def test_names_the_lines_do_not_say_exactly_go_as_possibly_misheard() -> None:
    """The episode-three problem: speech-to-text spells the saved name another way, so an
    exact match finds nothing. The name still reaches the translator, flagged as one the
    transcript may have misheard."""
    from lumina.intelligence.translate import _ask_text

    text = _ask_text(
        ["雷君说了算。"],
        source="zh",
        target="my",
        keep=(),
        insist=None,
        whole=False,
        names={"雷军": "လေကျွင်း", "王芳": "ဝမ်ဖန်"},
    )
    assert "misheard" in text
    assert '"雷军" -> "လေကျွင်း"' in text and '"王芳" -> "ဝမ်ဖန်"' in text
    assert "do not force a match" in text.lower().replace(";", "")


def test_an_exact_name_is_not_repeated_as_a_misheard_one() -> None:
    from lumina.intelligence.translate import _split

    said, heard = _split({"雷军": "လေကျွင်း", "雷君": "လေကျွင်း", "王芳": "ဝမ်ဖန်"}, ["雷军说了算。"])
    assert said == {"雷军": "လေကျွင်း"}
    # 雷君 is the same person already covered exactly; only the unrelated name remains.
    assert heard == {"王芳": "ဝမ်ဖန်"}


def test_a_long_translation_is_asked_for_in_two_rows_at_a_pause() -> None:
    """Burmese has no spaces, so only the translator knows where its phrases are; a renderer
    left to wrap it cut "အစီရင်ခံစာ" in half."""
    from lumina.intelligence.translate import _SYSTEM, _ask_text

    text = _ask_text(["一句很长的话"], source="zh", target="my", keep=(), insist=None, whole=False)
    assert "about 30 characters" in text
    assert "newline" in _SYSTEM and "never" in _SYSTEM.lower()


@pytest.mark.parametrize(
    ("got", "want"),
    [
        # Two rows, as asked.
        ("မင်္ဂလာဆောင်လာရတာ အစီရင်ခံစာရေးဖို့\nတန်၊ မတန် အရင်သေချာစစ်ဦး။", None),
        # A third row folds into the second with a space: the translator breaks between
        # phrases, and joined with nothing "မတန်" ran into "အရင်…".
        (
            "မင်္ဂလာဆောင်လာရတာ အစီရင်ခံစာရေးဖို့\nတန်၊ မတန်\nအရင်သေချာစစ်ဦး။",
            "မင်္ဂလာဆောင်လာရတာ အစီရင်ခံစာရေးဖို့\nတန်၊ မတန် အရင်သေချာစစ်ဦး။",
        ),
        # A short line broken anyway is put back on one row, with a space where it broke.
        ("ကြည့်\nကောင်းလား။", "ကြည့် ကောင်းလား။"),
        # Blank rows and stray whitespace go.
        ("  ကြည့်ကောင်းလား။ \n\n", "ကြည့်ကောင်းလား။"),
    ],
)
def test_a_translation_is_held_to_two_rows_broken_only_when_needed(got: str, want) -> None:
    from lumina.intelligence.translate import _rows

    assert _rows(got, "my") == (got if want is None else want)


def test_a_spaced_script_folds_a_third_row_with_a_space() -> None:
    from lumina.intelligence.translate import _rows

    long = "a" * 30
    assert _rows(f"{long}\n{long}\nend", "en") == f"{long}\n{long} end"
