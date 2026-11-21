"""The ad's writer, its shots' words to the image model, and its fonts (`intelligence.ads`)."""

from __future__ import annotations

from lumina.intelligence import ads

AD = {
    "photo_asset_ids": ["a", "b"],
    "product": "HANA Rice Water Toner",
    "price": "12,900 Ks",
    "offer": "This week only",
    "order": "m.me/hanabeauty",
    "kind": "sale",
    "scene": "studio",
    "seconds": 15,
}


def test_a_fifteen_second_ad_is_five_lines_and_a_thirty_second_one_eight() -> None:
    for seconds, n in ((15, 5), (30, 8)):
        script = ads.offline({**AD, "seconds": seconds}, ads.LINES[seconds])
        assert len(script.shots) == n
        #: The offer, then how to order, always last.
        assert [s.role for s in script.shots][-2:] == ["offer", "order"]
        assert script.shots[-1].say == "Order now: m.me/hanabeauty."


def test_an_ad_without_a_price_never_says_one() -> None:
    script = ads.offline({**AD, "price": "", "offer": ""}, 5)
    said = " ".join(s.say for s in script.shots)
    assert "Ks" not in said and "only" not in said.lower()


def test_every_shot_shows_the_product_from_every_photo() -> None:
    script = ads._as_script(ads.offline(AD, 5), AD)
    assert all(s.who == ["product", "product2"] for s in script.shots)
    assert all(not s.moves for s in script.shots)


def test_a_shot_keeps_the_product_s_own_label_and_adds_no_words() -> None:
    prompt = ads.shot_prompt({"picture": "The bottle on a shelf.", "size": "close"}, AD, refs=1)
    assert "label and the text printed on it, letter for letter" in prompt
    assert "No added text" in prompt and "only the product's own label" in prompt
    assert ads.SCENES["studio"] in prompt


def test_the_fonts_are_the_creator_s_or_the_language_s_own() -> None:
    assert ads.fonts_for({}, "my") == {"title": "fraunces", "caption": "sagar"}
    assert ads.fonts_for({}, "en") == {"title": "fraunces", "caption": "instrument_sans"}
    assert ads.fonts_for({"title_font": "bodoni", "caption_font": "nope"}, "my") == {
        "title": "bodoni",
        "caption": "sans",
    }


def test_the_writer_is_never_asked_for_claims_the_creator_did_not_give() -> None:
    rules = ads._WRITE
    for words in ("Never invent a price", "heals, cures, treats", "before-and-after"):
        assert words in rules
