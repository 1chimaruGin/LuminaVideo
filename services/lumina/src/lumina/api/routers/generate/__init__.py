"""Generate: the tools that make something new, rather than work on a video someone filmed.

Each tool is a project like any other — a plan and its scenes — so everything downstream
(the storyboard, the editor, export, Your videos, refunds) treats a generated clip exactly as
it treats the rest. What a tool adds is the shortcut: it writes the plan the creator would
otherwise have to build by hand, then starts the work it implies.

Importing each module here is what puts its routes on `router`. Only public names are
re-exported; a helper is imported from the module that defines it.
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
    log,
    router,
)
from lumina.api.routers.generate.animate import (
    animate,
    animate_price,
)
from lumina.api.routers.generate.ask import (
    ask,
)
from lumina.api.routers.generate.cast import (
    cast,
    cast_price,
    set_motion,
)
from lumina.api.routers.generate.comic import (
    PAGE_MAX_MS,
    comic_price,
    comic_video,
)
from lumina.api.routers.generate.draw import (
    WAIT,
    draw,
    draw_price,
)
from lumina.api.routers.generate.explainers import (
    EXPLAINER_SHOTS,
    SHOT_MS,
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
    PAGES_MAX,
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
    ad_price,
    shop_ad,
)
from lumina.api.routers.generate.story import (
    LINE_MS,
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
