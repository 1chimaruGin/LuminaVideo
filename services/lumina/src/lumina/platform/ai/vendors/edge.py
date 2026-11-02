"""Microsoft Edge's read-aloud voices, through the `edge-tts` library: the Free tier's voices
(`Quality.FREE`), costing nothing and needing no key.

Off unless `EDGE_TTS_ENABLED` is set, and on purpose. It is not a product Microsoft sells: the
library speaks to the service the Edge browser reads pages aloud with, which has no SLA, answers
403 when one address asks too often, and whose terms Microsoft's own answers say commercial use
without an Azure subscription may breach. And every line it speaks is sent to Microsoft, which
no other part of the product sends creators' words to. Turning it on is a decision about all
three, made once, in configuration.

Every answer is an MP3 (24 kHz mono, 48 kbps — the library asks for nothing else), which
`execution.speak.as_pcm` turns into the samples every engine is brought to.
"""

from __future__ import annotations

from typing import ClassVar, Literal

import aiohttp
import structlog

from lumina.config import get_settings
from lumina.domain.voice import Quality
from lumina.intelligence.languages import get_pack
from lumina.platform.ai.kinds import Pacing, Speaks
from lumina.platform.ai.speech import (
    EmptyResponseError,
    NoVoiceError,
    SpeechBusyError,
    SpeechFalteredError,
    SpeechRejectedError,
)

log = structlog.get_logger(__name__)

#: How long to wait for each piece of an answer. A line usually comes back in a few seconds;
#: one Burmese line took 37 s on the day this was measured (2 November), so this is well past
#: that and well short of a stall.
TIMEOUT_S = 90

#: How long to wait after a 403 before asking again. The block is on asking too often from one
#: address; the library has already retried once by the time it reaches here.
BLOCKED_WAIT_S = 10.0

#: Lines asked for at once. Kept low: the 403s people report come from many requests from one
#: address in a short time.
AT_ONCE = 2


class EdgeVoice:
    """Free voices named `edge:<voice id>` — `edge:my-MM-NilarNeural` — spoken as named."""

    name = "edge"
    speaks: ClassVar[Speaks] = Speaks(names={"edge": ("", Quality.FREE)})
    #: An MP3, unwrapped by `speak.as_pcm`.
    container: Literal["pcm", "any"] = "any"
    lift: str | None = None

    def ready(self) -> bool:
        #: No key to have: the setting is the decision to use it (see the module docstring).
        return get_settings().edge_tts_enabled

    def pacing(self) -> Pacing:
        return Pacing(per_minute=get_settings().edge_speech_rpm, at_once=AT_ONCE)

    async def say(self, text: str, *, language: str, voice: str, model: str = "") -> bytes:
        import edge_tts
        from edge_tts import exceptions

        if not self.ready():
            raise NoVoiceError(language, configured=False)
        try:
            spoken = edge_tts.Communicate(
                get_pack(language).normalize(text), voice, receive_timeout=TIMEOUT_S
            )
            audio = [
                chunk["data"]
                async for chunk in spoken.stream()
                if chunk["type"] == "audio" and "data" in chunk
            ]
        except ValueError as exc:
            #: A voice name the library refuses before asking: it fails the same way every time.
            raise SpeechRejectedError(self.name, str(exc)[:200]) from exc
        except exceptions.NoAudioReceived as exc:
            raise EmptyResponseError(self.name) from exc
        except aiohttp.ClientResponseError as exc:
            if exc.status == 403:
                #: Worth seeing in the log on its own: a run of these means this address is
                #: being turned away, which no retry fixes.
                log.warning("ai.edge_blocked", voice=voice)
                raise SpeechBusyError(
                    self.name, f"403 {exc.message}"[:200], retry_after=BLOCKED_WAIT_S
                ) from exc
            raise SpeechFalteredError(self.name, f"{exc.status} {exc.message}"[:200]) from exc
        except (exceptions.EdgeTTSException, aiohttp.ClientError, TimeoutError) as exc:
            #: A dropped socket, a malformed answer, a stall: the service's trouble, not the
            #: line's, and asked again shortly.
            raise SpeechFalteredError(self.name, f"{type(exc).__name__} {exc}"[:200]) from exc
        data = b"".join(audio)
        if not data:
            raise EmptyResponseError(self.name)
        return data


__all__ = ["EdgeVoice"]
