"""What every speech engine must do, checked the same way for each of them.

The engines differ in everything `speak` must not care about — how they are called, what they
answer with, how each says no. So each is held to one contract, with its own API's replies
stood in for (written in the shape each API documents, not recorded from it — nothing here
touches the network):

- It says the line it was handed, in the voice it was asked for, and what comes back is audio
  `speak` can lay on a track.
- It declares what it speaks and how fast it may be asked, and is ready exactly when its key
  is there.
- Without its key it says it is not set up, and asks nobody.
- Each kind of no comes back as its type: busy and faltered are asked again, spent and
  rejected are not, an answer with no audio in it is tried again — and the vendor's own words
  never reach the creator.

A new engine is a new `Case` below, and the contract runs on it.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import httpx
import multidict
import pytest
import yarl

from lumina.config import get_settings
from lumina.execution import speak
from lumina.platform import ai, failures
from lumina.platform.ai import speech
from lumina.platform.ai.vendors import edge, elevenlabs, google, house, openai

#: The line every engine is asked to say.
LINE = "Light is fast."

#: In every refusal's body, so a test can tell whether the vendor's own words got out.
VENDOR_WORDS = "zqx-vendor-detail"

#: A tenth of a second of `speak.RATE` samples: what each engine "said".
SAMPLES = b"\x01\x02" * (speak.RATE // 10)

#: Each kind of no, and whether the same line asked again shortly may yet be said.
KINDS: dict[str, tuple[type[Exception], bool]] = {
    "busy": (speech.SpeechBusyError, True),
    "faltered": (speech.SpeechFalteredError, True),
    "spent": (speech.SpeechSpentError, False),
    "rejected": (speech.SpeechRejectedError, False),
    "empty": (speech.EmptyResponseError, True),
}


@dataclass(frozen=True)
class Case:
    """One engine, and how to stand in for its API.

    `answer(monkeypatch, kind)` installs a reply — the line said when `kind` is "said", or one
    of `KINDS` — and returns a dict the request is recorded in, with the `text` and `voice`
    it named. `voice` and `model` are what `ai.voice_named` would hand the engine.
    """

    make: Callable[[], Any]
    configure: Callable[[pytest.MonkeyPatch], None]
    unset: Callable[[pytest.MonkeyPatch], None]
    answer: Callable[[pytest.MonkeyPatch, str], dict[str, Any]]
    voice: str
    model: str = ""
    #: Kinds of no this engine's service has no way to say — Edge has no account to spend.
    never: frozenset[str] = frozenset()


def _setting(monkeypatch: pytest.MonkeyPatch, **values: str) -> None:
    for name, value in values.items():
        monkeypatch.setattr(get_settings(), name, value)


#: The real client, kept before any test swaps it.
_REAL_CLIENT = httpx.AsyncClient


def _http(
    monkeypatch: pytest.MonkeyPatch,
    reply: httpx.Response,
    read: Callable[[httpx.Request], dict[str, Any]],
) -> dict[str, Any]:
    """Answer every request with `reply`, recording what the last one named (`read`)."""
    seen: dict[str, Any] = {}

    def record(request: httpx.Request) -> httpx.Response:
        seen.update(read(request))
        return reply

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: _REAL_CLIENT(transport=httpx.MockTransport(record), **kw),
    )
    return seen


# ------------------------------------------------------------------------- each API's replies


def _openai(monkeypatch: pytest.MonkeyPatch, kind: str) -> dict[str, Any]:
    def error(code: str, message: str) -> dict[str, Any]:
        return {"error": {"code": code, "message": f"{message} {VENDOR_WORDS}"}}

    replies = {
        "said": httpx.Response(200, content=SAMPLES),
        "busy": httpx.Response(429, json=error("rate_limit", "Please try again in 1.5s.")),
        "spent": httpx.Response(429, json=error("insufficient_quota", "Out of credit.")),
        "faltered": httpx.Response(503, json=error("server_error", "Overloaded.")),
        "rejected": httpx.Response(400, json=error("invalid_value", "No such voice.")),
        "empty": httpx.Response(200, content=b""),
    }

    def read(request: httpx.Request) -> dict[str, Any]:
        body = json.loads(request.content)
        return {"text": body["input"], "voice": body["voice"]}

    return _http(monkeypatch, replies[kind], read)


def _eleven(monkeypatch: pytest.MonkeyPatch, kind: str) -> dict[str, Any]:
    def error(status: str) -> dict[str, Any]:
        return {"detail": {"status": status, "message": VENDOR_WORDS}}

    replies = {
        "said": httpx.Response(200, content=SAMPLES),
        "busy": httpx.Response(429, json=error("too_many_concurrent_requests")),
        "spent": httpx.Response(401, json=error("quota_exceeded")),
        "faltered": httpx.Response(500, json=error("internal_error")),
        "rejected": httpx.Response(400, json=error("voice_not_found")),
        "empty": httpx.Response(200, content=b""),
    }

    def read(request: httpx.Request) -> dict[str, Any]:
        #: The voice is in the address, not the body.
        return {
            "text": json.loads(request.content)["text"],
            "voice": request.url.path.rsplit("/", 1)[-1],
        }

    return _http(monkeypatch, replies[kind], read)


def _gemini(monkeypatch: pytest.MonkeyPatch, kind: str) -> dict[str, Any]:
    from google.genai import errors

    #: Fresh for each test: a model refused as busy is skipped until its wait is over.
    monkeypatch.setattr(speech, "SPENT", {})

    def error(code: int, status: str, message: str) -> Exception:
        body = {"error": {"code": code, "status": status, "message": f"{message} {VENDOR_WORDS}"}}
        return (errors.ServerError if code >= 500 else errors.ClientError)(code, body)

    def audio(data: bytes) -> Any:
        part = SimpleNamespace(inline_data=SimpleNamespace(data=data))
        return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[part]))])

    replies: dict[str, Any] = {
        #: A whole WAV file, as the newer models send — `speak` unwraps it.
        "said": audio(speak.wav(SAMPLES)),
        "busy": error(429, "RESOURCE_EXHAUSTED", "Quota exceeded. Please retry in 7s."),
        "spent": error(429, "RESOURCE_EXHAUSTED", "Your project has exceeded its spending cap."),
        "faltered": error(503, "UNAVAILABLE", "The model is overloaded."),
        "rejected": error(400, "INVALID_ARGUMENT", "Voice name is not supported."),
        "empty": SimpleNamespace(candidates=[]),
    }
    seen: dict[str, Any] = {}

    async def generate_content(*, model: str, contents: str, config: Any) -> Any:
        seen.update(
            text=contents,
            voice=config.speech_config.voice_config.prebuilt_voice_config.voice_name,
        )
        reply = replies[kind]
        if isinstance(reply, Exception):
            raise reply
        return reply

    models = SimpleNamespace(generate_content=generate_content)
    made = SimpleNamespace(aio=SimpleNamespace(models=models))
    monkeypatch.setattr(google, "client", lambda *a, **k: made)
    return seen


def _edge(monkeypatch: pytest.MonkeyPatch, kind: str) -> dict[str, Any]:
    """The edge-tts library, stood in for: it streams audio pieces, or raises. Its real answer
    is an MP3 (tested on its own in `test_edge_voice`); a WAV here keeps the samples exact."""
    import aiohttp
    import edge_tts
    from edge_tts import exceptions

    def blocked() -> Exception:
        info = aiohttp.RequestInfo(
            url=yarl.URL("wss://speech.platform.bing.com/"),
            method="GET",
            headers=multidict.CIMultiDictProxy(multidict.CIMultiDict()),
        )
        return aiohttp.ClientResponseError(info, (), status=403, message=VENDOR_WORDS)

    replies: dict[str, Any] = {
        "said": [speak.wav(SAMPLES)],
        "busy": blocked(),
        "faltered": exceptions.WebSocketError(VENDOR_WORDS),
        "rejected": ValueError(f"Invalid voice '{VENDOR_WORDS}'."),
        "empty": exceptions.NoAudioReceived(VENDOR_WORDS),
    }
    seen: dict[str, Any] = {}

    class Communicate:
        def __init__(self, text: str, voice: str, **_: Any) -> None:
            reply = replies[kind]
            #: The library checks the voice's name as it is made, before asking anyone.
            if isinstance(reply, ValueError):
                raise reply
            seen.update(text=text, voice=voice)

        async def stream(self) -> Any:
            reply = replies[kind]
            if isinstance(reply, Exception):
                raise reply
            for data in reply:
                yield {"type": "audio", "data": data}
                yield {"type": "SentenceBoundary", "offset": 0, "duration": 0, "text": ""}

    monkeypatch.setattr(edge_tts, "Communicate", Communicate)
    return seen


def _house(monkeypatch: pytest.MonkeyPatch, kind: str) -> dict[str, Any]:
    """Our voice server: a WAV at the model's own rate when it speaks — here already ours, so
    the samples stay exact — and plain HTTP statuses when it does not."""
    replies = {
        "said": httpx.Response(200, content=speak.wav(SAMPLES)),
        "busy": httpx.Response(
            503, text=f"still loading {VENDOR_WORDS}", headers={"Retry-After": "20"}
        ),
        "faltered": httpx.Response(500, text=VENDOR_WORDS),
        "rejected": httpx.Response(404, text=f"no voice {VENDOR_WORDS}"),
        "empty": httpx.Response(200, content=b""),
    }

    def read(request: httpx.Request) -> dict[str, Any]:
        body = json.loads(request.content)
        return {"text": body["text"], "voice": body["voice"]}

    return _http(monkeypatch, replies[kind], read)


CASES: dict[str, Case] = {
    "gemini": Case(
        make=google.GeminiVoice,
        configure=lambda mp: _setting(mp, gemini_api_key="g-test"),
        unset=lambda mp: _setting(mp, gemini_api_key=""),
        answer=_gemini,
        voice="Kore",
    ),
    "openai": Case(
        make=openai.OpenAIVoice,
        configure=lambda mp: _setting(mp, openai_api_key="o-test"),
        unset=lambda mp: _setting(mp, openai_api_key=""),
        answer=_openai,
        voice="coral",
    ),
    "eleven": Case(
        make=elevenlabs.ElevenVoice,
        configure=lambda mp: _setting(mp, elevenlabs_api_key="el-test"),
        unset=lambda mp: _setting(mp, elevenlabs_api_key=""),
        answer=_eleven,
        voice="21m00Tcm4TlvDq8ikWAM",
        model="eleven_multilingual_v2",
    ),
    #: No key: the setting is what turns it on, and off is "not set up".
    "edge": Case(
        make=edge.EdgeVoice,
        configure=lambda mp: mp.setattr(get_settings(), "edge_tts_enabled", True),
        unset=lambda mp: mp.setattr(get_settings(), "edge_tts_enabled", False),
        answer=_edge,
        voice="en-US-AvaMultilingualNeural",
        never=frozenset({"spent"}),
    ),
    #: Our own server: no account to spend, so never "spent".
    "house": Case(
        make=house.HouseVoice,
        configure=lambda mp: _setting(mp, house_voice_url="http://voices.test"),
        unset=lambda mp: _setting(mp, house_voice_url=""),
        answer=_house,
        voice="m1",
        never=frozenset({"spent"}),
    ),
}


async def _say(case: Case) -> bytes:
    engine = case.make()
    said: bytes = await engine.say(LINE, language="en", voice=case.voice, model=case.model)
    return said


def test_every_engine_the_registry_can_choose_is_held_to_the_contract() -> None:
    """A new engine is not done until it is a `Case` here."""
    assert set(ai.speech_engines()) == set(CASES)


@pytest.mark.parametrize("name", CASES)
async def test_an_engine_says_the_line_in_the_voice_it_was_asked_for(name, monkeypatch) -> None:
    case = CASES[name]
    case.configure(monkeypatch)
    seen = case.answer(monkeypatch, "said")

    said = await _say(case)

    assert seen["text"] == LINE, name
    assert seen["voice"] == case.voice, name
    #: What `speak.say` makes of it before anything downstream sees it.
    pcm = said if case.make().container == "pcm" else await speak.as_pcm(said)
    assert pcm == SAMPLES, f"{name}'s audio is not {speak.RATE} Hz 16-bit mono samples"


@pytest.mark.parametrize("name", CASES)
def test_an_engine_declares_what_it_speaks_and_how_fast(name, monkeypatch) -> None:
    case = CASES[name]
    engine = case.make()

    assert engine.name == name
    assert engine.speaks.names, f"{name} speaks no voice"
    pacing = engine.pacing()
    assert pacing.per_minute >= 1, name
    assert pacing.at_once is None or pacing.at_once >= 1, name

    case.unset(monkeypatch)
    assert not engine.ready(), f"{name} is ready without its key"
    case.configure(monkeypatch)
    assert engine.ready(), f"{name} is not ready with its key"


@pytest.mark.parametrize("name", CASES)
async def test_an_engine_that_is_not_set_up_says_so_and_asks_nobody(name, monkeypatch) -> None:
    case = CASES[name]
    case.unset(monkeypatch)
    seen = case.answer(monkeypatch, "said")

    with pytest.raises(speech.NoVoiceError) as caught:
        await _say(case)
    assert caught.value.configured is False, name
    assert not seen, f"{name} sent a request with no key"


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("name", CASES)
async def test_each_kind_of_no_comes_back_as_its_type(name, kind, monkeypatch) -> None:
    """The type is what `speak` retries on and `failures` words for the creator; text matching
    above the engine is gone, so an engine that raises the wrong type is a dub that waits on
    a spent account or gives up on a busy one."""
    case = CASES[name]
    if kind in case.never:
        pytest.skip(f"{name} has no way to say {kind}")
    case.configure(monkeypatch)
    case.answer(monkeypatch, kind)
    expected, retried = KINDS[kind]

    with pytest.raises(expected) as caught:
        await _say(case)

    assert failures.transient(caught.value) is retried, (name, kind)
    assert VENDOR_WORDS not in failures.public(caught.value), f"{name}'s own words got out"
    if isinstance(caught.value, speech.SpeechRefusedError):
        assert caught.value.engine == name
    if isinstance(caught.value, speech.SpeechBusyError):
        assert 0 < caught.value.retry_after <= 70, (name, caught.value.retry_after)
