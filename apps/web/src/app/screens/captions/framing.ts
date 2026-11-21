/**
 * Framing: where the footage sits in the shape being previewed.
 *
 * The frame is the export, and the picture inside it is moved by dragging it and magnified by
 * scrolling — but always a fill: it can be moved and zoomed, never shrunk to leave bars. Kept
 * per shape, because the crop that puts a face in a 9:16 frame has nothing to say about the
 * 16:9 one.
 *
 * Where a framing starts and what each of the Background panel's controls does are pure
 * functions, tested without a browser; `useFraming` holds the framing under the hand and saves
 * it, and `useBackdrop` draws the blurred background.
 */
import { type RefObject, useCallback, useEffect, useRef, useState } from 'react'

import { type Framing, FITTED, MAX_ZOOM, clamp, fillZoom, framed } from './model'
import type { FramingControls } from './panels'

/**
 * The framing a shape starts from: as saved, over the fitted default. A narration's pictures
 * cover the frame until the creator frames them — what the export does too, for a shape never
 * framed — so its starting point is fill, not fit.
 */
export const startingFraming = (
  saved: Partial<Framing> | undefined,
  narrating: boolean,
  filled: number,
): Framing => ({
  ...FITTED,
  ...(narrating && !saved ? { zoom: filled } : {}),
  ...saved,
})

/**
 * The Background panel's controls for `frame`, each handing the framing it asks for to `set`.
 *
 * Fit is the whole picture, Fill just covers the frame, and both put it back in the middle.
 * Choosing a background leaves the zoom alone.
 */
export function controlsFor(frame: Framing, filled: number, set: (next: Framing) => void): FramingControls {
  //: The background colour as it renders: a project saved with "black" is the colour black.
  const colour = frame.background === 'black' ? '#000000' : frame.color
  const isFill = Math.abs(frame.zoom - filled) < 0.01
  return {
    fit: frame.zoom === 1,
    fill: isFill,
    covered: isFill || frame.zoom > filled,
    //: Black was a third choice once; it is the colour black, which it still is.
    background: frame.background === 'blur' ? 'blur' : 'color',
    colour,
    blur: frame.blur,
    zoom: frame.zoom,
    flip: frame.flip,
    onFlip: (flip) => set({ ...frame, flip }),
    onFit: () => set({ ...frame, zoom: 1, x: 0.5, y: 0.5 }),
    onFill: () => set({ ...frame, zoom: filled, x: 0.5, y: 0.5 }),
    onBackground: (b) =>
      set(b === 'blur' ? { ...frame, background: 'blur' } : { ...frame, background: 'color', color: colour }),
    onColour: (color) => set({ ...frame, background: 'color', color }),
    onBlur: (blur) => set({ ...frame, background: 'blur', blur }),
    onZoom: (zoom) => set({ ...frame, zoom }),
  }
}

//: How long the hand must rest before a framing from the panel or a scroll is saved.
const SETTLE_MS = 350

/**
 * The framing of the shape on screen: as saved, or as the hand has it now.
 *
 * `moving` is the position under the hand. It outlives the release until the saved value
 * catches up, so the picture never jumps back for the length of a round trip.
 *
 * `framable` is whether there is a picture whose own shape (`natural`) is known; `ratio` is
 * the frame's. The picture is moved and zoomed only while `now` is set — the screen sets it
 * while the Background panel is in view — and a scroll zooms the framing only while the
 * preview is not magnified (`viewNow`).
 */
export function useFraming({
  natural,
  ratio,
  shape,
  narrating,
  saved,
  setFraming,
  framable,
  viewNow,
}: {
  natural: number | null
  ratio: number
  shape: string
  narrating: boolean
  saved: Partial<Framing> | undefined
  setFraming: (shape: string, framing: Framing) => void
  framable: boolean
  viewNow: RefObject<number>
}) {
  const filled = natural ? fillZoom(natural, ratio) : 1
  const stored = startingFraming(saved, narrating, filled)
  const storedKey = JSON.stringify([shape, stored])
  const [moving, setMoving] = useState<Framing | null>(null)
  useEffect(() => setMoving(null), [storedKey])
  const frame = moving ?? stored
  const box = framable && natural ? framed(natural, ratio, frame) : null

  /*
   * Whether the picture can be moved and zoomed: only while its Background panel is in view.
   * Any time, a scroll that passed over the video — a trackpad nudge on the way to the panel
   * beside it — zoomed the export, and a click on the picture moved it, saved either way
   * with nothing to show for it: a 16:9 video exported 6% zoomed into a corner of itself.
   */
  const now = useRef(false)

  //: Read through refs by the listeners below, which are bound once rather than per render.
  const latest = useRef(frame)
  latest.current = frame
  const save = useRef(setFraming)
  save.current = setFraming
  const shapeNow = useRef(shape)
  shapeNow.current = shape
  const settle = useRef<number | undefined>(undefined)

  /** Show a framing now, and save it once the hand has stopped moving. */
  const nudge = useCallback((next: Framing) => {
    setMoving(next)
    window.clearTimeout(settle.current)
    const aspect = shapeNow.current
    settle.current = window.setTimeout(() => save.current(aspect, next), SETTLE_MS)
  }, [])
  useEffect(() => () => window.clearTimeout(settle.current), [])

  //: How the picture sits in this shape and what fills around it — the Background panel's
  //: controls. Absent until there is a picture whose own shape is known.
  const controls: FramingControls | null = framable ? controlsFor(frame, filled, nudge) : null

  /**
   * Drag the picture. It follows the hand: moving right moves it right — along the room left
   * beside it when it is fitted, and across the part hanging outside when it is filled.
   */
  const grab = (e: React.PointerEvent<HTMLElement>) => {
    if (!box || e.button !== 0 || !now.current) return
    const el = e.currentTarget
    const rect = (el.parentElement ?? el).getBoundingClientRect()
    const from = { x: e.clientX, y: e.clientY, f: frame }
    //: Pixels of travel per unit of x/y. Nothing to move along an axis the picture exactly
    //: spans — a fitted 16:9 picture in a 9:16 frame only travels up and down.
    const spanX = (1 - box.w) * rect.width
    const spanY = (1 - box.h) * rect.height
    el.setPointerCapture(e.pointerId)
    let last = from.f
    //: A press is a click until the hand has gone a few pixels, as on the timeline: a click on
    //: the picture moved it by the pixel the hand shook, and saved that.
    const slop = e.pointerType === 'mouse' ? 3 : 8
    let going = false
    //: Shown once a frame, as the timeline's drags are: a pointer can move 120 times a second
    //: or more, and each move re-rendered the whole editor.
    let shown = 0
    el.onpointermove = (m) => {
      if (!going) {
        if (Math.hypot(m.clientX - from.x, m.clientY - from.y) < slop) return
        going = true
      }
      last = {
        ...from.f,
        x: Math.abs(spanX) > 0.5 ? clamp(from.f.x + (m.clientX - from.x) / spanX, 0, 1) : from.f.x,
        y: Math.abs(spanY) > 0.5 ? clamp(from.f.y + (m.clientY - from.y) / spanY, 0, 1) : from.f.y,
      }
      if (!shown)
        shown = requestAnimationFrame(() => {
          shown = 0
          setMoving(last)
        })
    }
    const done = () => {
      el.onpointermove = null
      el.onpointerup = null
      el.onpointercancel = null
      cancelAnimationFrame(shown)
      if (last !== from.f) {
        setMoving(last)
        save.current(shapeNow.current, last)
      }
    }
    el.onpointerup = done
    el.onpointercancel = done
  }

  //: Scroll over the picture adjusts the framing zoom — at 100% view, with the Background
  //: panel in view. Once the view is zoomed in, plain scrolling pans around it instead, and
  //: Ctrl/⌘ + scroll belongs to the view. Bound by hand because React's wheel listener is
  //: passive.
  const stage = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = stage.current
    if (!el || !framable) return
    const onWheel = (e: WheelEvent) => {
      //: Over the picture itself — the footage, or a narration's still or clip.
      if (!(e.target instanceof HTMLElement) || !e.target.closest('[data-framed]')) return
      if (!now.current || e.ctrlKey || e.metaKey || viewNow.current > 1) return
      e.preventDefault()
      const f = latest.current
      nudge({ ...f, zoom: clamp(f.zoom * Math.exp(-e.deltaY * 0.0015), 1, MAX_ZOOM) })
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [framable, nudge, viewNow])

  return { frame, moving, box, filled, controls, grab, stage, now }
}

/**
 * The blurred backdrop, drawn from the playing picture so it moves with it. Drawn small and
 * stretched, which is what the export does too (`ffmpeg.place`) — a blur at an eighth of the
 * size is the same picture at a fraction of the cost.
 *
 * `source` gives the element to draw from — the footage, or a narration's clip or still — and
 * `sourceKey` changes whenever that element does.
 */
export function useBackdrop({
  on,
  frame,
  natural,
  ratio,
  source,
  sourceKey,
}: {
  on: boolean
  frame: Framing
  natural: number | null
  ratio: number
  source: () => HTMLVideoElement | HTMLImageElement | null
  sourceKey: string
}) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const blurring = on && frame.background === 'blur'
  //: The chosen strength, scaled as the export scales its sigma: 40 is the blur there was.
  const backdropBlur = (2 * frame.blur) / 40
  const sourceNow = useRef(source)
  sourceNow.current = source
  useEffect(() => {
    const c = canvas.current
    const el = sourceNow.current()
    if (!blurring || !c || !el || !natural) return
    const ctx = c.getContext('2d')
    if (!ctx) return
    c.height = 48
    c.width = Math.max(2, Math.round(48 * ratio))
    const draw = () => {
      if (!(el instanceof HTMLVideoElement) || el.readyState >= 2) {
        //: Cover, centred — the backdrop is never letterboxed itself.
        const scale = Math.max(c.width / natural, c.height / 1)
        const w = natural * scale
        const h = scale
        ctx.filter = `blur(${backdropBlur.toFixed(2)}px) brightness(0.88)`
        ctx.drawImage(el, (c.width - w) / 2, (c.height - h) / 2, w, h)
      }
    }
    //: A still is drawn once, when it has loaded.
    if (!(el instanceof HTMLVideoElement)) {
      draw()
      el.addEventListener('load', draw)
      return () => el.removeEventListener('load', draw)
    }
    //: Footage every frame only while it plays — the blur filter is not cheap, and it used to run
    //: every frame with the video paused, redrawing the same picture. Once more on each seek,
    //: pause and load, so a paused frame is still the one under it.
    let raf = 0
    const run = () => {
      draw()
      raf = requestAnimationFrame(run)
    }
    const start = () => {
      cancelAnimationFrame(raf)
      run()
    }
    const stop = () => {
      cancelAnimationFrame(raf)
      draw()
    }
    const events: [string, () => void][] = [
      ['playing', start],
      ['pause', stop],
      ['ended', stop],
      ['seeked', draw],
      ['loadeddata', draw],
    ]
    for (const [name, on] of events) el.addEventListener(name, on)
    if (el.paused) draw()
    else start()
    return () => {
      cancelAnimationFrame(raf)
      for (const [name, on] of events) el.removeEventListener(name, on)
    }
  }, [blurring, backdropBlur, natural, ratio, sourceKey])
  return { canvas, blurring }
}
