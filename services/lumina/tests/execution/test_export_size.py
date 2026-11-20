"""How big an export comes out, and the bitrate it is encoded at.

The sizes are the real uploads exported in the month before this rule (21 November): enlarged
past their own size, every extra pixel was encode time for no detail.
"""

from __future__ import annotations

import pytest

from lumina.execution.compose import ffmpeg
from lumina.execution.compose.ffmpeg import Quality, Size


@pytest.mark.parametrize(
    ("aspect", "upload", "out"),
    [
        #: Enlarged half again at 1080: shown at its own size instead.
        ("9:16", Size(720, 1280), Size(720, 1280)),
        ("original", Size(720, 1280), Size(720, 1280)),
        #: Its own width: the footage fills a 16:9 frame at exactly its size.
        ("16:9", Size(1310, 720), Size(1310, 736)),
        #: Barely enlarged: barely smaller.
        ("9:16", Size(1024, 576), Size(1024, 1820)),
        #: Shown smaller than it is already — a wide upload in a tall frame — so kept at 1080.
        ("9:16", Size(1920, 1080), Size(1080, 1920)),
        ("9:16", Size(1280, 720), Size(1080, 1920)),
        #: Tiny: never below 720.
        ("9:16", Size(640, 360), Size(720, 1280)),
        ("16:9", Size(640, 360), Size(1280, 720)),
    ],
)
def test_an_export_shows_its_footage_at_no_more_than_its_own_size(
    aspect: str, upload: Size, out: Size
) -> None:
    assert ffmpeg.size_for(aspect, upload, shown=upload) == out


def test_without_footage_on_screen_the_shape_keeps_its_full_size() -> None:
    """A narration's background upload says nothing about its pictures."""
    assert ffmpeg.size_for("9:16", Size(720, 1280)) == Size(1080, 1920)
    assert ffmpeg.size_for("9:16") == Size(1080, 1920)


def test_a_smaller_size_asked_for_is_given_and_a_larger_one_is_not() -> None:
    assert ffmpeg.size_for("9:16", Size(1920, 1080), short=720, shown=Size(1920, 1080)) == Size(
        720, 1280
    )
    #: Asking for 720 of a 720 upload changes nothing; nothing asks for more than the footage.
    assert ffmpeg.size_for("9:16", Size(720, 1280), short=720, shown=Size(720, 1280)) == Size(
        720, 1280
    )


def test_every_side_is_even() -> None:
    for w, h in [(1310, 720), (1024, 576), (999, 333), (1918, 1080)]:
        for aspect in ("9:16", "16:9", "original", "1:1"):
            size = ffmpeg.size_for(aspect, Size(w, h), shown=Size(w, h))
            assert size is not None and size.w % 2 == 0 and size.h % 2 == 0, (aspect, w, h)


def test_the_qualities_are_bitrates_in_order_and_scale_with_the_picture() -> None:
    tall = Size(1080, 1920)
    rates = [
        ffmpeg.bitrate_for(tall, q) for q in (Quality.SMALLER, Quality.RECOMMENDED, Quality.BEST)
    ]
    assert rates == sorted(rates)
    #: Recommended is where crf 23 was: about 4 Mbps at 1080x1920.
    assert 3_500_000 < rates[1] < 4_500_000
    small = ffmpeg.bitrate_for(Size(720, 1280), Quality.RECOMMENDED)
    assert small == pytest.approx(rates[1] * (720 * 1280) / (1080 * 1920), rel=0.01)


def test_the_finished_video_is_encoded_at_a_bitrate_and_a_piece_at_a_quality() -> None:
    """A bitrate is what any encoder — this one or a browser's — can be given; `crf` stays for
    what is decoded again straight away."""
    final = ffmpeg.video_codec(4_000_000)
    assert final[final.index("-b:v") + 1] == "4000000"
    assert final[final.index("-maxrate") + 1] == "6000000"
    assert "-crf" not in final
    assert "-crf" in ffmpeg.video_codec()
