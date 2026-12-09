"""OpenAI: GPT for text, speech for the languages it reads well, and Whisper for transcription.

Over plain HTTP, as the speech call always was, rather than through the SDK: three endpoints
do not justify a dependency, and `httpx.AsyncClient` is the seam the tests already fake.
"""

from __future__ import annotations

import base64
import re
from typing import Any, ClassVar, Literal

import httpx
from pydantic import BaseModel, ValidationError

from lumina.config import get_settings
from lumina.domain.voice import Quality
from lumina.intelligence.languages import LanguagePack, get_pack
from lumina.platform.ai.kinds import Answer, Ask, Image, Need, Pacing, Speaks
from lumina.platform.ai.speech import (
    EmptyResponseError,
    NoVoiceError,
    SpeechBusyError,
    SpeechFalteredError,
    SpeechRejectedError,
    SpeechSpentError,
)
from lumina.platform.ai.vendors.groq import HostedWhisper

CHAT_URL = "https://api.openai.com/v1/chat/completions"
SPEECH_URL = "https://api.openai.com/v1/audio/speech"
TRANSCRIBE_URL = "https://api.openai.com/v1/audio/transcriptions"


class OpenAIWhisper(HostedWhisper):
    """Whisper at OpenAI: the same OpenAI-shaped endpoint Groq serves, so the same engine — the
    chunking under the 25 MB upload cap, the named language, the filters on what a speech model
    invents — with OpenAI's address, key and model.

    Never in Burmese's list: Whisper's Burmese is fluent and wrong (see `transcribe.transcriber`).
    Elsewhere it comes last, after the engines measured for the language, so a server whose only
    key is OpenAI's can still make subtitles.
    """

    name = "openai"
    url = TRANSCRIBE_URL
    label = "openai"

    def _key(self) -> str:
        return get_settings().openai_api_key

    def _model(self, pack: LanguagePack) -> str:
        return get_settings().openai_transcribe_model or pack.asr.models["openai"]


#: How much quieter OpenAI speaks than Gemini, measured on the same sentence: -29.5 LUFS
#: against -17.8. Lifted by a fixed amount rather than normalised per line, so the natural
#: rise and fall between lines survives; the limiter keeps a loud syllable from clipping.
LIFT = "volume=11.5dB,alimiter=limit=0.89:level=disabled"
#: A plan or a long translation batch takes up to a minute or two; five is a stall.
TEXT_TIMEOUT_S = 300


def has_key() -> bool:
    return bool(get_settings().openai_api_key)


def has_text() -> bool:
    """A text engine only once its model is named: a key that is here for speech must not start
    spending on text unasked."""
    settings = get_settings()
    return bool(settings.openai_api_key and settings.openai_model)


class GPT:
    name = "openai"
    needs: frozenset[Need] = frozenset({"images"})

    def _model(self, ask: Ask) -> str:
        settings = get_settings()
        if ask.tier == "fast" and settings.openai_fast_model:
            return settings.openai_fast_model
        return settings.openai_model

    def _request(self, ask: Ask) -> dict[str, Any]:
        """Temperature is not sent: OpenAI's reasoning models refuse any but their own, and the
        temperatures callers set were tuned for Gemini."""
        messages: list[dict[str, Any]] = []
        system = "\n\n".join(text for text in ask.system if text)
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": _content(ask)})
        return {
            "model": self._model(ask),
            "messages": messages,
            "max_completion_tokens": ask.max_tokens,
        }

    async def structured[T: BaseModel](self, ask: Ask, schema: type[T]) -> Answer[T]:
        request = self._request(ask)
        #: Not strict: OpenAI's strict mode refuses schemas with optional fields and defaults,
        #: which most of ours have. The answer is validated here instead, as Gemini's is.
        request["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": schema.__name__.lstrip("_") or "answer",
                "schema": schema.model_json_schema(),
                "strict": False,
            },
        }
        said, model, finish = await _chat(request)
        try:
            value = schema.model_validate_json(said) if said.strip() else None
        except ValidationError:
            value = None
        #: "length": stopped at `max_completion_tokens`, reasoning included — the answer is
        #: unfinished JSON, or none. Said so, as Claude and Gemini say it (`Answer.cut_off`).
        return Answer(value, model, cut_off=finish == "length")

    async def text(self, ask: Ask) -> Answer[str]:
        said, model, finish = await _chat(self._request(ask))
        return Answer(said, model, cut_off=finish == "length")


async def _chat(request: dict[str, Any]) -> tuple[str, str, str]:
    """One chat completion: the answer's text, the model that wrote it, and why it stopped
    (`finish_reason`). A refusal is an empty answer, which callers treat as nothing usable."""
    async with httpx.AsyncClient(timeout=TEXT_TIMEOUT_S) as http:
        reply = await http.post(
            CHAT_URL,
            headers={"Authorization": f"Bearer {get_settings().openai_api_key}"},
            json=request,
        )
    if reply.status_code >= 400:
        #: The body goes in the message: `platform.failures` tells a spent account
        #: ("insufficient_quota") from a busy one by it, and the status by `response`.
        raise httpx.HTTPStatusError(
            f"OpenAI text {reply.status_code} {reply.text[:300]}",
            request=reply.request,
            response=reply,
        )
    body = reply.json()
    choice = (body.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    return (
        message.get("content") or "",
        str(body.get("model") or request["model"]),
        str(choice.get("finish_reason") or ""),
    )


class OpenAIVoice:
    """`pcm` is 24 kHz, 16-bit, mono, little-endian — the shape every engine is brought to —
    but quieter than the others, hence the lift."""

    name = "openai"
    #: Basic voices, `openai:coral`; the model is `OPENAI_TTS_MODEL`.
    speaks: ClassVar[Speaks] = Speaks(names={"openai": ("", Quality.BASIC)})
    container: Literal["pcm", "any"] = "pcm"
    lift: str | None = LIFT

    def ready(self) -> bool:
        return has_key()

    def pacing(self) -> Pacing:
        #: Far more than Gemini's: pacing it at Gemini's rate made a forty-line dub take four
        #: minutes for no reason (`OPENAI_SPEECH_RPM`).
        return Pacing(per_minute=get_settings().openai_speech_rpm)

    async def say(self, text: str, *, language: str, voice: str, model: str = "") -> bytes:
        settings = get_settings()
        if not settings.openai_api_key:
            raise NoVoiceError(language, configured=False)
        model = model or settings.openai_tts_model
        async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0)) as client:
            response = await client.post(
                SPEECH_URL,
                headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                json={
                    "model": model,
                    "voice": voice,
                    "input": get_pack(language).normalize(text),
                    "response_format": "pcm",
                },
            )
        if response.status_code == 200 and response.content:
            return response.content
        if response.status_code == 200:
            raise EmptyResponseError(model)
        body = response.text[:300]
        detail = f"{response.status_code} {body}"
        if "insufficient_quota" in body:
            #: Out of credit, not out of breath: a 429 like a rate limit, and waiting does not
            #: help. The account needs credit at platform.openai.com.
            raise SpeechSpentError(self.name, detail)
        if response.status_code == 429:
            #: "Please try again in 1.234s." — or the header, or half a minute.
            named = re.search(r"try again in ([0-9.]+)s", body)
            wait = float(named.group(1)) + 1 if named else _header_wait(response) or 30.0
            raise SpeechBusyError(self.name, detail, retry_after=min(wait, 65.0))
        if response.status_code >= 500:
            raise SpeechFalteredError(self.name, detail)
        raise SpeechRejectedError(self.name, detail)


def _header_wait(response: httpx.Response) -> float | None:
    """The seconds a refusal's `Retry-After` names, when it names them."""
    try:
        return float(response.headers.get("retry-after", "")) + 1
    except ValueError:
        return None


def _content(ask: Ask) -> str | list[dict[str, Any]]:
    """A lone text part goes as a plain string; anything with a picture goes as parts."""
    if len(ask.parts) == 1 and isinstance(ask.parts[0], str):
        return ask.parts[0]
    return [
        {
            "type": "image_url",
            "image_url": {"url": f"data:{p.mime_type};base64,{base64.b64encode(p.data).decode()}"},
        }
        if isinstance(p, Image)
        else {"type": "text", "text": p}
        for p in ask.parts
    ]
