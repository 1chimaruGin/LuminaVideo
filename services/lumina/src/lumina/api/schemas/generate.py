"""Generate: the tools that make something new, and the library they draw a cast from."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field

from lumina.api.schemas.scenes import VideoQuality

#: The camera moves Photo to video offers, by the name the Studio sends.
CameraMove = Literal["push_in", "pull_back", "pan", "orbit", "rise", "handheld"]


class PhotoVideoIn(BaseModel):
    """Photo to video: one photo, one camera move, a few seconds of motion."""

    photo_asset_id: uuid.UUID
    move: CameraMove = "push_in"
    #: Anything else that should move — "balloons drift slowly". Optional.
    prompt: str = Field(default="", max_length=400)
    #: Standard is the Studio's usual finish; premium is steadier with people and can run ten
    #: seconds. Ten seconds is premium only: the standard model holds at five.
    quality: Literal["standard", "premium"] = "standard"
    seconds: Literal[5, 10] = 5
    aspect: Literal["9:16", "1:1", "16:9"] = "9:16"


class ScriptVideoIn(BaseModel):
    """Video from a script: the creator's words, read as written, with a picture under each."""

    script: str = Field(min_length=1, max_length=8_000)
    look: Literal[
        "cinematic",
        "anime",
        "documentary",
        "old_film",
        "dark",
        "watercolour",
        "manga",
        "bright",
        "news",
    ] = "cinematic"
    #: A voice from `/projects/voices`; none means the language's default.
    voice_id: str | None = None
    aspect: Literal["9:16", "16:9"] = "9:16"


class ShopAdIn(BaseModel):
    """Shop ad: the product's photos, what it is, the offer — Lumina writes the words."""

    photo_asset_ids: list[uuid.UUID] = Field(min_length=1, max_length=4)
    product: str = Field(min_length=1, max_length=120)
    offer: str = Field(default="", max_length=120)
    style: Literal["studio", "in_hand", "cinematic", "food"] = "studio"
    voice_id: str | None = None
    seconds: Literal[15, 30] = 15


class TalkingQuoteIn(BaseModel):
    words: str = Field(min_length=1, max_length=600)
    voice_id: str | None = None
    #: The language the words are spoken in; read from the words when not said.
    language: str | None = Field(default=None, max_length=12)


class TalkingIn(BaseModel):
    """Talking avatar: a portrait reads the creator's words, lips in sync."""

    portrait_asset_id: uuid.UUID
    words: str = Field(min_length=1, max_length=600)
    voice_id: str
    aspect: Literal["9:16", "16:9"] = "9:16"
    #: The language the words are spoken in; read from the words when not said.
    language: str | None = Field(default=None, max_length=12)
    #: That the face is the creator's own, or that they have its owner's permission. A face is
    #: not a stock picture: making someone say words they never said needs their say-so.
    consent: bool = False


class AskIn(BaseModel):
    text: str = Field(min_length=1, max_length=2_000)


class ImageIn(BaseModel):
    """AI image: a description, a style, a shape, and how many to choose from."""

    prompt: str = Field(min_length=1, max_length=600)
    style: Literal["photo", "anime", "watercolour", "old_film"] = "photo"
    aspect: Literal["9:16", "1:1", "16:9"] = "9:16"
    count: Literal[1, 2, 4] = 2


class ComicVideoIn(BaseModel):
    """Comic to video: pages in reading order, each becoming a narrated scene."""

    page_asset_ids: list[uuid.UUID] = Field(min_length=1, max_length=10)
    #: `keep` moves the pages as drawn; the others redraw each page's main moment first.
    style: Literal["keep", "anime", "ghibli", "watercolour"] = "keep"
    voice_id: str | None = None
    aspect: Literal["9:16", "16:9"] = "9:16"


class LibraryIn(BaseModel):
    """A character or a place for the library — from words, or from the creator's photo."""

    kind: Literal["person", "place"]
    name: str = Field(min_length=1, max_length=60)
    description: str = Field(default="", max_length=600)
    look: Literal["photo", "anime", "manga", "watercolour"] = "photo"
    #: Their own photo: it is the face (or the place) as it is, and the other views are drawn
    #: from it. Without one, everything is drawn from `description`.
    photo_asset_id: uuid.UUID | None = None


class LibraryEdit(BaseModel):
    """Draw it again, from new words or a new photo, or only rename it."""

    name: str | None = Field(default=None, min_length=1, max_length=60)
    description: str | None = Field(default=None, max_length=600)
    look: Literal["photo", "anime", "manga", "watercolour"] | None = None
    photo_asset_id: uuid.UUID | None = None
    redraw: bool = False


class LibraryItemOut(BaseModel):
    id: uuid.UUID
    kind: str
    name: str
    description: str
    look: str
    #: The pictures, in order — a person's face, side and full body; a place's one view —
    #: each null until drawn.
    views: list[uuid.UUID | None]
    #: `drawing` while any picture is being made, `failed` if one did not finish, else `ready`.
    state: str
    #: How many videos it is in.
    uses: int = 0


class LibraryPriceOut(BaseModel):
    price: int


class PagesOut(BaseModel):
    """A PDF or a comic archive, as one picture per page, in reading order."""

    page_asset_ids: list[uuid.UUID]
    #: Pages in the file beyond the ones kept — a long book is cut at `PAGES_MAX`.
    left_out: int = 0


class AdPriceOut(BaseModel):
    """What an ad of this length holds when its storyboard is drafted."""

    shots: int
    price: int


class EffectIn(BaseModel):
    """A trend tool. Which inputs it takes depends on the effect:

    - figure, anime, product_photo: `picture_asset_id`, redrawn.
    - face_swap: `picture_asset_id` (the scene) and `face_asset_id` (whose face goes in it).
    - dance: `picture_asset_id` (who dances) and `video_asset_id` (the moves to copy).
    - lipsync: `video_asset_id` and the `words` it will say, in `voice_id`.
    - wings, pet_shake, outfit: `picture_asset_id`, made into five seconds of video (outfit: the
      new look in `words`, if the creator gives one).
    """

    effect: Literal[
        "figure",
        "anime",
        "product_photo",
        "face_swap",
        "dance",
        "lipsync",
        "wings",
        "pet_shake",
        "outfit",
    ]
    picture_asset_id: uuid.UUID | None = None
    face_asset_id: uuid.UUID | None = None
    video_asset_id: uuid.UUID | None = None
    words: str = Field(default="", max_length=600)
    voice_id: str | None = None
    aspect: Literal["9:16", "1:1", "16:9"] = "9:16"
    #: That the faces in it are the creator's own, or that they have permission to use them.
    consent: bool = False
    #: For a trend's five seconds of video.
    quality: VideoQuality = "standard"


class MagicIn(BaseModel):
    """A change to one scene in the editor. Which inputs it takes depends on the change:

    - restyle: `look`, the style the scene's picture is redrawn in.
    - face_swap: `face_asset_id`, whose face goes into the picture.
    - talk: nothing more — the scene says its own line, lips in sync.
    - dance: `video_asset_id`, the moves the picture copies.
    """

    effect: Literal["restyle", "face_swap", "talk", "dance"]
    look: Literal["anime", "manga", "old_film", "watercolour", "figure"] | None = None
    face_asset_id: uuid.UUID | None = None
    video_asset_id: uuid.UUID | None = None
    #: That the faces in it are the creator's own, or that they have permission to use them.
    consent: bool = False


class IdeaOut(BaseModel):
    """One suggestion for this video: a change to one scene, ready to be made."""

    scene_id: uuid.UUID
    effect: Literal["restyle", "talk", "move"]
    look: str | None = None
    title: str
    price: int


class ExplainerIn(BaseModel):
    """An explainer: a topic, researched and written into 3 or 4 lines over real footage."""

    topic: str = Field(min_length=2, max_length=300)
    #: The kind of explainer, which sets what the writer looks for and the music under it.
    pack: Literal["space", "how_made", "chemistry", "history", "generals", "dark_facts"] = "space"
    language: Literal["my", "en", "th", "ja", "ko", "zh"] | None = None
    voice_id: str | None = None
    aspect: Literal["9:16", "1:1", "16:9"] = "9:16"


class ExplainerPackOut(BaseModel):
    id: str
    name: str
    ideas: list[str]


class StoryIn(BaseModel):
    """A video of a kind — a horror story, the news, a recipe — written from the creator's idea,
    or made from words they already have (`script`, used as written)."""

    kind: Literal[
        "horror",
        "folk",
        "true",
        "motivation",
        "kids",
        "dhamma",
        "news",
        "explainer",
        "top5",
        "tutorial",
        "tips",
        "recipe",
        "promo",
    ]
    idea: str = Field(default="", max_length=600)
    script: str = Field(default="", max_length=8_000)
    look: Literal[
        "cinematic",
        "anime",
        "documentary",
        "old_film",
        "dark",
        "watercolour",
        "manga",
        "bright",
        "news",
    ] = "cinematic"
    #: The language Lumina writes it in, whatever language the idea was typed in. Unset: the
    #: idea's own. Words the creator wrote stay in theirs.
    language: Literal["my", "en", "th", "ja", "ko", "zh"] | None = None
    #: Characters and places from the library to draw the scenes they are in from.
    cast: list[uuid.UUID] = Field(default_factory=list, max_length=6)
    voice_id: str | None = None
    aspect: Literal["9:16", "16:9"] = "9:16"
    #: How long Lumina writes for, when it writes. Your own words run as long as they run.
    seconds: Literal[30, 60, 180] = 60


class ScriptQuoteIn(BaseModel):
    script: str = Field(min_length=1, max_length=8_000)
    #: The voice priced: narration is charged at its quality's rate.
    voice_id: str | None = None


class ScriptQuoteOut(BaseModel):
    """What a script becomes before it is made: its scenes, its running time, its price."""

    lines: int
    seconds: int
    #: Credits the storyboard draft will hold: the storyboard and its narration.
    price: int


class CreationOut(BaseModel):
    """A Generate tool's answer: what was started, where to watch it, and what it holds.

    `scene_id` is set when the tool makes one clip the Studio can show as soon as it lands;
    the storyboard tools leave it unset and the creator continues on the project instead.
    """

    project_id: uuid.UUID
    scene_id: uuid.UUID | None = None
    job_id: uuid.UUID | None = None
    #: Credits held for this, in credits (1 credit = 1 US cent).
    price: int
