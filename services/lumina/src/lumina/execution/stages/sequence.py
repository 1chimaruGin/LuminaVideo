"""The edit's sequence, and where each scene and line sits in it."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from lumina.db.models import Asset, Project, Scene
from lumina.domain import sequence as edit


async def sequence_of(
    session: AsyncSession, project: Project, stored: object = None
) -> edit.Sequence:
    """The project's edit, or its whole upload once when it has not been edited. `stored`
    overrides the project's own — a render's snapshot of the edit it was asked for."""
    length = None
    if project.source_asset_id is not None:
        source = await session.get(Asset, project.source_asset_id)
        length = source.duration_ms if source is not None else None
    return edit.Sequence.of(
        stored if stored is not None else project.sequence, project.source_asset_id, length
    )


def placements(seq: edit.Sequence, project: Project, scene: Scene) -> list[tuple[int, int]]:
    """Where a line said in an upload lands in the finished video — once, never (it was cut
    out), or more than once (that stretch was used twice). See `edit.Sequence.place`."""
    if scene.source_start_ms is None:
        return []
    start, end = scene.source_start_ms, scene.source_start_ms + scene.duration_ms
    asset = scene.source_asset_id or project.source_asset_id
    #: No edit to apply — no upload on record, so nothing to cut — means the line is exactly
    #: where it was said. Dropping it instead drew no captions at all.
    if asset is None or not seq.clips:
        return [(start, end)]
    return seq.place(asset, start, end)


def line_for(scene: Scene, language: str, source_language: str) -> str:
    """This scene's line in one language.

    The scene's own text is already in the source language, so that one is not a translation
    and is never looked up — which also means a project whose primary track *is* the spoken
    language keeps working with no translations stored at all.
    """
    if language == source_language:
        return scene.caption or scene.script_line
    return scene.translations.get(language) or scene.caption or scene.script_line
