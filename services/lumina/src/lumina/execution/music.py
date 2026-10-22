"""Music made for a video, by Google's Lyria, through the same Gemini key that speaks it.

A story with no music under its narrator sounds like a draft. Lyria writes a half-minute of
instrumental music from a few words of mood; the export loops it under the whole video,
dipping while the voice speaks (`ffmpeg.MusicBed`), so half a minute is enough for any length.

What the music should feel like comes from the kind of video — a horror story wants a low
drone, a children's story a xylophone — so nothing has to be asked of the creator.
"""

from __future__ import annotations

import base64

import httpx
import structlog

from lumina.config import get_settings

log = structlog.get_logger()

#: Said at the end of every request: music to sit under a narrator, never a song over one.
_UNDER = (
    " Instrumental only, no vocals, no singing. Background music to sit quietly under a "
    "narrator: steady, no sudden loud hits, ending with a gentle fade."
)

#: The mood of each kind of video. Kinds not listed get `DEFAULT_MOOD`.
MOODS: dict[str, str] = {
    "horror": "Dark, tense horror underscore: low drones, distant creaking strings, sparse "
    "eerie piano notes and a slow heartbeat pulse.",
    "folk": "Warm traditional Southeast Asian folk music: harp, bamboo flute and soft hand "
    "percussion, with a gentle storytelling feel.",
    "true": "Reflective documentary underscore: soft piano and warm strings, slow and sincere.",
    "motivation": "Uplifting cinematic build: piano, strings and steady drums rising, hopeful.",
    "kids": "Playful, gentle children's music: xylophone, ukulele and soft claps, light and happy.",
    "dhamma": "Calm meditative ambient music: a soft temple bell and warm pads, slow and peaceful.",
    "recipe": "Cheerful cooking-show background: acoustic guitar and light percussion, warm "
    "and lively.",
    "promo": "Bright modern commercial background: an upbeat pop groove, positive and catchy.",
    "shop_ad": "Bright modern commercial background: an upbeat pop groove, positive and catchy.",
    "news": "Light modern news background: a clean electronic pulse and soft synth, neutral.",
    "explainer": "Light modern background: a clean electronic pulse and soft synth, curious "
    "and upbeat.",
}
DEFAULT_MOOD = "Gentle cinematic background music, warm and unobtrusive."

#: Looks that change the mood more than the kind does.
_LOOK_MOODS = {
    "dark": "Keep it dark and suspenseful.",
    "watercolour": "Keep it soft and dreamy.",
    "bright": "Keep it bright and warm.",
    "old_film": "Give it a nostalgic, old-recording warmth.",
}


def prompt_for(kind: str | None, look: str | None) -> str:
    """What Lyria is asked for, from what the video is."""
    mood = MOODS.get(kind or "", DEFAULT_MOOD)
    extra = _LOOK_MOODS.get(look or "", "")
    return f"{mood} {extra}".strip() + _UNDER


def from_mood(mood: str) -> str:
    """What Lyria is asked for, from the creator's own few words of mood."""
    return mood.strip() + _UNDER


class MusicError(RuntimeError):
    """Lyria made no music. Worded for the creator: it shows on the Video tab."""


class EmptyMusicError(MusicError):
    """Lyria finished without the audio — now and then it does. Tried again by the worker."""


async def compose(prompt: str) -> bytes:
    """Half a minute of music as MP3 bytes.

    A 429 is worded as one, so the worker's retry loop waits and tries again; anything else
    is the job's failure, refunded like any other.
    """
    settings = get_settings()
    if not settings.gemini_api_key:
        raise MusicError("Music needs a Gemini key on the server.")
    async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=10.0)) as client:
        response = await client.post(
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
