"""The audio mix: a dub over the original, which ducks where the voice speaks, and music under
the voice.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

#: Spoken windows closer than this are one window: unmuting the original for a breath
#: between two lines reads as the background flickering, not as a pause.
DUB_JOIN_MS = 250

#: How long the original takes to fall away before a dubbed line, and to come back after it.
#: Short enough not to eat the sound between lines; long enough not to click.
DUB_FADE_MS = 100


def _spoken_gain(windows: list[tuple[int, int]], fade_ms: int) -> str:
    """An ffmpeg expression in `t`: 0 inside the spoken windows, 1 away from them, a straight
    ramp over `fade_ms` either side. The windows are merged further apart than two fades, so
    multiplying them is the same as taking the least."""
    fade = max(fade_ms, 1) / 1000
    return "*".join(
        f"clip(max(({a / 1000:.3f}-t)/{fade},(t-{b / 1000:.3f})/{fade}),0,1)" for a, b in windows
    )


#: How far music falls while the voice speaks, as a share of its own level: low enough that
#: the words are clear over it, high enough that the music is still plainly there.
MUSIC_UNDER_VOICE = 0.35

#: How long the music takes to fade away at the end of the video.
MUSIC_FADE_OUT_MS = 2000


@dataclass(frozen=True, slots=True)
class MusicBed:
    """Background music under a dub: its file, how loud, and how it behaves.

    `windows` are where the voice speaks, in the finished video's time; with `duck` the music
    dips to `MUSIC_UNDER_VOICE` of its level in them. `total_ms` is the finished video's
    length, which the music is looped or padded to and cut at, so it can never make the video
    longer or shorter than its picture.

    It comes in at `start_ms` of the video, playing the file from `in_ms`, and stops at
    `end_ms` (the video's end when None) — where the timeline's music bar was placed.
    """

    path: Path
    total_ms: int
    volume: float = 0.3
    duck: bool = True
    loop: bool = True
    fade_out: bool = True
    windows: tuple[tuple[int, int], ...] = ()
    start_ms: int = 0
    in_ms: int = 0
    end_ms: int | None = None

    @property
    def span(self) -> tuple[int, int]:
        """Where in the video it plays, held inside the video."""
        start = min(max(0, self.start_ms), self.total_ms)
        end = self.total_ms if self.end_ms is None else self.end_ms
        return start, min(max(start, end), self.total_ms)


def music_bed(source: str, out: str, bed: MusicBed) -> str:
    """The music as one filter chain: exactly as long as the video, at its level, dipping under
    the voice and fading out where it stops."""
    start, end = bed.span
    chain: list[str] = []
    #: Into the file first, then cut to the bar's length and moved to where the bar begins —
    #: a looped input carries on from the file's start after `in_ms`, as the preview does.
    if bed.in_ms > 0:
        chain += [f"atrim=start={bed.in_ms / 1000:.3f}", "asetpts=PTS-STARTPTS"]
    if start > 0 or end < bed.total_ms:
        chain.append(f"atrim=end={(end - start) / 1000:.3f}")
    #: Moved by its timestamps, the gap before it filled with silence. Not `adelay`: its
    #: frames' timestamps came out short, and the `atrim` below cut the video's sound early.
    if start > 0:
        chain += [f"asetpts=PTS-STARTPTS+{start / 1000:.3f}/TB", "aresample=async=1:first_pts=0"]
    chain += ["apad", f"atrim=end={bed.total_ms / 1000:.3f}", "asetpts=PTS-STARTPTS"]
    if bed.duck and bed.windows:
        gain = _spoken_gain(list(bed.windows), DUB_FADE_MS)
        rest = 1 - MUSIC_UNDER_VOICE
        chain += [
            "asetnsamples=n=240",
            f"volume='{bed.volume:.3f}*({MUSIC_UNDER_VOICE}+{rest:.2f}*({gain}))':eval=frame",
        ]
    else:
        chain.append(f"volume={bed.volume:.3f}")
    if bed.fade_out and end - start > 2 * MUSIC_FADE_OUT_MS:
        fade = (end - MUSIC_FADE_OUT_MS) / 1000
        chain.append(f"afade=t=out:st={fade:.3f}:d={MUSIC_FADE_OUT_MS / 1000:.3f}")
    return f"[{source}]{','.join(chain)}[{out}]"


def spoken_windows(
    spans: list[tuple[int, int]], *, join_ms: int = DUB_JOIN_MS
) -> list[tuple[int, int]]:
    """The stretches a dub speaks in, sorted and merged where they touch or nearly do."""
    out: list[tuple[int, int]] = []
    for start, end in sorted(s for s in spans if s[1] > s[0]):
        if out and start - out[-1][1] <= join_ms:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out


def dub_under(
    original: str,
    voice: str,
    out: str,
    windows: list[tuple[int, int]],
    *,
    offset_ms: int = 0,
    fade_ms: int = DUB_FADE_MS,
    volume: float = 1.0,
    floor: float = 0.0,
) -> str:
    """Lay a dub over the original sound, silencing the original only while the dub speaks —
    or, with `floor`, turning it down to that share of its level, as under the creator's own
    voice-overs, where the drama is meant to go on being heard beneath them.

    The original is not the enemy: it carries the music, the room, the laugh, the line nobody
    translated. Replacing it wholesale with the dub — what this did before — left a video that
    is dead air between lines. So it plays throughout, except under the voice that replaces
    it. `offset_ms` is where this audio starts in the windows' timeline, for a clip cut out of
    the middle of its upload; `normalize=0` so neither track is halved to make room.
    `fade_ms=0` switches the original off and on at each line instead of fading it; `volume`
    is how loud the original is wherever it is heard (1 as recorded, up to 2).
    """
    #: Before the ducking, so the fades ramp from the level the creator set, not from 1.
    level = f"volume={volume:.3f}," if volume != 1 else ""
    shifted = [(a - offset_ms, b - offset_ms) for a, b in windows if b + fade_ms > offset_ms]
    if shifted and fade_ms <= 0:
        when = "+".join(f"between(t,{max(0, a) / 1000:.3f},{b / 1000:.3f})" for a, b in shifted)
        quieted = f"[{original}]{level}volume={floor:.3f}:enable='{when}'[dubbed_under]"
    elif shifted:
        #: Faded rather than switched: the original falls away over the breath before a line
        #: and comes back over the one after, never inside it — so it does not sit under the
        #: voice, and music under the dub dips instead of cutting out. Each window's gain is 1
        #: outside its fades, 0 inside it, a straight ramp between; the windows are merged
        #: further apart than two fades, so multiplying them is the same as taking the least.
        gain = _spoken_gain(shifted, fade_ms)
        if floor > 0:
            gain = f"{floor:.3f}+{1 - floor:.3f}*({gain})"
        #: Small frames, so the ramp is evaluated every 5ms rather than every ~21ms default
        #: frame: a fade in five steps is audible as steps.
        quieted = f"[{original}]{level}asetnsamples=n=240,volume='{gain}':eval=frame[dubbed_under]"
    else:
        quieted = f"[{original}]{level.rstrip(',') or 'anull'}[dubbed_under]"
    return f"{quieted};[dubbed_under][{voice}]amix=inputs=2:duration=first:normalize=0[{out}]"
