"""What a phase holds and books (`pricing.Bill`), and what making a project costs
(`pricing.preparing`).

The amounts `preparing` gives are what `POST /projects` charged when it worked them out inline:
the cases below pin them recipe by recipe, so moving the arithmetic changed nothing it charges.
"""

from __future__ import annotations

import pytest

from lumina.domain.money import Cents
from lumina.domain.recipes import Recipe, spec
from lumina.intelligence import pricing

MINUTES = 10 * 60_000


def _lines(bill: pricing.Bill) -> dict[str, int]:
    return {reason: int(amount) for amount, reason in bill.held()}


def test_the_bill_never_books_more_than_it_held() -> None:
    bill = pricing.Bill(fixed=((40, "listen"),), watching=30, translating=10)
    assert sum(int(a) for a, _ in bill.held()) == 80
    owed = dict(
        (r, int(a)) for a, r in bill.owed(watched=False, translated_ms=60 * 60_000, tracks={})
    )
    assert owed == {"listen": 40, "translate": 10}, "unwatched is free, translation capped"
    watched = bill.owed(watched=True, translated_ms=0, tracks={})
    assert dict((r, int(a)) for a, r in watched) == {"listen": 40, "watch video": 30}
    assert pricing.Bill.from_json(bill.to_json()) == bill


def test_a_join_books_each_caption_language_on_its_own_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """As adding a track always has — "translate my", "translate en" — within one ceiling."""
    monkeypatch.setattr(pricing, "translate_price", lambda ms: Cents(ms // 1000))
    bill = pricing.Bill(fixed=((5, "listen"),), translating=50)
    owed = bill.owed(watched=False, translated_ms=0, tracks={"my": 30_000, "en": 40_000})
    assert [(r, int(a)) for a, r in owed] == [
        ("listen", 5),
        ("translate en", 40),
        ("translate my", 10),
    ], "never more than was held"


def _preparing(recipe: Recipe, **given: object) -> pricing.Bill:
    defaults: dict[str, object] = {
        "listened_ms": MINUTES,
        "transcript_given": False,
        "watch": False,
        "translating": False,
        "target_ms": 60_000,
    }
    return pricing.preparing(spec(recipe.value), **{**defaults, **given})  # type: ignore[arg-type]


def test_a_subtitled_video_is_listened_to_unless_its_file_is_given() -> None:
    listened = _lines(_preparing(Recipe.SUBTITLE_ONLY))
    assert listened == {"listen": int(pricing.listen_price(MINUTES))}
    assert _lines(_preparing(Recipe.SUBTITLE_ONLY, transcript_given=True)) == {}


def test_a_clip_also_pays_for_finding_its_moments() -> None:
    assert _lines(_preparing(Recipe.CLIP_LONG_VIDEO)) == {
        "listen": int(pricing.listen_price(MINUTES)),
        "find moments": int(pricing.FIND_MOMENTS),
    }


def test_a_recap_holds_watching_and_never_translation() -> None:
    bill = _preparing(Recipe.RECAP, watch=True, translating=True)
    assert _lines(bill) == {
        "listen": int(pricing.listen_price(MINUTES)),
        "write recap": int(pricing.recap_price(MINUTES)),
        "watch video": int(pricing.recap_watch_price(MINUTES)),
    }
    assert bill.translating == 0, "written in its own language, not translated into it"


def test_a_translation_holds_the_most_it_could_cost() -> None:
    dub = _preparing(Recipe.DUB, translating=True)
    assert dub.translating == int(pricing.translate_price(MINUTES)), "the whole video"
    explainer = _preparing(Recipe.EXPLAINER, listened_ms=None, translating=True, target_ms=MINUTES)
    assert explainer.translating == int(pricing.translate_price(MINUTES)), "the length asked for"


def test_a_narration_pays_for_its_script_and_never_listens_to_its_footage() -> None:
    assert _lines(_preparing(Recipe.NARRATE)) == {"write script": int(pricing.WRITE_SCRIPT)}
