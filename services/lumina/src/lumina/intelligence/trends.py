"""The trend effects: a photo in, five seconds of real-looking video out.

Each is what the trend apps call a preset — a hidden, tuned prompt the creator never sees or
writes. They tap the card, give one photo (two for a hug) and get the clip. The prompts are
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

    @property
    def prompt(self) -> str:
        return self.motion + _REAL


TRENDS: dict[str, Trend] = {
    t.id: t
    for t in (
        Trend(
            id="glam",
            name="Longyi glam",
            photos=1,
            motion="Continuing from this photo, they smile, raise their hands and do one graceful "
            "spin; mid-spin their clothes transform seamlessly into an elegant traditional Burmese "
            "outfit — a shimmering gold-embroidered silk longyi and fitted top, jasmine flowers "
            "and gold jewellery — and they finish the turn facing the camera, glowing.",
        ),
        Trend(
            id="earth_zoom",
            name="Earth zoom out",
            photos=1,
            motion="Continuing from this photo, they look up and wave at the camera, and the "
            "camera rockets straight up and away in one continuous accelerating shot — the place "
            "around them, then the whole city, then the coastline and the country, until the "
            "camera is in space looking down at the blue Earth. Photoreal satellite detail, "
            "no cuts.",
        ),
        Trend(
            id="hug",
            name="AI hug",
            photos=2,
            frame="The two pictures show two people. Keep both exactly as they look there — faces, "
            "hair, clothes. A real smartphone photo: they stand facing each other a step apart in "
            "a warm, softly lit room, smiling with emotion, reaching out to each other. Vertical "
            "frame, no text.",
            motion="Continuing from this photo, they step together into a long, warm hug; one "
            "closes their eyes and pats the other's back, both emotional and smiling. Natural, "
            "unhurried movement; the camera holds steady, then gently pushes in.",
        ),
        Trend(
            id="old_photo",
            name="Old photo comes alive",
            photos=1,
            motion="The camera slowly pushes into this old photograph; as it fills the frame the "
            "photo becomes living colour footage — the people in it blink, breathe and break into "
            "gentle smiles, natural skin tones, soft light, fine film grain.",
        ),
        Trend(
            id="heart",
            name="Couple heart",
            photos=1,
            motion="Continuing from this photo, the couple lean together, one rests their head on "
            "the other's shoulder, then together they form a heart shape with their hands toward "
            "the camera and smile; a gentle breeze moves their hair. Warm and unhurried.",
        ),
    )
}
