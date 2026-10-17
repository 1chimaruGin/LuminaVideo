"""The post text that goes with the video, from whichever model the server has.

Claude when its key is set; Gemini otherwise — the engine a dubbing server already runs on —
and only with neither, a draft built from the script's own sentences. Each is held to the
same things: one post per platform asked for, inside that platform's limit.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from lumina.intelligence import script
from lumina.intelligence.script import PLATFORMS, PostCopyDraft, PostCopySet


def _keys(monkeypatch, *, gemini: str, anthropic: str) -> None:
    """On the cached settings instance, as the rest of the suite sets keys."""
    from lumina.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "gemini_api_key", gemini)
    monkeypatch.setattr(settings, "anthropic_api_key", anthropic)


def _gemini_answering(monkeypatch, answer) -> list[dict]:
    """Gemini, faked at its client: records what it was asked and gives `answer` back."""
    asked: list[dict] = []

    async def generate_content(**kwargs):
        asked.append(kwargs)
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(parsed=answer)

    fake = SimpleNamespace(
        aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    )
    monkeypatch.setattr(script.gemini, "client", lambda: fake)
    return asked


@pytest.mark.anyio
async def test_gemini_writes_the_post_when_there_is_no_claude_key(monkeypatch) -> None:
    _keys(monkeypatch, gemini="g", anthropic="")
    asked = _gemini_answering(
        monkeypatch,
        PostCopySet(
            posts=[
                PostCopyDraft(platform="tiktok", text="Light takes time.", hashtags=["#light"]),
                PostCopyDraft(platform="shorts", text="x" * 300, hashtags=["#light"]),
                PostCopyDraft(platform="x", text="Not asked for.", hashtags=["#light"]),
            ]
        ),
    )

    posts = await script.post_copy(
        "Light", "Light is fast.", language="en", platforms=["tiktok", "shorts"]
    )

    assert len(asked) == 1, "Gemini was not asked"
    assert "Light is fast." in asked[0]["contents"]
    assert [p.platform for p in posts] == ["tiktok", "shorts"], "only the platforms asked for"
    assert len(posts[1].text) <= PLATFORMS["shorts"][0], "past the platform's own limit"


@pytest.mark.anyio
async def test_a_failed_gemini_answer_is_the_offline_draft_not_an_error(monkeypatch) -> None:
    _keys(monkeypatch, gemini="g", anthropic="")
    _gemini_answering(monkeypatch, RuntimeError("quota"))

    posts = await script.post_copy("Light", "Light is fast. It is not instant.", language="en")

    assert posts and all(p.text for p in posts), "the panel was left empty"


def test_the_offline_draft_reads_every_script_and_skips_a_date_for_a_title() -> None:
    """Burmese ends a sentence with "။", not "."; an added video is named "1016-0157"."""
    posts = script._offline_copy(
        "1016-0157", "နေကောင်းလား။ ဘာလုပ်နေလဲ။ မနက်ဖြန်တွေ့မယ်။", ["tiktok", "shorts"]
    )
    tiktok, shorts = posts
    assert shorts.text == "နေကောင်းလား။", "the hook is the first sentence, whole"
    assert tiktok.text.startswith("နေကောင်းလား။\n")
    assert all("1016" not in tag for tag in tiktok.hashtags), "a date is not a hashtag"
    assert all(not tag.endswith("။") for tag in tiktok.hashtags)


def test_a_sentence_run_together_is_not_kept_as_a_hashtag() -> None:
    """What Gemini gave for a Burmese script: one "hashtag" several sentences long."""
    long = "#" + "နေ့စဉ်မှတ်တမ်းပြတိုက်" * 5
    posts = script._tidy(
        [PostCopyDraft(platform="tiktok", text="t", hashtags=[long, "#ရာသီဥတု", "two words"])],
        "1016-0157",
        "နေကောင်းလား။ ဘာလုပ်နေလဲ။",
    )
    assert posts[0].hashtags == ["#ရာသီဥတု"]

    none_left = script._tidy(
        [PostCopyDraft(platform="tiktok", text="t", hashtags=[long])],
        "1016-0157",
        "နေကောင်းလား။ ဘာလုပ်နေလဲ။",
    )
    assert none_left[0].hashtags == ["#နေကောင်းလား", "#ဘာလုပ်နေလဲ"], "the draft's own stand in"


def test_the_model_is_told_what_the_video_is_not_just_what_it_says() -> None:
    """The subtitles as context, with what else is known — and not the date an added video is
    named by, which says nothing and has been written about."""
    asked = script._copy_prompt(
        "1016-0157",
        "နေကောင်းလား။",
        ["tiktok"],
        texts=["EP 7", " "],
        kind="dubbed into Burmese from Chinese",
        language="my",
    )
    assert "1016-0157" not in asked
    assert "Text shown on screen:\n- EP 7" in asked
    assert "Kind of video: dubbed into Burmese from Chinese" in asked
    assert "Write in Burmese" in asked
    assert "Subtitles:\nနေကောင်းလား။" in asked

    named = script._copy_prompt(
        "The CEO's secret wife", "x", ["tiktok"], texts=[], kind="", language="en"
    )
    assert "Title: The CEO's secret wife" in named
