"""Edge's voices: the Free tier, off until turned on, beside Basic's voices rather than in their
place, spoken as named at no charge — and an MP3 made into the samples every engine gives.

Nothing here touches the network. The contract every engine is held to — the line said in the
voice asked for, each kind of no as its type — is in `test_speech_contract`.
"""

from __future__ import annotations

import asyncio
import math

import pytest

from lumina.config import get_settings
from lumina.domain.voice import Quality
from lumina.execution import speak
from lumina.execution.compose import ffmpeg
from lumina.intelligence.pricing import voice_price
from lumina.platform import ai

needs_ffmpeg = pytest.mark.skipif(not ffmpeg.available(), reason="ffmpeg not installed")

NILAR = "edge:my-MM-NilarNeural"


@pytest.fixture
def edge_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Edge turned on, beside a Gemini key — as a server offering both tiers is."""
    settings = get_settings()
    monkeypatch.setattr(settings, "edge_tts_enabled", True)
    monkeypatch.setattr(settings, "gemini_api_key", "g-test")


async def _mp3(seconds: float) -> bytes:
    """A tone as an MP3 in Edge's own shape: 24 kHz mono at 48 kbps."""
    tone = b"".join(
        int(8000 * math.sin(2 * math.pi * 440 * i / speak.RATE)).to_bytes(2, "little", signed=True)
        for i in range(int(speak.RATE * seconds))
    )
    proc = await asyncio.create_subprocess_exec(
        *("ffmpeg", "-v", "error", "-f", "s16le", "-ar", str(speak.RATE), "-ac", "1"),
        *("-i", "pipe:0", "-b:a", "48k", "-f", "mp3", "pipe:1"),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
    )
    out, _ = await proc.communicate(tone)
    assert proc.returncode == 0 and out
    return out


@needs_ffmpeg
async def test_an_mp3_becomes_the_samples_every_engine_gives() -> None:
    """Read as samples, an MP3 is loud static. Edge answers in nothing else."""
    mp3 = await _mp3(2.0)
    assert speak.is_mp3(mp3)

    pcm = await speak.as_pcm(mp3)

    seconds = len(pcm) / speak.WIDTH / speak.RATE
    assert 1.9 <= seconds <= 2.2, seconds
    assert pcm != mp3


def test_only_an_mp3_is_taken_for_one() -> None:
    assert speak.is_mp3(b"ID3\x04\x00rest")
    assert speak.is_mp3(b"\xff\xf3\x64\xc4")  # an MPEG-2 layer III frame, Edge's own
    assert not speak.is_mp3(b"RIFF....WAVE")
    assert not speak.is_mp3(b"\x00\x00\x01\x00")  # samples starting in silence
    assert not speak.is_mp3(b"")


def test_an_edge_voice_is_free_and_named_for_its_engine() -> None:
    assert ai.voice_named(NILAR) == ("edge", "my-MM-NilarNeural", "")
    assert ai.voice_quality(NILAR) is Quality.FREE
    assert voice_price(600_000, NILAR) == 0, "ten minutes in a Free voice cost nothing"
    assert voice_price(600_000, "Kore") > 0


def test_no_free_voice_is_offered_until_edge_is_turned_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Free and keyless, so nothing but the setting stands between a server and sending every
    line to Microsoft — and it ships off."""
    monkeypatch.setattr(get_settings(), "gemini_api_key", "g-test")
    assert get_settings().edge_tts_enabled is False
    assert speak.free_voices_for("my") == []

    monkeypatch.setattr(get_settings(), "edge_tts_enabled", True)
    assert speak.free_voices_for("my")


@pytest.mark.usefixtures("edge_on")
def test_free_voices_sit_beside_basic_s_rather_than_in_their_place() -> None:
    """Edge as a Basic engine took the place of Gemini's voices; as its own tier it does not."""
    free = speak.free_voices_for("my")
    assert [v.name for _q, _name, v in free] == ["Nilar", "Ava", "Emma", "Thiha", "Andrew", "Brian"]
    assert all(q is Quality.FREE and name.startswith("edge:") for q, name, _v in free)
    assert speak.engine_for("my") == "gemini"
    assert [v.id for v in speak.voices_for("my")][:1] == ["Kore"], "Basic is still Gemini's"


@pytest.mark.usefixtures("edge_on")
def test_a_free_voice_is_spoken_as_named_and_a_basic_one_stays_basic() -> None:
    assert speak.speaker("my", NILAR) == NILAR
    assert speak.speaker("my", "Kore") == "Kore"
    assert speak.is_voice("my", NILAR)
    assert speak.is_voice("en", "edge:en-US-AvaMultilingualNeural")


@pytest.mark.usefixtures("edge_on")
def test_a_recap_for_an_edge_voice_is_written_to_edge_s_pace() -> None:
    from lumina.intelligence import recap

    assert speak.engine_speaking("my", NILAR) == "edge"
    assert recap.spoken_cps("my", "edge") == recap.SPOKEN_CPS["my"]["edge"]
