"""Voice-overs' words as text layers (`execution.voiceovers.layers`)."""

from __future__ import annotations

from lumina.api.schemas import TextLayerIn
from lumina.execution import voiceovers


def _piece(**over: object) -> dict[str, object]:
    return {
        "id": "v1",
        "asset_id": "00000000-0000-0000-0000-000000000001",
        "at_ms": 1000,
        "duration_ms": 2000,
        "text": " Watch her. ",
        "show_text": True,
        **over,
    }


def test_a_new_layer_is_a_whole_text_layer() -> None:
    """Made by the server, saved back by the editor: the same shape a saved layer has."""
    [layer] = voiceovers.layers({}, {"voiceovers": [_piece()]})["layers"]
    assert TextLayerIn.model_validate(layer).model_dump() == layer
    assert (layer["text"], layer["start_ms"], layer["end_ms"]) == ("Watch her.", 1000, 3000)


def test_a_piece_still_being_said_or_not_showing_its_words_has_no_layer() -> None:
    for piece in (_piece(asset_id=None, duration_ms=0), _piece(show_text=False)):
        assert voiceovers.layers({}, {"voiceovers": [piece]})["layers"] == []


def test_the_creator_s_look_is_kept_and_their_own_layers_left_alone() -> None:
    own = {"id": "mine", "text": "Title", "voiceover": None}
    styled = {**voiceovers.fresh_layer("v1"), "style": "paper", "text": "old", "start_ms": 0}
    out = voiceovers.layers({"layers": [own, styled]}, {"voiceovers": [_piece()]})["layers"]
    assert out[0] == own
    assert (out[1]["style"], out[1]["text"], out[1]["start_ms"]) == ("paper", "Watch her.", 1000)


def test_a_frozen_piece_s_words_end_at_its_moment() -> None:
    [layer] = voiceovers.layers({}, {"voiceovers": [_piece(freeze=True)]})["layers"]
    assert (layer["start_ms"], layer["end_ms"]) == (1000 - voiceovers.FROZEN_WORDS_LEAD_MS, 1000)
