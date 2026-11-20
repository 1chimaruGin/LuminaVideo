"""Which engine reads which language, and what happens when none can.

The spread between engines is not a matter of taste. Whisper is at or near the state of the
art for English, Chinese, Japanese and Korean and costs about four cents an hour on Groq; its
published Burmese word error rate is above 80%. A bad ASR on a low-resource language does not
fail — it returns confident, fluent, wrong sentences, which for a subtitle nobody in the room
can read is the worst possible outcome.
"""

from __future__ import annotations

import pytest

from lumina.config import get_settings
from lumina.execution import transcribe
from lumina.intelligence.languages import get_pack, packs
from lumina.transcript import lines


@pytest.fixture
def keys(monkeypatch):
    """Turn engines on and off by their environment, as a deployment would."""

    def install(
        *,
        groq: str = "",
        eleven: str = "",
        local: str = "even-split",
        gemini: str = "",
        google_cloud: bool = False,
        paraformer: str = "",
    ) -> None:
        settings = get_settings()
        monkeypatch.setattr(settings, "groq_api_key", groq)
        monkeypatch.setattr(settings, "elevenlabs_api_key", eleven)
        monkeypatch.setattr(settings, "asr_engine", local)
        monkeypatch.setattr(settings, "gemini_api_key", gemini)
        monkeypatch.setattr(settings, "openai_api_key", "")
        monkeypatch.setattr(settings, "seamless_model_dir", "")
        monkeypatch.setattr(settings, "paraformer_model_dir", paraformer)
        monkeypatch.setattr(settings, "ai_order_transcribe", "")
        monkeypatch.setattr(settings, "google_credentials", "/tmp/sa.json" if google_cloud else "")
        monkeypatch.setattr(settings, "google_project", "a-project" if google_cloud else "")

    return install


async def _heard(engine, wav, *, language: str, duration_ms: int) -> list[lines.Segment]:
    """What an engine heard, made into lines the way the pipeline makes them."""
    raw = await engine.hear(wav, language=language, duration_ms=duration_ms)
    return lines.finish(raw, get_pack(language))


def test_every_language_names_an_engine_that_exists() -> None:
    """A pack asking for an engine nothing implements would fall through to the split
    silently, and the lane would refuse for a reason no error message explains."""
    known = {"paraformer", "whisper", "scribe", "google", "vertex", "seamless", "gemini", "openai"}
    for pack in packs():
        assert pack.asr.engines, f"{pack.code} names no engine"
        assert set(pack.asr.engines) <= known, f"{pack.code} wants {pack.asr.engines}"


def test_every_ranked_engine_has_a_model_to_run() -> None:
    """The bug the bench found: one `model_id` for a language that ranks several engines is
    one answer to several different questions, and `faster-whisper` was handed "scribe_v1"."""
    for pack in packs():
        for engine in pack.asr.engines:
            assert engine in pack.asr.models, f"{pack.code} ranks {engine} with no model"


def test_no_language_names_a_model_for_an_engine_it_does_not_rank() -> None:
    """Dead configuration drifts. Whisper has no Burmese entry precisely because it must never
    be reached for Burmese, and a stray model id there would quietly make it reachable."""
    for pack in packs():
        extra = set(pack.asr.models) - set(pack.asr.engines)
        assert not extra, f"{pack.code} carries unused models for {sorted(extra)}"


def test_burmese_never_falls_back_to_whisper(keys) -> None:
    """The whole reason the ranking is per language.

    With only Whisper configured, Burmese gets the split — which produces nothing and makes
    the lane refuse — rather than a fluent hallucination in a script the creator's audience
    reads and they cannot check.
    """
    keys(groq="gsk-test")
    assert isinstance(transcribe.transcriber(language="my"), transcribe.EvenSplit)
    assert "whisper" not in get_pack("my").asr.engines
    #: OpenAI's is Whisper too, so the same rule holds for it.
    assert "openai" not in get_pack("my").asr.engines


def test_burmese_uses_scribe_when_it_is_available(keys) -> None:
    keys(eleven="sk-test")
    assert isinstance(transcribe.transcriber(language="my"), transcribe.Scribe)


@pytest.mark.parametrize("code", ["en", "ja", "zh", "ko"])
def test_the_well_served_languages_take_the_cheap_engine_first(keys, code: str) -> None:
    """Whisper is both the best and by far the cheapest for these, so it leads. Preferring
    Scribe here would multiply the bill for no accuracy."""
    keys(groq="gsk-test", eleven="sk-test")
    assert isinstance(transcribe.transcriber(language=code), transcribe.HostedWhisper)


@pytest.mark.parametrize("code", ["en", "ja", "zh", "ko"])
def test_they_fall_back_to_scribe_rather_than_refusing(keys, code: str) -> None:
    keys(eleven="sk-test")
    assert isinstance(transcribe.transcriber(language=code), transcribe.Scribe)


def test_thai_prefers_scribe_but_will_take_whisper(keys) -> None:
    keys(groq="gsk-test", eleven="sk-test")
    assert isinstance(transcribe.transcriber(language="th"), transcribe.Scribe)
    keys(groq="gsk-test")
    assert isinstance(transcribe.transcriber(language="th"), transcribe.HostedWhisper)


def test_with_nothing_configured_every_language_gets_the_split(keys) -> None:
    """The default a fresh checkout is in: no keys, no model download, no network, and the
    pipeline still runs end to end."""
    keys()
    for pack in packs():
        assert isinstance(transcribe.transcriber(language=pack.code), transcribe.EvenSplit)


def test_the_split_refuses_rather_than_inventing_words(keys) -> None:
    """It distributes text it was handed. Handed none, it returns none — the lanes then say
    so. An earlier version returned a "No speech detected" sentence, which passed the
    emptiness check and became the script."""
    keys()
    engine = transcribe.transcriber(language="en")
    assert engine.name == "even-split"


def test_a_local_model_stands_in_for_hosted_whisper(keys) -> None:
    """`ASR_ENGINE=whisper` is the self-hosted path. It satisfies the same slot in the
    ranking, so a language wanting Whisper gets it without knowing where it runs."""
    keys(local="whisper")
    assert isinstance(transcribe.transcriber(language="en"), transcribe.LocalWhisper)
    # ...and still does not get used for the language it cannot read.
    assert isinstance(transcribe.transcriber(language="my"), transcribe.EvenSplit)


def test_chinese_takes_paraformer_first_where_it_is_set_up(keys) -> None:
    """Built for Mandarin, timed a character at a time and free to run: ahead of hosted
    Whisper for Chinese, and never reached for a language it does not read."""
    keys(groq="gsk-test", paraformer="/models/paraformer-zh")
    assert isinstance(transcribe.transcriber(language="zh"), transcribe.Paraformer)
    for code in ("en", "ja", "ko"):
        assert isinstance(transcribe.transcriber(language=code), transcribe.HostedWhisper)
    keys(groq="gsk-test")
    assert isinstance(transcribe.transcriber(language="zh"), transcribe.HostedWhisper)


ENGINES = (
    transcribe.HostedWhisper,
    transcribe.OpenAIWhisper,
    transcribe.Scribe,
    transcribe.GoogleChirp,
    transcribe.VertexGemini,
    transcribe.Gemini,
    transcribe.LocalWhisper,
    transcribe.Seamless,
    transcribe.Paraformer,
    transcribe.EvenSplit,
)


@pytest.mark.parametrize("engine", ENGINES, ids=lambda e: e.__name__)
def test_every_engine_says_what_it_can_do(engine) -> None:
    """The registry chooses by what an engine declares, so one that declares nothing — or
    declares itself hosted while running here — would be chosen wrongly without a word."""
    assert isinstance(engine.hears, transcribe.Hears)
    local = engine in (
        transcribe.LocalWhisper,
        transcribe.Seamless,
        transcribe.Paraformer,
        transcribe.EvenSplit,
    )
    assert engine.hears.runs == ("here" if local else "hosted")


def test_a_file_in_no_named_language_goes_only_to_an_engine_that_detects_it(keys) -> None:
    """Whisper and Scribe are told the language; handed `auto`, they would force one language
    onto a file that may hold two. Only the engines that find the languages themselves."""
    keys(groq="gsk-test", eleven="sk-test")
    assert isinstance(transcribe.transcriber(language=transcribe.AUTO), transcribe.EvenSplit)
    keys(groq="gsk-test", google_cloud=True)
    assert isinstance(transcribe.transcriber(language=transcribe.AUTO), transcribe.VertexGemini)
    keys(groq="gsk-test", google_cloud=True, gemini="g-test")
    assert isinstance(transcribe.transcriber(language=transcribe.AUTO), transcribe.Gemini)


def test_an_engine_with_a_limit_on_one_request_says_so() -> None:
    """The engines sent the file inline, or under an upload cap, are heard a piece at a time
    (`hearing.heard`); the ones that upload or run here take the whole recording."""
    limited = {e.__name__ for e in ENGINES if e.hears.longest_s is not None}
    assert limited == {"HostedWhisper", "OpenAIWhisper", "Scribe", "GoogleChirp", "VertexGemini"}
    assert transcribe.GoogleChirp.hears.longest_s < 60, "under Google's one-minute cap"


async def test_vertex_says_when_its_answer_cannot_be_read(monkeypatch, wav, keys) -> None:
    """Not an empty transcript: that told the creator the video had no speech in it."""
    from lumina.platform import failures
    from lumina.platform.ai.vendors import google

    keys(google_cloud=True)
    monkeypatch.setattr(google, "_google_token", lambda path: "token")
    _stub(monkeypatch, {"candidates": [{"content": {"parts": [{"text": "not json"}]}}]}, {})

    with pytest.raises(transcribe.UnreadableAnswerError) as caught:
        await transcribe.VertexGemini().hear(wav, language="my", duration_ms=1_000)
    assert failures.transient(caught.value), "a model asked for JSON writes it anew next time"
    assert failures.public(caught.value) == caught.value.message


async def test_vertex_hearing_nothing_is_an_empty_answer(monkeypatch, wav, keys) -> None:
    """An empty array is the model saying it heard no speech, which the prompt asks for."""
    from lumina.platform.ai.vendors import google

    keys(google_cloud=True)
    monkeypatch.setattr(google, "_google_token", lambda path: "token")
    _stub(monkeypatch, {"candidates": [{"content": {"parts": [{"text": "[]"}]}}]}, {})

    heard = await transcribe.VertexGemini().hear(wav, language="my", duration_ms=1_000)
    assert heard == transcribe.Heard()


# ----------------------------------------------------------------- what the adapters parse


@pytest.fixture
def wav(tmp_path):
    """A file to hand the adapter. Its bytes never reach a real server."""
    path = tmp_path / "speech.wav"
    path.write_bytes(b"RIFF....WAVE")
    return path


def _stub(monkeypatch, payload: dict, seen: dict) -> None:
    """Answer any POST with `payload`, recording what was sent."""
    import httpx

    class Reply:
        status_code = 200

        def json(self) -> dict:
            return payload

        def raise_for_status(self) -> None:
            return None

    class Client:
        def __init__(self, *a, **kw) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a) -> None:
            return None

        async def post(self, url, **kw):
            seen.update(url=url, **kw)
            return Reply()

    monkeypatch.setattr(httpx, "AsyncClient", Client)


async def test_whisper_asks_for_the_language_rather_than_letting_it_guess(monkeypatch, wav, keys):
    """Whisper's own detection is a coin toss between Chinese and Japanese on a short clip,
    and guessing wrong produces fluent output in the wrong script rather than an error."""
    keys(groq="gsk-test")
    seen: dict = {}
    _stub(monkeypatch, {"segments": [{"start": 0.5, "end": 2.0, "text": " Hello there. "}]}, seen)

    out = await _heard(transcribe.HostedWhisper(), wav, language="ja", duration_ms=3000)

    assert seen["data"]["language"] == "ja"
    assert seen["data"]["model"] == "whisper-large-v3-turbo"
    assert seen["data"]["response_format"] == "verbose_json"
    assert "groq.com" in seen["url"]
    # Trimmed, and in milliseconds.
    assert out == [lines.Segment(text="Hello there.", start_ms=500, duration_ms=1500)]


async def test_openai_whisper_is_the_same_engine_at_openai(monkeypatch, wav, keys):
    """Same request, same filters; OpenAI's address, key and timestamped model."""
    keys()
    monkeypatch.setattr(get_settings(), "openai_api_key", "sk-test")
    seen: dict = {}
    _stub(monkeypatch, {"segments": [{"start": 0.5, "end": 2.0, "text": " Hello there. "}]}, seen)

    out = await _heard(transcribe.OpenAIWhisper(), wav, language="en", duration_ms=3000)

    assert seen["url"] == "https://api.openai.com/v1/audio/transcriptions"
    assert seen["headers"]["Authorization"] == "Bearer sk-test"
    assert seen["data"]["model"] == "whisper-1", "the OpenAI model that returns timings"
    assert seen["data"]["response_format"] == "verbose_json"
    assert seen["data"]["language"] == "en"
    assert out == [lines.Segment(text="Hello there.", start_ms=500, duration_ms=1500)]


def test_openai_transcribes_where_nothing_measured_is_configured(monkeypatch, keys) -> None:
    """Last in every list it is in: a server whose only key is OpenAI's still makes subtitles
    in English, and Burmese still refuses rather than hallucinate."""
    keys()
    monkeypatch.setattr(get_settings(), "openai_api_key", "sk-test")
    assert isinstance(transcribe.transcriber(language="en"), transcribe.OpenAIWhisper)
    assert isinstance(transcribe.transcriber(language="my"), transcribe.EvenSplit)
    keys(groq="gsk-test")
    assert isinstance(transcribe.transcriber(language="en"), transcribe.HostedWhisper)
    assert not isinstance(transcribe.transcriber(language="en"), transcribe.OpenAIWhisper)


async def test_whisper_drops_the_empty_segments_it_emits_on_silence(monkeypatch, wav, keys):
    keys(groq="gsk-test")
    _stub(
        monkeypatch,
        {
            "segments": [
                {"start": 0.0, "end": 1.0, "text": "   "},
                {"start": 1.0, "end": 2.0, "text": "Real words."},
            ]
        },
        {},
    )
    out = await _heard(transcribe.HostedWhisper(), wav, language="en", duration_ms=2000)
    assert [s.text for s in out] == ["Real words."]


async def test_scribe_groups_words_into_lines_on_the_pauses(monkeypatch, wav, keys):
    """Scribe times every word. One caption per word would be unreadable, so they are grouped
    where the speaker actually paused."""
    keys(eleven="sk-test")
    words = [
        {"type": "word", "text": "Light", "start": 0.0, "end": 0.4},
        {"type": "word", "text": "is", "start": 0.4, "end": 0.6},
        {"type": "word", "text": "fast.", "start": 0.6, "end": 1.0},
        # A second and a half of silence: a new line.
        {"type": "word", "text": "But", "start": 2.5, "end": 2.8},
        {"type": "word", "text": "not", "start": 2.8, "end": 3.0},
        {"type": "word", "text": "instant.", "start": 3.0, "end": 3.6},
        {"type": "spacing", "text": " ", "start": 3.6, "end": 3.7},
    ]
    seen: dict = {}
    _stub(monkeypatch, {"words": words}, seen)

    out = await _heard(transcribe.Scribe(), wav, language="en", duration_ms=4000)

    assert seen["data"]["timestamps_granularity"] == "word"
    assert [s.text for s in out] == ["Light is fast.", "But not instant."]
    assert out[0].start_ms == 0 and out[0].end_ms == 1000
    assert out[1].start_ms == 2500


async def test_scribe_does_not_put_spaces_into_a_script_that_has_none(monkeypatch, wav, keys):
    """Joining Burmese words with spaces is a spelling error, not a formatting choice — the
    language is written continuously. The pack already knows; the adapter asks it."""
    keys(eleven="sk-test")
    words = [
        {"type": "word", "text": "မြန်မာ", "start": 0.0, "end": 0.5},
        {"type": "word", "text": "စာ", "start": 0.5, "end": 0.9},
    ]
    _stub(monkeypatch, {"words": words}, {})
    out = await _heard(transcribe.Scribe(), wav, language="my", duration_ms=1000)
    assert [s.text for s in out] == ["မြန်မာစာ"]


async def test_scribe_breaks_a_speaker_who_never_pauses(monkeypatch, wav, keys):
    """Otherwise one unbroken delivery becomes a single caption the length of the video."""
    keys(eleven="sk-test")
    words = [
        {"type": "word", "text": f"w{i}", "start": i * 0.4, "end": i * 0.4 + 0.4} for i in range(40)
    ]
    _stub(monkeypatch, {"words": words}, {})
    out = await _heard(transcribe.Scribe(), wav, language="en", duration_ms=16_000)
    assert len(out) > 1
    assert all(s.duration_ms <= lines.MAX_MS + 500 for s in out)


def test_a_server_reports_what_it_can_hear_language_by_language(keys) -> None:
    """`/projects/languages` drives the editor's "this server cannot listen" banner, and a
    single yes/no would be wrong on every mixed deployment — which is all of them, since the
    cheap engine covers four languages and not the fifth."""
    keys(groq="gsk-test")
    assert transcribe.can_hear("en") is True
    assert transcribe.can_hear("ja") is True
    assert transcribe.can_hear("my") is False, "Groq alone cannot read Burmese"

    keys(groq="gsk-test", eleven="sk-test")
    assert all(transcribe.can_hear(p.code) for p in packs())

    keys()
    assert not any(transcribe.can_hear(p.code) for p in packs())
