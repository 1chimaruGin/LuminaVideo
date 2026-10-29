"""Music made for a video, by Google's Lyria, through the same Gemini key that speaks it.

A story with no music under its narrator sounds like a draft. Lyria writes a half-minute of
instrumental music from a few words of mood; the export loops it under the whole video,
dipping while the voice speaks (`ffmpeg.MusicBed`), so half a minute is enough for any length.

What the music should feel like comes from the kind of video — a horror story wants a low
drone, a children's story a xylophone — so nothing has to be asked of the creator.
"""

from __future__ import annotations

from lumina.platform.ai.vendors import google

#: Kept under their old names: the worker and `platform.failures` ask `music` for them.
MusicError = google.MusicError
EmptyMusicError = google.EmptyMusicError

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


async def compose(prompt: str) -> bytes:
    """Half a minute of music as MP3 bytes. See `vendors.google.music`."""
    return await google.music(prompt)
