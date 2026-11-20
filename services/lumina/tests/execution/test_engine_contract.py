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
    engine needs to run. `asked(seen)` reads the language the request named — None for an
    engine built for one language, which is never told it. `language` is the one it is asked
    to hear.
    """

    make: Callable[[], Any]
    configure: Callable[[pytest.MonkeyPatch], None]
    unset: Callable[[pytest.MonkeyPatch], None]
    answer: Callable[[pytest.MonkeyPatch, bool], dict[str, Any]]
    asked: Callable[[dict[str, Any]], str] | None
    language: str = "en"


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


def _paraformer(monkeypatch: pytest.MonkeyPatch, said: bool) -> dict[str, Any]:
    """Paraformer's tokens — English in sub-word pieces — each with where it starts, and the
    punctuation model's text, cut into two stretches the way the model hears a recording."""
    seen: dict[str, Any] = {}
    pieces = [
        local._Piece(0, ("light", "is", "fa@@", "st"), (0.2, 0.5, 0.8, 0.95), "light is fast."),
        local._Piece(
            1_400, ("but", "not", "in@@", "stant"), (0.1, 0.4, 0.7, 0.9), "but not instant."
        ),
    ]

    class Model:
        def heard(self, audio: Path) -> Any:
            seen["audio"] = audio
            return iter(pieces if said else [])

    monkeypatch.setattr(local.Paraformer, "_load", lambda self: Model())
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
    "paraformer": Case(
        make=transcribe.Paraformer,
        configure=lambda mp: _setting(mp, paraformer_model_dir="/models/paraformer-zh"),
        unset=lambda mp: _setting(mp, paraformer_model_dir=""),
        answer=_paraformer,
        #: Mandarin's own model: never told a language, and refuses the ones it cannot read.
        asked=None,
        language="zh",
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
        transcribe.Paraformer,
    ):
        assert engine.__name__ in covered, engine.__name__


@pytest.mark.parametrize("name", CASES)
async def test_what_an_engine_heard_comes_back_inside_the_recording(name, monkeypatch, wav):
    case = CASES[name]
    case.configure(monkeypatch)
    case.answer(monkeypatch, True)

    heard = await case.make().hear(wav, language=case.language, duration_ms=LONG_MS)

    assert isinstance(heard, lines.Heard)
    made = lines.finish(heard, get_pack(case.language))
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

    heard = await case.make().hear(wav, language=case.language, duration_ms=LONG_MS)

    assert lines.finish(heard, get_pack(case.language)) == [], name


@pytest.mark.parametrize("name", CASES)
async def test_an_engine_that_is_not_set_up_says_so(name, monkeypatch, wav):
    """Never an empty transcript, which reads as "your video has no speech in it". Local
    Whisper's "setting" is a model for the language, which Burmese deliberately lacks."""
    case = CASES[name]
    case.unset(monkeypatch)
    case.answer(monkeypatch, True)

    with pytest.raises(transcribe.NoSpeechError) as caught:
        await case.make().hear(
            wav, language="my" if name == "faster-whisper" else case.language, duration_ms=LONG_MS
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
    if case.asked is None:
        pytest.skip("built for one language: refuses the others (below)")
    case.configure(monkeypatch)
    seen = case.answer(monkeypatch, True)

    await case.make().hear(wav, language="ja", duration_ms=LONG_MS)

    pack = get_pack("ja")
    named = {"ja", pack.english_name, *pack.asr.decode.values()}
    asked = str(case.asked(seen))
    assert any(code == asked or (len(code) > 3 and code in asked) for code in named), (name, asked)


@pytest.mark.parametrize("language", ["en", "ja", "my"])
async def test_paraformer_refuses_a_language_it_does_not_read(language, monkeypatch, wav):
    """Mandarin's model, handed Japanese, would write it as Chinese characters with
    confidence: refused, so the next engine in the language's own list hears it."""
    CASES["paraformer"].configure(monkeypatch)
    _paraformer(monkeypatch, True)

    with pytest.raises(transcribe.NoSpeechError):
        await transcribe.Paraformer().hear(wav, language=language, duration_ms=LONG_MS)


async def test_paraformer_says_its_marks_were_read_not_heard(monkeypatch, wav):
    """Its punctuation is a second model's reading of the text, so its lines are made from the
    pauses (`lines.group`); the engines that hear their marks say nothing of the kind."""
    CASES["paraformer"].configure(monkeypatch)
    _paraformer(monkeypatch, True)

    heard = await transcribe.Paraformer().hear(wav, language="zh", duration_ms=LONG_MS)
    assert heard.words and heard.read_marks is True


def test_paraformer_characters_end_where_the_next_starts_or_soon_after() -> None:
    """Paraformer times only where each character starts. A pause between two shows as one,
    which is where `group` breaks a line."""
    piece = local._Piece(5_000, ("你", "好", "再", "见"), (0.0, 0.2, 1.5, 1.7), "你好。再见。")

    words = local._timed(piece)

    assert [w.text for w in words] == ["你", "好。", "再", "见。"]
    assert [(w.start_ms, w.end_ms) for w in words] == [
        (5_000, 5_200),
        (5_200, 5_200 + local.CHAR_MS),
        (6_500, 6_700),
        (6_700, 6_700 + local.CHAR_MS),
    ]
    made = lines.group(words, get_pack("zh"))
    assert [m.text for m in made] == ["你好。", "再见。"]


def test_paraformer_marks_are_dropped_rather_than_put_on_the_wrong_characters() -> None:
    """The punctuation model's text should differ only in its marks. When it differs in a
    character, no marks at all: lines then end on pauses, never mid-word on a stray comma."""
    piece = local._Piece(0, ("你", "好", "吗"), (0.0, 0.2, 0.4), "你们好吗？")  # noqa: RUF001

    assert [w.text for w in local._timed(piece)] == ["你", "好", "吗"]


def test_paraformer_keeps_the_space_between_english_words_in_a_chinese_line() -> None:
    piece = local._Piece(0, ("我", "用", "you@@", "tube", "music"), (0.0, 0.2, 0.4, 0.6, 0.9), "")

    words = local._timed(piece)

    assert [w.text for w in words] == ["我", "用", "youtube", " music"]
    assert words[2].start_ms == 400, "a word split in pieces starts where its first piece does"
