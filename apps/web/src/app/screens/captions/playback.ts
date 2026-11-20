/**
 * Playing the edit in the subtitle editor: which upload the video element holds and stepping
 * over the cuts (`useClipPlayer`), the transport — seek, play and pause, the picture under a
 * timeline drag, the clock when there is no video (`useTransport`) — and the keys
 * (`usePlaybackKeys`).
 *
 * The decisions — what to do at a frame of an edited video, which line `[` and `]` mark and
 * where — are pure functions in `model.ts` (`stepEdit`, `markEdge`), tested without a browser.
 */
import { type RefObject, useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { useMediaLinkState } from '../../../api/media'
import type { Playhead } from '../../playhead'
import {
  type Cue,
  type DraggedLine,
  FRAME_MS,
  type Placed,
  clamp,
  clipAt,
  markEdge,
  stepEdit,
  withMarks,
} from './model'
import { HOLD_MS } from './timing'
import { type Peek, peekStore } from './Preview'

/**
 * Playing the edit. The video element holds one upload at a time; which one, and from where,
 * comes from the clip at the playhead. At a clip's end it jumps — within the same upload by
 * seeking, to another by switching source — so the preview plays the finished video, not the
 * raw upload with the cut-out parts still in it.
 *
 * `proxyOf` gives the light copy of an upload where one has been made (`stages.proxy`): the
 * same moments in a fraction of the bytes, with a keyframe every second, so play starts at once
 * and seeks land where asked. Exports never use it.
 */
export function useClipPlayer({
  video,
  placed,
  own,
  proxyOf,
  duration,
  setAt,
}: {
  video: RefObject<HTMLVideoElement | null>
  placed: Placed[] | null
  own: string | null
  proxyOf: (assetId: string) => string | null | undefined
  duration: number
  setAt: (ms: number) => void
}) {
  const [clipIndex, setClipIndex] = useState(0)
  const clipNow = placed ? (placed[Math.min(clipIndex, placed.length - 1)] ?? null) : null
  //: Fetched from where it is stored — object storage near the viewer, or the API — in the
  //: mode that storage needs (see `api/media.ts`).
  const playable = (id: string | null) => (id && proxyOf(id)) || id
  const link$ = useMediaLinkState(playable(clipNow ? clipNow.asset_id : own))
  const playingLink = link$.link
  const playingSrc = playingLink?.url ?? null

  /*
   * Whether the video has actually arrived — so a frame that is still empty says so.
   *
   * It used to stay black with nothing on it: the browser held the request back for seconds
   * at a time (and, with other tabs open, for as long as they stayed open), and the captions
   * and text drew over an empty frame as if that were the video. Now the frame says it is
   * loading; a video that has not arrived in a few seconds is asked for again, twice, and
   * after that the creator gets a button rather than a black box.
   */
  const [vidState, setVidState] = useState<'loading' | 'ready' | 'failed'>('loading')
  const tries = useRef(0)
  //: No link to load from at all — the request for it failed, after its own retries. Said
  //: as a failure, not as "Loading the video…" for as long as the tab stays open.
  const linkFailed = !playingSrc && Boolean(link$.error)
  useEffect(() => {
    if (linkFailed) setVidState('failed')
  }, [linkFailed])
  useEffect(() => {
    setVidState('loading')
    tries.current = 0
    if (!playingSrc) return
    let timer = 0
    const check = () => {
      const el = video.current
      if (!el || el.readyState >= 2) return
      if (tries.current < 2) {
        tries.current += 1
        el.load()
        timer = window.setTimeout(check, 6000)
      } else {
        setVidState('failed')
      }
    }
    timer = window.setTimeout(check, 5000)
    return () => window.clearTimeout(timer)
  }, [playingSrc, video])
  /*
   * A fresh link, not the same one again.
   *
   * The commonest reason a video stops loading after a while is that its signed link has
   * expired, and reloading the element only asks for the expired address a third time. The
   * link is asked for anew; a new address reloads the element by itself, and the same one is
   * loaded again once it has arrived.
   */
  const reloadVideo = () => {
    tries.current = 0
    setVidState('loading')
    link$.retry()
    video.current?.load()
  }
  //: The element's own load events: arrived, or failed — tried once more by itself, and after
  //: that the button.
  const onLoadedData = () => setVidState('ready')
  const onError = () => {
    if (tries.current < 2) {
      tries.current += 1
      window.setTimeout(() => video.current?.load(), 800)
    } else setVidState('failed')
  }

  const placedRef = useRef(placed)
  placedRef.current = placed
  const indexRef = useRef(clipIndex)
  indexRef.current = clipIndex
  const durationRef = useRef(duration)
  durationRef.current = duration
  //: A seek waiting for the next upload to load: where to land, and whether to keep playing.
  const pendingSeek = useRef<{ src: number; play: boolean } | null>(null)
  useEffect(() => {
    if (placed && clipIndex >= placed.length) setClipIndex(Math.max(0, placed.length - 1))
  }, [placed, clipIndex])

  //: A drag on the timeline is showing the picture (`peekAt`): the video is where the drag is,
  //: and the screen's clock stays where it was until the drag ends.
  const peeking = useRef(false)

  /** Keep the playhead in the edit: map the element's time to the finished video's, and step
   *  over every cut. Called on each frame while playing and on every time update. */
  const follow = useCallback(
    (el: HTMLVideoElement) => {
      if (peeking.current) return
      const list = placedRef.current
      if (!list?.length) {
        setAt(Math.round(el.currentTime * 1000))
        return
      }
      if (pendingSeek.current) return
      const step = stepEdit(list, indexRef.current, el.currentTime * 1000)
      if (step.kind === 'at') setAt(step.ms)
      else if (step.kind === 'back') el.currentTime = step.src / 1000
      else if (step.kind === 'end') {
        el.pause()
        setAt(durationRef.current)
      } else {
        if (step.sameUpload) el.currentTime = step.src / 1000
        else pendingSeek.current = { src: step.src, play: !el.paused }
        indexRef.current = step.index
        setClipIndex(step.index)
        setAt(step.at)
      }
    },
    [setAt],
  )

  return {
    clipNow,
    setClipIndex,
    playingLink,
    playingSrc,
    vidState,
    reloadVideo,
    onLoadedData,
    onError,
    follow,
    pendingSeek,
    peeking,
    placedRef,
    indexRef,
    durationRef,
  }
}

type ClipPlayer = ReturnType<typeof useClipPlayer>
/** The voice track, as `useDubTrack` gives it: the element, and whether it has a voice in it. */
type Voice = { ref: RefObject<HTMLAudioElement | null>; ready: boolean }

/**
 * The transport: seek, play and pause, and the picture under a timeline drag (`peekAt`).
 *
 * Scrubbing moves the voice as well as the picture, or the picture jumps and the speech carries
 * on from where it was. A narrated video has no footage to keep time: the narration does, once
 * it has loaded, and before that a bare clock, so the preview still moves.
 */
export function useTransport({
  video,
  head,
  playing,
  setPlaying,
  duration,
  player,
  dub,
}: {
  video: RefObject<HTMLVideoElement | null>
  head: Playhead
  playing: boolean
  setPlaying: React.Dispatch<React.SetStateAction<boolean>>
  duration: number
  player: ClipPlayer
  dub: Voice
}) {
  const setAt = head.set
  const { placedRef, indexRef, durationRef, pendingSeek, peeking, setClipIndex, follow } = player
  const peeks = useMemo(peekStore, [])

  //: `quiet`: the picture only, the screen's clock left where it is — see `peeking`.
  const seek = useCallback(
    (ms: number, quiet = false) => {
      const el = video.current
      const list = placedRef.current
      if (list?.length) {
        //: Into the edit: the clip at that moment, and the moment in its upload.
        const hit = clipAt(list, clamp(ms, 0, Math.max(0, durationRef.current - 1)))
        if (hit) {
          if (hit.index !== indexRef.current) {
            const sameUpload = list[hit.index]!.asset_id === list[indexRef.current]?.asset_id
            if (sameUpload && el) el.currentTime = hit.src / 1000
            else pendingSeek.current = { src: hit.src, play: el ? !el.paused : false }
            indexRef.current = hit.index
            setClipIndex(hit.index)
          } else if (el) {
            el.currentTime = hit.src / 1000
          }
          const speech = dub.ref.current
          if (speech && dub.ready) speech.currentTime = hit.src / 1000
        }
        if (!quiet) setAt(ms)
        return
      }
      if (el) el.currentTime = Math.max(0, ms / 1000)
      const speech = dub.ref.current
      if (speech && dub.ready) speech.currentTime = Math.max(0, ms / 1000)
      if (!quiet) setAt(ms)
    },
    [dub.ref, dub.ready, video, placedRef, durationRef, indexRef, pendingSeek, setClipIndex, setAt],
  )

  //: Every frame while playing, so a cut is stepped over on time — a time update fires only a
  //: few times a second, which would show a quarter-second of what was cut out.
  const edited = Boolean(placedRef.current)
  useEffect(() => {
    if (!playing || !edited) return
    let raf = 0
    const tick = () => {
      if (video.current) follow(video.current)
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [playing, edited, follow, video])

  /*
   * A drag on the timeline showing the picture at `ms`, with the dragged line where it now
   * is; null when the drag ends. The video is moved directly (`seek` quietly). One asked for
   * while the last is still finding its frame waits for it, and only the newest is kept — a
   * fast drag never queues seeks up behind the hand.
   */
  const peekWant = useRef<number | null>(null)
  //: The caption on the picture follows at most every 80ms: drawing it measures it, and once a
  //: frame that was a phone's second of work in every few dragged. The video follows each frame.
  const peekShown = useRef<{ next: Peek; timer: number }>({ next: null, timer: 0 })
  const peekAt = (ms: number | null, line?: DraggedLine) => {
    const shown = peekShown.current
    if (ms == null) {
      peeking.current = false
      peekWant.current = null
      window.clearTimeout(shown.timer)
      shown.timer = 0
      peeks.set(null)
      return
    }
    peeking.current = true
    if (line) {
      shown.next = { at: ms, line }
      if (!shown.timer) {
        if (!peeks.get()) peeks.set(shown.next)
        shown.timer = window.setTimeout(() => {
          shown.timer = 0
          if (peeking.current) peeks.set(shown.next)
        }, 80)
      }
    }
    if (video.current?.seeking) peekWant.current = ms
    else seek(ms, true)
  }
  const peekSeeked = () => {
    const want = peekWant.current
    if (!peeking.current || want == null) return
    peekWant.current = null
    seek(want, true)
  }

  const toggle = useCallback(() => {
    const el = video.current
    if (el) {
      if (el.paused) {
        //: From the start again once the end has been reached.
        if (placedRef.current?.length && head.get() >= durationRef.current - 50) seek(0)
        //: Refused while the source is still arriving, or by autoplay rules: the play button
        //: simply stays a play button, which says as much.
        void el.play().catch(() => {})
      } else el.pause()
      return
    }
    //: No video on a narrated project — the pictures are stills. If the narration is loaded
    //: it is the thing being played, and the pictures follow it; otherwise the bare clock
    //: below runs so the preview still moves before any voice has been made.
    const speech = dub.ref.current
    if (speech && dub.ready) {
      if (speech.paused) void speech.play().catch(() => {})
      else speech.pause()
      setPlaying(speech.paused)
      return
    }
    setPlaying((was) => !was)
  }, [dub.ref, dub.ready, head, seek, video, placedRef, durationRef, setPlaying])

  /*
   * The narration drives everything when it is playing.
   *
   * One clock or the pictures and the voice drift apart — they were two independent timers,
   * so a line could be on screen while a different one was being spoken. The audio is the
   * authority because it is the thing whose length is real: a beat lasts exactly as long as
   * its line took to say.
   */
  //: Only with no video. A dub's voice chases the video in the *upload's* time, not the
  //: edit's, so on an edit of several uploads its last time update on a pause put the playhead
  //: that far into the first video. Asked at each event, not once: the video element can mount
  //: after the voice is ready.
  useEffect(() => {
    const speech = dub.ref.current
    if (!speech || !dub.ready) return
    const onTime = () => {
      if (!video.current) setAt(Math.round(speech.currentTime * 1000))
    }
    const started = () => {
      if (!video.current) setPlaying(true)
    }
    const stopped = () => {
      if (!video.current) setPlaying(false)
    }
    speech.addEventListener('timeupdate', onTime)
    speech.addEventListener('play', started)
    speech.addEventListener('pause', stopped)
    speech.addEventListener('ended', stopped)
    return () => {
      speech.removeEventListener('timeupdate', onTime)
      speech.removeEventListener('play', started)
      speech.removeEventListener('pause', stopped)
      speech.removeEventListener('ended', stopped)
    }
  }, [dub.ref, dub.ready, setAt, setPlaying, video])

  /*
   * The clock, when there is no video to be one.
   *
   * Every other lane inherits time from the footage it is previewing. A narrated video has no
   * footage yet — it is a script, a voice and a pile of pictures — so pressing play advanced
   * nothing and the preview sat on the first line forever.
   *
   * Real time, sampled, rather than a frame counter: the beats come from measured speech, so
   * the preview should drift the same way the render will.
   */
  useEffect(() => {
    //: Only when nothing else is keeping time — a video, or a narration that has loaded.
    if (!playing || video.current || (dub.ref.current && dub.ready)) return
    //: Started once per play, from wherever the playhead is. It used to depend on the time
    //: itself, so every tick tore the timer down and built a new one.
    const started = Date.now() - head.get()
    const tick = setInterval(() => {
      const now = Date.now() - started
      if (now >= duration) {
        setAt(duration)
        setPlaying(false)
        return
      }
      setAt(now)
    }, 100)
    return () => clearInterval(tick)
  }, [playing, duration, head, setAt, dub.ref, dub.ready, video, setPlaying])

  return { seek, toggle, peekAt, peekSeeked, peeks }
}

/**
 * Space plays and pauses, the arrows step a frame (Shift: a second), J and L a second, K plays
 * and pauses — the shortcuts every editor has, and the reason a captioner can work without
 * reaching for the mouse. `[` and `]` mark the start and end of a line while listening, the way
 * captioning is actually done: you hear the line begin, you press `[` (see `markEdge`).
 *
 * Ignored while typing, or space would insert a character instead of pausing.
 */
export function usePlaybackKeys({
  toggle,
  seek,
  head,
  duration,
  cues,
  live,
  retime,
}: {
  toggle: () => void
  seek: (ms: number) => void
  head: Playhead
  duration: number
  cues: readonly Cue[]
  live: Cue | null
  retime: RefObject<(id: string, startMs: number, durationMs: number) => void>
}) {
  //: Marks sent and not saved yet, held as the In and Out steppers hold theirs (`useLineFocus`),
  //: so the next mark is made on the line as just marked. Each let go once the saved times
  //: match it, or after `HOLD_MS` if the save never lands.
  const marked = useRef(new Map<string, { startMs: number; endMs: number; at: number }>())
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null
      if (el && (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT')) return
      if (e.metaKey || e.ctrlKey || e.altKey) return
      const at = head.get()
      if (e.code === 'Space' || e.key.toLowerCase() === 'k') {
        e.preventDefault()
        toggle()
      } else if (e.code === 'ArrowRight') seek(Math.min(duration, at + (e.shiftKey ? 1000 : FRAME_MS)))
      else if (e.code === 'ArrowLeft') seek(Math.max(0, at - (e.shiftKey ? 1000 : FRAME_MS)))
      else if (e.key.toLowerCase() === 'l') seek(Math.min(duration, at + 1000))
      else if (e.key.toLowerCase() === 'j') seek(Math.max(0, at - 1000))
      else if (e.key === '[' || e.key === ']') {
        const now = performance.now()
        for (const [id, m] of marked.current) {
          const saved = cues.find((c) => c.id === id)
          if (!saved || now - m.at > HOLD_MS || (saved.startMs === m.startMs && saved.endMs === m.endMs)) {
            marked.current.delete(id)
          }
        }
        const lines = withMarks(cues, marked.current)
        const showing = live ? (lines.find((c) => c.id === live.id) ?? null) : null
        const mark = markEdge(lines, showing, at, e.key, duration)
        if (!mark) return
        e.preventDefault()
        marked.current.set(mark.id, { startMs: mark.startMs, endMs: mark.startMs + mark.durationMs, at: now })
        retime.current(mark.id, mark.startMs, mark.durationMs)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [toggle, seek, head, duration, cues, live, retime])
}
