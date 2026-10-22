"""Drawing a scene from a picture of someone — or somewhere — in it.

The library's characters and places, and the cast Lumina finds in a story, are kept the same
in every scene the same way: the scene is redrawn *from* their picture, told to keep them as
they are and put them in the scene. Shared by the API that sets a scene up and the stage that
releases one once its person's picture has been drawn.
"""

from __future__ import annotations

#: What goes before a scene's own description. The person or place is kept; the scene around
#: them is what changes.
CAST_PROMPT = {
    "person": "Keep this person exactly as they are — the same face, hair, skin and clothes. "
    "Show them in this scene: {scene}",
    "place": "Keep this place exactly as it is — the same buildings, shapes and colours. Show it "
    "in this scene: {scene}",
}
_TAIL = "in this scene: "


def cast_prompt(kind: str, scene_prompt: str) -> str:
    return CAST_PROMPT[kind].format(scene=bare(scene_prompt))


def bare(prompt: str) -> str:
    """A scene's own description, without the "keep this person" a cast drawing wrapped it in."""
    return prompt.split(_TAIL, 1)[1] if prompt.startswith("Keep this") else prompt
