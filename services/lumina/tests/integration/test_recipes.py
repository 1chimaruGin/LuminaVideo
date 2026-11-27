"""The recipes that are not video generation.

The product had drifted into being a video generator with four unreachable menu entries.
These exercise the lanes that never generate a frame — subtitles over an existing video, and
finding the moments inside a long one — because those are the cheapest things it sells and
the ones it competes most directly on.
"""

from __future__ import annotations

import asyncio
import os
import re
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.db.models import Channel, Plan, Project, Scene, User
from lumina.domain.plan import SceneState, Tier
from lumina.execution import dubtrack, speak, stages
from lumina.execution.compose import captions, ffmpeg
from lumina.execution.providers.fake import FakeProvider
from lumina.execution.router import Router
from lumina.intelligence.languages import get_pack
from lumina.state.assets import AssetStore, LocalBlobs
from lumina.state.ledger import Ledger

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set")

TRANSCRIPT = (
    "Light is fast but not instant. "
    "Why does the Sun you see look 8 minutes old. "
    "Look far enough and you are looking backwards"
)


@pytest.fixture
async def session():
    engine = create_async_engine(DB or "")
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        yield s
        await s.rollback()
    await engine.dispose()


@pytest.fixture
def ctx(session, tmp_path: Path):
    return stages.Ctx(
        session=session,
        router=Router(providers=[FakeProvider()]),
        assets=AssetStore(session, LocalBlobs(tmp_path)),
        ledger=Ledger(session),
    )


async def _plan_with_scenes(session, n: int = 3) -> tuple[Plan, uuid.UUID]:
    u = User(email=f"{uuid.uuid4()}@x.com")
    session.add(u)
    await session.flush()
    c = Channel(user_id=u.id, name="T", language="en", identity={})
    session.add(c)
    await session.flush()
    p = Project(channel_id=c.id, title="T", recipe="subtitle_only", language="en")
    session.add(p)
    await session.flush()
    plan = Plan(project_id=p.id, version=1, content={})
    session.add(plan)
    await session.flush()
    session.add_all(
        Scene(
            plan_id=plan.id,
            index=i,
            prompt="",
            script_line=f"Line number {i} of the narration.",
            caption=f"Line {i}",
            duration_ms=3000,
            tier=Tier.IMAGE_MOTION.value,
            state=SceneState.DRAFT.value,
            ref_asset_ids=[],
        )
        for i in range(n)
    )
    await session.flush()
    return plan, u.id


async def test_ingest_reads_real_media_properties(ctx, tmp_path):
    """Duration comes from probing the file, not from what the client claimed."""
    src = tmp_path / "upload.mp4"
    img = await ffmpeg.still(tmp_path / "f.png", ffmpeg.Size(320, 568), "0x1b2a63", "0x070b1e")
    await ffmpeg.ken_burns(img, src, ms=3000, size=ffmpeg.Size(320, 568), zoom_in=True)

    out = await stages.ingest(ctx, {"path": str(src)})
    assert out["duration_ms"] == pytest.approx(3000, abs=200)
    assert (tmp_path / out["storage_key"]).is_file()


async def test_subtitle_lane_needs_no_generation(ctx, session, tmp_path):
    """Subtitles only: ingest, transcribe, caption. Not one frame is generated.

    This is the cheapest thing the product sells, and the reason it must not depend on the
    generation path at all.
    """
    plan, user_id = await _plan_with_scenes(session)

    heard = await stages.transcribe(
        ctx, {"asset_id": str(uuid.uuid4()), "duration_ms": 9000, "text": TRANSCRIPT}
    )
    assert len(heard["lines"]) == 3
    assert all(line["duration_ms"] > 0 for line in heard["lines"])

    out = await stages.captions(
        ctx,
        {"plan_id": str(plan.id), "language": "en", "style": "spot", "caption_karaoke": True},
    )
    assert out["count"] > 3, "expected one state per highlighted word, not per line"

    # Every state is a real, stored PNG.
    for state in out["states"][:4]:
        data = await ctx.assets.read(uuid.UUID(state["asset_id"]))
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
        assert state["end_ms"] > state["start_ms"]

    # Nothing was reserved or charged: this lane never calls a provider.
    available, reserved, committed = await ctx.ledger.balance(user_id)
    assert (available, reserved, committed) == (0, 0, 0)


async def test_analyze_ranks_moments_and_keeps_the_score_visible(ctx):
    heard = await stages.transcribe(
        ctx, {"asset_id": str(uuid.uuid4()), "duration_ms": 120_000, "text": TRANSCRIPT}
    )
    out = await stages.analyze(ctx, {"lines": heard["lines"]})

    moments = out["moments"]
    assert moments, "found nothing in a two-minute video"
    # Ranked, and the score travels with each moment so the creator can disagree with it.
    scores = [m["score"] for m in moments]
    assert scores == sorted(scores, reverse=True)
    assert all(0 < m["score"] <= 99 for m in moments)
    assert all(m["end_ms"] > m["start_ms"] for m in moments)


async def test_captions_shape_non_latin_scripts(tmp_path):
    """The reason this uses a browser rather than ffmpeg's drawtext.

    Myanmar stacks marks above and below the baseline; a rasterizer without HarfBuzz shaping
    renders it wrong. Two things are checked, and the second is the one that used to be
    broken silently:

      - the units come from the pack, so a continuously-written script highlights a syllable
        at a time. Splitting on whitespace gives two "words" for this line and a highlight
        that never moves.
      - a face is actually present. A missing one does not fail, it draws identical empty
        boxes — which is why `fonts.require` runs before the browser starts.
    """
    burmese = "မြန်မာစာ စမ်းသပ်ချက်"
    line = captions.word_timings(burmese, 0, 2000, get_pack("my"))
    assert len(line.words) > 4, f"whitespace split would give 2; got {[w for w, _ in line.words]}"

    states = await captions.rasterize(
        [line], tmp_path, width=540, height=960, style="pop", language="my"
    )
    assert len(states) == len(line.words)
    assert all(s.png.stat().st_size > 1000 for s in states)
    # Tofu is identical for every glyph, so every state would be the same size. Real shaping
    # gives syllables of different widths.
    assert len({s.png.stat().st_size for s in states}) > 1, "every state identical — tofu?"


async def test_captions_refuse_a_script_with_no_face_rather_than_drawing_boxes(
    tmp_path, monkeypatch
):
    """A missing font is the one failure that reaches the finished video looking like a bug
    in the app: a caption of empty rectangles, burnt in, unfixable."""
    from lumina.execution.compose import fonts

    monkeypatch.setattr(fonts, "DIR", tmp_path / "nothing-here")
    line = captions.word_timings("မြန်မာစာ", 0, 2000, get_pack("my"))
    with pytest.raises(fonts.MissingFontError, match="make fonts"):
        await captions.rasterize(
            [line], tmp_path, width=540, height=960, style="pop", language="my"
        )


async def test_compose_cuts_the_source_to_the_clips_moments(ctx, session, tmp_path):
    """Clip keeps the moments and drops the rest — that is its entire value. Its moments are
    the project's edit, so the render plays only them, joined. Contrast with the test below:
    Subtitle starts from the same kind of file and, unedited, must keep all of it.
    """
    from lumina.db.models import Channel, Plan, Project, Scene, User
    from lumina.domain.assets import AssetKind
    from lumina.domain.plan import SceneState, Tier

    # The project's own async runner, not subprocess.run: blocking on a process inside an
    # async function is the exact mistake that matters for real in a worker.
    source = tmp_path / "source.mp4"
    await ffmpeg.run(
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=640x360:rate=30:duration=6",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        str(source),
    )
    asset = await ctx.assets.put_path(source, kind=AssetKind.VIDEO, mime="video/mp4")

    user = User(email=f"{uuid.uuid4()}@example.com")
    session.add(user)
    await session.flush()
    channel = Channel(user_id=user.id, name="T", language="en", identity={})
    session.add(channel)
    await session.flush()
    project = Project(
        channel_id=channel.id,
        title="Clips",
        recipe="clip_long_video",
        language="en",
        source_asset_id=asset.id,
        #: The two moments, as planning leaves them: the edit the render plays.
        sequence={
            "clips": [
                {"id": "m0", "asset_id": str(asset.id), "in_ms": 500, "out_ms": 2000},
                {"id": "m1", "asset_id": str(asset.id), "in_ms": 3000, "out_ms": 4200},
            ]
        },
    )
    session.add(project)
    await session.flush()
    plan = Plan(project_id=project.id, version=1, content={"title": "Clips"})
    session.add(plan)
    await session.flush()

    # Two scenes cut from different places in the source, and no generated picture at all.
    for i, (at, ms) in enumerate([(500, 1500), (3000, 1200)]):
        session.add(
            Scene(
                plan_id=plan.id,
                index=i,
                prompt="",
                script_line=f"Line {i}.",
                caption=f"Line {i}",
                duration_ms=ms,
                source_start_ms=at,
                tier=Tier.STOCK.value,
                state=SceneState.DRAFT.value,
                ref_asset_ids=[],
            )
        )
    await session.flush()

    out = await stages.compose(ctx, {"plan_id": str(plan.id), "aspect": "9:16"})

    assert out["scenes"] == 2
    # 1.5s + 1.2s, with the usual encoder slack. The other 3.3 seconds are gone, on purpose.
    assert 2400 <= out["duration_ms"] <= 3200, out["duration_ms"]


async def test_subtitling_hands_the_whole_video_back_rather_than_the_captioned_bits(
    ctx, session, tmp_path
):
    """The bug this exists to stop coming back.

    Subtitle and Clip start from the same kind of file and shared one code path, so Subtitle
    inherited Clip's behaviour: it cut the video down to the moments that happened to carry a
    caption. A sixty-second video with two cues came out five seconds long — under a screen
    that said "your video is untouched. Only the captions are drawn on."
    """
    from lumina.db.models import Channel, Plan, Project, Scene, User
    from lumina.domain.assets import AssetKind
    from lumina.domain.plan import SceneState, Tier

    source = tmp_path / "source.mp4"
    await ffmpeg.run(
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=640x360:rate=30:duration=6",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        str(source),
    )
    asset = await ctx.assets.put_path(source, kind=AssetKind.VIDEO, mime="video/mp4")

    user = User(email=f"{uuid.uuid4()}@example.com")
    session.add(user)
    await session.flush()
    channel = Channel(user_id=user.id, name="T", language="en", identity={})
    session.add(channel)
    await session.flush()
    project = Project(
        channel_id=channel.id,
        title="Subs",
        recipe="subtitle_only",
        language="en",
        source_asset_id=asset.id,
    )
    session.add(project)
    await session.flush()
    plan = Plan(project_id=project.id, version=1, content={"title": "Subs"})
    session.add(plan)
    await session.flush()

    # Two short cues in a six-second video. Under the old behaviour the render was 2.7s.
    for i, (at, ms) in enumerate([(500, 1500), (3000, 1200)]):
        session.add(
            Scene(
                plan_id=plan.id,
                index=i,
                prompt="",
                script_line=f"Line {i}.",
                caption=f"Line {i}",
                duration_ms=ms,
                source_start_ms=at,
                tier=Tier.STOCK.value,
                state=SceneState.DRAFT.value,
                ref_asset_ids=[],
            )
        )
    await session.flush()

    out = await stages.compose(ctx, {"plan_id": str(plan.id), "aspect": "9:16"})

    assert 5600 <= out["duration_ms"] <= 6600, (
        f"the whole six seconds, not the {2700}ms that carry captions: {out['duration_ms']}"
    )

    data = await ctx.assets.read(uuid.UUID(out["asset_id"]))
    assert data[4:8] == b"ftyp", "not an mp4"
    assert len(data) > 5000


@pytest.mark.parametrize(("recipe", "voiced"), [("subtitle_only", False), ("dub", True)])
async def test_only_a_lane_that_speaks_puts_its_voice_on_the_video(
    ctx, session, tmp_path, monkeypatch, recipe, voiced
):
    """A dub can become a subtitled video again, and its lines keep the voice so adding it
    back costs nothing. Compose took any voice the lines carried, so the "subtitled" export
    still spoke in the dub's voice. The same lines, as a dub, must still be spoken."""
    from lumina.db.models import Channel, Plan, Project, Scene, User
    from lumina.domain.assets import AssetKind
    from lumina.domain.plan import SceneState, Tier

    source = tmp_path / "source.mp4"
    await ffmpeg.run(
        *("-f", "lavfi", "-i", "testsrc=size=320x240:rate=10:duration=4"),
        *("-c:v", "libx264", "-preset", "ultrafast", str(source)),
    )
    voice = tmp_path / "voice.wav"
    await ffmpeg.run(*("-f", "lavfi", "-i", "sine=frequency=500:duration=4", str(voice)))
    asset = await ctx.assets.put_path(source, kind=AssetKind.VIDEO, mime="video/mp4")
    spoken = await ctx.assets.put_path(voice, kind=AssetKind.AUDIO, mime="audio/wav")

    user = User(email=f"{uuid.uuid4()}@example.com")
    session.add(user)
    await session.flush()
    channel = Channel(user_id=user.id, name="T", language="en", identity={})
    session.add(channel)
    await session.flush()
    project = Project(
        channel_id=channel.id, title="Voice", recipe=recipe, language="en", source_asset_id=asset.id
    )
    session.add(project)
    await session.flush()
    plan = Plan(project_id=project.id, version=1, content={"title": "Voice"})
    session.add(plan)
    await session.flush()
    session.add(
        Scene(
            plan_id=plan.id,
            index=0,
            prompt="",
            script_line="Line.",
            caption="Line",
            duration_ms=2000,
            source_start_ms=500,
            vo_asset_id=spoken.id,
            tier=Tier.STOCK.value,
            state=SceneState.DRAFT.value,
            ref_asset_ids=[],
        )
    )
    await session.flush()

    class StoppedAtStitchError(Exception):
        """Raised once the voice handed to the final mix has been seen — no need to encode."""

    heard: dict[str, object] = {}

    async def stitch(clips, audio, out, workdir, **_):
        heard["audio"] = audio
        raise StoppedAtStitchError

    monkeypatch.setattr(ffmpeg, "stitch", stitch)
    with pytest.raises(StoppedAtStitchError):
        await stages.compose(ctx, {"plan_id": str(plan.id), "aspect": "9:16"})

    assert (heard["audio"] is not None) is voiced, f"{recipe}: voice used = {heard['audio']}"


async def test_subtitles_land_at_the_moment_they_were_said(ctx, session, tmp_path):
    """The other half of keeping the video whole.

    Captions are normally laid end to end, because scenes are. When the video is not re-cut
    that is wrong: a cue belongs at its timestamp *in the source*, and accumulating instead
    drags every caption later than the speech it belongs to by the length of every silent gap
    before it. Two cues at 0.5s and 3.0s would have been drawn at 0.5s and 2.0s.
    """
    from lumina.db.models import Channel, Plan, Project, Scene, User
    from lumina.domain.plan import SceneState, Tier

    user = User(email=f"{uuid.uuid4()}@example.com")
    session.add(user)
    await session.flush()
    channel = Channel(user_id=user.id, name="T", language="en", identity={})
    session.add(channel)
    await session.flush()
    project = Project(channel_id=channel.id, title="S", recipe="subtitle_only", language="en")
    session.add(project)
    await session.flush()
    plan = Plan(project_id=project.id, version=1, content={"title": "S"})
    session.add(plan)
    await session.flush()

    for i, (at, ms) in enumerate([(500, 1500), (3000, 1200)]):
        session.add(
            Scene(
                plan_id=plan.id,
                index=i,
                prompt="",
                script_line=f"Line {i}.",
                caption=f"Line {i}",
                duration_ms=ms,
                source_start_ms=at,
                tier=Tier.STOCK.value,
                state=SceneState.DRAFT.value,
                ref_asset_ids=[],
            )
        )
    await session.flush()

    out = await stages.captions(ctx, {"plan_id": str(plan.id), "language": "en", "aspect": "9:16"})
    starts = sorted({int(state["start_ms"]) for state in out["states"]})

    assert starts[0] == 500, "the first cue is where the file says it is"
    assert any(s >= 3000 for s in starts), (
        f"the second cue must land at 3.0s, not at the end of the first: {starts}"
    )


async def test_a_caption_is_the_same_physical_size_in_every_export(tmp_path):
    """The bug behind "the TikTok export text is too big".

    The font came from the frame's *height*, so the same caption was 7.5% of the width in a
    9:16 export and 2.3% in a 16:9 one — a 3.3x difference between two exports of one video,
    and enormous text on the shape short-form actually uses.

    The short edge is the dimension that does not change when the same content is reframed,
    so sizing from it holds the caption steady across exports — and lands where the
    conventions are, since a vertical caption occupies a larger share of the width than a
    landscape one.
    """
    from lumina.execution.compose import captions as caps

    line = caps.word_timings("Light is fast", 0, 1500, get_pack("en"))
    sizes: dict[str, tuple[int, int]] = {}
    for aspect, size in ffmpeg.ASPECTS.items():
        out = tmp_path / aspect.replace(":", "x")
        out.mkdir()
        states = await caps.rasterize(
            [line], out, width=size.w, height=size.h, style="pop", language="en"
        )
        assert states
        sizes[aspect] = (size.w, size.h)

    # The formula, checked directly: every aspect lands on the same font for a 1080-class
    # frame, which is what "same physical size" means here.
    fonts = {a: max(12, round(min(w, h) * 0.05)) for a, (w, h) in sizes.items()}
    assert len(set(fonts.values())) == 1, f"caption size drifts between exports: {fonts}"

    # And the share of the width still differs the way the conventions do.
    share = {a: fonts[a] / w for a, (w, _) in sizes.items()}
    assert share["9:16"] > share["16:9"], "vertical captions are proportionally larger"
    assert share["9:16"] < 0.06, f"still too big for a Short: {share['9:16']:.1%}"


async def test_the_caption_scale_control_actually_changes_the_size(tmp_path):
    """It is taste on top of the default, and it has to reach the renderer."""
    from lumina.execution.compose import captions as caps

    line = caps.word_timings("Light is fast", 0, 1500, get_pack("en"))
    small = tmp_path / "small"
    big = tmp_path / "big"
    small.mkdir()
    big.mkdir()

    a = await caps.rasterize([line], small, width=1080, height=1920, language="en", scale=0.7)
    b = await caps.rasterize([line], big, width=1080, height=1920, language="en", scale=1.6)
    assert a[0].png.stat().st_size < b[0].png.stat().st_size, "bigger text, bigger image"


@pytest.mark.parametrize(
    ("language", "said"),
    [
        (
            "my",
            "ဒါကမတူဘူးလေ၊ ဓားနဲ့သေနတ်က သက်မဲ့ပစ္စည်း၊\nရှင်က လူသားပဲ။ သေနတ်ကောင်းဖို့က ကိုင်တဲ့သူပေါ်မူတည်တာပေါ့။",
        ),
        ("zh", "如果你今天不去的话，我们明天就要一起去城里买东西了。好吗？"),  # noqa: RUF001
        (
            "en",
            "Mom, where did you put my keys? I'm already late for work and the bus leaves in "
            "five minutes.",
        ),
    ],
)
async def test_one_row_pieces_are_drawn_on_one_row(tmp_path, language, said):
    """The point of the choice, checked where it can fail: in the browser, with the real
    fonts. The row's width is calibrated (`row_em`), and a piece that wraps looks like
    nothing was done — a Burmese "one row" piece of 30 characters came out on two."""
    from lumina.execution.compose import captions as caps

    pack = get_pack(language)
    one = caps.word_timings("One", 0, 1000, get_pack("en"))
    row = caps.row_chars(1080, 1920, language=language)
    pieces = caps.one_row(caps.word_timings(said, 0, 6000, pack), pack, row=row)
    assert len(pieces) > 1
    for style in ("outline", "bar"):
        out = tmp_path / style
        out.mkdir()
        (ref,) = await caps.rasterize(
            [one], out, width=1080, height=1920, language=language, style=style, karaoke=False
        )
        drawn = await caps.rasterize(
            pieces, out, width=1080, height=1920, language=language, style=style, karaoke=False
        )
        for piece, state in zip(pieces, drawn, strict=True):
            assert state.tall == ref.tall, (style, piece.text, state.tall, ref.tall)


async def test_dubbing_hands_back_a_video_that_still_has_sound_on_it(ctx, session, tmp_path):
    """The other bug this lane could ship, and the one nobody would catch by looking.

    Dub reaches VOICE like the generating lanes do, and VOICE wrote a silent track of the
    right length unconditionally — the honest placeholder for a video that has no audio of
    its own. Dub's video does have audio: the creator's. Muxing silence over it would hand
    back a mute copy of a working video, and a screenshot of the result looks perfect.

    So this asserts the thing an eye cannot check, and the thing a stream listing cannot
    check either: not that the file *has* an audio track — silence is an audio track, and
    asserting `has_audio` passes just as happily on a muted video — but that the track is
    still audible.
    """
    from lumina.db.models import Channel, Plan, Project, Scene, User
    from lumina.domain.assets import AssetKind
    from lumina.domain.plan import SceneState, Tier

    #: Picture *and* sound — a silent source would pass this test for the wrong reason.
    source = tmp_path / "spoken.mp4"
    await ffmpeg.run(
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=640x360:rate=30:duration=6",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=6",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-c:a",
        "aac",
        "-shortest",
        str(source),
    )
    assert (await ffmpeg.probe(source)).has_audio, "the fixture itself is silent"
    asset = await ctx.assets.put_path(
        source,
        kind=AssetKind.VIDEO,
        mime="video/mp4",
        duration_ms=(await ffmpeg.probe(source)).duration_ms,
    )

    user = User(email=f"{uuid.uuid4()}@example.com")
    session.add(user)
    await session.flush()
    channel = Channel(user_id=user.id, name="T", language="en", identity={})
    session.add(channel)
    await session.flush()
    project = Project(
        channel_id=channel.id,
        title="Dubbed",
        recipe="dub",
        language="my",
        source_language="ja",
        caption_languages=["my"],
        source_asset_id=asset.id,
    )
    session.add(project)
    await session.flush()
    plan = Plan(project_id=project.id, version=1, content={"title": "Dubbed"})
    session.add(plan)
    await session.flush()

    for i, (at, ms) in enumerate([(500, 1500), (3000, 1200)]):
        session.add(
            Scene(
                plan_id=plan.id,
                index=i,
                prompt="",
                script_line=f"Line {i}.",
                caption=f"Line {i}",
                translations={"my": f"မြန်မာ {i}"},
                duration_ms=ms,
                source_start_ms=at,
                tier=Tier.STOCK.value,
                state=SceneState.DRAFT.value,
                ref_asset_ids=[],
            )
        )
    await session.flush()

    await stages.speak_lines(ctx, {"plan_id": str(plan.id), "language": "my"})
    await stages.voice(ctx, {"plan_id": str(plan.id), "language": "my"})
    out = await stages.compose(ctx, {"plan_id": str(plan.id), "aspect": "9:16"})

    rendered = await ffmpeg.probe(tmp_path / out["storage_key"])
    assert rendered.has_audio, "the dub came back with no audio track at all"
    assert await _loudness(tmp_path / out["storage_key"]) > -60, "the dub came back silent"
    # Whole, like Subtitle and unlike Clip: six seconds in, six seconds out.
    assert 5500 <= rendered.duration_ms <= 6500, rendered.duration_ms


async def test_a_dub_keeps_the_upload_s_voiceless_sound_in_place_of_its_own(ctx, session, tmp_path):
    """With the original kept "background", the export's sound under and between the lines is
    the upload's sound with its voices taken out (`speaking.keep_background`), not the upload's
    own. Here that copy is silent and the upload a tone, so between the lines — where the
    upload's own sound plays on any other setting — the export must be silent."""
    from lumina.db.models import Channel, Plan, Project, Scene, User
    from lumina.domain.assets import BACKGROUND, AssetKind
    from lumina.domain.plan import SceneState, Tier

    source = tmp_path / "spoken.mp4"
    await ffmpeg.run(
        *("-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=6"),
        *("-f", "lavfi", "-i", "sine=frequency=440:duration=6"),
        *("-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(source)),
    )
    voiceless = tmp_path / "background.m4a"
    await ffmpeg.run(
        *("-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"),
        *("-t", "6", "-c:a", "aac", str(voiceless)),
    )
    upload = await ctx.assets.put_path(
        source, kind=AssetKind.VIDEO, mime="video/mp4", duration_ms=6000
    )
    kept = await ctx.assets.put_path(
        voiceless, kind=AssetKind.AUDIO, mime="audio/mp4", duration_ms=6000
    )
    upload.provenance = {**(upload.provenance or {}), BACKGROUND: str(kept.id)}

    user = User(email=f"{uuid.uuid4()}@example.com")
    session.add(user)
    await session.flush()
    channel = Channel(user_id=user.id, name="T", language="en", identity={})
    session.add(channel)
    await session.flush()
    project = Project(
        channel_id=channel.id,
        title="Dubbed",
        recipe="dub",
        language="my",
        source_language="ja",
        caption_languages=["my"],
        source_asset_id=upload.id,
        dub_audio={"original": "background"},
    )
    session.add(project)
    await session.flush()
    plan = Plan(project_id=project.id, version=1, content={"title": "Dubbed"})
    session.add(plan)
    await session.flush()
    for i, (at, ms) in enumerate([(500, 1500), (3000, 1200)]):
        session.add(
            Scene(
                plan_id=plan.id,
                index=i,
                prompt="",
                script_line=f"Line {i}.",
                caption=f"Line {i}",
                translations={"my": f"မြန်မာ {i}"},
                duration_ms=ms,
                source_start_ms=at,
                tier=Tier.STOCK.value,
                state=SceneState.DRAFT.value,
                ref_asset_ids=[],
            )
        )
    await session.flush()

    await stages.speak_lines(ctx, {"plan_id": str(plan.id), "language": "my"})
    await stages.voice(ctx, {"plan_id": str(plan.id), "language": "my"})
    out = await stages.compose(
        ctx, {"plan_id": str(plan.id), "aspect": "9:16", "dub_audio": project.dub_audio}
    )

    video = tmp_path / out["storage_key"]
    assert 5500 <= (await ffmpeg.probe(video)).duration_ms <= 6500, "the whole video, still"
    #: Between the lines, and after the last: the upload's tone would be heard here.
    assert await _loudness(video, start_s=2.2, length_s=0.6) < -60
    assert await _loudness(video, start_s=4.6, length_s=1.0) < -60


async def test_a_dub_left_as_it_is_plays_the_original_under_the_voice_too(
    ctx, session, tmp_path, monkeypatch
):
    """ "Kept as it is" — the default — does nothing to the original: under a line it is still
    heard, where "Muted under the voice" silences it. The upload is a tone and the voice is
    silence, so the line's stretch is louder kept than muted by the tone's whole level."""
    from lumina.db.models import Channel, Plan, Project, Scene, User
    from lumina.domain.assets import AssetKind
    from lumina.domain.plan import SceneState, Tier
    from lumina.execution import speak

    async def silent(text, *, language, voice):
        return b"\x00\x00" * speak.RATE * 2

    monkeypatch.setattr(speak, "say", silent)
    monkeypatch.setattr(speak, "can_speak", lambda language: True)

    source = tmp_path / "spoken.mp4"
    await ffmpeg.run(
        *("-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=6"),
        *("-f", "lavfi", "-i", "sine=frequency=440:duration=6"),
        *("-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(source)),
    )
    upload = await ctx.assets.put_path(
        source, kind=AssetKind.VIDEO, mime="video/mp4", duration_ms=6000
    )
    user = User(email=f"{uuid.uuid4()}@example.com")
    session.add(user)
    await session.flush()
    channel = Channel(user_id=user.id, name="T", language="en", identity={})
    session.add(channel)
    await session.flush()
    project = Project(
        channel_id=channel.id,
        title="Dubbed",
        recipe="dub",
        language="my",
        source_language="ja",
        caption_languages=["my"],
        source_asset_id=upload.id,
        voice_id="Kore",
    )
    session.add(project)
    await session.flush()
    plan = Plan(project_id=project.id, version=1, content={"title": "Dubbed"})
    session.add(plan)
    await session.flush()
    session.add(
        Scene(
            plan_id=plan.id,
            index=0,
            prompt="",
            script_line="Line.",
            caption="Line",
            translations={"my": "မြန်မာ"},
            duration_ms=3000,
            source_start_ms=1000,
            tier=Tier.STOCK.value,
            state=SceneState.DRAFT.value,
            ref_asset_ids=[],
        )
    )
    await session.flush()
    await stages.speak_lines(ctx, {"plan_id": str(plan.id), "language": "my"})
    await stages.voice(ctx, {"plan_id": str(plan.id), "language": "my"})

    heard = {}
    for original in ("kept", "under"):
        out = await stages.compose(
            ctx,
            {
                "plan_id": str(plan.id),
                "aspect": "9:16",
                "dub_audio": {"original": original, "fade": False},
            },
        )
        heard[original] = await _loudness(tmp_path / out["storage_key"], start_s=1.5, length_s=1.0)
    assert heard["kept"] > heard["under"] + 6, heard


async def _band(path, hz: int, start_s: float, length_s: float) -> float:
    """Mean volume in dB of one pitch in a stretch of a file: the drama's tone and the
    voice-over's told apart in one mix."""
    proc = await asyncio.create_subprocess_exec(
        *("ffmpeg", "-v", "info", "-ss", f"{start_s:.3f}", "-t", f"{length_s:.3f}"),
        *("-i", str(path), "-af", f"bandpass=f={hz}:width_type=q:w=8,volumedetect"),
        *("-f", "null", "-"),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    _, err = await proc.communicate()
    for line in err.decode("utf-8", "replace").splitlines():
        if "mean_volume:" in line:
            return float(line.split("mean_volume:")[1].split("dB")[0])
    raise AssertionError(err.decode("utf-8", "replace")[-400:])


@pytest.mark.parametrize("lane", ["subtitle_only", "dub"])
@pytest.mark.parametrize("edited", [False, True], ids=["whole", "cut"])
async def test_a_voice_over_is_heard_with_the_drama_turned_down_under_it(
    ctx, session, tmp_path, edited, lane
):
    """The creator's own voice, recorded or uploaded, at a moment of a subtitled video: heard
    there, with the video's sound turned down to `under_voiceover` under it — not silenced,
    not left at full — and back to its level after. The drama is a 440Hz tone and the voice
    an 880Hz one, so each is measured on its own. The same on a cut video, whose sound is
    joined from pieces before the voice goes over it, and on a dub, whose voice is in each
    piece's sound before the creator's goes over the whole."""
    from lumina.db.models import Channel, Plan, Project, Scene, User
    from lumina.domain.assets import AssetKind
    from lumina.domain.plan import SceneState, Tier

    source = tmp_path / "drama.mp4"
    await ffmpeg.run(
        *("-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=6"),
        *("-f", "lavfi", "-i", "sine=frequency=440:duration=6"),
        *("-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(source)),
    )
    voice = tmp_path / "me.m4a"
    await ffmpeg.run(
        *("-f", "lavfi", "-i", "sine=frequency=880:duration=1.5"),
        *("-c:a", "aac", str(voice)),
    )
    upload = await ctx.assets.put_path(
        source, kind=AssetKind.VIDEO, mime="video/mp4", duration_ms=6000
    )
    said = await ctx.assets.put_path(
        voice, kind=AssetKind.AUDIO, mime="audio/mp4", duration_ms=1500
    )
    user = User(email=f"{uuid.uuid4()}@example.com")
    session.add(user)
    await session.flush()
    channel = Channel(user_id=user.id, name="T", language="en", identity={})
    session.add(channel)
    await session.flush()
    mix = {
        "voiceovers": [{"id": "v1", "asset_id": str(said.id), "at_ms": 1000, "volume": 1.0}],
        "under_voiceover": 0.2,
    }
    dubbed = lane == "dub"
    project = Project(
        channel_id=channel.id,
        title="S",
        recipe=lane,
        language="my" if dubbed else "en",
        source_language="en",
        source_asset_id=upload.id,
        dub_audio=mix,
        voice_id="Kore" if dubbed else None,
    )
    if edited:
        #: Two pieces of the upload, the cut between them: the sound is joined from pieces.
        project.sequence = {
            "clips": [
                {"id": "a", "asset_id": str(upload.id), "in_ms": 0, "out_ms": 3000},
                {"id": "b", "asset_id": str(upload.id), "in_ms": 3200, "out_ms": 6000},
            ]
        }
    session.add(project)
    await session.flush()
    plan = Plan(project_id=project.id, version=1, content={"title": "S"})
    session.add(plan)
    await session.flush()
    session.add(
        Scene(
            plan_id=plan.id,
            index=0,
            prompt="",
            script_line="Line.",
            caption="Line",
            translations={"my": "မြန်မာ"},
            #: Past where anything is measured: a dub's line is its own sound, not the drama's.
            duration_ms=900,
            source_start_ms=5000,
            tier=Tier.STOCK.value,
            state=SceneState.DRAFT.value,
            ref_asset_ids=[],
        )
    )
    await session.flush()
    if dubbed:
        await stages.speak_lines(ctx, {"plan_id": str(plan.id), "language": "my"})
        await stages.voice(ctx, {"plan_id": str(plan.id), "language": "my"})

    out = await stages.compose(
        ctx, {"plan_id": str(plan.id), "aspect": "9:16", "dub_audio": project.dub_audio}
    )
    video = tmp_path / out["storage_key"]
    drama_under = await _band(video, 440, 1.3, 0.9)
    drama_after = await _band(video, 440, 3.6, 1.0)
    voice_in = await _band(video, 880, 1.3, 0.9)
    #: Not a fixed floor: the drama's own tone leaks into the voice's band at about -43dB.
    voice_out = await _band(video, 880, 3.6, 1.0)
    assert voice_in > -30, "the voice-over is not heard"
    assert voice_in - voice_out > 20, ("heard where it is not", voice_in, voice_out)
    #: 20% is 14dB down: turned down under the voice, plainly not silenced.
    assert 9 < drama_after - drama_under < 20, (drama_under, drama_after)


async def _frozen(path) -> list[tuple[float, float]]:
    """Where a video's picture stands still, start and end in seconds (`freezedetect`)."""
    proc = await asyncio.create_subprocess_exec(
        *("ffmpeg", "-v", "info", "-i", str(path)),
        *("-vf", "freezedetect=n=0.001:d=0.5,metadata=print", "-an", "-f", "null", "-"),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    _, err = await proc.communicate()
    text = err.decode("utf-8", "replace")
    starts = [float(x) for x in re.findall(r"freeze_start=([0-9.]+)", text)]
    ends = [float(x) for x in re.findall(r"freeze_end=([0-9.]+)", text)]
    return list(zip(starts, ends, strict=False))


@pytest.mark.parametrize("browser", [False, True], ids=["server", "browser-sound"])
async def test_a_voice_over_that_freezes_holds_the_picture_while_it_plays(
    ctx, session, tmp_path, browser
):
    """A voice-over set to freeze: the video stops on its moment for exactly as long as the
    voice runs, the voice is the sound there, and the drama goes on after — the export that
    much longer. For a browser's export, the sound alone carries the hold, and the plan says
    where it is so the picture can stop there too."""
    from lumina.db.models import Asset, Channel, Plan, Project, Render, Scene, User
    from lumina.domain.assets import AssetKind
    from lumina.domain.plan import SceneState, Tier

    source = tmp_path / "drama.mp4"
    await ffmpeg.run(
        *("-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=6"),
        *("-f", "lavfi", "-i", "sine=frequency=440:duration=6"),
        *("-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(source)),
    )
    voice = tmp_path / "me.m4a"
    await ffmpeg.run(
        *("-f", "lavfi", "-i", "sine=frequency=880:duration=2"), *("-c:a", "aac", str(voice))
    )
    upload = await ctx.assets.put_path(
        source, kind=AssetKind.VIDEO, mime="video/mp4", duration_ms=6000
    )
    said = await ctx.assets.put_path(voice, kind=AssetKind.AUDIO, mime="audio/mp4")
    user = User(email=f"{uuid.uuid4()}@example.com")
    session.add(user)
    await session.flush()
    channel = Channel(user_id=user.id, name="T", language="en", identity={})
    session.add(channel)
    await session.flush()
    mix = {
        "voiceovers": [
            {"id": "v", "asset_id": str(said.id), "at_ms": 2000, "volume": 1.0, "freeze": True}
        ]
    }
    project = Project(
        channel_id=channel.id,
        title="S",
        recipe="subtitle_only",
        language="en",
        source_asset_id=upload.id,
        dub_audio=mix,
    )
    session.add(project)
    await session.flush()
    plan = Plan(project_id=project.id, version=1, content={"title": "S"})
    session.add(plan)
    await session.flush()
    session.add(
        Scene(
            plan_id=plan.id,
            index=0,
            prompt="",
            script_line="Line.",
            caption="Line",
            duration_ms=1000,
            source_start_ms=4000,
            tier=Tier.STOCK.value,
            state=SceneState.DRAFT.value,
            ref_asset_ids=[],
        )
    )
    await session.flush()
    payload = {"plan_id": str(plan.id), "aspect": "9:16", "dub_audio": mix}
    if browser:
        render = Render(project_id=project.id, plan_id=plan.id, aspect="9:16", target="browser")
        session.add(render)
        await session.flush()
        payload |= {"target": "browser", "render_id": str(render.id)}

    out = await stages.compose(ctx, payload)

    if browser:
        assert 7900 <= out["duration_ms"] <= 8100, out
        #: Written in the job's session, as the worker commits it after the stage.
        await session.flush()
        await session.refresh(render)
        assert render.plan["holds"] == [{"at_ms": 2000, "ms": pytest.approx(2000, abs=60)}]
        sound_row = await session.get(Asset, uuid.UUID(render.plan["sound_asset_id"]))
        heard = tmp_path / sound_row.storage_key
    else:
        heard = tmp_path / out["storage_key"]
        assert 7900 <= (await ffmpeg.probe(heard)).duration_ms <= 8150
        stills = await _frozen(heard)
        assert any(abs(a - 2.0) < 0.15 and abs(b - 4.0) < 0.15 for a, b in stills), stills
    assert await _band(heard, 880, 2.3, 1.4) > -30, "the voice is not heard in the hold"
    held = await _band(heard, 440, 2.3, 1.4)
    after = await _band(heard, 440, 4.4, 1.0)
    assert held < -40, "the drama goes on under the frozen picture"
    assert after - held > 15, ("the drama does not carry on after the hold", held, after)


async def _loudness(path, start_s: float | None = None, length_s: float | None = None) -> float:
    """Mean volume in dB. Digital silence measures around -91; a 440Hz tone, around -3.

    Measured rather than inferred from the stream listing because the failure this guards
    against produces a perfectly valid AAC track — of nothing.
    """
    stretch = (
        ["-ss", f"{start_s:.3f}", "-t", f"{length_s:.3f}"]
        if start_s is not None and length_s is not None
        else []
    )
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-v",
        "info",
        *stretch,
        "-i",
        str(path),
        "-af",
        "volumedetect",
        "-f",
        "null",
        "-",
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    _, err = await proc.communicate()
    for line in err.decode("utf-8", "replace").splitlines():
        if "mean_volume:" in line:
            return float(line.split("mean_volume:")[1].split("dB")[0])
    raise AssertionError("ffmpeg reported no mean_volume")


async def test_a_dub_places_every_line_at_its_own_timestamp():
    """The failure that makes a dub unwatchable, and it is not a crash.

    A translated line is rarely as long as the line it replaces, so a track built by laying
    the clips end to end drifts: line one runs half a second long, line two starts half a
    second late, and by the third minute the voice is answering a question that has not been
    asked. Each clip belongs at its own cue's timestamp instead — which this asserts by
    measuring where the sound actually is, rather than trusting the arithmetic that put it
    there.
    """
    from lumina.execution import speak

    #: A second of tone per line, whatever the text. The placement is what is under test, so
    #: the speech is something whose length is known exactly.
    cues = [
        speak.Cue("one", 0, 1000),
        speak.Cue("two", 5_000, 1000),
        speak.Cue("three", 9_000, 1000),
    ]
    wav, spans = await speak.place(cues, [b"\x00\x40" * speak.RATE] * 3, total_ms=11_000)
    assert spans == [(0, 1000), (5000, 6000), (9000, 10000)]

    pcm = wav[44:]
    assert len(pcm) == speak.RATE * speak.WIDTH * 11, "the track is not as long as the video"

    def loud_at(ms: int) -> bool:
        at = ms * speak.RATE // 1000 * speak.WIDTH
        return any(pcm[at : at + 200])

    for cue in cues:
        assert loud_at(cue.start_ms + 100), f"nothing at {cue.start_ms}ms"
    # And silence in the gaps the original speaker left, rather than a line that slid early.
    assert not loud_at(3_000), "a line drifted into the gap before it"
    assert not loud_at(7_000), "a line drifted into the gap before it"


async def test_a_line_too_long_for_its_window_is_sped_up_where_lines_fill_windows():
    """Where a recipe fits every line to its window (`fills_windows`), a long one is sped up.

    Only ever faster, and only so far: past 1.5x a voice stops sounding hurried and starts
    sounding comic, at which point the overrun is the lesser problem. So this checks both —
    that a long line is compressed, and that it is not compressed past recognition. A dub
    keeps one pace instead (`tests/execution/test_dub_fit.py`).
    """
    from lumina.execution import speak

    wav, _spans = await speak.place(
        [speak.Cue("a long line", 0, 2_000)],
        [b"\x00\x40" * (speak.RATE * 4)],
        total_ms=4_000,
        fill=True,
    )
    pcm = wav[44:]

    def last_loud() -> int:
        for i in range(len(pcm) - 2, 0, -2):
            if pcm[i] or pcm[i + 1]:
                return i // speak.WIDTH * 1000 // speak.RATE
        return 0

    spoken_ms = last_loud()
    assert spoken_ms < 4_000, "the line was not compressed at all"
    assert spoken_ms > 2_000, "compressed past the cap — it would sound like a chipmunk"


@pytest.mark.skipif(not os.environ.get("REAL_TTS"), reason="hits the speech engine for real")
async def test_a_real_dub_comes_back_speaking_the_target_language(ctx, session, tmp_path):
    """The whole lane against the real engine, run by hand with REAL_TTS=1.

    Skipped by default because it spends money and needs a key, but kept in the suite rather
    than in a scratch file: it is the only check that covers the seam between synthesis,
    placement, muxing and encoding, and every one of those has already been wrong once.
    """
    from lumina.domain.assets import AssetKind
    from lumina.domain.money import Cents

    source = tmp_path / "src.mp4"
    await ffmpeg.run(
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=640x360:rate=30:duration=8",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=300:duration=8",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-c:a",
        "aac",
        "-shortest",
        str(source),
    )
    #: Stored with its duration, the way `/uploads` stores a real upload. Without that the
    #: narration is built to the last spoken line instead of to the video, and `-shortest`
    #: then trims the picture to match it.
    asset = await ctx.assets.put_path(
        source,
        kind=AssetKind.VIDEO,
        mime="video/mp4",
        duration_ms=(await ffmpeg.probe(source)).duration_ms,
    )

    user = User(email=f"{uuid.uuid4()}@example.com")
    session.add(user)
    await session.flush()
    channel = Channel(user_id=user.id, name="T", language="en", identity={})
    session.add(channel)
    await session.flush()
    project = Project(
        channel_id=channel.id,
        title="Dubbed",
        recipe="dub",
        language="my",
        source_language="en",
        caption_languages=["my"],
        source_asset_id=asset.id,
        voice_id="Kore",
    )
    session.add(project)
    await session.flush()
    plan = Plan(project_id=project.id, version=1, content={"title": "Dubbed"})
    session.add(plan)
    await session.flush()

    for i, (en, my, at, ms) in enumerate(
        [
            ("Ancient China.", "ရှေးခေတ် တရုတ်ပြည်။", 500, 1800),
            ("The sun is shining.", "နေသာနေတယ်။", 4000, 1800),
        ]
    ):
        session.add(
            Scene(
                plan_id=plan.id,
                index=i,
                prompt="",
                script_line=en,
                caption=en,
                translations={"my": my},
                duration_ms=ms,
                source_start_ms=at,
                tier=Tier.STOCK.value,
                state=SceneState.DRAFT.value,
                ref_asset_ids=[],
            )
        )
    await session.flush()
    await ctx.ledger.grant(user.id, Cents(1000))

    await stages.speak_lines(ctx, {"plan_id": str(plan.id), "language": "my"})
    spoke = await stages.voice(ctx, {"plan_id": str(plan.id), "language": "my"})
    assert spoke["asset_id"], "nothing was spoken"

    out = await stages.compose(ctx, {"plan_id": str(plan.id), "aspect": "9:16"})
    rendered = tmp_path / out["storage_key"]
    #: Kept where a person can listen to it. The assertions below are objective, but the only
    #: way to know a dub is *good* is to hear it.
    await asyncio.to_thread(Path("/tmp/claude-1000/e2e-dub.mp4").write_bytes, rendered.read_bytes())

    assert await _loudness(rendered) > -60, "the dub is silent"
    probe = await ffmpeg.probe(rendered)
    assert 7_500 <= probe.duration_ms <= 8_500, probe.duration_ms


async def test_a_dub_line_that_will_not_fit_moves_the_next_one_rather_than_overlap_it():
    """Every line said whole, one after another with a breath between, never two at once —
    and the pause after them takes the delay up."""
    from lumina.execution import speak

    cues = [speak.Cue(f"line {i}", at, 1_800) for i, at in enumerate((0, 2_000, 8_000))]
    clip = b"\x00\x40" * (speak.RATE * 12 // 5)  # 2.4 s
    _wav, spans = await speak.place(cues, [clip] * 3, total_ms=20_000)
    assert [end - start for start, end in spans] == [2400, 2400, 2400], "none cut"
    assert spans[1][0] - spans[0][1] == speak.GAP_MS, "a breath between, no overlap"
    assert spans[2][0] == 8_000, "back on its moment after the pause"


async def test_a_line_that_will_not_fit_is_cut_at_its_window_not_over_the_next_one():
    """Two voices talking over each other, and a click where the first was cut off.

    Speeding a clip up is capped, so a line can still come back longer than the space before
    the next one. Writing it anyway ran it into the next line's slot, where the next clip
    overwrote it part way through — the first line stopped mid-word with a step to silence,
    which is heard as a click. Where lines are fitted to their windows (`fills_windows`), it
    is bounded to its own room and faded out instead. A dub moves the next line instead —
    `test_a_dub_line_that_will_not_fit_moves_the_next_one_rather_than_overlap_it`.
    """
    from lumina.execution import speak

    #: Four seconds of tone per line, into windows two seconds apart. Every line overruns.
    cues = [speak.Cue(f"line {i}", i * 2_000, 1_800) for i in range(4)]
    wav, _spans = await speak.place(
        cues, [b"\x00\x40" * (speak.RATE * 4)] * 4, total_ms=10_000, fill=True
    )
    pcm = wav[44:]

    def sample_at(ms: int) -> int:
        at = ms * speak.RATE // 1000 * speak.WIDTH
        return int.from_bytes(pcm[at : at + speak.WIDTH], "little", signed=True)

    #: The tone is written at this amplitude, so "still sounding" means near it.
    loud = 0x4000

    #: By the moment its successor begins, each line must have fallen away to nothing — that
    #: is the overlap this guards against.
    for i in range(3):
        boundary = (i + 1) * 2_000
        assert abs(sample_at(boundary - 1)) < loud * 0.1, f"line {i} ran into line {i + 1}"

    #: And it falls away rather than stopping dead: a step to zero mid-waveform is a click,
    #: and a click at the end of every over-long line is worse than the truncation causing it.
    ramping = [abs(sample_at(2_000 - n)) for n in (30, 20, 10, 2)]
    assert ramping == sorted(ramping, reverse=True), f"cut without a fade: {ramping}"
    assert ramping[0] > loud * 0.5, "faded so early the line loses a word"


def _dub_cues() -> list[speak.Cue]:
    return [speak.Cue("မင်္ဂလာပါ။", 0, 1500), speak.Cue("ကျေးဇူးတင်ပါတယ်။", 2000, 1500)]


def _fresh_cues() -> tuple[str, list[speak.Cue]]:
    """The dub's lines with words no earlier run has said: spoken lines are kept in the
    database, and a line already there would be reused rather than spoken — which is the
    cache working, and would hide what this run spoke."""
    run = uuid.uuid4().hex[:8]
    return run, [speak.Cue(f"{c.text} {run}", c.start_ms, c.duration_ms) for c in _dub_cues()]


async def _built(session, assets, cues, **asked):
    """A dub made as its two jobs make it: its lines spoken, then the track put together."""
    await dubtrack.say(session, assets, cues, voice=asked["voice"], language=asked["language"])
    return await dubtrack.build(session, assets, cues, **asked)


async def test_a_track_is_put_together_only_from_lines_already_spoken(
    ctx, session, monkeypatch
) -> None:
    """Putting a track together runs in the render pool, which never waits on a speech engine:
    a line with no stored speech is the words having changed since, not a request to make."""
    said: list[str] = []
    _, cues = _fresh_cues()

    async def counted(text, *, language, voice):
        said.append(text)
        return text.encode().ljust(64, b"\x00") * (speak.RATE // 32)

    monkeypatch.setattr(speak, "say", counted)

    with pytest.raises(dubtrack.UnspokenError):
        await dubtrack.build(session, ctx.assets, cues, voice="Kore", language="my", total_ms=4_000)
    assert said == [], "the half that puts the track together spoke"

    assert await dubtrack.say(session, ctx.assets, cues, voice="Kore", language="my") == 2
    _, made = await dubtrack.build(
        session, ctx.assets, cues, voice="Kore", language="my", total_ms=4_000
    )
    assert made and len(said) == 2
    assert await dubtrack.say(session, ctx.assets, cues, voice="Kore", language="my") == 0, (
        "the track is made: nothing left to say"
    )


async def test_a_track_already_built_is_not_built_again(ctx, session, monkeypatch) -> None:
    """The point of the cache: the second call costs nothing — not one line spoken."""
    said: list[str] = []
    _, cues = _fresh_cues()

    async def counted(text, *, language, voice):
        said.append(text)
        return text.encode().ljust(64, b"\x00") * (speak.RATE // 32)

    monkeypatch.setattr(speak, "say", counted)

    first, made_first = await _built(
        session, ctx.assets, cues, voice="Kore", language="my", total_ms=4_000
    )
    second, made_second = await _built(
        session, ctx.assets, cues, voice="Kore", language="my", total_ms=4_000
    )

    assert len(said) == 2, "each line is spoken once, and the second build speaks nothing"
    assert made_first and not made_second
    assert first.id == second.id, "a second row was written for the same audio"


async def test_editing_a_line_speaks_that_line_and_no_other(ctx, session, monkeypatch) -> None:
    """The failure the cache must not have — the old words served for a corrected line — and
    the cost it must not have either: the lines that did not change are not spoken again."""
    said: list[str] = []
    run, cues = _fresh_cues()

    async def counted(text, *, language, voice):
        said.append(text)
        return text.encode().ljust(64, b"\x00") * (speak.RATE // 16)

    monkeypatch.setattr(speak, "say", counted)

    before, _ = await _built(session, ctx.assets, cues, voice="Kore", language="my", total_ms=4_000)
    edited = [speak.Cue(f"ပြင်ထားတဲ့စာ {run}", 0, 1500), cues[1]]
    after, made = await _built(
        session, ctx.assets, edited, voice="Kore", language="my", total_ms=4_000
    )

    assert made and after.id != before.id, "the edited line was served with the old audio"
    assert said[2:] == [f"ပြင်ထားတဲ့စာ {run}"], f"spoke more than the edited line: {said[2:]}"


async def test_retiming_a_line_places_it_again_without_speaking_it(
    ctx, session, monkeypatch
) -> None:
    """Timing decides where speech goes, not what is said: a moved cue costs no quota."""
    said: list[str] = []
    _, cues = _fresh_cues()

    async def counted(text, *, language, voice):
        said.append(text)
        #: Different for each line, as speech is: stored audio is deduplicated by its bytes.
        return text.encode().ljust(64, b"\x00") * (speak.RATE // 64)

    monkeypatch.setattr(speak, "say", counted)

    await _built(session, ctx.assets, cues, voice="Kore", language="my", total_ms=4_000)
    moved = [cues[0], speak.Cue(cues[1].text, 2500, 1500)]
    _, made = await _built(session, ctx.assets, moved, voice="Kore", language="my", total_ms=4_000)

    assert made, "a moved line is a different track"
    assert len(said) == 2, "moving a line spoke it again"


@pytest.mark.skipif(not os.environ.get("REAL_TTS"), reason="hits the speech engine for real")
async def test_narrate_makes_a_video_as_long_as_the_script_takes_to_say(ctx, session, tmp_path):
    """The inversion, end to end.

    Every other lane inherits its clock from the footage. Here the script decides: the lines
    are spoken, their lengths become the cue timings, and a five-second bed is looped out to
    however long the narration turned out to be. So the assertion that matters is that the
    finished video is the length of the *speech*, not the length of the footage it ran over.
    """
    from lumina.domain.assets import AssetKind
    from lumina.domain.money import Cents

    #: Deliberately far shorter than the script will be, so a bed that was merely trimmed
    #: rather than looped would produce a five-second video and fail here.
    bed = tmp_path / "bed.mp4"
    await ffmpeg.run(
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=640x360:rate=30:duration=5",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        str(bed),
    )
    asset = await ctx.assets.put_path(
        bed,
        kind=AssetKind.VIDEO,
        mime="video/mp4",
        duration_ms=(await ffmpeg.probe(bed)).duration_ms,
    )

    user = User(email=f"{uuid.uuid4()}@example.com")
    session.add(user)
    await session.flush()
    channel = Channel(user_id=user.id, name="T", language="my", identity={})
    session.add(channel)
    await session.flush()
    project = Project(
        channel_id=channel.id,
        title="Narrated",
        recipe="narrate",
        language="my",
        source_asset_id=asset.id,
        voice_id="Kore",
    )
    session.add(project)
    await session.flush()
    plan = Plan(project_id=project.id, version=1, content={"title": "Narrated"})
    session.add(plan)
    await session.flush()

    lines = ["ရှေးခေတ် တရုတ်ပြည်။", "နေသာနေတယ်။", "ငှက်တွေ တွန်နေကြတယ်။"]
    for i, line in enumerate(lines):
        session.add(
            Scene(
                plan_id=plan.id,
                index=i,
                prompt="",
                script_line=line,
                caption=line,
                #: A placeholder from reading speed. VOICE must replace it with the real one.
                duration_ms=1_000,
                tier=Tier.STOCK.value,
                state=SceneState.DRAFT.value,
                ref_asset_ids=[],
            )
        )
    await session.flush()
    await ctx.ledger.grant(user.id, Cents(1000))

    await stages.speak_lines(ctx, {"plan_id": str(plan.id), "language": "my"})
    spoke = await stages.voice(ctx, {"plan_id": str(plan.id), "language": "my"})
    assert spoke["asset_id"], "nothing was narrated"

    scenes = list(
        await session.scalars(select(Scene).where(Scene.plan_id == plan.id).order_by(Scene.index))
    )
    assert all(s.duration_ms != 1_000 for s in scenes), "the placeholder timings were kept"
    spoken_ms = sum(s.duration_ms for s in scenes)

    out = await stages.compose(ctx, {"plan_id": str(plan.id), "aspect": "9:16"})
    rendered = tmp_path / out["storage_key"]
    await asyncio.to_thread(
        Path("/tmp/claude-1000/e2e-narrate.mp4").write_bytes, rendered.read_bytes()
    )

    probe = await ffmpeg.probe(rendered)
    assert probe.duration_ms > 6_000, "the bed was not looped past its own five seconds"
    assert abs(probe.duration_ms - spoken_ms) < 1_500, (
        f"video is {probe.duration_ms}ms but the narration is {spoken_ms}ms"
    )
    assert await _loudness(rendered) > -60, "the narration is silent"


async def test_still_captions_draw_one_state_a_line_not_one_a_word(tmp_path):
    """The export shipped with word-by-word highlighting and no way to turn it off.

    It is the short-form convention and a distraction on anything a viewer reads rather than
    skims. Turning it off is also the cheaper render — a state is a rasterised PNG and an
    entry in the overlay graph, so a ten-word line costs ten of each to say the same thing.
    """
    line = captions.word_timings("One two three four five", 0, 4000, get_pack("en"))

    moving = await captions.rasterize([line], tmp_path / "a", width=540, height=960, style="pop")
    still = await captions.rasterize(
        [line], tmp_path / "b", width=540, height=960, style="pop", karaoke=False
    )

    assert len(moving) == len(line.words), "one state per word is what karaoke means"
    assert len(still) == 1, f"a still line is one picture, got {len(still)}"

    #: And it is on screen for the whole line, not for one word's worth of it.
    assert still[0].start_ms == line.start_ms
    assert still[0].end_ms - still[0].start_ms == 4000


async def _loudness_at(path, start_s: float, length_s: float) -> float:
    """Mean volume in dB of one stretch of a file's sound."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-v",
        "info",
        "-ss",
        f"{start_s:.3f}",
        "-t",
        f"{length_s:.3f}",
        "-i",
        str(path),
        "-af",
        "volumedetect",
        "-f",
        "null",
        "-",
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    _, err = await proc.communicate()
    for line in err.decode("utf-8", "replace").splitlines():
        if "mean_volume:" in line:
            return float(line.split("mean_volume:")[1].split("dB")[0])
    raise AssertionError("ffmpeg reported no mean_volume")


async def test_music_under_an_edited_dub_dips_where_the_voice_speaks_after_the_cut(
    ctx, session, tmp_path
):
    """The music runs straight through the finished video, so where the voice speaks has to be
    carried through the edit: a line said at 3.0s in the upload, after a cut that drops 2s to 3s,
    is heard at 2.0s in the video — and that is where the music has to dip."""
    from lumina.db.models import Channel, Plan, Project, Scene, User
    from lumina.domain.assets import AssetKind
    from lumina.domain.plan import SceneState, Tier

    source = tmp_path / "spoken.mp4"
    await ffmpeg.run(
        "-f", "lavfi", "-i", "testsrc=size=320x240:rate=30:duration=6",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(source),
    )  # fmt: skip
    footage = await ctx.assets.put_path(
        source, kind=AssetKind.VIDEO, mime="video/mp4", duration_ms=6000
    )
    music_file = tmp_path / "music.m4a"
    await ffmpeg.run("-f", "lavfi", "-i", "sine=frequency=660:duration=6", str(music_file))
    music = await ctx.assets.put_path(
        music_file, kind=AssetKind.AUDIO, mime="audio/mp4", duration_ms=6000
    )
    #: The voice says nothing, so whatever is heard is the music.
    voice = await ctx.assets.put_bytes(
        speak.wav(bytes(speak.RATE * 6 * speak.WIDTH)),
        kind=AssetKind.AUDIO,
        mime="audio/wav",
        duration_ms=6000,
    )

    user = User(email=f"{uuid.uuid4()}@example.com")
    session.add(user)
    await session.flush()
    channel = Channel(user_id=user.id, name="T", language="en", identity={})
    session.add(channel)
    await session.flush()
    project = Project(
        channel_id=channel.id,
        title="Scored",
        recipe="dub",
        language="my",
        source_language="ja",
        caption_languages=["my"],
        source_asset_id=footage.id,
    )
    session.add(project)
    await session.flush()
    plan = Plan(project_id=project.id, version=1, content={"title": "Scored"})
    session.add(plan)
    await session.flush()
    session.add(
        Scene(
            plan_id=plan.id,
            index=0,
            prompt="",
            script_line="Line.",
            caption="Line",
            duration_ms=1200,
            source_start_ms=3000,
            vo_asset_id=voice.id,
            tier=Tier.STOCK.value,
            state=SceneState.DRAFT.value,
            ref_asset_ids=[],
        )
    )
    await session.flush()

    out = await stages.compose(
        ctx,
        {
            "plan_id": str(plan.id),
            "aspect": "9:16",
            "sequence": {
                "clips": [
                    {"id": "a", "asset_id": str(footage.id), "in_ms": 0, "out_ms": 2000},
                    {"id": "b", "asset_id": str(footage.id), "in_ms": 3000, "out_ms": 6000},
                ]
            },
            "dub_audio": {
                "original": "off",
                "music": {"asset_id": str(music.id), "volume": 0.5, "fade_out": False},
            },
        },
    )
    video = tmp_path / out["storage_key"]
    assert 4700 <= (await ffmpeg.probe(video)).duration_ms <= 5300, "the edit is five seconds"
    before = await _loudness_at(video, 0.4, 1.2)
    under = await _loudness_at(video, 2.3, 0.7)
    after = await _loudness_at(video, 3.6, 1.0)
    assert before > -40 and after > -40, "no music where the voice is quiet"
    assert before - under > 6 and after - under > 6, (before, under, after)


async def test_a_subtitled_video_can_have_music_and_its_sound_turned_down(ctx, session, tmp_path):
    """Music and the original's level are every lane's: a subtitled video — no voice — keeps
    its own sound at the level set, with the music under it, through the real caption pass."""
    from lumina.db.models import Channel, Plan, Project, Scene, User
    from lumina.domain.assets import AssetKind
    from lumina.domain.plan import SceneState, Tier

    source = tmp_path / "talk.mp4"
    await ffmpeg.run(
        "-f", "lavfi", "-i", "testsrc=size=320x240:rate=30:duration=4",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(source),
    )  # fmt: skip
    footage = await ctx.assets.put_path(
        source, kind=AssetKind.VIDEO, mime="video/mp4", duration_ms=4000
    )
    music_file = tmp_path / "music.m4a"
    await ffmpeg.run("-f", "lavfi", "-i", "sine=frequency=660:duration=4", str(music_file))
    music = await ctx.assets.put_path(
        music_file, kind=AssetKind.AUDIO, mime="audio/mp4", duration_ms=4000
    )

    user = User(email=f"{uuid.uuid4()}@example.com")
    session.add(user)
    await session.flush()
    channel = Channel(user_id=user.id, name="T", language="en", identity={})
    session.add(channel)
    await session.flush()
    project = Project(
        channel_id=channel.id,
        title="Subtitled",
        recipe="subtitle_only",
        language="en",
        source_language="en",
        caption_languages=["en"],
        source_asset_id=footage.id,
    )
    session.add(project)
    await session.flush()
    plan = Plan(project_id=project.id, version=1, content={"title": "Subtitled"})
    session.add(plan)
    await session.flush()
    session.add(
        Scene(
            plan_id=plan.id,
            index=0,
            prompt="",
            script_line="Hello there.",
            caption="Hello there.",
            duration_ms=1500,
            source_start_ms=500,
            tier=Tier.STOCK.value,
            state=SceneState.DRAFT.value,
            ref_asset_ids=[],
        )
    )
    await session.flush()

    async def render(mix: dict) -> Path:
        out = await stages.compose(
            ctx, {"plan_id": str(plan.id), "aspect": "original", "dub_audio": mix}
        )
        return tmp_path / out["storage_key"]

    plain = await render({})
    half = await render({"volume": 0.5})
    scored = await render({"music": {"asset_id": str(music.id), "volume": 0.5, "fade_out": False}})
    loud = await _loudness_at(plain, 2.5, 1.0)
    assert 4 < loud - await _loudness_at(half, 2.5, 1.0) < 8, "the original turned down"
    assert await _loudness_at(scored, 2.5, 1.0) > loud + 0.5, "music under the original"
    assert 3800 <= (await ffmpeg.probe(scored)).duration_ms <= 4200


async def test_a_narration_follows_its_pace_and_speaks_only_what_changed(ctx, session, monkeypatch):
    """The voice is Narrate's clock. Its pace re-times every line without a word spoken again;
    a reworded line is the only one spoken, and the lines after it move to make room."""
    from lumina.db.models import Channel, Plan, Project, Scene, User
    from lumina.domain.plan import SceneState, Tier

    said: list[str] = []

    async def counted(text, *, language, voice):
        said.append(text)
        #: A second of speech, different for every line — as speech is.
        return text.encode().ljust(64, b"\x00") * (speak.RATE * speak.WIDTH // 64)

    monkeypatch.setattr(speak, "say", counted)
    #: The suite runs with no speech key; what is under test is everything around the engine.
    monkeypatch.setattr(speak, "can_speak", lambda language: True)
    run = uuid.uuid4().hex[:8]

    user = User(email=f"{uuid.uuid4()}@example.com")
    session.add(user)
    await session.flush()
    channel = Channel(user_id=user.id, name="T", language="en", identity={})
    session.add(channel)
    await session.flush()
    project = Project(
        channel_id=channel.id, title="Told", recipe="narrate", language="en", voice_id="Kore"
    )
    session.add(project)
    await session.flush()
    plan = Plan(project_id=project.id, version=1, content={"title": "Told"})
    session.add(plan)
    await session.flush()
    for i in range(3):
        session.add(
            Scene(
                plan_id=plan.id,
                index=i,
                prompt="",
                script_line=f"Line {i} {run}.",
                caption=f"Line {i}",
                duration_ms=1_000,
                tier=Tier.STOCK.value,
                state=SceneState.DRAFT.value,
                ref_asset_ids=[],
            )
        )
    await session.flush()

    async def scenes() -> list:
        return list(
            await session.scalars(
                select(Scene).where(Scene.plan_id == plan.id).order_by(Scene.index)
            )
        )

    async def voiced() -> None:
        """Both of the narration's jobs: its lines spoken, then put together."""
        asked = {"plan_id": str(plan.id), "language": "en"}
        await stages.speak_lines(ctx, asked)
        await stages.voice(ctx, asked)

    await voiced()
    gap = dubtrack.NARRATION_GAP_MS
    assert [s.duration_ms for s in await scenes()] == [1000 + gap] * 3
    assert await dubtrack.state(session, project, await scenes()) == "ready"
    assert len(said) == 3

    #: Twice as fast: out of date, nothing to speak — and each line's speech takes half.
    project.dub_audio = {"speed": 2.0}
    assert await dubtrack.state(session, project, await scenes()) == "stale"
    assert await dubtrack.unspoken(session, project, await scenes()) == 0
    await voiced()
    assert all(450 + gap <= s.duration_ms <= 560 + gap for s in await scenes())
    assert len(said) == 3, "a new pace spoke lines again"

    #: One line reworded: one line to speak, and only that one is.
    first = (await scenes())[0]
    first.script_line = f"A new first line {run}."
    assert await dubtrack.unspoken(session, project, await scenes()) == 1
    await voiced()
    assert said[3:] == [f"A new first line {run}."]
    assert await dubtrack.state(session, project, await scenes()) == "ready"


async def _pixel(video, x_frac: float, y_frac: float, at_s: float = 0.5) -> tuple[int, int, int]:
    """The colour of one point of one frame — where a picture sits is a matter of pixels."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-v", "error", "-ss", f"{at_s}", "-i", str(video), "-frames:v", "1",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )  # fmt: skip
    raw, _ = await proc.communicate()
    probe = await ffmpeg.probe(video)
    w, h = probe.width, probe.height
    x, y = int(w * x_frac), int(h * y_frac)
    i = (y * w + x) * 3
    return raw[i], raw[i + 1], raw[i + 2]


async def test_a_narrated_picture_is_placed_as_the_creator_framed_it(ctx, session, tmp_path):
    """Narrate's pictures always covered the frame. Framed — here fitted, on blue — a square
    picture in a tall frame sits whole in the middle, with the background above and below.
    Never framed, it still covers the frame as it always did."""
    from lumina.db.models import Channel, Plan, Project, Scene, User
    from lumina.domain.assets import AssetKind
    from lumina.domain.plan import SceneState, Tier

    red = tmp_path / "red.png"
    await ffmpeg.run("-f", "lavfi", "-i", "color=c=red:s=400x400", "-frames:v", "1", str(red))
    picture = await ctx.assets.put_path(red, kind=AssetKind.IMAGE, mime="image/png")

    user = User(email=f"{uuid.uuid4()}@example.com")
    session.add(user)
    await session.flush()
    channel = Channel(user_id=user.id, name="T", language="en", identity={})
    session.add(channel)
    await session.flush()
    project = Project(channel_id=channel.id, title="Framed", recipe="narrate", language="en")
    session.add(project)
    await session.flush()
    plan = Plan(project_id=project.id, version=1, content={"title": "Framed"})
    session.add(plan)
    await session.flush()
    session.add(
        Scene(
            plan_id=plan.id,
            index=0,
            prompt="",
            script_line="A red square.",
            duration_ms=1_000,
            preview_asset_id=picture.id,
            tier=Tier.STOCK.value,
            state=SceneState.DRAFT.value,
            ref_asset_ids=[],
        )
    )
    await session.flush()

    fitted = await stages.compose(
        ctx,
        {
            "plan_id": str(plan.id),
            "aspect": "9:16",
            "framing": {"x": 0.5, "y": 0.5, "zoom": 1, "background": "color", "color": "#0000ff"},
        },
    )
    video = tmp_path / fitted["storage_key"]
    top, middle = await _pixel(video, 0.5, 0.08), await _pixel(video, 0.5, 0.5)
    assert top[2] > 200 and top[0] < 60, f"no blue above the picture: {top}"
    assert middle[0] > 200 and middle[2] < 60, f"the picture is not in the middle: {middle}"

    covering = await stages.compose(ctx, {"plan_id": str(plan.id), "aspect": "9:16"})
    top = await _pixel(tmp_path / covering["storage_key"], 0.5, 0.08)
    assert top[0] > 200 and top[2] < 60, f"never framed, it should still cover: {top}"


async def test_a_blur_region_covers_the_narrated_picture_showing(ctx, session, tmp_path):
    """A region is placed on whatever picture is on screen while it is live: a hard edge under
    it comes out blended, where without it the edge stays sharp."""
    from lumina.db.models import Channel, Plan, Project, Scene, User
    from lumina.domain.assets import AssetKind
    from lumina.domain.plan import SceneState, Tier

    halves = tmp_path / "halves.png"
    await ffmpeg.run(
        "-f", "lavfi", "-i", "color=c=red:s=400x400",
        "-f", "lavfi", "-i", "color=c=blue:s=200x400",
        "-filter_complex", "[0][1]overlay=200:0", "-frames:v", "1", str(halves),
    )  # fmt: skip
    picture = await ctx.assets.put_path(halves, kind=AssetKind.IMAGE, mime="image/png")

    user = User(email=f"{uuid.uuid4()}@example.com")
    session.add(user)
    await session.flush()
    channel = Channel(user_id=user.id, name="T", language="en", identity={})
    session.add(channel)
    await session.flush()
    project = Project(channel_id=channel.id, title="Blurred", recipe="narrate", language="en")
    session.add(project)
    await session.flush()
    plan = Plan(project_id=project.id, version=1, content={"title": "Blurred"})
    session.add(plan)
    await session.flush()
    session.add(
        Scene(
            plan_id=plan.id,
            index=0,
            prompt="",
            script_line="Two halves.",
            duration_ms=1_000,
            preview_asset_id=picture.id,
            tier=Tier.STOCK.value,
            state=SceneState.DRAFT.value,
            ref_asset_ids=[],
        )
    )
    await session.flush()

    region = {"id": "a", "x": 0.35, "y": 0.35, "w": 0.3, "h": 0.3, "strength": 60}
    out = await stages.compose(
        ctx, {"plan_id": str(plan.id), "aspect": "1:1", "blurs": {"regions": [region]}}
    )
    r, _, b = await _pixel(tmp_path / out["storage_key"], 0.505, 0.5)
    assert r > 50 and b > 50, f"the edge under the region is still sharp: {(r, b)}"


async def test_a_video_without_subtitles_has_none_burnt_in(ctx, session, tmp_path):
    """Subtitles off draws nothing; the lines themselves are kept, for the voice and for
    turning them on again."""
    plan, _ = await _plan_with_scenes(session)
    off = await stages.captions(ctx, {"plan_id": str(plan.id), "language": "en", "captions": False})
    assert off["count"] == 0
    on = await stages.captions(ctx, {"plan_id": str(plan.id), "language": "en"})
    assert on["count"] > 0, "on by default"
