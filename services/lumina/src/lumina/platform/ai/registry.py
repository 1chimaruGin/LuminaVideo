"""Which engine does a piece of work, on this server.

Engines come from the vendor modules, and only those whose keys are set are on offer. The
order they are tried in comes from `order` — configuration first, then the measured defaults.
"""

from __future__ import annotations

from collections.abc import Collection

from lumina.config import get_settings
from lumina.domain.voice import Quality
from lumina.intelligence.languages import get_pack
from lumina.platform.ai import order
from lumina.platform.ai.fallback import Fallback
from lumina.platform.ai.hearing import AUTO, NoSpeechError, Transcriber
from lumina.platform.ai.kinds import Need, SpeechEngine, TextModel
from lumina.platform.ai.vendors import (
    anthropic,
    edge,
    elevenlabs,
    google,
    groq,
    house,
    local,
    openai,
)


def text_engines() -> dict[str, TextModel]:
    """The text engines this server has keys for. Read per call, so a key is a restart."""
    out: dict[str, TextModel] = {}
    if anthropic.has_key():
        out["claude"] = anthropic.Claude()
    if google.has_key():
        out["gemini"] = google.Gemini()
    if openai.has_text():
        out["openai"] = openai.GPT()
    return out


def text(
    task: order.Task = "write",
    *,
    needs: Collection[Need] = (),
    only: Collection[str] | None = None,
) -> TextModel | None:
    """The first engine in `task`'s order that this server has and that can do what is asked,
    or None when there is none — the caller then falls back to its offline draft, or refuses.
    `only` narrows the choice for work that has only ever run on some engines.

    With `AI_FALLBACK` on and more than one such engine, all of them, in order: the next is
    asked when the one before has spent its quota (`fallback.Fallback`).
    """
    have = text_engines()
    able = [
        model
        for name in order.order(task)
        if (only is None or name in only)
        and (model := have.get(name)) is not None
        and set(needs) <= model.needs
    ]
    if not able:
        return None
    if len(able) > 1 and get_settings().ai_fallback:
        return Fallback(task, able)
    return able[0]


def available() -> bool:
    """Whether any text engine is configured here."""
    return bool(text_engines())


#: Every speech engine, by the name language packs call it. What each speaks, and the names
#: its voices go by, it declares (`Speaks`); nothing outside this module and the vendors names
#: one. A Basic voice is chosen by order (`speech_engine_for`); a Standard or Premium voice is
#: one engine's own, and found by its name.
_SPEAKERS: dict[str, type[SpeechEngine]] = {
    "gemini": google.GeminiVoice,
    "openai": openai.OpenAIVoice,
    "eleven": elevenlabs.ElevenVoice,
    #: The Free tier's voices, off unless `EDGE_TTS_ENABLED` — see `vendors.edge` for why.
    "edge": edge.EdgeVoice,
    #: Our own trained voices, on our own server, for the accounts allowed them.
    "house": house.HouseVoice,
}


def speech_engine(name: str) -> SpeechEngine:
    """The engine of this name, whether or not its key is set — an engine without one says so
    itself, with a `NoVoiceError` the caller already handles."""
    return _SPEAKERS[name]()


def speech_engines(quality: Quality | None = None) -> list[str]:
    """Every speech engine's name — or those that speak voices of `quality` — in one order."""
    return [
        name
        for name, make in _SPEAKERS.items()
        if quality is None or quality in make.speaks.qualities
    ]


def speaking() -> set[str]:
    """The engines that can speak a Basic voice on this server: those with a key set."""
    return {name for name in speech_engines(Quality.BASIC) if speech_engine(name).ready()}


def _read(voice: str) -> tuple[str, str, str, Quality]:
    """`(engine, the engine's own id for the voice, model, quality)` for a voice name.

    `<prefix>:<id>` is the engine whose `Speaks.names` has that prefix, with the model and the
    quality that prefix stands for; a name with no prefix any engine declares is the engine
    whose prefix is empty — Gemini's bare names, as they always were.
    """
    prefix, colon, rest = voice.partition(":")
    for name, make in _SPEAKERS.items():
        if colon and prefix in make.speaks.names:
            return name, rest, *make.speaks.names[prefix]
    bare = next(name for name, make in _SPEAKERS.items() if "" in make.speaks.names)
    return bare, voice, *_SPEAKERS[bare].speaks.names[""]


def voice_named(voice: str) -> tuple[str, str, str]:
    """`(engine, the engine's own id for the voice, model)` for a voice name: which engine
    speaks it, as what, with which model ("" for the engine's own choice). See `_read`."""
    engine, voice_id, model, _quality = _read(voice)
    return engine, voice_id, model


def voice_quality(voice: str | None) -> Quality:
    """The quality a voice name speaks at, and so is priced at, as its engine declares it.
    No voice is Basic."""
    return _read(voice)[3] if voice else Quality.BASIC


def voice_name(engine: str, voice_id: str, quality: Quality = Quality.BASIC) -> str:
    """The name a voice of `engine` goes by at `quality` — what `voice_named` reads back."""
    prefix = next(p for p, (_model, q) in _SPEAKERS[engine].speaks.names.items() if q is quality)
    return f"{prefix}:{voice_id}" if prefix else voice_id


def hearing() -> dict[str, type[Transcriber]]:
    """The transcription engines this server has keys for, by the names language packs use.

    In the order a file in no named language tries those that detect it (`Hears.detects`):
    Gemini before Vertex, the speech model before the chat model asked for a transcript.
    """
    settings = get_settings()
    google_cloud = bool(settings.google_credentials and settings.google_project)
    have: dict[str, type[Transcriber]] = {}
    if groq.has_key():
        have["whisper"] = groq.HostedWhisper
    if openai.has_key():
        have["openai"] = openai.OpenAIWhisper
    if elevenlabs.has_key():
        have["scribe"] = elevenlabs.Scribe
    if google_cloud:
        have["google"] = google.GoogleChirp
    if google.has_key():
        have["gemini"] = google.GeminiHearing
    if settings.paraformer_model_dir:
        have["paraformer"] = local.Paraformer
    if settings.seamless_model_dir and settings.seamless_python:
        have["seamless"] = local.Seamless
    if google_cloud:
        have["vertex"] = google.VertexGemini
    #: The local model is opt-in and stands in for hosted Whisper when it is the one running.
    if settings.asr_engine == "whisper" and "whisper" not in have:
        have["whisper"] = local.LocalWhisper
    return have


def transcriber(known_text: str = "", language: str = "en") -> Transcriber:
    """The best engine this server has for this language; the even split when it has none.

    The **language pack** ranks the engines that can read its script — a fact about the
    language — unless `AI_ORDER_TRANSCRIBE` says otherwise, and the **keys** say which of them
    this server has. The first that is both wanted and available wins. However long the
    recording: one an engine cannot take whole is heard a piece at a time (`hearing.heard`).

    A language whose engines are all unconfigured falls back to the split rather than to
    another engine: Burmese lists only Scribe, and running Whisper on it instead would return
    a confident, fluent, wrong transcript rather than nothing. Silence is recoverable; a
    plausible lie in a script the creator's audience reads and they do not is not.
    """
    have = hearing()
    if language == AUTO:
        #: Ranked by capability rather than by a pack, because there is no pack: only an engine
        #: that detects the language itself can be handed a file nobody has classified. Not
        #: Whisper — it takes one language for the whole file, which is exactly the assumption
        #: `auto` exists to avoid.
        wanted = tuple(
            name
            for name in order.order("transcribe", pack=tuple(have))
            if name in have and have[name].hears.detects
        )
    else:
        wanted = order.order("transcribe", pack=get_pack(language).asr.engines)
    for name in wanted:
        if (make := have.get(name)) is not None:
            return make()
    return local.EvenSplit(known_text)


def transcriber_named(name: str) -> Transcriber:
    """The engine of this name, which the step before chose and cut the recording for
    (`stages.listen.prepare`) — not chosen again, so the two halves of hearing cannot pick
    different engines. One this server has no key for says so, as it would have here."""
    make = hearing().get(name)
    if make is None:
        raise NoSpeechError(configured=False)
    return make()


def speech_engine_for(pack_engines: tuple[str, ...]) -> str | None:
    """Which engine speaks a language's Basic voices here: the first in the speech order — the
    language pack's own list unless `AI_ORDER_SPEECH` says otherwise — that has a key."""
    have = speaking()
    return next((e for e in order.order("speech", pack=pack_engines) if e in have), None)
