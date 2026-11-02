"""Which engine speaks which language, and what that does to voices and caches.

Burmese is read correctly by Gemini alone; every other pack prefers OpenAI, which has no
daily cap. The rules worth pinning are the ones a regression would hide: Burmese never
leaves Gemini, a project saved with a Gemini voice keeps a voice of the same kind, and a
line spoken by one engine is never reused for the other.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from lumina.config import get_settings
from lumina.execution import dubtrack, speak


@pytest.fixture
def both_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "gemini_api_key", "g-test")
    monkeypatch.setattr(settings, "openai_api_key", "o-test")


def test_nothing_speaks_without_a_key() -> None:
    assert speak.engine_for("en") is None
    assert not speak.can_speak("my")
    #: Still listed — the picker shows what it would sound like — by the preferred engine.
    assert {v.id for v in speak.voices_for("en")} >= {"coral"}
    assert {v.id for v in speak.voices_for("my")} >= {"Kore"}


@pytest.mark.usefixtures("both_keys")
def test_burmese_stays_on_gemini_and_the_rest_prefer_openai() -> None:
    assert speak.engine_for("my") == "gemini"
    for code in ("en", "ja", "ko", "zh", "th"):
        assert speak.engine_for(code) == "openai", code
    assert {v.id for v in speak.voices_for("en")} >= {"coral", "ash"}
    assert {v.id for v in speak.voices_for("my")} >= {"Kore", "Puck"}


def test_gemini_alone_still_speaks_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "gemini_api_key", "g-test")
    assert speak.engine_for("en") == "gemini"
    assert speak.speaker("en", "coral") == "Kore"  # the first female voice, carried back


@pytest.mark.usefixtures("both_keys")
def test_a_gemini_voice_is_carried_across_by_kind() -> None:
    assert speak.speaker("en", "Kore") == "openai:coral"  # first female → first female
    assert speak.speaker("en", "Aoede") == "openai:nova"  # second female → second
    assert speak.speaker("en", "Puck") == "openai:ash"  # first male → first male
    assert speak.speaker("en", "openai:onyx") == "openai:onyx"
    assert speak.speaker("my", "Kore") == "Kore"  # Burmese names stay bare: old caches hit
    assert speak.is_voice("en", "Kore") and speak.is_voice("en", "coral")
    assert not speak.is_voice("en", "nobody")


def test_every_voice_name_says_which_engine_speaks_it_and_with_which_model() -> None:
    """The names every project already stores, read by the engines' own declarations — not
    by a branch per vendor — and written back the same way."""
    from lumina.platform import ai

    assert ai.voice_named("Kore") == ("gemini", "Kore", "")
    assert ai.voice_named("openai:coral") == ("openai", "coral", "")
    assert ai.voice_named("eleven-turbo:M9Zx") == ("eleven", "M9Zx", "eleven_v4_turbo")
    assert ai.voice_named("eleven:M9Zx") == ("eleven", "M9Zx", "eleven_v4")
    for engine in ai.speech_engines():
        for _model, quality in ai.speech_engine(engine).speaks.names.values():
            named = ai.voice_name(engine, "someone", quality)
            assert ai.voice_named(named)[:2] == (engine, "someone"), named


def test_no_two_engines_answer_to_one_name() -> None:
    """One prefix, one engine — and exactly one engine whose voices go by bare names."""
    from lumina.platform import ai

    prefixes = [p for e in ai.speech_engines() for p in ai.speech_engine(e).speaks.names]
    assert len(prefixes) == len(set(prefixes))
    assert prefixes.count("") == 1


def test_natural_voices_are_offered_once_per_quality_with_the_name_they_go_by(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Burmese has its own: native speakers, each at Standard and Premium. None without the
    engine's key here."""
    from lumina.domain.voice import Quality

    assert speak.natural_voices_for("my") == []
    monkeypatch.setattr(get_settings(), "elevenlabs_api_key", "sk-test")
    natural = speak.natural_voices_for("my")
    moe = [(q, name) for q, name, v in natural if v.name == "Moe Moe"]
    assert moe == [
        (Quality.STANDARD, "eleven-turbo:ClAtsC1ukzT6U0XgCO4c"),
        (Quality.PREMIUM, "eleven:ClAtsC1ukzT6U0XgCO4c"),
    ]
    assert all(speak.is_voice("my", name) for _q, name, _v in natural)


def test_every_basic_voice_is_offered_and_the_old_six_keep_their_places() -> None:
    """Gemini's and OpenAI's whole sets, each voice female or male. The six of each offered
    before stay first and in order: a voice moves between the two as the n-th of its gender,
    so their places are what keep a project on the voice it had."""
    from lumina.intelligence.languages.base import DEFAULT_VOICES, OPENAI_VOICES

    assert len(DEFAULT_VOICES) == 29 and len(OPENAI_VOICES) == 13
    old_gemini = ["Kore", "Puck", "Charon", "Aoede", "Sulafat", "Achird"]
    assert [v.id for v in DEFAULT_VOICES[:6]] == old_gemini
    women = [v.id for v in OPENAI_VOICES if v.gender == "female"]
    men = [v.id for v in OPENAI_VOICES if v.gender == "male"]
    assert women[:3] == ["coral", "nova", "shimmer"] and men[:3] == ["ash", "echo", "onyx"]
    for voices in (DEFAULT_VOICES, OPENAI_VOICES):
        assert all(v.gender in ("female", "male") for v in voices)
        assert len({v.id for v in voices}) == len(voices)


@pytest.mark.usefixtures("both_keys")
def test_a_new_voice_is_carried_across_by_its_place_too() -> None:
    assert speak.speaker("en", "Zephyr") == "openai:marin"  # fourth female → fourth female
    assert speak.speaker("en", "Fenrir") == "openai:cedar"  # fourth male → fourth male
    #: More of Gemini's than of OpenAI's: a late one lands on OpenAI's last of its kind.
    assert speak.speaker("en", "Vindemiatrix") == "openai:sage"


def test_a_burmese_dub_has_more_than_one_woman_to_speak_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The library's Burmese speakers are nine men and one woman, so a female dub had only Moe
    Moe. The multilingual voices follow the native ones, which stay first in each gender."""
    from lumina.domain.voice import Quality

    monkeypatch.setattr(get_settings(), "elevenlabs_api_key", "sk-test")
    standard = [v for q, _name, v in speak.natural_voices_for("my") if q is Quality.STANDARD]
    women = [v.name for v in standard if v.gender == "female"]
    men = [v.name for v in standard if v.gender == "male"]

    assert women == ["Moe Moe", "Sarah", "Jessica", "Alice", "Laura"]
    assert men[0] == "Zayar" and men[-4:] == ["Liam", "Brian", "George", "Chris"]
    assert len({v.id for v in standard}) == len(standard), "no voice listed twice"


async def test_a_new_engine_is_one_entry_in_the_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing above the registry names a vendor: an engine that declares its names, and a
    pack that lists its voices, is spoken through without a line changed anywhere else."""
    from typing import ClassVar

    from lumina.domain.voice import Quality
    from lumina.intelligence.languages import get_pack
    from lumina.intelligence.languages.base import Voice
    from lumina.platform.ai import registry
    from lumina.platform.ai.kinds import Speaks

    asked: dict[str, str] = {}

    import asyncio

    from lumina.platform.ai.kinds import Pacing

    in_flight = {"now": 0, "most": 0}

    class Newcomer:
        name = "newcomer"
        speaks: ClassVar[Speaks] = Speaks(names={"new": ("new-v1", Quality.STANDARD)})
        container = "pcm"
        lift = None

        def ready(self) -> bool:
            return True

        def pacing(self) -> Pacing:
            return Pacing(per_minute=600, at_once=2)

        async def say(self, text: str, *, language: str, voice: str, model: str = "") -> bytes:
            asked.update(voice=voice, model=model)
            in_flight["now"] += 1
            in_flight["most"] = max(in_flight["most"], in_flight["now"])
            await asyncio.sleep(0.01)
            in_flight["now"] -= 1
            return b"\x01\x00" * 240

    monkeypatch.setitem(registry._SPEAKERS, "newcomer", Newcomer)  # type: ignore[arg-type]
    pack = get_pack("en")
    monkeypatch.setitem(pack.tts.voices, "newcomer", (Voice("v9", "Clear", "female", "Nova"),))

    assert "new:v9" in {name for _q, name, _v in speak.natural_voices_for("en")}
    assert speak.is_voice("en", "new:v9")
    assert await speak.say("Hello there.", language="en", voice="new:v9") == b"\x01\x00" * 240
    assert asked == {"voice": "v9", "model": "new-v1"}
    #: Its limits are its own, and kept the same way every engine's are.
    assert speak._pace_for("en", "new:v9").rpm == 600
    await speak.lines([f"Line {i}." for i in range(12)], language="en", voice="new:v9")
    assert in_flight["most"] == 2, "never more at once than the engine takes"


@pytest.mark.usefixtures("both_keys")
def test_each_engine_is_paced_on_its_own_allowance(monkeypatch: pytest.MonkeyPatch) -> None:
    """Gemini's ten a minute for Burmese, OpenAI's far larger one for English, and the natural
    voices' own — each read from what the engine says, not from a list of vendors here."""
    settings = get_settings()
    monkeypatch.setattr(settings, "speech_rpm", 10)
    monkeypatch.setattr(settings, "openai_speech_rpm", 200)
    monkeypatch.setattr(settings, "elevenlabs_rpm", 120)
    assert speak._pace_for("my", "Kore").rpm == 10
    assert speak._pace_for("en", "Kore").rpm == 200, "a Gemini voice carried to OpenAI"
    assert speak._pace_for("my", "eleven:M9Zx").rpm == 120


def test_a_line_is_not_reused_across_engines(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "gemini_api_key", "g-test")
    on_gemini = dubtrack.line_key("Hello there.", voice="Kore", language="en")
    monkeypatch.setattr(settings, "openai_api_key", "o-test")
    on_openai = dubtrack.line_key("Hello there.", voice="Kore", language="en")
    assert on_gemini != on_openai
    #: Burmese did not move, so nothing cached for it is lost.
    burmese = dubtrack.line_key("မင်္ဂလာပါ", voice="Kore", language="my")
    monkeypatch.setattr(settings, "openai_api_key", "")
    assert dubtrack.line_key("မင်္ဂလာပါ", voice="Kore", language="my") == burmese


@pytest.mark.usefixtures("both_keys")
async def test_openai_returns_pcm_the_pipeline_can_use(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def answer(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = request.content
        return httpx.Response(200, content=b"\x01\x00" * 2400)

    real = httpx.AsyncClient

    def client(**kw: Any) -> httpx.AsyncClient:
        return real(transport=httpx.MockTransport(answer), **kw)

    monkeypatch.setattr(httpx, "AsyncClient", client)
    pcm = await speak.say("Hi.", language="en", voice="Kore")
    assert len(pcm) == 4800
    assert seen["url"].endswith("/v1/audio/speech")
    assert b'"voice":"coral"' in seen["body"].replace(b" ", b"")
    assert b'"response_format":"pcm"' in seen["body"].replace(b" ", b"")


@pytest.mark.usefixtures("both_keys")
async def test_out_of_credit_is_not_retried_as_a_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"code": "insufficient_quota"}})

    real = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer), **kw)
    )
    from lumina.platform import failures

    with pytest.raises(speak.SpeechSpentError) as caught:
        await speak.say("Hi.", language="en", voice="Kore")
    assert not failures.transient(caught.value), "waiting does not put credit on the account"
    assert "insufficient_quota" not in failures.public(caught.value), "the vendor's words stay out"


@pytest.mark.usefixtures("both_keys")
async def test_openai_rate_limit_wait_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429, json={"error": {"message": "Rate limit reached. Please try again in 1.5s."}}
        )

    real = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer), **kw)
    )
    with pytest.raises(speak.SpeechBusyError) as caught:
        await speak.say("Hi.", language="en", voice="Kore")
    assert caught.value.retry_after == 2.5, "the service's wait, and a little more"


#: The real client, kept before any test swaps it, so a test can swap it more than once.
_REAL_CLIENT = httpx.AsyncClient


def _eleven(monkeypatch: pytest.MonkeyPatch, answer: Any) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return answer(request)

    def client(**kw: Any) -> httpx.AsyncClient:
        return _REAL_CLIENT(transport=httpx.MockTransport(record), **kw)

    monkeypatch.setattr(get_settings(), "elevenlabs_api_key", "el-key")
    monkeypatch.setattr(httpx, "AsyncClient", client)
    return seen


async def test_a_natural_voice_asks_elevenlabs_for_its_model_in_the_project_s_language(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Standard and Premium are the same voice on two models; the language is named, never
    guessed, so a Burmese line with English words in it is still read as Burmese."""
    pcm = b"\x01\x00" * 2400
    seen = _eleven(monkeypatch, lambda r: httpx.Response(200, content=pcm))

    assert await speak.say("မင်္ဂလာပါ", language="my", voice="eleven-turbo:VOICE1") == pcm
    assert await speak.say("မင်္ဂလာပါ", language="my", voice="eleven:VOICE1") == pcm

    import json

    turbo, full = (json.loads(r.content) for r in seen)
    assert seen[0].url.path == "/v1/text-to-speech/VOICE1"
    assert seen[0].url.params["output_format"] == "pcm_24000"
    assert seen[0].headers["xi-api-key"] == "el-key"
    assert (turbo["model_id"], full["model_id"]) == ("eleven_v4_turbo", "eleven_v4")
    assert turbo["language_code"] == "my"


async def test_a_spent_allowance_says_so_and_a_busy_one_waits_a_moment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    #: Imported before `httpx.AsyncClient` is swapped for a function: the Gemini SDK, which
    #: `failures` reaches, subclasses it on first import.
    import google.genai.errors  # noqa: F401

    from lumina.platform import failures

    _eleven(
        monkeypatch, lambda r: httpx.Response(401, json={"detail": {"status": "quota_exceeded"}})
    )
    with pytest.raises(speak.SpeechSpentError) as spent:
        await speak.say("hi", language="en", voice="eleven:VOICE1")
    assert failures.public(spent.value) == speak.ELEVEN_SPENT
    assert not failures.transient(spent.value), "waiting does not bring a month's allowance back"
    assert failures.explain(spent.value)[:2] == (402, speak.ELEVEN_SPENT)

    _eleven(monkeypatch, lambda r: httpx.Response(429, json={"detail": "too_many_concurrent"}))
    with pytest.raises(speak.SpeechBusyError) as busy:
        await speak.say("hi", language="en", voice="eleven:VOICE1")
    assert failures.transient(busy.value)
    assert busy.value.retry_after == 3.0, "a short wait, not a quota's half minute"


async def test_a_long_dub_queues_for_elevenlabs_instead_of_asking_all_at_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The plan takes a handful of requests at once and refuses the rest. Sixty lines asked
    for together used to be refused together, retried together, and fail; queued, they all
    come back."""
    import asyncio

    monkeypatch.setattr(get_settings(), "elevenlabs_concurrency", 4)
    in_flight = {"now": 0, "most": 0}
    pcm = b"\x01\x00" * 2400

    async def answer(request: httpx.Request) -> httpx.Response:
        in_flight["now"] += 1
        in_flight["most"] = max(in_flight["most"], in_flight["now"])
        try:
            if in_flight["now"] > 5:
                return httpx.Response(429, json={"detail": "too_many_concurrent_requests"})
            await asyncio.sleep(0.01)
            return httpx.Response(200, content=pcm)
        finally:
            in_flight["now"] -= 1

    def client(**kw: Any) -> httpx.AsyncClient:
        return _REAL_CLIENT(transport=httpx.MockTransport(answer), **kw)

    monkeypatch.setattr(get_settings(), "elevenlabs_api_key", "el-key")
    monkeypatch.setattr(httpx, "AsyncClient", client)

    clips = await speak.lines(
        [f"Line {i}." for i in range(60)], language="en", voice="eleven-turbo:VOICE1"
    )
    assert len(clips) == 60 and all(c == pcm for c in clips)
    assert in_flight["most"] <= 4, "never more in flight than the plan allows"


def test_busy_is_not_an_allowance_used_up() -> None:
    from lumina.platform import failures

    busy = speak.SpeechBusyError("eleven", "429 too_many_concurrent", retry_after=3.0)
    status, sentence, _ = failures.explain(busy)
    assert status == 503 and "busy" in sentence and "allowance" not in sentence
