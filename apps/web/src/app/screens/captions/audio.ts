/**
 * What the editor plays besides the video: the dub's voice (`useDubTrack`), the music under it
 * (`useMusicTrack`), and how loud the creator's own sound sits beneath both
 * (`useOriginalLevel`) — each following the edit's clock, not its own.
 */
import { useEffect, useRef, useState } from 'react'
import { assetUrl, fetchDubPreview } from '../../../api/client'
import { messageOf } from '../../../api/errors'
import { useMediaLinkState } from '../../../api/media'
import type { DubMusic, VoiceOver } from '@lumina/client'

import { voiceOverWindows } from './model'

type DubTrack = {
  /** Loading the first time, or after the voice changed. */
  working: boolean
  /** Seconds spent preparing, so a long wait can say how long it has been. */
  elapsed: number
  /** The speech itself, so a lane with no video can use it as the clock. */
  ref: React.RefObject<HTMLAudioElement | null>
  /** True once there is audio loaded and playable. */
  ready: boolean
  /** Why there is nothing to play, in words a creator can act on. */
  problem: string | null
}

/**
 * The dub, played against the picture instead of the original audio.
 *
 * The video element stays the clock — it is what the timeline, the captions and the cue list
 * are all already following — and the speech is a second element chased to it. The other way
 * round (audio as clock, video seeking to match) is what produces the stutter people
 * associate with dubbed playback: video seeks are expensive and land on keyframes.
 *
 * "Chased" rather than "synced once", because they drift: two media elements decoding
 * separately do not stay together over minutes. Correcting only past a threshold matters as
 * much as correcting at all — assigning `currentTime` every frame re-buffers the audio and
 * produces a click each time, so a tenth of a second of drift is left alone and anything
 * larger is snapped.
 */
/**
 * The original's loudness, from silent to twice as loud — the export's `volume` on the same
 * sound. A media element tops out at 100%, so above it the sound goes through a gain node.
 *
 * Built only once the level leaves 100%: a project that never touches the slider plays
 * through the element exactly as before, with no audio graph in between.
 *
 * One graph per element, ever, kept outside React. An element can be connected to a source
 * node exactly once, and React runs effects twice in development — set up, clean up, set up
 * again — so a graph made in the effect and closed in its cleanup was made a second time on
 * the same element, which throws. Uncaught, that blanked the whole app for anyone whose
 * project had a saved volume. Now the graph is found again rather than made again, is
 * suspended rather than closed when the editor goes, and a failure leaves the element's own
 * volume in charge instead of taking the screen down.
 */
type Level = { ctx: AudioContext; gain: GainNode; level: number; duck: number }
const LEVELS = new WeakMap<HTMLMediaElement, Level>()

/** The gain is the creator's level times the ducking around the dub's lines. */
function applyLevel(g: Level) {
  g.gain.gain.value = g.level * g.duck
}

/**
 * The creator's level for an element with no graph — no Web Audio, or one that would not
 * connect — so ducking it keeps that level instead of putting the element back to full.
 */
const PLAIN_LEVELS = new WeakMap<HTMLMediaElement, number>()

/**
 * Duck the original under the dub: through the gain when there is a graph — an element's
 * `volume` is not reliably applied once its sound is routed into one — else the element,
 * at the creator's level times the duck. Setting the element to the duck alone threw the
 * level away every frame: a dub kept as it is played its original at 100% in the editor
 * while the export had it at the 10% set (24 November).
 */
function duckOriginal(el: HTMLMediaElement, duck: number, by: Ducker = 'dub') {
  const all = DUCKS.get(el) ?? new Map<Ducker, number>()
  all.set(by, duck)
  DUCKS.set(el, all)
  applyDucks(el)
}

/**
 * What turns a sound down, each on its own: the dub's lines (`useDubTrack`) and the creator's
 * voice-overs (`useVoiceOvers`). On a dub both duck the same video, every frame; one setting
 * would let each undo the other, so each keeps its own and the element plays at their product.
 */
type Ducker = 'dub' | 'voiceover'
const DUCKS = new WeakMap<HTMLMediaElement, Map<Ducker, number>>()

function applyDucks(el: HTMLMediaElement) {
  let duck = 1
  for (const d of DUCKS.get(el)?.values() ?? []) duck *= d
  const g = LEVELS.get(el)
  if (g) {
    g.duck = duck
    applyLevel(g)
    el.volume = 1
    el.muted = false
  } else {
    const gain = Math.min(1, (PLAIN_LEVELS.get(el) ?? 1) * duck)
    el.muted = gain === 0
    el.volume = gain
  }
}

function levelGraph(el: HTMLMediaElement): Level | null {
  const had = LEVELS.get(el)
  if (had) return had
  try {
    const ctx = new AudioContext()
    const gain = ctx.createGain()
    ctx.createMediaElementSource(el).connect(gain).connect(ctx.destination)
    //: A context starts suspended until the page has been interacted with; playing is.
    el.addEventListener('play', () => void ctx.resume())
    const made = { ctx, gain, level: 1, duck: 1 }
    LEVELS.set(el, made)
    return made
  } catch {
    return null
  }
}

export function useOriginalLevel(
  video: React.RefObject<HTMLVideoElement | null>,
  level: number,
  /** What the element plays: it can mount after the level is known, and is set again then. */
  src: string | null,
) {
  useEffect(() => {
    const el = video.current
    if (!el) return
    PLAIN_LEVELS.set(el, level)
    if (!LEVELS.has(el) && level === 1) {
      el.volume = 1
      return
    }
    const graph = levelGraph(el)
    if (!graph) {
      //: No Web Audio: as close as the element itself can get — and kept by the ducking.
      el.volume = Math.min(1, level)
      return
    }
    graph.level = level
    applyLevel(graph)
    void graph.ctx.resume()
  }, [video, level, src])
  //: Suspended, not closed, when the editor goes: the element may come back (React remounts
  //: in development), and its one source node with it.
  useEffect(() => {
    const el = video.current
    return () => {
      if (el) void LEVELS.get(el)?.ctx.suspend()
    }
  }, [video])
}

/** `ffmpeg.MUSIC_UNDER_VOICE` and `MUSIC_FADE_OUT_MS`: kept in step, so preview is export. */
const MUSIC_UNDER_VOICE = 0.35
const MUSIC_FADE_OUT_MS = 2000

/**
 * Background music in the preview, as the export mixes it (`ffmpeg.music_bed`).
 *
 * Follows the *edit's* clock, not the video element's: the element plays one upload at a
 * time and jumps between them at clip boundaries, while the music runs straight through the
 * finished video. Chased every frame rather than started once — the two drift, and a jump to
 * the next clip would otherwise leave the music where the last one ended. Dips to
 * `MUSIC_UNDER_VOICE` of its level while the voice speaks, with the export's 100ms ramps, and
 * fades over the last two seconds; played once rather than looped, it falls silent at its end.
 */
export function useMusicTrack(
  player: React.RefObject<HTMLAudioElement | null>,
  {
    music,
    clock,
    total,
    windows,
  }: {
    music: DubMusic | null
    /** Where the finished video is, and whether it is playing — see `musicClock`. */
    clock: React.RefObject<{ now: () => number; playing: () => boolean }>
    total: number
    windows: [number, number][]
  },
) {
  const settings = useRef({ music, total, windows })
  settings.current = { music, total, windows }
  const media = useMediaLinkState(music?.asset_id)
  const link = media.link
  const src = link?.url ?? null
  const cors = link?.cors ?? 'use-credentials'
  /*
   * Music that will not play: a fresh link once, by itself — a signed one left open for hours
   * has expired — and after that a sentence in the music panel. It was silence, which is
   * exactly what music that is working but turned down sounds like.
   */
  const retry = useRef(media.retry)
  retry.current = media.retry
  const [failedSrc, setFailedSrc] = useState<string | null>(null)
  const retried = useRef<string | null>(null)

  useEffect(() => {
    const audio = player.current
    if (!audio) return
    if (!src) {
      audio.onerror = null
      audio.pause()
      audio.removeAttribute('src')
      return
    }
    audio.onerror = () => {
      const asset = settings.current.music?.asset_id ?? null
      if (asset && retried.current !== asset) {
        retried.current = asset
        retry.current()
      } else setFailedSrc(src)
    }
    //: Before the source: the mode is read when the fetch starts.
    audio.crossOrigin = cors
    audio.src = src
    let frame = 0
    const tick = () => {
      frame = requestAnimationFrame(tick)
      const { music: m, total: end, windows: spoken } = settings.current
      if (!m) return
      const at = clock.current.now()
      //: Where its bar was placed on the timeline (`musicSpan`), and how far into the file.
      const { start, end: stop, inMs } = musicSpan(m, end)
      const length = (m.duration_ms || audio.duration * 1000 || 0) / 1000
      const loop = m.loop !== false
      const into = (inMs + at - start) / 1000
      const past = !loop && length > 0 && into >= length
      if (!clock.current.playing() || past || at < start || at >= stop) {
        if (!audio.paused) audio.pause()
        return
      }
      const target = loop && length > 0 ? into % length : into
      if (Math.abs(audio.currentTime - target) > 0.25) audio.currentTime = target
      if (audio.paused) void audio.play().catch(() => {})
      let gain = m.volume ?? 0.3
      if (m.duck !== false && spoken.length) {
        const clear = spoken.reduce(
          (g, [a, b]) => g * Math.min(1, Math.max(0, (a - at) / DUB_FADE_MS, (at - b) / DUB_FADE_MS)),
          1,
        )
        gain *= MUSIC_UNDER_VOICE + (1 - MUSIC_UNDER_VOICE) * clear
      }
      if (m.fade_out !== false && stop - start > 2 * MUSIC_FADE_OUT_MS) {
        gain *= Math.min(1, Math.max(0, (stop - at) / MUSIC_FADE_OUT_MS))
      }
      audio.volume = Math.min(1, Math.max(0, gain))
    }
    frame = requestAnimationFrame(tick)
    return () => {
      cancelAnimationFrame(frame)
      audio.onerror = null
      audio.pause()
    }
  }, [player, src, clock])

  //: Why there is no music to hear, for the music panel; null while it plays or there is none.
  return music
    ? (media.error ?? (failedSrc && failedSrc === src ? 'The music did not load.' : null))
    : null
}

/**
 * The creator's own voice-overs in the preview, as the export mixes them: each heard from its
 * moment of the finished video, at its level, and the video's sound turned down to `floor` of
 * its level under them with the export's 100ms ramps (`ffmpeg.dub_under`'s `floor`).
 *
 * One element, pointed at whichever piece is under the playhead, on the edit's clock like the
 * music. On a dub the dub's voice and any kept sound are in the video's sound in the export,
 * so they go down with it here (`also`); each element's dub ducking is kept beside this one.
 *
 * A piece that freezes the picture (`freeze`) is a hold, as the export makes it
 * (`ffmpeg.with_holds`): when playback reaches its moment the video stops there, the piece is
 * heard from its start, and the video carries on when it ends. Pressing play or moving the
 * playhead during it ends it there.
 */
/** How far before a frozen piece's moment the preview stops: inside the export's held frame,
 *  and inside its words' window (`FROZEN_WORDS_LEAD_MS`, 120). */
const HOLD_BACK_MS = 60
/** How far the playhead may be from a hold's moment and still be in it; past this, it was
 *  moved by hand. Wider than the 500ms late a hold can be noticed plus the step back. */
const HOLD_SLACK_MS = 700

export function useVoiceOvers(
  player: React.RefObject<HTMLAudioElement | null>,
  video: React.RefObject<HTMLVideoElement | null>,
  {
    pieces,
    clock,
    floor,
    total,
    on,
    also = [],
  }: {
    pieces: readonly VoiceOver[]
    clock: React.RefObject<{ now: () => number; playing: () => boolean }>
    floor: number
    total: number
    on: boolean
    /** Other sounds of the video turned down with it: a dub's voice, its kept sound. */
    also?: readonly React.RefObject<HTMLMediaElement | null>[]
  },
) {
  const settings = useRef({ pieces, floor, total, also })
  settings.current = { pieces, floor, total, also }
  const any = on && pieces.length > 0
  useEffect(() => {
    const audio = player.current
    if (!audio || !any) return
    audio.crossOrigin = 'use-credentials'
    //: The video's sound at `level` of itself: the picture's own, and every other part of it.
    const duck = (level: number) => {
      const el = video.current
      if (el) duckOriginal(el, level, 'voiceover')
      for (const other of settings.current.also) {
        if (other.current) duckOriginal(other.current, level, 'voiceover')
      }
    }
    //: The piece a hold is playing, and where the video stopped for it.
    let holding: { at: number } | null = null
    //: The piece last held, not held again as the video plays on from just before it.
    let held: VoiceOver | null = null
    //: Where the playhead was a frame ago, to see a frozen piece's moment go past.
    let before: number | null = null
    const point = (piece: VoiceOver) => {
      //: By the asset, not the address: `src` reads back resolved, so it never matches.
      if (audio.dataset.asset !== piece.asset_id) {
        audio.dataset.asset = piece.asset_id
        audio.src = assetUrl(piece.asset_id)
      }
      //: Past 100% only in the export: an element tops out there.
      audio.volume = Math.min(1, Math.max(0, piece.volume ?? 1))
    }
    let frame = 0
    const tick = () => {
      frame = requestAnimationFrame(tick)
      const { pieces: all, floor: under, total: end } = settings.current
      const at = clock.current.now()
      const el = video.current
      if (holding) {
        //: Played or moved by hand: the hold is over, where the creator took it.
        const taken = (el && !el.paused) || Math.abs(at - holding.at) > HOLD_SLACK_MS
        if (taken || audio.ended) {
          if (!taken && el) void el.play().catch(() => {})
          if (!audio.paused) audio.pause()
          holding = null
          before = at
        }
        return
      }
      const playing = clock.current.playing()
      if (held && Math.abs(at - held.at_ms) > HOLD_SLACK_MS) held = null
      const frozen = playing && before !== null
        ? all.find(
            (p) => p.freeze && p !== held && before! < p.at_ms && p.at_ms <= at && at - p.at_ms < 500,
          )
        : undefined
      before = at
      if (frozen && el) {
        el.pause()
        //: Back to just before its moment: the frame the export holds, which its words are on
        //: (`voiceover_layers` ends them there).
        el.currentTime = Math.max(0, el.currentTime - (at - frozen.at_ms + HOLD_BACK_MS) / 1000)
        duck(1)
        point(frozen)
        audio.currentTime = 0
        void audio.play().catch(() => {})
        holding = { at: frozen.at_ms }
        held = frozen
        return
      }
      //: The video's sound under every piece that plays over it, faded in and out around it.
      const clear = voiceOverWindows(all, end).reduce(
        (g, [a, b]) => g * Math.min(1, Math.max(0, (a - at) / DUB_FADE_MS, (at - b) / DUB_FADE_MS)),
        1,
      )
      duck(under + (1 - under) * clear)
      const now = all.find((p) => !p.freeze && p.at_ms <= at && at < p.at_ms + (p.duration_ms ?? 0))
      if (!now || !playing) {
        if (!audio.paused) audio.pause()
        return
      }
      point(now)
      const target = (at - now.at_ms) / 1000
      if (Math.abs(audio.currentTime - target) > 0.25) audio.currentTime = target
      if (audio.paused) void audio.play().catch(() => {})
    }
    frame = requestAnimationFrame(tick)
    return () => {
      cancelAnimationFrame(frame)
      audio.pause()
      duck(1)
    }
  }, [player, video, clock, any])
}

/**
 * Where the music plays in a video `total` long, as the export places it (`ffmpeg.MusicBed`):
 * from `start` to `end` of the video, the file from `inMs`. `most` is as far as it can run —
 * the video's end looped, the file's end once.
 */
export function musicSpan(music: DubMusic, total: number) {
  const length = music.duration_ms || 0
  const loop = music.loop !== false
  const start = Math.min(Math.max(0, music.start_ms ?? 0), total)
  const inMs = Math.max(0, music.in_ms ?? 0)
  const most = loop || !length ? total : Math.min(total, start + Math.max(0, length - inMs))
  const end = Math.max(start, Math.min(music.end_ms ?? total, most))
  return { start, end, inMs, length, loop, most }
}

/** `ffmpeg.DUB_FADE_MS`: how long the original takes to fall away around a dubbed line. */
export const DUB_FADE_MS = 100

export function useDubTrack(
  video: React.RefObject<HTMLVideoElement | null>,
  speech: React.RefObject<HTMLAudioElement | null>,
  {
    on,
    projectId,
    voice,
    upload = null,
    recorded = null,
    spoken = null,
    fadeMs = DUB_FADE_MS,
    under = null,
    underEl = null,
    underLevel = 1,
  }: {
    on: boolean
    projectId: string | null
    voice: string | null
    /**
     * The playing upload's sound with its voices taken out, when the dub keeps that under
     * the voice: played in `underEl`, chased to the picture as the speech is, while the
     * video's own sound is muted throughout (`spoken` null). As the export mixes it.
     */
    under?: string | null
    underEl?: React.RefObject<HTMLAudioElement | null> | null
    /** The original's level, 0 to 2; an element tops out at 1. */
    underLevel?: number
    /** Which upload is playing — each has its own track, in its own time. */
    upload?: string | null
    /**
     * A voice already generated for this upload, played as it is. A dub's voice is made when
     * the creator asks and kept on the lines; only Narrate still builds one to audition.
     */
    recorded?: string | null
    /**
     * Where the voice speaks, in the playing upload's own time. The original is muted only
     * inside these — its music and room sound carry on between lines, as in the export. Null:
     * muted throughout (Narrate's audition, which has no sound of its own worth keeping).
     */
    spoken?: [number, number][] | null
    /** How long the original takes to fall away around a line; 0 switches it. */
    fadeMs?: number
  },
): DubTrack {
  const [working, setWorking] = useState(false)
  const [elapsed, setElapsed] = useState(0)
  const [problem, setProblem] = useState<string | null>(null)
  const [ready, setReady] = useState(false)
  /*
   * The speech is an element on the page, not a `new Audio()`.
   *
   * A detached element plays perfectly well and is invisible to everything else: it cannot be
   * inspected, it is not torn down with the tree, and nothing outside this hook can tell
   * whether the narration is actually running. Rendering it makes the preview's state
   * observable — including to the person debugging it.
   */
  const audio = speech
  //: Read each frame rather than a dependency: the windows are a new array on every render,
  //: and reloading the voice for that would restart it.
  const spokenNow = useRef(spoken)
  spokenNow.current = spoken
  const fadeNow = useRef(fadeMs)
  fadeNow.current = fadeMs

  //: The kept sound's level follows the slider without reloading it — kept by the ducking
  //: under a voice-over, which turns it down from there.
  useEffect(() => {
    const bed = underEl?.current
    if (!bed) return
    PLAIN_LEVELS.set(bed, Math.min(1, Math.max(0, underLevel)))
    applyDucks(bed)
  }, [underEl, underLevel, under])

  useEffect(() => {
    const el = video.current
    const bed = under ? (underEl?.current ?? null) : null

    if (!on || !projectId || (!voice && !recorded)) {
      //: Give the original audio back on the way out. A screen that leaves the video muted
      //: after the toggle is off looks like it broke the video.
      if (el) duckOriginal(el, 1)
      audio.current?.pause()
      underEl?.current?.pause()
      setProblem(null)
      setReady(false)
      return
    }

    const track = audio.current
    if (!track) return
    //: Every element that follows the picture: the speech, and the kept sound under it.
    const followers = bed ? [track, bed] : [track]
    if (bed && under) {
      //: By the asset, not the address: `src` reads back resolved, so it never matches.
      if (bed.dataset.asset !== under) {
        bed.dataset.asset = under
        bed.src = assetUrl(under)
      }
      if (el) bed.currentTime = el.currentTime
      if (el && !el.paused) void bed.play().catch(() => {})
    }

    let dropped = false
    let objectUrl: string | null = null
    //: The original under the voice: muted while a line is spoken, heard between lines. Every
    //: frame rather than on `timeupdate`, which fires a few times a second — late enough to
    //: hear the first syllable of the original under the dub at every line.
    //: Faded over the 100ms either side of a line, as the export fades it (`DUB_FADE_MS`):
    //: down before the voice starts, up after it ends, never under it.
    let frame = 0
    const duck = () => {
      if (!el) return
      const windows = spokenNow.current
      const ms = el.currentTime * 1000
      if (windows) {
        const fade = fadeNow.current
        const gain =
          fade > 0
            ? windows.reduce(
                (g, [a, b]) => g * Math.min(1, Math.max(0, (a - ms) / fade, (ms - b) / fade)),
                1,
              )
            : windows.some(([a, b]) => ms >= a && ms < b)
              ? 0
              : 1
        duckOriginal(el, gain)
      } else {
        duckOriginal(el, 0)
      }
      frame = requestAnimationFrame(duck)
    }
    duck()
    setWorking(true)
    setProblem(null)
    setReady(false)

    //: Synthesis takes a while the first time each voice is heard — it is the whole video,
    //: one request per line — so the picture keeps playing and the speech joins when it is
    //: ready rather than freezing the screen behind a spinner. The toggle reports `working`
    //: so the wait is explained rather than mysterious.
    //: Stopped with the effect, so a voice switched away from is no longer asked after.
    const asking = new AbortController()
    const load = recorded
      ? Promise.resolve(assetUrl(recorded))
      : fetchDubPreview(projectId, voice ?? '', upload, asking.signal)
    void load
      .then((url) => {
        if (dropped) {
          if (!recorded) URL.revokeObjectURL(url)
          return
        }
        if (!recorded) objectUrl = url
        track.src = url
        if (el) track.currentTime = el.currentTime
        setWorking(false)
        setReady(true)
        if (el && !el.paused) void track.play().catch(() => {})
      })
      .catch((why: unknown) => {
        if (dropped) return
        setWorking(false)
        //: The video is audible again rather than left silent behind a dub that never came.
        cancelAnimationFrame(frame)
        if (el) duckOriginal(el, 1)
        setProblem(messageOf(why, 'The voice could not be prepared.'))
      })

    /*
     * Two modes, and which one applies is decided by whether there is a picture to follow.
     *
     * With a video the picture is the clock and the speech chases it — video seeks are
     * expensive and land on keyframes, so driving it the other way stutters. A narrated
     * project has no video at all: its pictures are stills swapped at beat boundaries, so
     * there is nothing to chase and the speech *is* the clock. The hook used to require a
     * video element and returned immediately without one, which is why "Hear it" silently
     * did nothing on this lane.
     */
    if (!el) {
      return () => {
        dropped = true
        asking.abort()
        cancelAnimationFrame(frame)
        track.pause()
        bed?.pause()
        if (objectUrl) URL.revokeObjectURL(objectUrl)
      }
    }

    const play = () => {
      for (const f of followers) {
        //: The speech has no source until it has loaded; it joins from `load` above.
        if (!f.src) continue
        f.currentTime = el.currentTime
        void f.play().catch(() => {})
      }
    }
    const pause = () => followers.forEach((f) => f.pause())
    const chase = () => {
      for (const f of followers) {
        if (f.src && Math.abs(f.currentTime - el.currentTime) > 0.1) f.currentTime = el.currentTime
      }
    }

    el.addEventListener('play', play)
    el.addEventListener('pause', pause)
    el.addEventListener('seeked', chase)
    el.addEventListener('timeupdate', chase)
    return () => {
      dropped = true
      asking.abort()
      el.removeEventListener('play', play)
      el.removeEventListener('pause', pause)
      el.removeEventListener('seeked', chase)
      el.removeEventListener('timeupdate', chase)
      cancelAnimationFrame(frame)
      track.pause()
      bed?.pause()
      duckOriginal(el, 1)
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [on, projectId, voice, upload, recorded, video, audio, under, underEl])

  /*
   * Count the wait out loud.
   *
   * Preparing a narration is one speech request per line against a per-minute quota, so a
   * thirty-line script is minutes, not seconds. A label that never changes is
   * indistinguishable from a hang. A number that moves is proof it is still alive.
   */
  useEffect(() => {
    if (!working) {
      setElapsed(0)
      return
    }
    const started = Date.now()
    const tick = setInterval(() => setElapsed(Math.round((Date.now() - started) / 1000)), 1000)
    return () => clearInterval(tick)
  }, [working])

  return { working, problem, elapsed, ref: audio, ready }
}

