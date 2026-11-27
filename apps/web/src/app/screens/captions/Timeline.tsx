/**
 * The timeline under the picture: the ruler, the caption blocks, and the lanes beside them —
 * the clips of the edit, the voice, the music — on one shared clock, with the drags that move
 * and trim them and the playhead that follows playback (`playhead.ts`).
 */
import {
  createContext,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { API_BASE } from '../../../api/client'
import { useMediaLinkState } from '../../../api/media'
import { usePeaks } from '../../peaks'
import { type Playhead, usePlayhead } from '../../playhead'
import { formatPosition, formatTimecode } from '../../time'
import type { ClipIn, DubMusic, SequenceOut, StickerLayerIn, VideoOut, VoiceOver } from '@lumina/client'
import { musicSpan } from './audio'
import { laneRows } from './stickers'
import { type Cue, type DraggedLine, clamp, inside, placedOf, shift, zoomOf } from './model'

/** Intervals people count video in. The smallest that keeps the ruler under ten labels wins. */
const TICKS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800] .map((s) => s * 1000)

/**
 * The timeline: every cue as a block you can drag.
 *
 * This replaces a row of typed timecodes, and it is the difference between describing a
 * timing and adjusting one. Typing `0:12.8` asks the creator to convert what they *saw* —
 * "it comes in a beat late" — into a number, then check the result by playing it again.
 * Dragging the block is the same edit with the conversion and the check removed.
 *
 * Three grabs, which is what every editor that does this well settles on:
 *
 *   - the **body** moves the cue, keeping its length;
 *   - the **left edge** moves when it comes in;
 *   - the **right edge** moves when it goes out.
 *
 * Everything clamps against the neighbouring cues, because burnt-in captions cannot overlap —
 * two at once means one drawn on top of the other. Dragging commits on release, so one gesture
 * is one save rather than one per frame, and the block follows the pointer meanwhile.
 */
/** What a drag on the lanes is told, and tells back. See `follow` in `Timeline`. */
export type Follow = {
  /** The hand has moved far enough to be a drag, not a tap. */
  start?: () => void
  /** How far it has moved, in the video's time — scrolling under it included. */
  move: (byMs: number) => void
  /**
   * Let go: `moved` false is a tap, at `atMs` on the clock. After a drag, `putBack` returns
   * the playhead to where it was before the drag moved it — for a drag that changed nothing.
   */
  done: (moved: boolean, atMs: number, putBack?: () => void) => void
  /** Taken back — a second finger made it a pinch. */
  cancel: () => void
}
/**
 * The timeline's drag, for the lanes drawn by others — the music bar. Captions use it inside.
 * `snap` pulls a time onto the playhead, or one of `to`, within a few pixels of it.
 */
const LaneDrag = createContext<{
  follow: (e: React.PointerEvent<HTMLElement>, on: Follow) => void
  snap: (ms: number, to?: number[], from?: number) => number | null
  /** The time over a dragged edge, at `ms` on the clock; lit when it snapped. */
  tell: (ms: number, text: string, snapped?: boolean) => void
} | null>(null)

/**
 * The timeline's playhead line, the one part of it that moves while playing. `line` is the
 * element a drag also writes to directly (see `Timeline`).
 */
function TimelinePlayhead({
  head,
  duration,
  pct,
  line,
}: {
  head: Playhead
  duration: number
  pct: (ms: number) => number
  line: React.RefObject<HTMLSpanElement | null>
}) {
  const at = usePlayhead(head)
  return (
    <span
      ref={line}
      className="ed2-playhead"
      style={{ insetInlineStart: `${pct(Math.min(at, duration))}%` }}
      aria-hidden="true"
    >
      {/* Kept inside the lanes at either end, where half of it would be cut off. */}
      <b
        style={{
          transform: `translateX(${
            pct(at) < 4 ? '-6px' : pct(at) > 96 ? 'calc(-100% + 6px)' : '-50%'
          })`,
        }}
      >
        {formatTimecode(Math.min(at, duration))}
      </b>
    </span>
  )
}

/** The playhead as a timecode: the only part of the transport that moves while playing. */
export function Now({ head, show }: { head: Playhead; show: (ms: number) => string }) {
  return <>{show(usePlayhead(head))}</>
}

/** A lane under the captions: its name in the left column, its blocks on the shared clock. */
type Lane = {
  id: string
  label: string
  node: React.ReactNode
  /** Lit — the voice being heard. */
  on?: boolean
  /** Nothing on this lane in this kind of video. */
  off?: boolean
  title?: string | undefined
  /** Pressing the name does something — the voice's name switches it on and off. */
  onLabel?: (() => void) | undefined
}

export function Timeline({
  cues,
  head,
  duration,
  live,
  zoom,
  zoomMax,
  onZoom,
  rows,
  textOf,
  onSeek,
  onTime,
  onPause,
  onDraft,
  onPeek,
}: {
  cues: Cue[]
  /** The playhead. Read where it is drawn and when it is needed — never as a prop that would
   *  re-render every block on every frame. */
  head: Playhead
  duration: number
  live: string | null
  /** How many screens wide the lanes are drawn — set from the toolbar above, or pinched. */
  zoom: number
  /** As far in as a pinch or the phone's + goes. */
  zoomMax: number
  onZoom: (zoom: number) => void
  /** The lanes under the captions — voice, video, music — all on this one clock. */
  rows: Lane[]
  /** The words a caption block shows: what burns in. */
  textOf: (cue: Cue) => string
  onSeek: (ms: number) => void
  onTime: (id: string, startMs: number, endMs: number) => void
  /** Stop playing, if it is — as a drag on the lanes begins. */
  onPause: () => void
  /** A dropped line where it was dropped, until its save lands; then null. */
  onDraft: (line: DraggedLine | null) => void
  /** Show the picture at `ms` with the dragged line there, without moving the screen's clock;
   *  null when the drag ends. */
  onPeek: (ms: number | null, line?: DraggedLine) => void
}) {
  const track = useRef<HTMLDivElement>(null)
  const scroller = useRef<HTMLDivElement>(null)

  /*
   * Pinching, as every phone editor zooms its timeline. Two fingers anywhere on the lanes —
   * seen on the way down (capture), before a block or the track takes the press for itself;
   * one finger still scrubs and drags lines. While two are down, the drag or scrub the first
   * one started is let go (`pinching`), and the moment between the fingers stays under them.
   */
  const fingers = useRef(new Map<number, number>())
  const pinching = useRef<{ gap: number; zoom: number; ms: number; x: number } | null>(null)
  //: Where to hold a moment once the lanes have been drawn at their new width.
  const hold = useRef<{ ms: number; x: number } | null>(null)
  /*
   * Where the video is drawn inside the scroller: the scroll offset 0:00 sits at, and how
   * wide the whole video is. Not `scrollWidth` — that counts the padding and, on a phone,
   * the run-out past the end that keeps the last lines clear of the zoom buttons.
   */
  const drawn = (box: HTMLDivElement) => {
    const t = track.current
    if (!t) return { from: 0, width: box.scrollWidth }
    //: The rects are the screen's pixels and the scroll the scroller's own (`zoomOf`).
    const from = (t.getBoundingClientRect().left - box.getBoundingClientRect().left) / zoomOf(box) + box.scrollLeft
    return { from, width: t.offsetWidth || box.scrollWidth }
  }
  //: The moment `x` pixels into the view.
  const msAt = (box: HTMLDivElement, x: number) => {
    const d = drawn(box)
    return ((box.scrollLeft + x - d.from) / d.width) * duration
  }
  const zoomTo = (next: number, around?: { ms: number; x: number }) => {
    const to = Math.min(zoomMax, Math.max(1, Math.round(next * 100) / 100))
    if (to === zoom) return
    const box = scroller.current
    hold.current =
      around ?? (box ? { ms: msAt(box, box.clientWidth / 2), x: box.clientWidth / 2 } : null)
    onZoom(to)
  }
  useLayoutEffect(() => {
    const box = scroller.current
    const h = hold.current
    if (!box || !h || !duration) return
    hold.current = null
    const d = drawn(box)
    box.scrollLeft = d.from + (h.ms / duration) * d.width - h.x
  }, [zoom, duration])
  const gapOf = () => {
    const [a, b] = [...fingers.current.values()]
    return Math.abs((a ?? 0) - (b ?? 0))
  }
  const fingerDown = (e: React.PointerEvent) => {
    if (e.pointerType !== 'touch') return
    fingers.current.set(e.pointerId, e.clientX)
    const box = scroller.current
    if (fingers.current.size !== 2 || !box || !duration) return
    const [a, b] = [...fingers.current.values()]
    const mid = (((a ?? 0) + (b ?? 0)) / 2 - box.getBoundingClientRect().left) / zoomOf(box)
    pinching.current = {
      gap: Math.max(1, gapOf()),
      zoom,
      ms: msAt(box, mid),
      x: mid,
    }
  }
  const fingerMove = (e: React.PointerEvent) => {
    if (!fingers.current.has(e.pointerId)) return
    fingers.current.set(e.pointerId, e.clientX)
    const p = pinching.current
    if (p) zoomTo((p.zoom * gapOf()) / p.gap, { ms: p.ms, x: p.x })
  }
  const fingerUp = (e: React.PointerEvent) => {
    fingers.current.delete(e.pointerId)
    if (fingers.current.size < 2) pinching.current = null
  }
  //: − and + step by half again; a long press on − is Fit, the whole video at once.
  const fitTimer = useRef(0)
  /**
   * The cue being dragged, and after release the times it was dropped at.
   *
   * Retiming is not optimistic — it waits on the plan refetch — so without holding the drop
   * the block snaps back to its old place for a round trip and then jumps to the new one.
   * Held until the cue's times change from `from` (the save landed), or a few seconds if
   * the save never lands.
   */
  const [drag, setDrag] = useState<{
    id: string
    startMs: number
    endMs: number
    from: { startMs: number; endMs: number }
    held: boolean
  } | null>(null)
  const dragged = drag ? cues.find((c) => c.id === drag.id) : undefined
  const landed =
    !!drag?.held &&
    (!dragged || dragged.startMs !== drag.from.startMs || dragged.endMs !== drag.from.endMs)
  useEffect(() => {
    if (landed) setDrag(null)
  }, [landed])
  useEffect(() => {
    if (!drag?.held) return
    const t = window.setTimeout(() => setDrag(null), 5000)
    return () => window.clearTimeout(t)
  }, [drag])
  /**
   * How many screens wide the track is drawn.
   *
   * Not decoration. A 3:21 video in an 870px strip is 4.3 pixels a second, and the drag
   * handler converts pixels to time — so one pixel is 231ms and a cue edge cannot be placed
   * finer than a quarter of a second, which is visible as a caption landing late. Zooming
   * raises the resolution of the *edit*, not just of the picture.
   */

  const pct = (ms: number) => (duration ? (ms / duration) * 100 : 0)
  //: A block's place on the track — used by the render and by the drag, so both write the
  //: exact same values.
  //: As wide as the line is long. At least 0.5% of the track, as it was, is 3.8 seconds of a
  //: 12-minute video: every shorter line was drawn running into the next, though none did in
  //: the video. A couple of pixels, so the shortest can still be seen and taken hold of.
  const placeOf = (startMs: number, endMs: number) => ({
    insetInlineStart: `${pct(startMs)}%`,
    width: `max(2px, ${pct(endMs - startMs)}%)`,
  })


  //: Keep the playhead in view while it moves, but never fight a scroll the creator is
  //: making themselves — only nudge when it has actually left the window.
  //: Nor while something is being dragged: the lanes scroll then only under the hand.
  const dragging = useRef(false)
  //: Subscribed rather than re-run on a time prop: following the playhead re-rendered the whole
  //: timeline every frame to do what is a scroll check.
  useEffect(() => {
    if (zoom === 1 || !duration) return
    const keep = () => {
      const box = scroller.current
      if (!box || pinching.current || dragging.current) return
      const d = drawn(box)
      const x = d.from + (head.get() / duration) * d.width
      const edge = box.clientWidth * 0.15
      if (x < box.scrollLeft + edge || x > box.scrollLeft + box.clientWidth - edge) {
        box.scrollTo({ left: x - box.clientWidth / 2, behavior: 'smooth' })
      }
    }
    keep()
    return head.subscribe(keep)
  }, [head, zoom, duration])

  /*
   * One drag on the lanes — a caption's or the music's.
   *
   * Seamless means three things the plain pointer arithmetic did not give. A press is a tap
   * until the hand has gone a few pixels, so tapping a line to go to it no longer nudged it a
   * few milliseconds and saved that. Zoomed in, holding a block near either side of the view
   * scrolls the lanes along under it, and the distance counts that scroll — a line could only
   * be moved as far as the screen showed. And the move is applied once a frame, measured
   * against the track as it is then.
   */
  /*
   * The time over what is being dragged. On a phone the ruler is not drawn at all, and a line
   * was moved to "about there"; the bubble says where its edge is, to a tenth of a second,
   * and turns gold when it has snapped to the playhead. Written straight to the element, once
   * a frame, like the block itself.
   */
  const lanesRoot = useRef<HTMLDivElement>(null)
  const bubble = useRef<HTMLSpanElement>(null)
  /*
   * Where the playhead was when the drag began — what an edge snaps to, marked with a line
   * for as long as the drag lasts. The playhead itself goes with the edge (`peek`), so
   * without the mark there was nothing to show what the edge would snap to, or that it had.
   */
  const anchor = useRef<number | null>(null)
  const snapMark = useRef<HTMLSpanElement>(null)
  const wasSnapped = useRef(false)
  /*
   * The track and the lanes measured once a frame, at its start (`follow`), before anything
   * is written. Measured after a write — the bubble read its own width just after its text
   * changed — the browser laid the whole timeline out again mid-frame: on a 300-line video
   * that was most of a phone's time while a line was dragged.
   */
  const rects = useRef<{ track: DOMRect; root: DOMRect } | null>(null)
  const measure = () => {
    const t = track.current
    const root = lanesRoot.current
    rects.current = t && root ? { track: t.getBoundingClientRect(), root: root.getBoundingClientRect() } : null
    return rects.current
  }
  const tell = (ms: number | null, text = '', snapped = false) => {
    const el = bubble.current
    if (!el || !duration) return
    if (ms == null) {
      el.hidden = true
      wasSnapped.current = false
      return
    }
    const box = rects.current ?? measure()
    if (!box) return
    if (el.textContent !== text) el.textContent = text
    el.hidden = false
    if (snapped !== wasSnapped.current) {
      el.toggleAttribute('data-snapped', snapped)
      snapMark.current?.toggleAttribute('data-snapped', snapped)
      //: A tick under the finger as it lands — on the phones that can; elsewhere, the gold.
      if (snapped) navigator.vibrate?.(8)
      wasSnapped.current = snapped
    }
    //: Kept inside the lanes, as the playhead's own time is. Its width from its text, not
    //: read back: the face is monospaced, 0.6em a letter at 11.5px, and 18px of padding.
    const half = (text.length * 6.9 + 18) / 2
    //: Measured in the screen's pixels, written in the lanes' own (`zoomOf`).
    const z = zoomOf(el)
    const x = (box.track.left + (ms / duration) * box.track.width - box.root.left) / z
    el.style.left = `${Math.min(Math.max(x, half + 4), box.root.width / z - half - 4)}px`
  }
  /*
   * The frame at a dragged edge, in the preview as it is dragged: where the speaker starts
   * is seen while the line is being put there, not after letting go and playing it back.
   * Once a frame, and cheaply (`onPeek`): the picture and its caption move, and the playhead
   * here, written straight to the element — nothing else on the screen is drawn again.
   */
  const peekTo = useRef<number | null>(null)
  //: The dragged line with it, so the picture draws its words where it now is.
  const peekLine = useRef<DraggedLine | null>(null)
  const playhead = useRef<HTMLSpanElement>(null)
  //: Called from the drag's own frame (`follow`'s `apply`), after its measurements: writes only.
  const peek = (ms: number, line: DraggedLine) => {
    peekTo.current = ms
    peekLine.current = line
    onPeek(ms, line)
    const p = playhead.current
    if (p) {
      p.style.insetInlineStart = `${pct(Math.min(ms, duration))}%`
      if (!p.hasAttribute('data-peek')) p.setAttribute('data-peek', '')
    }
  }
  //: The drag over: the playhead back in React's hands, where the screen's clock says.
  const unpeek = () => {
    rects.current = null
    onPeek(null)
    const p = playhead.current
    if (p) {
      p.style.insetInlineStart = `${pct(Math.min(head.get(), duration))}%`
      p.removeAttribute('data-peek')
    }
  }
  //: Released, the line is held where it was dropped until the save lands; then the saved
  //: times are the picture's again. Taken back or not moved: at once.
  useEffect(() => {
    if (!drag) onDraft(null)
    else if (drag.held) onDraft({ id: drag.id, startMs: drag.startMs, endMs: drag.endMs })
  }, [drag]) // eslint-disable-line react-hooks/exhaustive-deps
  const follow = (e: React.PointerEvent<HTMLElement>, on: Follow) => {
    const box = scroller.current
    if (!box || !track.current || !duration) return
    e.stopPropagation()
    const el = e.currentTarget
    el.setPointerCapture(e.pointerId)
    const from = e.clientX
    const scrolledFrom = box.scrollLeft
    const slop = e.pointerType === 'mouse' ? 3 : 8
    let x = from
    let going = false
    let raf = 0
    let edgeRaf = 0
    const apply = () => {
      raf = 0
      //: Every measurement first, then only writes — see `rects`.
      //: In the screen's pixels, as the hand and the track's width are: the scroll is the
      //: scroller's own (`zoomOf`).
      const scrolled = (box.scrollLeft - scrolledFrom) * zoomOf(box)
      const width = measure()?.track.width || 1
      on.move(((x - from + scrolled) / width) * duration)
    }
    const later = () => {
      if (!raf) raf = requestAnimationFrame(apply)
    }
    //: Within a band at either side of the view, the lanes scroll — faster the deeper in. The
    //: view measured once, at the press: it does not move while the hand does, and read each
    //: frame — just after the drag had written — it laid the timeline out again (`rects`).
    const view = box.getBoundingClientRect()
    const nudge = () => {
      edgeRaf = 0
      const r = view
      const band = Math.min(48, r.width / 6)
      const by = x < r.left + band ? x - (r.left + band) : x > r.right - band ? x - (r.right - band) : 0
      if (!by) return
      const was = box.scrollLeft
      box.scrollLeft += Math.max(-24, Math.min(24, by / 2))
      if (box.scrollLeft !== was) later()
      edgeRaf = requestAnimationFrame(nudge)
    }
    const end = () => {
      el.onpointermove = null
      el.onpointerup = el.onpointercancel = null
      cancelAnimationFrame(raf)
      cancelAnimationFrame(edgeRaf)
      unpeek()
      dragging.current = false
      tell(null)
      if (snapMark.current) snapMark.current.hidden = true
    }
    //: Taken back: the playhead goes back to where it was, if the drag had moved it.
    const restore = () => {
      if (peekTo.current != null && anchor.current != null) onSeek(anchor.current)
    }
    el.onpointermove = (m) => {
      //: A second finger came down: this is a pinch, not a drag. Put it back.
      if (pinching.current) {
        el.onpointercancel?.(m)
        return
      }
      x = m.clientX
      if (!going) {
        if (Math.abs(x - from) < slop) return
        going = true
        dragging.current = true
        //: Stopped, as every editor stops: the preview is about to show the edge instead.
        onPause()
        anchor.current = head.get()
        peekTo.current = null
        const m = snapMark.current
        if (m) {
          m.style.insetInlineStart = `${(anchor.current / duration) * 100}%`
          m.removeAttribute('data-snapped')
          m.hidden = false
        }
        on.start?.()
      }
      later()
      if (!edgeRaf) edgeRaf = requestAnimationFrame(nudge)
    }
    el.onpointercancel = () => {
      end()
      restore()
      on.cancel()
    }
    el.onpointerup = (u) => {
      //: The last position first, then the drag's end — which takes the bubble away.
      if (going) apply()
      end()
      const r = track.current?.getBoundingClientRect()
      const atMs = r ? Math.max(0, Math.min(1, (u.clientX - r.left) / r.width)) * duration : 0
      //: Dragged and put back where it was: nothing changed, so neither does the playhead.
      if (going) on.done(true, atMs, restore)
      else on.done(false, atMs)
    }
  }
  //: Within six pixels of the playhead — or of a time given — a dragged edge lands on it.
  //: Not onto one beside where the edge began: tapping a line puts the playhead at its
  //: start, and the first pixels of every drag after that stuck to it. The playhead as it
  //: was when the drag began (`anchor`): it follows the edge from there on.
  const snap = (ms: number, to: number[] = [], from?: number) => {
    const near = (6 / ((rects.current ?? measure())?.track.width || 1)) * duration
    let best: number | null = null
    for (const t of [anchor.current ?? head.get(), ...to]) {
      if (from != null && Math.abs(t - from) <= near) continue
      if (Math.abs(ms - t) <= near && (best == null || Math.abs(ms - t) < Math.abs(ms - best))) best = t
    }
    return best
  }

  const grab = (
    e: React.PointerEvent<HTMLElement>,
    cue: Cue,
    edge: 'in' | 'out' | 'move',
    floor: number,
    ceiling: number,
  ) => {
    const block = e.currentTarget.closest<HTMLElement>('.ed-block')
    //: Its voice on the lane below goes with it, written the same way.
    const voice = track.current?.querySelector<HTMLElement>(`.ed-voice-line[data-cue="${CSS.escape(cue.id)}"]`)
    const span = cue.endMs - cue.startMs
    const was = { startMs: cue.startMs, endMs: cue.endMs }
    let next = { id: cue.id, startMs: cue.startMs, endMs: cue.endMs }
    const place = (p: { startMs: number; endMs: number }) => {
      if (block) Object.assign(block.style, placeOf(p.startMs, p.endMs))
      if (voice) {
        voice.style.left = `${pct(p.startMs)}%`
        voice.style.width = `${pct(p.endMs - p.startMs)}%`
      }
    }

    //: The block is moved directly, once a frame. Setting state on every pointer event
    //: re-rendered every cue on the track, which on a long video is hundreds of them.
    follow(e, {
      start: () => setDrag({ ...next, from: was, held: false }),
      move: (by) => {
        if (edge === 'move') {
          // Keeps its length, and stops at the neighbours rather than pushing through them.
          let startMs = cue.startMs + by
          const pull = snap(startMs, [], cue.startMs)
          const push = pull == null ? snap(startMs + span, [], cue.endMs) : null
          if (pull != null) startMs = pull
          else if (push != null) startMs = push - span
          startMs = Math.min(Math.max(startMs, floor), ceiling - span)
          next = { id: cue.id, startMs, endMs: startMs + span }
          const stuck = pull === startMs || (push != null && push === startMs + span)
          tell(startMs, `${formatTimecode(startMs, 1)} – ${formatTimecode(startMs + span, 1)} · ${shift(startMs - cue.startMs)}`, stuck)
        } else if (edge === 'in') {
          const pull = snap(cue.startMs + by, [], cue.startMs)
          const startMs = Math.min(Math.max(pull ?? cue.startMs + by, floor), cue.endMs - 200)
          next = { id: cue.id, startMs, endMs: cue.endMs }
          tell(startMs, `In ${formatTimecode(startMs, 1)} · ${((cue.endMs - startMs) / 1000).toFixed(1)} s long`, pull === startMs)
        } else {
          const pull = snap(cue.endMs + by, [], cue.endMs)
          const endMs = Math.max(Math.min(pull ?? cue.endMs + by, ceiling), cue.startMs + 200)
          next = { id: cue.id, startMs: cue.startMs, endMs }
          tell(endMs, `Out ${formatTimecode(endMs, 1)} · ${((endMs - cue.startMs) / 1000).toFixed(1)} s long`, pull === endMs)
        }
        place(next)
        //: The out edge shows its last frame with the line still up; the rest, the first.
        peek(edge === 'out' ? Math.max(next.startMs, next.endMs - 40) : inside(next.startMs, next.endMs), next)
      },
      cancel: () => {
        place(was)
        setDrag(null)
      },
      done: (going, _at, putBack) => {
        const moved =
          going && (Math.round(next.startMs) !== cue.startMs || Math.round(next.endMs) !== cue.endMs)
        if (going && !moved) putBack?.()
        const end = moved
          ? { startMs: Math.round(next.startMs), endMs: Math.round(next.endMs) }
          : was
        //: The DOM was written behind React's back; put it where the next render says it is.
        place(end)
        setDrag(moved ? { id: cue.id, ...end, from: was, held: true } : null)
        if (moved) onTime(cue.id, end.startMs, end.endMs)
        //: A press that did not move is a click: go to that line, the same as selecting its
        //: row. After a drag, go there too — the point of moving a caption is seeing where it
        //: now lands. Not when it is already the line on screen and nothing changed: the
        //: playhead should stay where the creator left it.
        if (moved || (!going && live !== cue.id)) onSeek(inside(end.startMs, end.endMs))
      },
    })
  }

  /*
   * A readable scale.
   *
   * Without one the track is a strip with some blocks near the left and no way to tell
   * whether that is the first ten seconds or the first two minutes — which for a file whose
   * captions all sit in the opening minute of a three-minute video is the single most useful
   * thing it could say. The step is chosen so there are six to nine labels at any length,
   * from a set of intervals people actually count in.
   */
  const step = TICKS.find((t) => duration / t <= 9) ?? TICKS.at(-1)!
  const marks: number[] = []
  // Stops short of the end: a label is drawn to the right of its tick, so one at the very
  // edge hangs outside the track and scrolls it sideways on a phone.
  for (let mark = 0; mark < duration * 0.93; mark += step) marks.push(mark)

  return (
    <div className="ed2-lanes" ref={lanesRoot}>
      {/* The time over a dragged edge — see `tell`. Outside the scroll, so it can stand above it. */}
      <span className="ed2-drag-time" ref={bubble} hidden aria-hidden="true" />
      {/* The lanes' names, outside the scroll so they stay put while the lanes move. */}
      <div className="ed2-lane-names">
        <span />
        <span>Captions</span>
        {rows.map((r) =>
          r.onLabel ? (
            <button
              key={r.id}
              type="button"
              data-on={r.on || undefined}
              data-off={r.off || undefined}
              //: A switch only where there is something to switch: the made voice.
              aria-pressed={r.off ? undefined : Boolean(r.on)}
              title={r.title}
              onClick={r.onLabel}
            >
              {r.label}
            </button>
          ) : (
            <span key={r.id} data-on={r.on || undefined} data-off={r.off || undefined} title={r.title}>
              {r.label}
            </span>
          ),
        )}
      </div>
      {/* A phone's zoom, in the lanes' corner: − and +, and a long press on − for Fit. */}
      <span className="ed2-tl-zoom" role="group" aria-label="Zoom the timeline">
        <button
          type="button"
          aria-label="Zoom out — hold for the whole video"
          disabled={zoom <= 1}
          onPointerDown={() => {
            fitTimer.current = window.setTimeout(() => {
              fitTimer.current = 0
              zoomTo(1)
            }, 500)
          }}
          onPointerUp={() => {
            if (!fitTimer.current) return
            window.clearTimeout(fitTimer.current)
            fitTimer.current = 0
            zoomTo(zoom / 1.5)
          }}
          onPointerLeave={() => {
            window.clearTimeout(fitTimer.current)
            fitTimer.current = 0
          }}
          onContextMenu={(e) => e.preventDefault()}
          //: From a keyboard, which presses with no pointer at all (`detail` 0): one step out.
          onClick={(e) => {
            if (e.detail === 0) zoomTo(zoom / 1.5)
          }}
        >
          −
        </button>
        <button
          type="button"
          aria-label="Zoom in"
          disabled={zoom >= zoomMax}
          onClick={() => zoomTo(zoom * 1.5)}
        >
          +
        </button>
      </span>
      <div
        className="ed-scroll ed2-scroll"
        ref={scroller}
        onPointerDownCapture={fingerDown}
        onPointerMoveCapture={fingerMove}
        onPointerUpCapture={fingerUp}
        onPointerCancelCapture={fingerUp}
      >
        <div
          className="ed2-track"
          ref={track}
          //: Less the run-out on a phone (`--tl-runout`), drawn after it by the scroller.
          style={{ width: `calc(${zoom * 100}% - var(--tl-runout, 0px))`, ['--lanes' as string]: rows.length }}
          /*
           * Scrubbing, not just seeking.
           *
           * Holding and dragging follows the pointer, including past the ends of the track,
           * because a scrub that stops when your finger leaves the strip is a scrub that fights
           * you. A press on a caption never reaches here — those stop propagation so a block can
           * be dragged — and neither does one on a clip's edge, which trims it.
           */
          onPointerDown={(e) => {
            if (!track.current || !duration) return
            const el = e.currentTarget
            el.setPointerCapture(e.pointerId)

            //: Measured on every move, not once at the press: zoomed in, the view follows the
            //: playhead, and a scrub toward the edge scrolls the track under the finger.
            const to = (x: number) => {
              const box = track.current?.getBoundingClientRect()
              if (box) onSeek(Math.max(0, Math.min(1, (x - box.left) / box.width)) * duration)
            }
            to(e.clientX)

            //: Not while two fingers are down: that is a pinch, and the scrub stops where it was.
            el.onpointermove = (m) => {
              if (!pinching.current) to(m.clientX)
            }
            el.onpointerup = el.onpointercancel = () => {
              el.onpointermove = null
              el.onpointerup = el.onpointercancel = null
            }
          }}
        >
          {/* A readable scale: six to nine labels at any length. */}
          <span className="ed2-ruler" aria-hidden="true">
            {marks.map((at) => (
              <i key={at} style={{ insetInlineStart: `${pct(at)}%` }}>
                {formatPosition(at)}
              </i>
            ))}
          </span>

          <div className="ed2-lane" data-lane="captions">
            {cues.map((cue, i) => {
              const shown = drag?.id === cue.id ? drag : cue
              const floor = cues[i - 1]?.endMs ?? 0
              const ceiling = cues[i + 1]?.startMs ?? duration
              return (
                <div
                  key={cue.id}
                  className="ed-block"
                  data-live={live === cue.id}
                  data-dragging={(drag?.id === cue.id && !drag.held) || undefined}
                  style={placeOf(shown.startMs, shown.endMs)}
                  title={cue.text}
                  onPointerDown={(e) => grab(e, cue, 'move', floor, ceiling)}
                >
                  <i
                    className="ed-edge"
                    data-side="in"
                    onPointerDown={(e) => grab(e, cue, 'in', floor, ceiling)}
                  />
                  <em>{textOf(cue)}</em>
                  <i
                    className="ed-edge"
                    data-side="out"
                    onPointerDown={(e) => grab(e, cue, 'out', floor, ceiling)}
                  />
                </div>
              )
            })}
          </div>
          <LaneDrag.Provider value={{ follow, snap, tell }}>
            {rows.map((r) => (
              <div key={r.id} className="ed2-lane" data-lane={r.id}>
                {r.node}
              </div>
            ))}
          </LaneDrag.Provider>

          {/* Where the playhead was when a drag began: what its edges snap to. See `anchor`. */}
          <span className="ed2-snap-mark" ref={snapMark} hidden aria-hidden="true" />
          <TimelinePlayhead head={head} duration={duration} pct={pct} line={playhead} />
        </div>
      </div>
    </div>
  )
}

/**
 * The edit's clips, as the timeline's video lane: one block per clip, at its place in the
 * finished video. Press one to choose it — the toolbar's Cut, Duplicate and moves act on it —
 * and drag either edge to trim it. Split, cut, duplicate and add live in the toolbar above.
 */
export function ClipLane({
  sequence,
  chosen,
  onChoose,
  onSeek,
  onChange,
}: {
  sequence: SequenceOut
  /** The clip the toolbar acts on. */
  chosen: string | null
  onChoose: (id: string) => void
  onSeek: (ms: number) => void
  onChange: (clips: ClipIn[]) => void
}) {
  const track = useRef<HTMLDivElement>(null)
  const [draft, setDraft] = useState<ClipIn[] | null>(null)
  //: A trim stays drawn as dropped until the saved list arrives; any new list replaces it.
  useEffect(() => setDraft(null), [sequence.clips])
  //: The lane's size, for how many frames fit along each clip and how tall they are.
  const [lane, setLane] = useState({ w: 0, h: 0 })
  useEffect(() => {
    const el = track.current
    if (!el) return
    const seen = new ResizeObserver(([entry]) => {
      const r = entry!.contentRect
      setLane((was) => (was.w === r.width && was.h === r.height ? was : { w: r.width, h: r.height }))
    })
    seen.observe(el)
    return () => seen.disconnect()
  }, [])
  const clips: ClipIn[] = draft ?? sequence.clips
  const shown = placedOf(clips)
  const total = shown.reduce((n, c) => n + c.out_ms - c.in_ms, 0) || 1
  const lengthOf = (asset: string) =>
    sequence.videos.find((v) => v.asset_id === asset)?.duration_ms ?? Number.MAX_SAFE_INTEGER

  const trim = (id: string, side: 'in' | 'out') => (e: React.PointerEvent<HTMLElement>) => {
    const bar = track.current
    if (!bar || e.button !== 0) return
    e.stopPropagation()
    onChoose(id)
    const el = e.currentTarget
    el.setPointerCapture(e.pointerId)
    const msPerPx = total / bar.getBoundingClientRect().width
    const from = e.clientX
    const start = clips.map((c) => ({ ...c }))
    const i = start.findIndex((c) => c.id === id)
    const c0 = start[i]!
    let next = start
    let raf = 0
    //: Redrawn once a frame rather than once per pointer event. Not a transform like the
    //: other drags: the lane is scaled to the total length, so a trim resizes every clip.
    el.onpointermove = (m) => {
      const by = (m.clientX - from) * msPerPx
      const c =
        side === 'in'
          ? { ...c0, in_ms: Math.round(clamp(c0.in_ms + by, 0, c0.out_ms - 100)) }
          : {
              ...c0,
              out_ms: Math.round(clamp(c0.out_ms + by, c0.in_ms + 100, lengthOf(c0.asset_id))),
            }
      next = start.map((x, k) => (k === i ? c : x))
      if (raf) return
      raf = requestAnimationFrame(() => {
        raf = 0
        setDraft(next)
      })
    }
    el.onpointerup = el.onpointercancel = () => {
      el.onpointermove = null
      el.onpointerup = el.onpointercancel = null
      cancelAnimationFrame(raf)
      const changed = next[i]!.in_ms !== c0.in_ms || next[i]!.out_ms !== c0.out_ms
      //: Kept on screen until the saved list replaces it, so the clip does not snap back.
      setDraft(changed ? next : null)
      if (!changed) return
      onChange(next)
      //: Show the new cut: the first frame kept, or the last — once the new list has drawn.
      const p = placedOf(next)[i]!
      window.setTimeout(() => onSeek(side === 'in' ? p.at : p.at + (p.out_ms - p.in_ms) - 120), 60)
    }
  }

  return (
    <div className="ed2-clips" ref={track}>
      {shown.map((c, i) => (
        <div
          key={c.id}
          className="ed2-clip"
          data-chosen={c.id === chosen || undefined}
          data-upload={sequence.videos.findIndex((v) => v.asset_id === c.asset_id) % 4}
          style={{
            left: `${(c.at / total) * 100}%`,
            width: `${((c.out_ms - c.in_ms) / total) * 100}%`,
          }}
          onPointerDown={() => onChoose(c.id)}
          title={`Clip ${i + 1}: ${formatPosition(c.in_ms, true)} – ${formatPosition(c.out_ms, true)} of its video`}
        >
          <Filmstrip
            video={sequence.videos.find((v) => v.asset_id === c.asset_id)}
            inMs={c.in_ms}
            outMs={c.out_ms}
            width={((c.out_ms - c.in_ms) / total) * lane.w}
            height={lane.h}
          />
          <i className="ed-clip-edge" data-side="in" onPointerDown={trim(c.id, 'in')} />
          <i className="ed-clip-edge" data-side="out" onPointerDown={trim(c.id, 'out')} />
        </div>
      ))}
    </div>
  )
}

/**
 * A clip's own frames, tiled along it: each tile is the frame from the moment under it, taken
 * from the video's filmstrip (`GET /assets/{id}/strip`) — one small image per video, so the
 * lane shows the footage and a trimmed clip shows the frames it kept.
 */
function Filmstrip({
  video,
  inMs,
  outMs,
  width,
  height,
}: {
  video: VideoOut | undefined
  inMs: number
  outMs: number
  /** The clip's width on screen, in pixels. */
  width: number
  height: number
}) {
  if (!video || width < 2 || height < 2) return null
  //: About a frame every two seconds of the video, within the strip's limits.
  const frames = Math.min(120, Math.max(8, Math.round(video.duration_ms / 2000)))
  const aspect = video.width && video.height ? video.width / video.height : 16 / 9
  const tileW = Math.max(8, height * aspect)
  const count = Math.min(200, Math.ceil(width / tileW))
  const span = Math.max(1, outMs - inMs)
  const url = `${API_BASE}/assets/${video.asset_id}/strip?frames=${frames}`
  return (
    <span className="ed2-film" aria-hidden="true">
      {Array.from({ length: count }, (_, k) => {
        //: The moment under the middle of this tile, and the strip's frame nearest it.
        const t = inMs + (((k + 0.5) * tileW) / width) * span
        const frame = Math.min(frames - 1, Math.max(0, Math.floor((t / video.duration_ms) * frames)))
        return (
          <span
            key={k}
            style={{
              left: k * tileW,
              width: tileW,
              backgroundImage: `url(${url})`,
              backgroundSize: `${frames * tileW}px ${height}px`,
              backgroundPosition: `${-frame * tileW}px 0`,
            }}
          />
        )
      })}
    </span>
  )
}

/** The shortest the music bar is trimmed to. */
const MUSIC_MIN_MS = 500

/** Where the music sits on the timeline — what dragging its bar changes. */
export type MusicPlacement = { start_ms: number; in_ms: number; end_ms: number | null }
export const placementOf = (m: DubMusic): MusicPlacement => ({
  start_ms: m.start_ms ?? 0,
  in_ms: m.in_ms ?? 0,
  end_ms: m.end_ms ?? null,
})

/** One edit Undo can take back, as things were before it. */
export type Step =
  | { kind: 'cut'; clips: ClipIn[]; texts: [string, string][] }
  | { kind: 'time'; id: string; startMs: number; endMs: number }
  | { kind: 'music'; asset: string; at: MusicPlacement }
/** What Undo takes back, in its tooltip and the command bar. */
export const STEP_NAME: Record<Step['kind'], string> = {
  cut: 'the last cut',
  time: 'moving the line',
  music: 'moving the music',
}

/**
 * The background music as the timeline's music lane: one bar, dragged to move it, its edges
 * to trim it — the left edge into the track, the right where it stops. Each loop's seam is
 * marked. Loudness and the rest are the music panel's.
 */
export function MusicLane({
  music,
  total,
  voiced,
  onSeek,
  onPlace,
}: {
  music: DubMusic
  total: number
  voiced: boolean
  onSeek: (ms: number) => void
  onPlace: (at: MusicPlacement) => void
}) {
  const lanes = useContext(LaneDrag)
  const span = Math.max(total, 1)
  const placed = musicSpan(music, span)
  /*
   * The bar while it is dragged, and after release until the saved setting comes back — the
   * save is optimistic, but lands a tick later, and the bar flicked back for that tick.
   */
  const [draft, setDraft] = useState<{ start: number; end: number; inMs: number; held: boolean } | null>(
    null,
  )
  useEffect(() => {
    setDraft((d) => (d?.held ? null : d))
  }, [music.start_ms, music.in_ms, music.end_ms])
  useEffect(() => {
    if (!draft?.held) return
    const t = window.setTimeout(() => setDraft(null), 5000)
    return () => window.clearTimeout(t)
  }, [draft])
  const shown = draft ?? placed
  const { length, loop, most } = placed

  /*
   * The track's loudness, so a beat or a drop can be lined up with a moment in the video by
   * eye: a flat green bar said only that there was music. One value every 50ms of the file,
   * between 200 and 4000 of them, decoded once per track (`usePeaks`).
   */
  const link = useMediaLinkState(music.asset_id).link
  const buckets = Math.min(4000, Math.max(200, Math.round(length / 50)))
  const peaks = usePeaks(length > 0 ? (link?.url ?? null) : null, buckets, link?.direct ?? false)
  const wave = useMemo(() => {
    if (!peaks?.length) return null
    //: Mirrored about the middle: the top edge left to right, the bottom back again.
    const top = peaks.map((p, i) => `${i},${(1 - p * 0.92).toFixed(3)}`)
    const bottom = peaks.map((p, i) => `${i},${(1 + p * 0.92).toFixed(3)}`).reverse()
    return { d: `M${top.join('L')}L${bottom.join('L')}Z`, n: peaks.length }
  }, [peaks])

  const grab = (e: React.PointerEvent<HTMLElement>, edge: 'in' | 'out' | 'move') => {
    if (!lanes) return
    const { start, end, inMs } = placed
    const width = end - start
    //: The bar's own ends pull to the video's ends as well as the playhead.
    const ends = [0, span]
    let next = { start, end, inMs }
    lanes.follow(e, {
      start: () => setDraft({ ...next, held: false }),
      move: (by) => {
        if (edge === 'move') {
          let s = start + by
          const pull = lanes.snap(s, ends, start)
          const push = pull == null ? lanes.snap(s + width, ends, end) : null
          if (pull != null) s = pull
          else if (push != null) s = push - width
          //: Past the video's end it is cut there, as the export cuts it: music that runs the
          //: whole video — as it does when added — could not be moved at all.
          s = Math.min(Math.max(0, s), span - MUSIC_MIN_MS)
          next = { start: s, end: Math.min(s + width, span), inMs }
          const stuck = pull === s || (push != null && push === s + width)
          lanes.tell(s, `Comes in at ${formatTimecode(s, 1)} · ${shift(s - start)}`, stuck)
        } else if (edge === 'in') {
          // The left edge trims into the file: the music under the bar stays where it was.
          const pull = lanes.snap(start + by, ends, start)
          const s = Math.min(Math.max(pull ?? start + by, 0, start - inMs), end - MUSIC_MIN_MS)
          const into = inMs + (s - start)
          next = { start: s, end, inMs: loop && length ? into % length : into }
          lanes.tell(s, `Comes in at ${formatTimecode(s, 1)} · ${formatTimecode(next.inMs, 1)} into the track`, pull === s)
        } else {
          const pull = lanes.snap(end + by, ends, end)
          const e2 = Math.max(start + MUSIC_MIN_MS, Math.min(pull ?? end + by, most))
          next = { start, end: e2, inMs }
          lanes.tell(e2, `Stops at ${formatTimecode(e2, 1)}`, pull === e2)
        }
        setDraft({ ...next, held: false })
      },
      cancel: () => setDraft(null),
      done: (moved, atMs) => {
        if (!moved) {
          setDraft(null)
          onSeek(atMs)
          return
        }
        const kept = { start: Math.round(next.start), end: Math.round(next.end), inMs: Math.round(next.inMs) }
        setDraft({ ...kept, held: true })
        onPlace({
          start_ms: kept.start,
          in_ms: kept.inMs,
          //: Run to the end: it follows the video's end if the video's length changes.
          end_ms: kept.end >= span - 1 ? null : kept.end,
        })
      },
    })
  }

  //: Where the file starts over, inside the bar.
  const seams: number[] = []
  if (loop && length > 0) {
    for (let t = shown.start + length - (shown.inMs % length); t < shown.end; t += length) seams.push(t)
  }
  /*
   * The pieces of the file the bar plays, in order: from `inMs` to the file's end, then the
   * whole file again for each loop, the last cut where the bar stops. The waveform is drawn
   * once for the whole file and each piece shows its own stretch of it, so trimming the left
   * edge slides the shape along under the bar — the beat stays where it is in the video.
   */
  const pieces: { at: number; from: number; to: number }[] = []
  if (length > 0) {
    let at = shown.start
    let from = shown.inMs % length
    while (at < shown.end - 1 && pieces.length < 500) {
      const run = Math.min(length - from, shown.end - at)
      pieces.push({ at, from, to: from + run })
      at += run
      from = 0
      if (!loop) break
    }
  }
  const pct = (ms: number) => (ms / span) * 100
  const barMs = Math.max(1, shown.end - shown.start)
  return (
    <div
      className="ed2-music"
      data-dragging={(draft && !draft.held) || undefined}
      style={{ left: `${pct(shown.start)}%`, width: `${pct(shown.end - shown.start)}%` }}
      title={`${music.name || 'Music'} — drag to move, drag an edge to trim`}
      onPointerDown={(e) => grab(e, 'move')}
    >
      {wave
        ? pieces.map((p) => (
            <svg
              key={`${p.at}`}
              className="ed2-music-wave"
              style={{ left: `${((p.at - shown.start) / barMs) * 100}%`, width: `${((p.to - p.from) / barMs) * 100}%` }}
              viewBox={`${(p.from / length) * wave.n} 0 ${Math.max(0.001, ((p.to - p.from) / length) * wave.n)} 2`}
              preserveAspectRatio="none"
              aria-hidden="true"
            >
              <path d={wave.d} />
            </svg>
          ))
        : null}
      <i className="ed-edge" data-side="in" onPointerDown={(e) => grab(e, 'in')} />
      {seams.map((t) => (
        <b key={t} className="ed2-music-seam" style={{ left: `${((t - shown.start) / Math.max(1, shown.end - shown.start)) * 100}%` }} />
      ))}
      <em>
        {music.name}
        {voiced && music.duck !== false ? ' · lowered under the voice' : ''}
      </em>
      <i className="ed-edge" data-side="out" onPointerDown={(e) => grab(e, 'out')} />
    </div>
  )
}

/**
 * The creator's voice-overs as a timeline lane: one block per piece at its moment, dragged to
 * move it, clicked to go to it. Their level and the rest are the Your voice panel's.
 */
export function VoiceOverLane({
  pieces,
  total,
  onSeek,
  onMove,
}: {
  pieces: readonly VoiceOver[]
  total: number
  onSeek: (ms: number) => void
  onMove: (id: string, atMs: number) => void
}) {
  const lanes = useContext(LaneDrag)
  const span = Math.max(total, 1)
  //: The block while it is dragged, and after release until the saved setting comes back.
  const [draft, setDraft] = useState<{ id: string; at: number; held: boolean } | null>(null)
  useEffect(() => {
    setDraft((d) => (d?.held ? null : d))
  }, [pieces])
  const pct = (ms: number) => (ms / span) * 100

  const grab = (e: React.PointerEvent<HTMLElement>, piece: VoiceOver) => {
    if (!lanes) return
    const start = piece.at_ms
    const width = Math.max(1, piece.duration_ms ?? 0)
    let next = start
    lanes.follow(e, {
      start: () => setDraft({ id: piece.id, at: start, held: false }),
      move: (by) => {
        let s = start + by
        const pull = lanes.snap(s, [0, span], start)
        if (pull != null) s = pull
        s = Math.min(Math.max(0, s), Math.max(0, span - Math.min(width, span)))
        next = s
        lanes.tell(s, `Starts at ${formatTimecode(s, 1)} · ${shift(s - start)}`, pull === s)
        setDraft({ id: piece.id, at: s, held: false })
      },
      cancel: () => setDraft(null),
      done: (moved, atMs) => {
        if (!moved) {
          setDraft(null)
          onSeek(atMs)
          return
        }
        const at = Math.round(next)
        setDraft({ id: piece.id, at, held: true })
        onMove(piece.id, at)
      },
    })
  }

  return (
    <>
      {pieces.map((p) => {
        const at = draft?.id === p.id ? draft.at : p.at_ms
        const length = Math.max(1, p.duration_ms ?? 0)
        //: A frozen piece takes no time of the video as laid out — the video waits for it —
        //: so it is a marker at its moment, not a bar over what follows.
        const width = p.freeze ? Math.min(pct(span) - pct(at), 1.2) : pct(Math.min(length, span - at))
        return (
          <div
            key={p.id}
            className="ed2-music ed2-voiceover"
            data-frozen={p.freeze || undefined}
            data-dragging={(draft?.id === p.id && !draft.held) || undefined}
            style={{ left: `${pct(at)}%`, width: `${width}%` }}
            title={`Your voice at ${formatTimecode(at, 1)}${p.freeze ? ', the picture frozen while it plays' : ''} — drag to move`}
            onPointerDown={(e) => grab(e, p)}
          >
            <em>{`${p.freeze ? '⏸ ' : ''}${(length / 1000).toFixed(1)}s`}</em>
          </div>
        )
      })}
    </>
  )
}

//: The shortest a sticker's window is dragged to: shorter, it is a flash nobody reads.
const STICKER_MIN_MS = 300

/**
 * The stickers, one bar each on their own lane: dragged to move one, by an edge to change when
 * it comes or goes, tapped to choose it. As the music bar, on the timeline's own drag (`LaneDrag`).
 */
export function StickerLane({
  stickers,
  nameOf,
  total,
  chosen,
  onChoose,
  onSeek,
  onTime,
}: {
  stickers: StickerLayerIn[]
  nameOf: (l: StickerLayerIn) => string
  total: number
  chosen: string | null
  onChoose: (id: string) => void
  onSeek: (ms: number) => void
  onTime: (id: string, start: number, end: number | null) => void
}) {
  const { row, rows } = laneRows(stickers, total)
  return (
    <>
      {stickers.map((l) => (
        <StickerBar
          key={l.id}
          layer={l}
          name={nameOf(l)}
          total={total}
          row={row.get(l.id) ?? 0}
          rows={rows}
          chosen={chosen === l.id}
          onChoose={() => onChoose(l.id)}
          onSeek={onSeek}
          onTime={(start, end) => onTime(l.id, start, end)}
        />
      ))}
    </>
  )
}

function StickerBar({
  layer,
  name,
  total,
  row,
  rows,
  chosen,
  onChoose,
  onSeek,
  onTime,
}: {
  layer: StickerLayerIn
  name: string
  total: number
  /** Its row of the lane (`laneRows`), of `rows`. */
  row: number
  rows: number
  chosen: boolean
  onChoose: () => void
  onSeek: (ms: number) => void
  onTime: (start: number, end: number | null) => void
}) {
  const lanes = useContext(LaneDrag)
  const span = Math.max(total, 1)
  const start = Math.min(layer.start_ms ?? 0, span)
  const end = Math.min(layer.end_ms ?? span, span)
  //: As the music bar's: shown where it is dragged, then held until the save comes back.
  const [draft, setDraft] = useState<{ start: number; end: number; held: boolean } | null>(null)
  useEffect(() => {
    setDraft((d) => (d?.held ? null : d))
  }, [layer.start_ms, layer.end_ms])
  const shown = draft ?? { start, end }

  const grab = (e: React.PointerEvent<HTMLElement>, edge: 'in' | 'out' | 'move') => {
    if (!lanes) return
    const width = end - start
    const ends = [0, span]
    let next = { start, end }
    lanes.follow(e, {
      start: () => setDraft({ ...next, held: false }),
      move: (by) => {
        if (edge === 'move') {
          let s = start + by
          const pull = lanes.snap(s, ends, start)
          const push = pull == null ? lanes.snap(s + width, ends, end) : null
          if (pull != null) s = pull
          else if (push != null) s = push - width
          s = clamp(s, 0, span - width)
          next = { start: s, end: s + width }
          lanes.tell(s, `${formatTimecode(s, 1)} – ${formatTimecode(s + width, 1)} · ${shift(s - start)}`, pull === s)
        } else if (edge === 'in') {
          const pull = lanes.snap(start + by, ends, start)
          const s = clamp(pull ?? start + by, 0, end - STICKER_MIN_MS)
          next = { start: s, end }
          lanes.tell(s, `Comes in at ${formatTimecode(s, 1)}`, pull === s)
        } else {
          const pull = lanes.snap(end + by, ends, end)
          const e2 = clamp(pull ?? end + by, start + STICKER_MIN_MS, span)
          next = { start, end: e2 }
          lanes.tell(e2, `Goes at ${formatTimecode(e2, 1)}`, pull === e2)
        }
        setDraft({ ...next, held: false })
      },
      cancel: () => setDraft(null),
      done: (moved, atMs) => {
        onChoose()
        if (!moved) {
          setDraft(null)
          onSeek(atMs)
          return
        }
        const kept = { start: Math.round(next.start), end: Math.round(next.end) }
        setDraft({ ...kept, held: true })
        //: Dragged to the end, it stays to the end — as "Whole video" leaves it.
        onTime(kept.start, kept.end >= span - 1 ? null : kept.end)
      },
    })
  }

  const pct = (ms: number) => (ms / span) * 100
  return (
    <div
      className="ed2-sticker"
      data-chosen={chosen}
      data-dragging={(draft && !draft.held) || undefined}
      style={{
        left: `${pct(shown.start)}%`,
        width: `${pct(shown.end - shown.start)}%`,
        top: `calc(3px + (100% - 6px) * ${row / rows})`,
        height: `calc((100% - 6px) / ${rows} - ${rows > 1 ? 1 : 0}px)`,
      }}
      title={`${name} — drag to move, drag an edge to change when it shows`}
      onPointerDown={(e) => grab(e, 'move')}
    >
      <i className="ed-edge" data-side="in" onPointerDown={(e) => grab(e, 'in')} />
      <em>{name}</em>
      <i className="ed-edge" data-side="out" onPointerDown={(e) => grab(e, 'out')} />
    </div>
  )
}

