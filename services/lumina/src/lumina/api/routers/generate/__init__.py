"""Generate: the tools that make something new, rather than work on a video someone filmed.

Each tool is a project like any other — a plan and its scenes — so everything downstream
(the storyboard, the editor, export, Your videos, refunds) treats a generated clip exactly as
it treats the rest. What a tool adds is the shortcut: it writes the plan the creator would
otherwise have to build by hand, then starts the work it implies.
"""

from __future__ import annotations

from lumina.api.routers.generate._shared import (
    EDITS,
    EFFECT_FLOOR,
    EFFECT_MAX_MS,
    MAX_CAST_REFS,
    NEEDS_CONSENT,
    TALKING_MAX_MS,
    TREND_FLOOR,
    _asset,
    _draw_each,
    _effect_ms,
    _effect_price,
    _made,
    _magic_price,
    _members,
    _music_prompt,
    _new_item,
    _open,
    _picture,
    _plan_cast,
    _script,
    _script_price,
    _script_project,
    _shot_price,
    _talking,
    log,
    router,
)
from lumina.api.routers.generate.animate import (
    _stills,
    animate,
    animate_price,
)
from lumina.api.routers.generate.ask import (
    ask,
)
from lumina.api.routers.generate.cast import (
    _cast_work,
    _idle,
    cast,
    cast_price,
    set_motion,
)
from lumina.api.routers.generate.comic import (
    PAGE_MAX_MS,
    _comic_price,
    comic_price,
    comic_video,
)
from lumina.api.routers.generate.draw import (
    WAIT,
    _draw_plan,
    _draw_quote,
    _face_scene,
    _local,
    _makes_music,
    draw,
    draw_price,
)
from lumina.api.routers.generate.explainers import (
    EXPLAINER_SHOTS,
    SHOT_MS,
    _narrator,
    explainer,
    explainer_packs,
    explainer_price,
)
from lumina.api.routers.generate.image import (
    ai_image,
    image_price_of,
)
from lumina.api.routers.generate.magic import (
    PICTURE_MAGIC,
    RESTYLES,
    VIDEO_MAGIC,
    _scene_project,
    ideas,
    keep_magic,
    magic,
    magic_price,
    undo_magic,
)
from lumina.api.routers.generate.music import (
    make_music,
    music_price,
)
from lumina.api.routers.generate.pages import (
    _PAGE_SUFFIXES,
    PAGES_MAX,
    _archive_pages,
    _head,
    _natural,
    _pdf_pages,
    comic_pages,
)
from lumina.api.routers.generate.photo import (
    MOVES,
    photo_video,
)
from lumina.api.routers.generate.script import (
    script_quote,
    script_video,
)
from lumina.api.routers.generate.shop_ad import (
    AD_SHOT_MAX_MS,
    _ad_price,
    ad_price,
    shop_ad,
)
from lumina.api.routers.generate.story import (
    LINE_MS,
    _cast_scenes,
    _minutes,
    _story_price,
    story_price,
    story_video,
)
from lumina.api.routers.generate.talking import (
    talking_avatar,
    talking_quote,
)
from lumina.api.routers.generate.trends import (
    EFFECT_TITLES,
    effect,
    effect_price,
)

__all__ = [
    "AD_SHOT_MAX_MS",
    "EDITS",
    "EFFECT_FLOOR",
    "EFFECT_MAX_MS",
    "EFFECT_TITLES",
    "EXPLAINER_SHOTS",
    "LINE_MS",
    "MAX_CAST_REFS",
    "MOVES",
    "NEEDS_CONSENT",
    "PAGES_MAX",
    "PAGE_MAX_MS",
    "PICTURE_MAGIC",
    "RESTYLES",
    "SHOT_MS",
    "TALKING_MAX_MS",
    "TREND_FLOOR",
    "VIDEO_MAGIC",
    "WAIT",
    "_PAGE_SUFFIXES",
    "_ad_price",
    "_archive_pages",
    "_asset",
    "_cast_scenes",
    "_cast_work",
    "_comic_price",
    "_draw_each",
    "_draw_plan",
    "_draw_quote",
    "_effect_ms",
    "_effect_price",
    "_face_scene",
    "_head",
    "_idle",
    "_local",
    "_made",
    "_magic_price",
    "_makes_music",
    "_members",
    "_minutes",
    "_music_prompt",
    "_narrator",
    "_natural",
    "_new_item",
    "_open",
    "_pdf_pages",
    "_picture",
    "_plan_cast",
    "_scene_project",
    "_script",
    "_script_price",
    "_script_project",
    "_shot_price",
    "_stills",
    "_story_price",
    "_talking",
    "ad_price",
    "ai_image",
    "animate",
    "animate_price",
    "ask",
    "cast",
    "cast_price",
    "comic_pages",
    "comic_price",
    "comic_video",
    "draw",
    "draw_price",
    "effect",
    "effect_price",
    "explainer",
    "explainer_packs",
    "explainer_price",
    "ideas",
    "image_price_of",
    "keep_magic",
    "log",
    "magic",
    "magic_price",
    "make_music",
    "music_price",
    "photo_video",
    "router",
    "script_quote",
    "script_video",
    "set_motion",
    "shop_ad",
    "story_price",
    "story_video",
    "talking_avatar",
    "talking_quote",
    "undo_magic",
]
