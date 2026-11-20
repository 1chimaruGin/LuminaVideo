"""A script read aloud in the Voice studio, sentence by sentence.

A reading is kept on the channel with the studio's other speech (`identity["speech"]`): the
script, the voice, and each sentence's takes, every take its own WAV. The whole reading is
those sentences joined with the pause the creator chose, as a WAV and an MP3. Keeping each
sentence apart is what lets one line be read again without paying for the rest.

What a creator writes and what the voice is given can differ: the words they told Lumina are
said another way (`respelled`) are changed in the voice's copy only, never in the script, the
captions or anything they download.
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Any, Literal

from lumina.domain.money import Cents
from lumina.domain.voice import Quality
from lumina.execution import speak
from lumina.execution.compose import ffmpeg
from lumina.intelligence.pricing import VOICE_PER_MINUTE
from lumina.platform import ai
from lumina.state.assets import AssetStore

Pause = Literal["short", "normal", "long"]

#: Silence between two sentences, by the creator's choice.
PAUSE_MS: dict[str, int] = {"short": 120, "normal": 300, "long": 650}

#: Takes kept of one sentence: enough to compare, few enough that the list stays small.
TAKES_KEPT = 5

#: Where a script is split into the lines that are spoken one by one.
_SENTENCE = re.compile(r"(?<=[.!?။\n])\s*")

#: Words our trained voices say another way, for everyone — the voice server changes them in
#: what it reads (`services/voice/server.py`, RESPELL), so this list is what the studio shows
#: of it, by language.
LUMINA_WORDS: dict[str, list[tuple[str, str]]] = {"my": [("နာရီ", "နာယီ")]}

#: Words a channel keeps, at most.
WORDS_KEPT = 200

#: The longest recording the Voice Changer takes at once.
CHANGE_LONGEST_MS = 10 * 60_000


class NothingHeardError(RuntimeError):
    """A recording with no speech in it to say again."""


def sentences(text: str) -> list[str]:
    """A script as the lines it is spoken in: at each sentence's end and each new line."""
    return [s.strip() for s in _SENTENCE.split(text) if s.strip()]


def words_of(identity: dict[str, Any] | None, language: str) -> list[tuple[str, str]]:
    """The creator's own words for `language`: (as written, as said)."""
    raw = (identity or {}).get("words")
    if not isinstance(raw, list):
        return []
    return [
        (str(w["written"]), str(w["say"]))
        for w in raw
        if isinstance(w, dict)
        and w.get("language") == language
        and str(w.get("written") or "").strip()
        and str(w.get("say") or "").strip()
    ]


def respelled(text: str, words: list[tuple[str, str]]) -> str:
    """`text` as the voice is given it. A word in Latin letters is matched whole and in any
    case ("Kichi", "kichi"); in a script without spaces between words, wherever it appears.
    Longest first, so a word inside a longer one does not change it."""
    for written, say in sorted(words, key=lambda w: -len(w[0])):
        if re.fullmatch(r"[A-Za-z0-9' -]+", written):
            text = re.sub(rf"\b{re.escape(written)}\b", say, text, flags=re.IGNORECASE)
        else:
            text = text.replace(written, say)
    return text


def per_minute(voice: str) -> int:
    return int(VOICE_PER_MINUTE[ai.voice_quality(voice)])


def line_price(ms: int, voice: str) -> Cents:
    """One sentence read again: by the second at the voice's rate a minute, at least one
    credit — not a whole started minute for a few seconds. Nothing in a Free voice."""
    rate = per_minute(voice)
    if not rate:
        return Cents(0)
    return Cents(max(1, -(-max(0, ms) * rate // 60_000)))


def change_price(source_ms: int, voice: str) -> Cents:
    """A recording said again in another voice: hearing it, and the voice, both on its length
    (`listen_price`, `voice_price`)."""
    from lumina.intelligence.pricing import listen_price, voice_price

    spoken = voice_price(source_ms, voice) if per_minute(voice) else Cents(0)
    return Cents(int(listen_price(source_ms)) + int(spoken))


def is_trained(voice: str) -> bool:
    return voice.startswith("house:")


def quality_of(voice: str) -> Quality:
    return ai.voice_quality(voice)


async def say_line(text: str, *, language: str, voice: str, words: list[tuple[str, str]]) -> bytes:
    """One sentence spoken, as raw PCM — waiting its turn and retrying as every line does."""
    said = await speak.lines([respelled(text, words)], language=language, voice=voice)
    return said[0] if said else b""


def ms_of(pcm: bytes) -> int:
    return len(pcm) // speak.WIDTH * 1000 // speak.RATE


def chosen(line: dict[str, Any]) -> dict[str, Any] | None:
    """The take a sentence is heard in."""
    takes = line.get("takes") or []
    if not takes:
        return None
    at = int(line.get("take") or 0)
    take: dict[str, Any] = takes[max(0, min(at, len(takes) - 1))]
    return take


async def join(lines: list[dict[str, Any]], pause: str, assets: AssetStore) -> tuple[bytes, int]:
    """Every sentence's chosen take, in order, with the pause between: one WAV, and its
    length."""
    import uuid

    gap = b"\0\0" * (speak.RATE * PAUSE_MS.get(pause, PAUSE_MS["normal"]) // 1000)
    parts: list[bytes] = []
    for line in lines:
        take = chosen(line)
        if take is None:
            continue
        pcm = speak.strip_wav(await assets.read(uuid.UUID(str(take["asset_id"]))))
        if pcm:
            parts.append(pcm)
    pcm = gap.join(parts)
    return speak.wav(pcm), ms_of(pcm)


async def build(
    entry: dict[str, Any], lines: list[dict[str, Any]], assets: AssetStore
) -> tuple[bytes, int]:
    """The whole of a reading from its sentences' chosen takes: joined with its pause, or — for
    a changed voice — each put back where it was said in the recording, over its length."""
    if entry.get("kind") != "change":
        return await join(lines, str(entry.get("pause") or "normal"), assets)
    import uuid

    cues, clips = [], []
    for line in lines:
        take = chosen(line)
        pcm = speak.strip_wav(await assets.read(uuid.UUID(str(take["asset_id"])))) if take else None
        start = int(line.get("start_ms") or 0)
        cues.append(
            speak.Cue(
                text=str(line["text"]),
                start_ms=start,
                duration_ms=max(0, int(line.get("end_ms") or start) - start),
            )
        )
        clips.append(pcm or b"")
    total = int(entry.get("source_ms") or 0) or max(
        (c.start_ms + c.duration_ms for c in cues), default=0
    )
    wav = await speak.place(
        cues, clips, total_ms=total, language=str(entry["language"]), voice=str(entry["voice"])
    )
    return wav, total


async def heard_lines(assets: AssetStore, asset_id: str, language: str) -> list[dict[str, Any]]:
    """What was said in a recording, as parts with where each was said — heard by the best
    engine this server has for the language."""
    import uuid

    from lumina.execution import transcribe
    from lumina.execution.compose.ffmpeg import probe_duration_ms
    from lumina.intelligence.languages import get_pack
    from lumina.transcript import lines as lines_mod

    engine = transcribe.transcriber(language=language)
    if isinstance(engine, transcribe.EvenSplit):
        raise NothingHeardError(f"nothing on this server can hear {language}")
    with tempfile.TemporaryDirectory(prefix="lumina-change-") as tmp:
        src = await assets.save_to(uuid.UUID(asset_id), Path(tmp) / "in")
        audio = Path(tmp) / "heard.wav"
        await ffmpeg.run("-i", str(src), "-vn", "-ac", "1", "-ar", "16000", str(audio))
        ms = await probe_duration_ms(audio)
        heard = await transcribe.heard(engine, audio, language=language, duration_ms=ms)
    segments = lines_mod.finish(heard, get_pack(language))
    return [
        {"text": s.text, "start_ms": s.start_ms, "end_ms": s.end_ms, "takes": [], "take": 0}
        for s in segments
        if s.text.strip()
    ]


async def length_of(assets: AssetStore, asset_id: Any) -> int:
    """How long a recording is, read from the file."""
    from lumina.execution.compose.ffmpeg import probe_duration_ms

    with tempfile.TemporaryDirectory(prefix="lumina-len-") as tmp:
        src = await assets.save_to(asset_id, Path(tmp) / "in")
        return await probe_duration_ms(src)


async def mp3_of(wav: bytes) -> bytes | None:
    """The same reading as an MP3, for phones and editors. None if this server's ffmpeg cannot
    make one — the WAV is still there."""
    with tempfile.TemporaryDirectory(prefix="lumina-read-") as tmp:
        src, out = Path(tmp) / "in.wav", Path(tmp) / "out.mp3"
        src.write_bytes(wav)
        try:
            await ffmpeg.run("-i", str(src), "-c:a", "libmp3lame", "-b:a", "160k", str(out))
        #: An MP3 is a convenience; the WAV is the reading.
        except Exception:
            return None
        return out.read_bytes() if out.exists() else None
