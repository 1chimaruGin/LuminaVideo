"""What a failed job tells the creator."""

from __future__ import annotations

from lumina.platform import failures


def test_a_photo_with_no_face_says_so_rather_than_something_went_wrong() -> None:
    """fal's face swap names the photo it found no face in; the creator can fix that."""
    exc = RuntimeError(
        '{"detail":[{"loc":["body","swap_image_url"],"msg":"No face found in the image"}]}'
    )
    assert failures.public(exc).startswith("No face was found in the photo.")
    assert failures.public(RuntimeError("boom")) == (
        "Something went wrong while making this. Try again."
    )
