"""Speech to timed text.

Same shape as the provider adapter, and for the same reason: nothing above this file knows
which engine is running. The two recipes that start from a file the creator already has —
Subtitles only and Clip my long video — are entirely dependent on this, so the engine behind
it will be swapped, tuned and per-language before anything else in the product is.

The engines themselves live with their vendors in `platform.ai.vendors` — hosted Whisper with
Groq, Scribe with ElevenLabs, Chirp, Vertex and Gemini with Google, Paraformer,
faster-whisper, Seamless and the even split in `local` — and
`platform.ai.registry.transcriber` picks one. This module keeps the names every caller and
test has always used.

Where the narration is our own TTS this is not used at all. The script is already known, and
forced alignment against known text is both cheaper and more accurate than transcribing it
back — a distinction that matters most in the languages where ASR is weakest, which are
exactly the ones the language packs exist for.
"""

from __future__ import annotations

from lumina.platform.ai import hearing, registry
from lumina.platform.ai.vendors import elevenlabs, google, groq, local, openai
from lumina.transcript import lines

#: Kept under their old names: the stages, the routers and the tests ask `transcribe` for them.
Segment = lines.Segment
Heard = lines.Heard
Transcriber = hearing.Transcriber
Hears = hearing.Hears
heard = hearing.heard
heard_in = hearing.heard_in
cut = hearing.cut
UnreadableAnswerError = hearing.UnreadableAnswerError
NoSpeechError = hearing.NoSpeechError
AUTO = hearing.AUTO
EvenSplit = local.EvenSplit
LocalWhisper = local.LocalWhisper
Seamless = local.Seamless
Paraformer = local.Paraformer
HostedWhisper = groq.HostedWhisper
OpenAIWhisper = openai.OpenAIWhisper
Scribe = elevenlabs.Scribe
GoogleChirp = google.GoogleChirp
VertexGemini = google.VertexGemini
Gemini = google.GeminiHearing


def can_hear(language: str) -> bool:
    """Whether this deployment can actually transcribe this language.

    Per language, because the answer differs by language on the same server: a box with a Groq
    key reads English and cannot read Burmese, and telling a Burmese creator "speech-to-text
    is available" would send them to a lane that refuses after the upload.
    """
    return not isinstance(transcriber(language=language), EvenSplit)


def transcriber(known_text: str = "", language: str = "en") -> hearing.Transcriber:
    """The best engine this deployment has for this language. See `registry.transcriber`."""
    return registry.transcriber(known_text, language)


def transcriber_named(name: str) -> hearing.Transcriber:
    """The engine of this name. See `registry.transcriber_named`."""
    return registry.transcriber_named(name)
