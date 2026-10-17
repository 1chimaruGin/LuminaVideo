"""Burmese typed in the order it is seen, stored in the order Unicode keeps it.

Many keyboards have the writer type "ေ" and "ြ" before their consonant, because that is where
they are drawn. The text then reached the caption as a lone "ေ" — split off as a syllable of
its own, and drawn apart from its consonant in every exported video, though the editor's
browser drew it acceptably. Normalizing puts it back in storage order; well-formed text is
left exactly as it was.
"""

from __future__ import annotations

import pytest

from lumina.execution.compose.captions import word_timings
from lumina.intelligence.languages import get_pack

PACK = get_pack("my")


@pytest.mark.parametrize(
    ("typed", "stored"),
    [
        #: "ေ" before its consonant — what the creator typed for "စောင့်အုံး".
        (
            "\u1031\u1005\u102c\u1004\u103a\u1037\u1021\u1036\u102f\u1038",
            "\u1005\u1031\u102c\u1004\u103a\u1037\u1021\u102f\u1036\u1038",
        ),
        #: "ေ" and "ြ" both before their consonant: "ကြောင်း".
        ("ေြကာင်း", "ကြောင်း"),
        #: "ြ" alone before its consonant, in the middle of a line.
        ("ဒါ ြကီး", "ဒါ ကြီး"),
    ],
)
def test_visual_order_is_put_into_storage_order(typed: str, stored: str) -> None:
    assert PACK.normalize(typed) == PACK.normalize(stored)


@pytest.mark.parametrize(
    "text",
    [
        "နေကောင်းလား ဘာလုပ်နေလဲ",
        "ကြောင်းကြောင်း ပြောပြပါ",
        "မြန်မာနိုင်ငံ",
        "စိတ်ဖိစီးမှုတွေ မထားဘဲ ပေါ့ပေါ့ပါးပါးပဲ နေပါနော်။",
        "နောက်မှ အေးအေးဆေးဆေး ထပ်စကားပြောကြတာပေါ့။",
    ],
)
def test_well_formed_burmese_is_left_as_it_was(text: str) -> None:
    assert PACK.normalize(text) == text


#: "စောင့်" with its last syllable typed both ways round: asat then dot below, and dot first.
ASAT_FIRST = "\u1005\u1031\u102c\u1004\u103a\u1037"
DOT_FIRST = "\u1005\u1031\u102c\u1004\u1037\u103a"


@pytest.mark.parametrize("word", [ASAT_FIRST, DOT_FIRST])
def test_an_asat_closes_its_syllable_whichever_way_the_dot_was_typed(word: str) -> None:
    """With the dot first, "စောင့်" used to light up as "စော" and "င့်"."""
    assert PACK.normalize(word) == word, "well-formed either way, so left as typed"
    assert [u.text for u in PACK.tokenize(word)] == [word]


def test_a_caption_typed_in_visual_order_keeps_each_syllable_whole() -> None:
    typed = " \u1031\u1005\u102c\u1004\u103a\u1037\u1021\u1036\u102f\u1038..."
    line = word_timings(typed, 0, 2000, PACK)
    assert [w for w, _ in line.words] == [ASAT_FIRST, "\u1021\u102f\u1036\u1038..."]
