"""Drawing a scene from pictures of who — and where — is in it.

The library's characters and places, and the cast Lumina finds in a story, are kept the same
in every scene the same way: the scene is drawn *from* their pictures, told that how they look
comes from the pictures and not from the scene's words. Shared by the API that sets a scene up
and the stage that releases one once its people's pictures have been drawn.
"""

from __future__ import annotations

#: What goes before a scene's own description. Its words were written before anyone in it was
#: drawn, so they can disagree with the pictures — "round glasses" on a man drawn without
#: them — and a model told nothing follows the words. The pictures win.
CAST_PROMPT = (
    "The pictures show who and what is in this scene. How they look comes only from the "
    "pictures: faces, hair, clothes, colours and shapes stay exactly as they are there. Where "
    "the words below describe their looks differently, follow the pictures. Keep the art style "
    "of the pictures. No words or letters in the picture. The scene: {scene}"
)
_HEAD = "The pictures show"
_TAIL = "The scene: "
#: How the wrapping read before several pictures were sent — still on scenes drawn then.
_OLD_HEAD, _OLD_TAIL = "Keep this", "in this scene: "


def cast_prompt(scene_prompt: str) -> str:
    return CAST_PROMPT.format(scene=bare(scene_prompt))


def bare(prompt: str) -> str:
    """A scene's own description, without the wrapping a cast drawing put round it."""
    if prompt.startswith(_HEAD) and _TAIL in prompt:
        return prompt.split(_TAIL, 1)[1]
    if prompt.startswith(_OLD_HEAD) and _OLD_TAIL in prompt:
        return prompt.split(_OLD_TAIL, 1)[1]
    return prompt
