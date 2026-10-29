"""Projects, plans and scenes.

Thin: validate, delegate, return. Everything that decides anything lives in a stage or a
service — a route handler that contains business logic is a handler that cannot be run by a
worker, and every one of these operations is also reachable from the queue.
"""

from __future__ import annotations

from lumina.api.routers.projects._shared import (
    FOR_THIS_VIDEO,
    _cast_of,
    _cast_plan_of,
    _cover,
    _pictures,
    _plan,
    _plan_content,
    _translate_into,
    _with_languages,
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
    _SAMPLES,
    ELEVEN_FLOOR,
    languages,
    list_projects,
    recipes,
    text_styles,
    voice_sample,
    voices,
)
from lumina.api.routers.projects.create import (
    _next_name,
    create_project,
)
from lumina.api.routers.projects.edit import (
    _owned,
    _sequence_out,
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
from lumina.api.routers.projects.subtitles import (
    _SUBTITLE_FORMATS,
    download_subtitles,
)
from lumina.api.routers.projects.timing import (
    _pace_state,
    _read_text,
    _remember_pace,
    _shown_bounds,
    _text_field,
    _write_text,
    fix_timing,
    reset_timing,
)
from lumina.api.routers.projects.tracks import (
    add_track,
    drop_track,
    set_tracks,
)
from lumina.api.routers.projects.voice import (
    _revoice,
    _speak_dub,
    _spoken,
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
    "_SAMPLES",
    "_SUBTITLE_FORMATS",
    "_cast_of",
    "_cast_plan_of",
    "_cover",
    "_next_name",
    "_owned",
    "_pace_state",
    "_pictures",
    "_plan",
    "_plan_content",
    "_read_text",
    "_remember_pace",
    "_revoice",
    "_sequence_out",
    "_shown_bounds",
    "_speak_dub",
    "_spoken",
    "_text_field",
    "_translate_into",
    "_with_languages",
    "_write_text",
    "add_track",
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
