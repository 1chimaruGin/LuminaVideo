"""What every transcription engine must do, checked the same way for each of them.

The engines differ in everything the code above them must not care about — how they are called,
what they answer with, how they time it. So each is held to one contract, with its own API's
replies stood in for (written in the shape each API documents, not recorded from it — nothing
here touches the network):

- What it heard comes back as a `Heard`, every time inside the recording it was handed.
- A recording with no speech in it comes back as nothing a subtitle is made from.
- Without its key (or its model) it says it is not set up — never an empty transcript.
- It is told the language it was asked to hear, not left to guess it.

A new engine is a new `Case` below, and the contract runs on it.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from lumina.config import get_settings
from lumina.execution import transcribe
from lumina.intelligence.languages import get_pack
from lumina.platform.ai.vendors import google, local
from lumina.transcript import lines

#: How long the recording each engine is handed is, as far as it is told.
LONG_MS = 3_000

#: What each engine "heard" when someone spoke: two sentences inside the recording.
SAID = [("Light is fast.", 0.2, 1.1), ("But not instant.", 1.5, 2.6)]


@dataclass(frozen=True)
class Case:
    """One engine, and how to stand in for its API.

    `answer(monkeypatch, said)` installs a reply — with speech when `said`, with none when not
    — and returns a dict the request is recorded in. `unset(monkeypatch)` takes away what the
    engine needs to run. `asked(seen)` reads the language the request named.
    """

    make: Callable[[], Any]
    configure: Callable[[pytest.MonkeyPatch], None]
    unset: Callable[[pytest.MonkeyPatch], None]
    answer: Callable[[pytest.MonkeyPatch, bool], dict[str, Any]]
    asked: Callable[[dict[str, Any]], str]


def _setting(monkeypatch: pytest.MonkeyPatch, **values: str) -> None:
    for name, value in values.items():
        monkeypatch.setattr(get_settings(), name, value)


def _http(monkeypatch: pytest.MonkeyPatch, payload: dict[str, Any]) -> dict[str, Any]:
    """Answer any POST with `payload`, recording what was sent."""
    import httpx

    seen: dict[str, Any] = {}

    class Reply:
        status_code = 200
        text = json.dumps(payload)

        def json(self) -> dict[str, Any]:
            return payload

    class Client:
        def __init__(self, *a: Any, **kw: Any) -> None:
            pass

        async def __aenter__(self) -> Client:
            return self

        async def __aexit__(self, *a: Any) -> None:
            return None

        async def post(self, url: str, **kw: Any) -> Reply:
            seen.update(url=url, **kw)
            return Reply()

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    return seen


# ------------------------------------------------------------------------- each API's replies


def _whisper(monkeypatch: pytest.MonkeyPatch, said: bool) -> dict[str, Any]:
    segments = [
        {"text": f" {text} ", "start": a, "end": b, "no_speech_prob": 0.01} for text, a, b in SAID
    ]
    return _http(monkeypatch, {"segments": segments if said else []})


def _scribe(monkeypatch: pytest.MonkeyPatch, said: bool) -> dict[str, Any]:
    words = [
        {"type": "word", "text": word, "start": a + i * 0.2, "end": a + i * 0.2 + 0.18}
        for text, a, _ in SAID
        for i, word in enumerate(text.split())
    ]
    return _http(monkeypatch, {"words": words if said else []})


def _chirp(monkeypatch: pytest.MonkeyPatch, said: bool) -> dict[str, Any]:
    monkeypatch.setattr(google, "_google_token", lambda path: "token")
    words = [
        {
            "word": word,
            "startOffset": f"{a + i * 0.2:.1f}s",
            "endOffset": f"{a + i * 0.2 + 0.2:.1f}s",
        }
        for text, a, _ in SAID
        for i, word in enumerate(text.split())
    ]
    results = [{"alternatives": [{"words": words}]}] if said else []
    return _http(monkeypatch, {"results": results})


def _vertex(monkeypatch: pytest.MonkeyPatch, said: bool) -> dict[str, Any]:
    monkeypatch.setattr(google, "_google_token", lambda path: "token")
    rows = [{"text": text, "start": a, "end": b} for text, a, b in SAID] if said else []
    return _http(
        monkeypatch, {"candidates": [{"content": {"parts": [{"text": json.dumps(rows)}]}}]}
    )


def _gemini(monkeypatch: pytest.MonkeyPatch, said: bool) -> dict[str, Any]:
    seen: dict[str, Any] = {}
    words = [
        SimpleNamespace(
            type="word_info",
            text=word,
            start_offset=f"{a + i * 0.2:.1f}s",
            end_offset=f"{a + i * 0.2 + 0.2:.1f}s",
        )
        for text, a, _ in SAID
        for i, word in enumerate(text.split())
    ]
    content = SimpleNamespace(annotations=words if said else [])
    interaction = SimpleNamespace(
        steps=[SimpleNamespace(content=[content])],
        output_text=" ".join(t for t, *_ in SAID) if said else "",
    )

    async def upload(file: str) -> Any:
        return SimpleNamespace(uri="files/abc", mime_type="audio/x-wav")

    async def create(**kw: Any) -> Any:
        seen.update(kw)
        return interaction

    made = SimpleNamespace(
        aio=SimpleNamespace(
            files=SimpleNamespace(upload=upload), interactions=SimpleNamespace(create=create)
        )
    )
    monkeypatch.setattr(google, "client", lambda *a, **k: made)
    return seen


def _faster_whisper(monkeypatch: pytest.MonkeyPatch, said: bool) -> dict[str, Any]:
    seen: dict[str, Any] = {}

    class Model:
        def transcribe(self, audio: str, **kw: Any) -> tuple[list[Any], Any]:
            seen.update(kw)
            segments = [SimpleNamespace(text=f" {t} ", start=a, end=b) for t, a, b in SAID]
            return (segments if said else []), None

    monkeypatch.setattr(local.LocalWhisper, "_load", lambda self, model_id: Model())
    return seen


def _seamless(monkeypatch: pytest.MonkeyPatch, said: bool) -> dict[str, Any]:
    seen: dict[str, Any] = {}
    segments = [
        {"text": t, "start_ms": round(a * 1000), "duration_ms": round((b - a) * 1000)}
        for t, a, b in SAID
    ]

    class Process:
        returncode = 0

        async def communicate(self, job: bytes) -> tuple[bytes, bytes]:
            seen.update(json.loads(job))
            return json.dumps({"segments": segments if said else [], "device": "cpu"}).encode(), b""

    async def started(*a: Any, **kw: Any) -> Process:
        return Process()

    monkeypatch.setattr(local.asyncio, "create_subprocess_exec", started)
    return seen


def _google_cloud(monkeypatch: pytest.MonkeyPatch) -> None:
    _setting(monkeypatch, google_credentials="/tmp/sa.json", google_project="a-project")


def _no_google_cloud(monkeypatch: pytest.MonkeyPatch) -> None:
    _setting(monkeypatch, google_credentials="", google_project="")


CASES: dict[str, Case] = {
    "whisper": Case(
        make=transcribe.HostedWhisper,
        configure=lambda mp: _setting(mp, groq_api_key="gsk-test"),
        unset=lambda mp: _setting(mp, groq_api_key=""),
        answer=_whisper,
        asked=lambda seen: seen["data"]["language"],
    ),
    "openai": Case(
        make=transcribe.OpenAIWhisper,
        configure=lambda mp: _setting(mp, openai_api_key="sk-test"),
        unset=lambda mp: _setting(mp, openai_api_key=""),
        answer=_whisper,
        asked=lambda seen: seen["data"]["language"],
    ),
    "scribe": Case(
        make=transcribe.Scribe,
        configure=lambda mp: _setting(mp, elevenlabs_api_key="sk-test"),
        unset=lambda mp: _setting(mp, elevenlabs_api_key=""),
        answer=_scribe,
        asked=lambda seen: seen["data"]["language_code"],
    ),
    "chirp": Case(
        make=transcribe.GoogleChirp,
        configure=_google_cloud,
        unset=_no_google_cloud,
        answer=_chirp,
        asked=lambda seen: seen["json"]["config"]["languageCodes"][0],
    ),
    "vertex": Case(
        make=transcribe.VertexGemini,
        configure=_google_cloud,
        unset=_no_google_cloud,
        answer=_vertex,
        #: Asked in words, in the prompt, by the language's English name.
        asked=lambda seen: seen["json"]["contents"][0]["parts"][1]["text"],
    ),
    "gemini": Case(
        make=transcribe.Gemini,
        configure=lambda mp: _setting(mp, gemini_api_key="g-test"),
        unset=lambda mp: _setting(mp, gemini_api_key=""),
        answer=_gemini,
        asked=lambda seen: seen["generation_config"]["transcription_config"]["language_codes"][0],
    ),
    "faster-whisper": Case(
        make=transcribe.LocalWhisper,
        configure=lambda mp: None,
        #: Nothing to unset but the model: a language with no Whisper model named has none.
        unset=lambda mp: None,
        answer=_faster_whisper,
        asked=lambda seen: seen["language"],
    ),
    "seamless": Case(
        make=transcribe.Seamless,
        configure=lambda mp: _setting(
            mp, seamless_model_dir="/models/seamless", seamless_python="/bin/python"
        ),
        unset=lambda mp: _setting(mp, seamless_model_dir="", seamless_python=""),
        answer=_seamless,
        asked=lambda seen: seen["language"],
    ),
}


@pytest.fixture
def wav(tmp_path: Path) -> Path:
    """A file to hand the engine. Its bytes never reach a real server."""
    path = tmp_path / "speech.wav"
    path.write_bytes(b"RIFF....WAVE")
    return path


def test_every_engine_the_registry_can_choose_is_held_to_the_contract() -> None:
    """A new engine is not done until it is a `Case` here."""
    covered = {type(case.make()).__name__ for case in CASES.values()}
    for engine in (
        transcribe.HostedWhisper,
        transcribe.OpenAIWhisper,
        transcribe.Scribe,
        transcribe.GoogleChirp,
        transcribe.VertexGemini,
        transcribe.Gemini,
        transcribe.LocalWhisper,
        transcribe.Seamless,
    ):
        assert engine.__name__ in covered, engine.__name__


@pytest.mark.parametrize("name", CASES)
async def test_what_an_engine_heard_comes_back_inside_the_recording(name, monkeypatch, wav):
    case = CASES[name]
    case.configure(monkeypatch)
    case.answer(monkeypatch, True)

    heard = await case.make().hear(wav, language="en", duration_ms=LONG_MS)

    assert isinstance(heard, lines.Heard)
    made = lines.finish(heard, get_pack("en"))
    assert made, f"{name} heard speech and gave no lines"
    for line in made:
        assert line.start_ms >= 0 and line.end_ms <= LONG_MS, f"{name}: {line} is outside"
        assert all(0 <= w.start_ms <= w.end_ms <= LONG_MS for w in line.words), name
    assert " ".join(line.text for line in made).count("fast") == 1, f"{name} lost or doubled words"


@pytest.mark.parametrize("name", CASES)
async def test_a_recording_with_no_speech_makes_no_subtitles(name, monkeypatch, wav):
    """Not a line reading "No speech", not a line with nothing in it: nothing."""
    case = CASES[name]
    case.configure(monkeypatch)
    case.answer(monkeypatch, False)

    heard = await case.make().hear(wav, language="en", duration_ms=LONG_MS)

    assert lines.finish(heard, get_pack("en")) == [], name


@pytest.mark.parametrize("name", CASES)
async def test_an_engine_that_is_not_set_up_says_so(name, monkeypatch, wav):
    """Never an empty transcript, which reads as "your video has no speech in it". Local
    Whisper's "setting" is a model for the language, which Burmese deliberately lacks."""
    case = CASES[name]
    case.unset(monkeypatch)
    case.answer(monkeypatch, True)

    with pytest.raises(transcribe.NoSpeechError) as caught:
        await case.make().hear(
            wav, language="my" if name == "faster-whisper" else "en", duration_ms=LONG_MS
        )
    assert caught.value.configured is False


async def test_gemini_words_without_times_are_an_answer_that_cannot_be_used(monkeypatch, wav):
    """Not one line covering the whole recording, which it used to be: an hour's transcript
    on screen for an hour. Said so, and tried again."""
    from types import SimpleNamespace

    from lumina.platform import failures

    CASES["gemini"].configure(monkeypatch)
    untimed = SimpleNamespace(
        steps=[SimpleNamespace(content=[SimpleNamespace(annotations=[])])],
        output_text="Light is fast. But not instant.",
    )

    async def upload(file: str) -> Any:
        return SimpleNamespace(uri="files/abc", mime_type="audio/x-wav")

    async def create(**kw: Any) -> Any:
        return untimed

    made = SimpleNamespace(
        aio=SimpleNamespace(
            files=SimpleNamespace(upload=upload), interactions=SimpleNamespace(create=create)
        )
    )
    monkeypatch.setattr(google, "client", lambda *a, **k: made)

    with pytest.raises(transcribe.UnreadableAnswerError) as caught:
        await transcribe.Gemini().hear(wav, language="en", duration_ms=LONG_MS)
    assert failures.transient(caught.value)


@pytest.mark.parametrize("name", CASES)
async def test_an_engine_is_told_the_language_it_was_asked_to_hear(name, monkeypatch, wav):
    """Named, never left to detection: Whisper's guess on a short clip is a coin toss between
    Chinese and Japanese, and a wrong guess is fluent text in the wrong script."""
    case = CASES[name]
    case.configure(monkeypatch)
    seen = case.answer(monkeypatch, True)

    await case.make().hear(wav, language="ja", duration_ms=LONG_MS)

    pack = get_pack("ja")
    named = {"ja", pack.english_name, *pack.asr.decode.values()}
    asked = str(case.asked(seen))
    assert any(code == asked or (len(code) > 3 and code in asked) for code in named), (name, asked)
