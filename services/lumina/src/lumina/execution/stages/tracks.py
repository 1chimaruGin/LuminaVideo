"""Caption tracks: a project's lines put into another language.

Shared by adding a track and setting them all (the `tracks` routes) and by joining a clip (the
`join` phase), so all three translate the same way: each line from the language it is actually
in, with the channel's kept terms and saved names, and never paying twice for a line that
already has this language. What it costs is the caller's to charge; this says how much was
translated.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.db.models import Channel, Project, Scene
from lumina.domain.errors import StepFailedError
from lumina.intelligence import translate
from lumina.intelligence.languages import detect_all
from lumina.state import channels
from lumina.transcript.lines import Segment


async def untranslated(
    session: AsyncSession, project: Project, language: str
) -> dict[str, list[Scene]]:
    """The lines that still need `language`, grouped by the language each is written in."""
    scenes = list(
        await session.scalars(
            select(Scene).where(Scene.plan_id == project.current_plan_id).order_by(Scene.index)
        )
    )
    if not scenes:
        raise StepFailedError("nothing to translate", status=409)

    spoken = project.source_language or project.language

    # Already translated, or it is the language the lines are already in.
    # Which language each line is actually in, not which language the project mostly is.
    #
    # A file can change language part way through — Japanese speech under an English song —
    # and asking "is the project's source language the same as the target" then answers for
    # the whole track at once. On that file, requesting an English track did nothing at all:
    # the project's source *was* English, so every line looked like it needed no translation,
    # including the six Japanese ones the creator asked for English precisely to read.
    said = detect_all(s.script_line for s in scenes)

    todo: dict[str, list[Scene]] = {}
    for scene, code in zip(scenes, said, strict=True):
        from_code = code or spoken
        if from_code == language or scene.translations.get(language):
            continue
        todo.setdefault(from_code, []).append(scene)
    return todo


def length_of(todo: dict[str, list[Scene]]) -> int:
    """How long the lines to translate run, in milliseconds — what translation is priced on."""
    return sum(scene.duration_ms for batch in todo.values() for scene in batch)


async def translate_into(
    channel: Channel | None, language: str, todo: dict[str, list[Scene]]
) -> int:
    """Translate the lines `untranslated` found, and say how long they run."""
    for from_code, batch in sorted(todo.items()):
        try:
            done = await translate.translate_segments(
                [
                    Segment(text=scene.script_line, start_ms=0, duration_ms=scene.duration_ms)
                    for scene in batch
                ],
                source=from_code,
                target=language,
                # The channel's do-not-translate list. On the identity kit because a creator's
                # technical vocabulary is stable across every video they make — re-typing
                # "Computer" for each one is not a thing anyone will do.
                keep=channels.glossary_of(channel) if channel else [],
                names=channels.names_of(channel, language) if channel else {},
            )
        except translate.TranslationUnavailableError as exc:
            raise StepFailedError(str(exc)) from exc
        for scene, line in zip(batch, done, strict=True):
            # Reassigned rather than mutated: SQLAlchemy does not see an in-place change to a
            # JSONB dict, so the write would be silently dropped on commit.
            scene.translations = {**scene.translations, language: line.text}
    return length_of(todo)
