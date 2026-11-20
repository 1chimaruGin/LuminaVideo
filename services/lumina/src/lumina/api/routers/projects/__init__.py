"""Projects, plans and scenes.

Thin: validate, delegate, return. Everything that decides anything lives in a stage or a
service — a route handler that contains business logic is a handler that cannot be run by a
worker, and every one of these operations is also reachable from the queue.

Importing each module here is what puts its routes on `router`. Only public names are
re-exported; a helper is imported from the module that defines it.
"""

from __future__ import annotations

from lumina.api.routers.projects._shared import (
    FOR_THIS_VIDEO,
    log,
    router,
)
from lumina.api.routers.projects.captions import (
    caption_layout,
    edit_lines,
    set_blurs,
    set_texts,
)
from lumina.api.routers.projects.catalogue import (
    ELEVEN_FLOOR,
    languages,
    list_projects,
    recipes,
    text_styles,
    voice_sample,
    voices,
)
from lumina.api.routers.projects.create import (
    create_project,
)
from lumina.api.routers.projects.edit import (
    choose_moments,
    get_sequence,
    join_clip,
    set_sequence,
)
from lumina.api.routers.projects.plan import (
    choose_picture,
    delete_project,
    draft,
    get_plan,
    get_project,
)
from lumina.api.routers.projects.settings import (
    choose_voice,
    rename_project,
    set_edit_shape,
    set_framing,
    switch_lane,
)
from lumina.api.routers.projects.source import (
    attach_source,
)
from lumina.api.routers.projects.subtitles import (
    download_subtitles,
)
from lumina.api.routers.projects.timing import (
    fix_timing,
    reset_timing,
)
from lumina.api.routers.projects.tracks import (
    add_track,
    drop_track,
    set_tracks,
)
from lumina.api.routers.projects.voice import (
    cover_captions,
    dub_preview,
    generate_voice,
    set_dub_audio,
    show_captions,
    voice_price_of,
)

__all__ = [
    "ELEVEN_FLOOR",
    "FOR_THIS_VIDEO",
    "add_track",
    "attach_source",
    "caption_layout",
    "choose_moments",
    "choose_picture",
    "choose_voice",
    "cover_captions",
    "create_project",
    "delete_project",
    "download_subtitles",
    "draft",
    "drop_track",
    "dub_preview",
    "edit_lines",
    "fix_timing",
    "generate_voice",
    "get_plan",
    "get_project",
    "get_sequence",
    "join_clip",
    "languages",
    "list_projects",
    "log",
    "recipes",
    "rename_project",
    "reset_timing",
    "router",
    "set_blurs",
    "set_dub_audio",
    "set_edit_shape",
    "set_framing",
    "set_sequence",
    "set_texts",
    "set_tracks",
    "show_captions",
    "switch_lane",
    "text_styles",
    "voice_price_of",
    "voice_sample",
    "voices",
]
