"""Google: Gemini, through the google-genai SDK.

`client()` is the one way to build a Gemini client, with a deadline, for every Gemini use here
— text, speech, transcription, watching video, web search. Callers in this module call it
through the module, so a test that replaces `google.client` replaces it everywhere.

The SDK's default is to wait forever. A request that stalls — it happens, and on a thinking
model a slow answer and a dead one look the same for a long while — then holds the worker
that made it with no error and no log line, until the queue's lease runs out. Every other
engine here already gives up after five minutes; this gives Gemini the same rule, so a stall
fails the job and the queue retries it.

And a second rule: a server error is tried again, twice, a few seconds apart. The SDK's
default is one attempt, so a single 503 from Google — they come in bursts when a model is
busy — failed a whole transcription or translation that the next request would have done.
Rate limits (429) are left to the callers: speech already waits out the delay Google names,
and a quick retry here would only spend the same minute's allowance faster.
"""

from __future__ import annotations

import asyncio
import base64
import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Literal

import httpx
import structlog
from pydantic import BaseModel, ValidationError

from lumina.config import get_settings
from lumina.domain.voice import Quality
from lumina.intelligence.languages import get_pack
from lumina.platform.ai.hearing import AUTO, Hears, NoSpeechError, UnreadableAnswerError, sent
from lumina.platform.ai.kinds import Answer, Ask, Image, Need, Pacing, Speaks
from lumina.platform.ai.speech import (
    EmptyResponseError,
    NoVoiceError,
    SpeechBusyError,
    is_spent,
    mark_spent,
    refusal,
)
from lumina.transcript import lines
from lumina.transcript.lines import Segment

if TYPE_CHECKING:
    from google import genai

log = structlog.get_logger(__name__)

#: A line-batch translation or a voice takes seconds to a minute. Five minutes is a stall.
TEXT_TIMEOUT_S = 300
#: A transcript is the whole video in one request, and its time grows with the video's length.
LONG_TIMEOUT_S = 900

#: Server errors only. See the module docstring for why 429 is not here.
RETRY_ON = (500, 502, 503, 504)

#: How long to wait for each piece of a streamed answer. Gemini thinks before it writes, and
#: on a long translation batch carrying saved names that took 40-50 s with nothing sent; two
#: minutes is well past that and well short of the five that a stall used to cost.
STREAM_TIMEOUT_S = 120
#: One retry: a stall is rare, and the same request usually goes through the second time.
STREAM_ATTEMPTS = 2


def has_key() -> bool:
    return bool(get_settings().gemini_api_key)


def client(timeout_s: int = TEXT_TIMEOUT_S) -> genai.Client:
    """Keep the client in a variable until its call is done: `client().aio.models...` inline
    leaves it unreferenced, and the SDK closes a client's connections when it is collected —
    mid-request, which fails as "Cannot send a request, as the client has been closed."
    """
    from google import genai
    from google.genai import types

    return genai.Client(
        api_key=get_settings().gemini_api_key,
        http_options=types.HttpOptions(
            timeout=timeout_s * 1000,
            retry_options=types.HttpRetryOptions(
                attempts=3, initial_delay=2.0, max_delay=20.0, http_status_codes=list(RETRY_ON)
            ),
            #: httpx, always. The SDK talks through aiohttp whenever it is installed — and
            #: edge-tts installs it — unless handed a transport of its own. Through aiohttp a
            #: stall is no `httpx.TransportError`, so `streamed` stopped asking again and the
            #: queue stopped retrying, and the timeout covers the whole answer instead of
            #: each wait for its next piece: a long recap or translation was cut off at two
            #: minutes however steadily it was arriving (2 November).
            async_client_args={"transport": httpx.AsyncHTTPTransport()},
        ),
    )


# ---------------------------------------------------------------------------------- speech


class GeminiVoice:
    """Newer Gemini speech models answer with a whole WAV file where earlier ones sent bare
    samples, so the container is "any" and `speak` unwraps it."""

    name = "gemini"
    #: Basic voices, by their bare names — "Kore" — as every line cached before a second
    #: engine existed was keyed. The model is the language pack's.
    speaks: ClassVar[Speaks] = Speaks(names={"": ("", Quality.BASIC)})
    container: Literal["pcm", "any"] = "any"
    lift: str | None = None

    def ready(self) -> bool:
        return has_key()

    def pacing(self) -> Pacing:
        #: The free tier's ten a minute by default (`SPEECH_RPM`).
        return Pacing(per_minute=get_settings().speech_rpm)

    async def say(self, text: str, *, language: str, voice: str, model: str = "") -> bytes:
        from google.genai import types

        if not has_key():
            raise NoVoiceError(language, configured=False)

        pack = get_pack(language)
        if not pack.tts.speakable:
            raise NoVoiceError(language)

        made = client()
        #: The primary, then whatever the pack says can stand in for it. Quota is counted per
        #: model, so this is a second allowance rather than a second attempt at the same one —
        #: which is the difference between a dub that finishes and one that stops half way with
        #: "that voice could not be prepared".
        chain = (
            model or pack.tts.models.get("gemini", "gemini-3.1-flash-tts-preview"),
            *pack.tts.alternates,
        )

        exhausted: SpeechBusyError | None = None
        silent = False
        #: Skip what is known to be out of quota. Without this every line in a dub pays a round
        #: trip to a model that has already refused — thirty-six wasted requests on a thirty-six
        #: line video, each one a chance to be counted against the allowance again.
        usable = [m for m in chain if not is_spent(m)] or [chain[-1]]
        for each in usable:
            try:
                response = await made.aio.models.generate_content(
                    model=each,
                    contents=pack.normalize(text),
                    config=types.GenerateContentConfig(
                        response_modalities=["AUDIO"],
                        speech_config=types.SpeechConfig(
                            voice_config=types.VoiceConfig(
                                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
                            )
                        ),
                    ),
                )
            # Broad on purpose: the SDK raises one class for every HTTP error, so what a failure
            # *is* has to be read off it — `refusal` does, and anything it cannot read (a
            # dropped connection) goes up as it came.
            except Exception as exc:
                said_no = refusal(self.name, exc)
                if said_no is None:
                    raise
                #: Only a busy model moves us down the chain. A bad voice name or a malformed
                #: request fails identically on every model, and walking the whole list to
                #: discover that turns one clear error into three slow ones.
                if not isinstance(said_no, SpeechBusyError):
                    raise said_no from exc
                exhausted = said_no
                mark_spent(each, said_no.retry_after)
                if each == usable[-1]:
                    break
                log.info(
                    "speak.exhausted", model=each, falling_back_to=usable[usable.index(each) + 1]
                )
                continue

            spoken = _audio_of(response)
            if spoken is not None:
                return spoken
            #: An answer with no audio in it. Measured on Burmese against the same model and the
            #: same line, this succeeds on the next attempt three times out of three — so it is a
            #: transient, not a refusal, and reporting it as a failure would give up on a line the
            #: engine was perfectly willing to speak.
            log.info("speak.no_audio", model=each, language=language)
            silent = True

        if silent:
            raise EmptyResponseError(chain[0])
        if exhausted is not None:
            raise exhausted
        raise EmptyResponseError(chain[0])


def _audio_of(response: Any) -> bytes | None:
    """The samples in a response, or None if it carried none.

    Walked rather than indexed. A refusal comes back as a well-formed response with no audio
    in it — `finish_reason` OTHER and an empty `parts` — and `candidates[0].content.parts[0]`
    raises a `TypeError` from inside the SDK on that shape, which reads like a bug in this
    file rather than a line the engine declined to read.
    """
    for candidate in response.candidates or ():
        for part in (candidate.content.parts if candidate.content else None) or ():
            if part.inline_data and part.inline_data.data:
                return bytes(part.inline_data.data)
    return None


# ------------------------------------------------------------------------------------ text


class Gemini:
    name = "gemini"
    needs: frozenset[Need] = frozenset({"images"})

    async def structured[T: BaseModel](self, ask: Ask, schema: type[T]) -> Answer[T]:
        config = _config(ask, schema)
        if ask.stream:
            said = await _streamed(_contents(ask), config)
            try:
                value = schema.model_validate_json(said.text) if said.text.strip() else None
            except ValidationError:
                value = None
            return Answer(value, said.version or _model(), cut_off=said.cut_off)
        response = await _generate(ask, config)
        parsed = response.parsed
        return Answer(
            parsed if isinstance(parsed, schema) else None,
            getattr(response, "model_version", None) or _model(),
            cut_off=_ran_out(response),
        )

    async def text(self, ask: Ask) -> Answer[str]:
        config = _config(ask, None)
        if ask.stream:
            said = await _streamed(_contents(ask), config)
            return Answer(said.text, said.version or _model(), cut_off=said.cut_off)
        response = await _generate(ask, config)
        return Answer(
            response.text or "",
            getattr(response, "model_version", None) or _model(),
            cut_off=_ran_out(response),
        )


async def streamed(contents: Any, config: Any) -> tuple[str, str | None]:
    """Ask Gemini and collect its answer as it is written. Returns the text and the model
    version that answered.

    Streamed, not asked for whole: asked for whole, a request whose answer took more than about
    forty seconds of silent thinking never came back at all — 52 lines with one saved name
    stalled every time until the five-minute deadline, while the same request streamed
    finished in under a minute. A stall that still happens is tried once more; the second
    `httpx.TransportError` goes to the caller, which knows what to tell the creator.
    """
    said = await _streamed(contents, config)
    return said.text, said.version


@dataclass(frozen=True, slots=True)
class _Said:
    """A streamed answer: its text, the model version that wrote it, and whether it stopped at
    the output limit rather than finishing (`Answer.cut_off`)."""

    text: str
    version: str | None
    cut_off: bool


async def _streamed(contents: Any, config: Any) -> _Said:
    """`streamed`, with whether the answer was cut off — which `structured` passes on."""
    for attempt in range(1, STREAM_ATTEMPTS + 1):
        try:
            return await _stream_once(contents, config)
        except httpx.TransportError as exc:
            log.warning("ai.stalled", engine="gemini", attempt=attempt, error=type(exc).__name__)
            if attempt == STREAM_ATTEMPTS:
                raise
    raise AssertionError("unreachable")  # pragma: no cover


async def _stream_once(contents: Any, config: Any) -> _Said:
    parts: list[str] = []
    version: str | None = None
    cut_off = False
    made = client(STREAM_TIMEOUT_S)
    stream = await made.aio.models.generate_content_stream(
        model=_model(), contents=contents, config=config
    )
    async for chunk in stream:
        parts.append(chunk.text or "")
        version = getattr(chunk, "model_version", None) or version
        #: The reason comes on the last piece; any piece saying it is enough.
        cut_off = cut_off or _ran_out(chunk)
    return _Said("".join(parts), version, cut_off)


def _ran_out(response: Any) -> bool:
    """Whether Gemini stopped at its output limit (`MAX_TOKENS`) rather than finishing. The
    limit is Gemini's own — no `max_output_tokens` is sent, so `Ask.max_tokens` (Claude's and
    OpenAI's) does not tighten it — but a long enough answer still reaches it."""
    candidates = getattr(response, "candidates", None) or []
    reason = getattr(candidates[0], "finish_reason", None) if candidates else None
    return reason is not None and str(getattr(reason, "name", reason)) == "MAX_TOKENS"


async def _generate(ask: Ask, config: Any) -> Any:
    #: Kept in a variable until the call is done; see `client`.
    made = client(ask.timeout_s) if ask.timeout_s else client()
    return await made.aio.models.generate_content(
        model=_model(), contents=_contents(ask), config=config
    )


def _model() -> str:
    return get_settings().gemini_model


def _config(ask: Ask, schema: type[BaseModel] | None) -> Any:
    from google.genai import types

    config: dict[str, Any] = {
        # No tools are in play, and leaving the automatic loop on makes the SDK warn about it
        # on every call.
        "automatic_function_calling": types.AutomaticFunctionCallingConfig(disable=True),
    }
    system = [text for text in ask.system if text]
    if system:
        config["system_instruction"] = system
    if schema is not None:
        config["response_mime_type"] = "application/json"
        config["response_schema"] = schema
    if ask.temperature is not None:
        config["temperature"] = ask.temperature
    return types.GenerateContentConfig(**config)


def _contents(ask: Ask) -> Any:
    """A lone text part goes as a plain string; anything with a picture goes as parts."""
    if len(ask.parts) == 1 and isinstance(ask.parts[0], str):
        return ask.parts[0]
    from google.genai import types

    return [
        types.Part.from_bytes(data=p.data, mime_type=p.mime_type)
        if isinstance(p, Image)
        else types.Part.from_text(text=p)
        for p in ask.parts
    ]


class GoogleChirp:
    """Google Cloud Speech-to-Text v2.

    Here because Chirp 2 is the only model at a major cloud that lists Burmese at all, and
    because it descends from USM, which was trained on the long tail rather than having it
    fall out of a mostly-English corpus.

    Chirp *3* is the newer model and does not cover Burmese — the model is chosen from the
    language pack for that reason, not pinned here.

    Auth is a service account rather than a key: v2 takes an OAuth bearer, so `google-auth`
    mints one from the credentials file. Imported lazily like every other optional engine, so
    a deployment that does not use Google does not carry the dependency.
    """

    name = "google"
    #: Under a minute a request: the file goes inline to `:recognize`, which Google caps at one
    #: minute of audio (or 10 MB). A longer recording is cut on its pauses (`hearing.heard`)
    #: rather than sent through `batchRecognize`, which wants it in Cloud Storage first.
    hears: ClassVar[Hears] = Hears(timing="words", detects=False, runs="hosted", longest_s=55)

    async def hear(self, audio: Path, *, language: str, duration_ms: int) -> lines.Heard:
        import base64

        import httpx

        settings = get_settings()
        pack = get_pack(language)
        if not (settings.google_credentials and settings.google_project):
            raise NoSpeechError(configured=False)

        token = await asyncio.to_thread(_google_token, settings.google_credentials)
        # Read off the loop: this is the creator's whole upload, and a synchronous read of a
        # hundred megabytes inside a coroutine stalls every other job on the worker.
        raw = await asyncio.to_thread(audio.read_bytes)
        where = settings.google_stt_location
        host = "speech.googleapis.com" if where == "global" else f"{where}-speech.googleapis.com"
        recognizer = f"projects/{settings.google_project}/locations/{where}/recognizers/_"

        body = {
            "config": {
                # Chirp 3 is newer and does not cover Burmese, so the model is the pack's
                # rather than a constant here.
                "model": pack.asr.models["google"],
                # BCP-47 with a region, which is what v2 wants — the pack carries it.
                "languageCodes": [pack.asr.decode.get("google", language)],
                "features": {"enableWordTimeOffsets": True},
                "autoDecodingConfig": {},
            },
            "content": base64.b64encode(raw).decode(),
        }
        async with httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=15.0)) as client:
            reply = await sent(
                lambda: client.post(
                    f"https://{host}/v2/{recognizer}:recognize",
                    headers={"Authorization": f"Bearer {token}"},
                    json=body,
                ),
                engine=self.name,
            )

        words: list[dict[str, Any]] = []
        for result in reply.json().get("results", []):
            best = (result.get("alternatives") or [{}])[0]
            for word in best.get("words", []):
                words.append(
                    {
                        "text": word.get("word", ""),
                        "start": _seconds(word.get("startOffset")),
                        "end": _seconds(word.get("endOffset")),
                    }
                )

        heard = tuple(lines.words_from(words))
        log.info("transcribe.hosted", engine="google", words=len(heard), language=language)
        return lines.Heard(words=heard)


def _seconds(offset: object) -> float:
    """`"3.5s"` — Google's duration format — as a float."""
    text = str(offset or "0s").removesuffix("s")
    try:
        return float(text)
    except ValueError:
        return 0.0


def _google_token(credentials_path: str) -> str:
    """An OAuth bearer for the Speech API, from a service account file.

    Blocking, so callers run it off the event loop. `google-auth` refreshes and caches
    internally, so this is one HTTP round trip an hour rather than one per transcription.
    """
    # Arrives with `google-genai`, which the translator needs, so it is no longer optional.
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    # `google-auth` annotates this constructor's return but not the constructor, so a strict
    # call check cannot see through it. Narrow ignore rather than an override for the whole
    # module, which would also silence real errors here.
    creds = service_account.Credentials.from_service_account_file(  # type: ignore[no-untyped-call]
        credentials_path, scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    creds.refresh(Request())
    token: str = creds.token
    return token


class VertexGemini:
    """Gemini on Vertex AI, asked to transcribe.

    Not the same thing as Cloud Speech-to-Text with a different URL. Chirp is an ASR model;
    this is a general audio model being asked for a transcript, and on a low-resource language
    the two can differ substantially in either direction — which is exactly why it is a
    separate entry to be measured rather than an alias.

    Timestamps are requested rather than emitted: the model is told to return a JSON array of
    segments with start and end times. That is less trustworthy than an alignment and is
    treated as such — anything unparseable falls back to one segment covering the file, which
    is honest about having no timing rather than inventing one.
    """

    name = "vertex"
    #: Seven minutes: the file goes inline, and Vertex caps inline data at 15-20 MB a request
    #: (its pages disagree) — about eight minutes of 16 kHz WAV before base64, less after. The
    #: times are the model's own writing, not a measurement.
    hears: ClassVar[Hears] = Hears(timing="guessed", detects=True, runs="hosted", longest_s=420)

    async def hear(self, audio: Path, *, language: str, duration_ms: int) -> lines.Heard:
        import base64

        import httpx

        settings = get_settings()
        pack = get_pack(language)
        if not (settings.google_credentials and settings.google_project):
            raise NoSpeechError(configured=False)

        token = await asyncio.to_thread(_google_token, settings.google_credentials)
        raw = await asyncio.to_thread(audio.read_bytes)
        where = settings.vertex_location
        url = (
            f"https://{where}-aiplatform.googleapis.com/v1/projects/"
            f"{settings.google_project}/locations/{where}/publishers/google/models/"
            f"{pack.asr.models.get('vertex', settings.vertex_model)}:generateContent"
        )

        asked = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {
                            "inlineData": {
                                "mimeType": "audio/wav",
                                "data": base64.b64encode(raw).decode(),
                            }
                        },
                        {"text": _ASR_PROMPT.format(language=pack.english_name)},
                    ],
                }
            ],
            # Deterministic: this is transcription, and a model free to paraphrase is a model
            # that will.
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
        }
        async with httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=15.0)) as client:
            reply = await sent(
                lambda: client.post(url, headers={"Authorization": f"Bearer {token}"}, json=asked),
                engine=self.name,
            )

        #: An answer that cannot be read is a failure, said so — not a video with no speech in
        #: it. An empty array is the model saying it heard none, which the prompt asks for.
        try:
            text = reply.json()["candidates"][0]["content"]["parts"][0]["text"]
            rows = json.loads(text)
            if not isinstance(rows, list):
                raise TypeError(type(rows).__name__)
            out = [
                Segment(
                    str(row.get("text", "")),
                    int(float(row.get("start", 0)) * 1000),
                    int((float(row.get("end", 0)) - float(row.get("start", 0))) * 1000),
                )
                for row in rows
            ]
        except (KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
            log.warning("transcribe.vertex.unparseable", language=language, error=repr(exc)[:200])
            raise UnreadableAnswerError(self.name) from exc

        log.info("transcribe.hosted", engine="vertex", segments=len(out), language=language)
        return lines.Heard(lines=tuple(out))


_ASR_PROMPT = (
    "Transcribe this audio in {language}, exactly as spoken. Do not translate, summarise, "
    "correct or paraphrase. Return a JSON array of objects with keys `start`, `end` "
    "(seconds, numbers) and `text` (the words said in that span). Break at natural pauses. "
    "If there is no speech, return an empty array."
)


class GeminiHearing:
    """Gemini 3.5 Transcribe, through the AI Studio API.

    Two things make it worth a slot rather than being a second name for `VertexGemini`.

    *It authenticates with a plain API key.* A deployment that set `GEMINI_API_KEY` for
    translation can already hear speech — no GCP project, no service account, no IAM role.
    For a hosted service that is the difference between transcribing and asking every creator
    to bring their own SRT.

    *It reports word times rather than guessing them.* This is a purpose-built speech model,
    not a chat model asked politely for JSON, so timings arrive as annotations on the words
    themselves. That matters more here than anywhere else in the product: a subtitle is wrong
    if it is late, however right the words are.

    It also covers Burmese (`my-MM`), which most hosted engines do not.
    """

    name = "gemini"
    #: Uploaded through the Files API rather than inlined, so no request cap applies here.
    hears: ClassVar[Hears] = Hears(timing="words", detects=True, runs="hosted")

    async def hear(self, audio: Path, *, language: str, duration_ms: int) -> lines.Heard:

        settings = get_settings()
        if not settings.gemini_api_key:
            raise NoSpeechError(configured=False)
        #: `auto` has no pack, by definition. Everything the pack would decide — the model,
        #: the decode hint, whether the script uses spaces — has a defensible default here,
        #: and the transcript arrives in whatever languages were actually spoken.
        pack = None if language == AUTO else get_pack(language)

        made = client(LONG_TIMEOUT_S)
        # Uploaded rather than inlined: an hour of 16 kHz mono is far past any inline cap,
        # and uploads expire on their own after 48 hours so there is nothing to clean up.
        handle = await made.aio.files.upload(file=str(audio))

        interaction = await made.aio.interactions.create(
            model=(pack.asr.models.get("gemini") if pack else None) or "gemini-3.5-transcribe",
            # The audio is a *step*, not a bare content block. Passing the block on its own
            # is accepted by the SDK and then rejected by the service as an unknown input
            # type, which is a confusing way to find out.
            input=[
                {
                    "type": "user_input",
                    "content": [
                        {
                            "type": "audio",
                            "uri": handle.uri,
                            # The uploaded file's own mime, not a normalised guess: the Files
                            # API calls a wav `audio/x-wav`, and the service checks what is
                            # declared here against what it stored.
                            "mime_type": handle.mime_type,
                        }
                    ],
                }
            ],
            generation_config={
                "transcription_config": {
                    # Named when the creator named it: detection on a low-resource language is
                    # a coin flip taken for no reason when the answer is already known.
                    #
                    # Omitted entirely for `auto`, which is what makes a code-switched file
                    # work — each stretch comes back in the language it was actually spoken
                    # in, rather than the whole file being forced through one.
                    **(
                        {"language_codes": [pack.asr.decode.get("google", language)]}
                        if pack
                        else {}
                    ),
                    "mode": {"type": "verbatim", "timestamp_granularities": ["word"]},
                }
            },
        )

        words = [
            annotation
            for step in (getattr(interaction, "steps", None) or [])
            for content in (getattr(step, "content", None) or [])
            for annotation in (getattr(content, "annotations", None) or [])
            if getattr(annotation, "type", None) == "word_info"
        ]

        if not words:
            #: Words, but no times for them — not an answer a subtitle can be made from, and
            #: said so (`UnreadableAnswerError`, tried again) rather than worked around. It
            #: used to come back as one line covering the whole recording: an hour's transcript
            #: on screen for an hour, which no creator could re-time by hand. Spreading the
            #: words by their length instead would be offsets invented from character counts.
            #: No words at all is silence, and comes back as such.
            said = str(getattr(interaction, "output_text", "") or "").strip()
            if said:
                log.warning("transcribe.gemini.untimed", language=language, chars=len(said))
                raise UnreadableAnswerError(self.name)
            log.info("transcribe.hosted", engine="gemini", words=0, language=language)
            return lines.Heard()

        heard = tuple(
            lines.words_from(
                {
                    "text": str(getattr(w, "text", "")),
                    "start": _seconds(getattr(w, "start_offset", 0)),
                    "end": _seconds(getattr(w, "end_offset", 0)),
                }
                for w in words
            )
        )
        log.info("transcribe.hosted", engine="gemini", words=len(heard), language=language)
        return lines.Heard(words=heard)


# ----------------------------------------------------------------------------------- music


class MusicError(RuntimeError):
    """Lyria made no music. Worded for the creator: it shows on the Video tab."""


class EmptyMusicError(MusicError):
    """Lyria finished without the audio — now and then it does. Tried again by the worker."""


async def music(prompt: str) -> bytes:
    """Half a minute of music as MP3 bytes, from Lyria, on the same key that speaks.

    A 429 is worded as one, so the worker's retry loop waits and tries again; anything else
    is the job's failure, refunded like any other.
    """
    settings = get_settings()
    if not settings.gemini_api_key:
        raise MusicError("Music needs a Gemini key on the server.")
    async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=10.0)) as http:
        response = await http.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{settings.music_model}:generateContent",
            headers={"x-goog-api-key": settings.gemini_api_key},
            json={"contents": [{"parts": [{"text": prompt}]}]},
        )
    if response.status_code == 429:
        raise RuntimeError("Lyria music 429 busy; try again in 10s")
    if response.status_code != 200:
        raise MusicError(f"Lyria music {response.status_code} {response.text[:200]}")
    for candidate in response.json().get("candidates") or []:
        for part in (candidate.get("content") or {}).get("parts") or []:
            data = (part.get("inlineData") or {}).get("data")
            if data:
                return base64.b64decode(data)
    raise EmptyMusicError("Lyria answered without music. Try again.")
