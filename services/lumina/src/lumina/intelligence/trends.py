"""The trend effects: a photo in, five seconds of real-looking video out.

Each is what the trend apps call a preset — a hidden, tuned prompt the creator never sees or
writes. They tap the card, give one photo and get the clip. The prompts are
the ones that made the examples on the Trends page, and they say three things every time:
what happens, that it is real footage, and that the faces stay as they are.
"""

from __future__ import annotations

from dataclasses import dataclass

#: Said of every trend clip: real footage, the creator's face kept, no voices or music of the
#: model's own — the creator adds the trending sound when they post.
_REAL = (
    " Realistic live-action footage, natural light, real skin and fabric, real weight in every "
    "movement. Faces stay exactly the same as in the photo. No dialogue, no music."
)


#: Said of every last picture drawn from a photo: it is still them.
_SAME = (
    " The same person as in the photo: exactly the same face, features, skin tone, body shape and "
    "hair colour, unmistakably them. Photorealistic, natural light, the same place."
)


@dataclass(frozen=True)
class Trend:
    """One trend effect.

    `photos` is how many the creator gives. With two, `frame` says how the first picture of
    the clip is drawn from both before it moves; with one, the photo itself is that picture.
    """

    id: str
    name: str
    photos: int
    motion: str
    frame: str = ""
    #: The place its result shows, by language code — the dress of it, here — so it goes to
    #: a model that draws it faithfully (`Capabilities.knows`).
    local: str = ""
    #: What the creator may say in their own words (the new outfit), and what is used when they
    #: say nothing; empty for a trend that takes no words.
    asks: str = ""
    #: The clip's last picture, drawn from the photo before it moves, when the trend changes how
    #: they look: the video then runs from the photo to it, so the face is theirs at both ends.
    #: Without it the model redraws the face on the way (8 Nov 2026: a different woman with the
    #: wings, a different man through the door).
    after: str = ""

    @property
    def prompt(self) -> str:
        return self.prompt_for("")

    def prompt_for(self, words: str) -> str:
        """The trend's prompt, with the creator's words where it takes some."""
        return self.motion.replace("{look}", self._said(words)) + _REAL

    def after_for(self, words: str) -> str:
        """What the clip's last picture is drawn as, from the photo; empty when it has none."""
        if not self.after:
            return ""
        return self.after.replace("{look}", self._said(words)) + _SAME

    def _said(self, words: str) -> str:
        return " ".join(words.split())[:200] or self.asks


TRENDS: dict[str, Trend] = {
    t.id: t
    for t in (
        #: Chosen 8 Nov 2026 from what was rising on TikTok that week (research/trends/now.md).
        #: The four before them (a longyi glam spin, an Earth zoom-out, an old photo coming
        #: alive, a couple's heart) were retired that day: the creator never wants to see them.
        Trend(
            id="wings",
            name="Wings glow-up",
            photos=1,
            motion="The clip opens exactly as this photo, plain and everyday. On the beat, a soft "
            "flash of light and drifting petals: they are suddenly glammed up — styled hair, "
            "flawless make-up, an elegant flowing outfit — and a pair of huge, luminous butterfly "
            "wings slowly unfolds from behind their back, catching the light, as they look into "
            "the camera with a confident smile. One continuous shot, no cuts.",
            after="They stand where they stood, now glammed up: styled hair, flawless make-up, an "
            "elegant flowing outfit, and a pair of huge, luminous butterfly wings spread behind "
            "their back, looking into the camera with a confident smile.",
        ),
        Trend(
            id="pet_shake",
            name="Pet head-shake",
            photos=1,
            motion="Continuing from this photo, the pet closes its eyes and slowly sways its head "
            "from side to side with a smug, blissful look, as if it is enjoying music; then "
            "suddenly its eyes pop wide open and it stares straight into the camera, frozen and "
            "startled. Natural pet movement, real fur, the pet unchanged. One continuous shot.",
        ),
        Trend(
            id="outfit",
            name="Outfit reveal",
            photos=1,
            motion="Continuing from this photo, they step out of frame behind a door that swings "
            "shut; on the beat the door swings open and they step back in, the same person with "
            "the same face, now wearing {look}, and strike a confident pose to the camera. Clean "
            "and stylish, one continuous shot.",
            asks="a sharp, stylish evening outfit",
            after="They stand full length in the same room, now wearing {look}, striking a "
            "confident pose to the camera.",
        ),
    )
}
