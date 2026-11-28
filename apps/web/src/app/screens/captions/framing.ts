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

import {
  BACKDROP_SHARP_BELOW,
  type Framing,
  FITTED,
  MAX_ZOOM,
  bandsOf,
  panelFill,
  panelShows,
  cardIn,
  clamp,
  coverIn,
  fillZoom,
  framedIn,
} from './model'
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
    background: frame.background === 'blur' || frame.background === 'image' ? frame.background : 'color',
    backgroundImage: frame.background_image,
    colour,
    blur: frame.blur,
    dim: frame.dim,
    glow: frame.glow,
    border: frame.border,
    borderColor: frame.border_color,
    zoom: frame.zoom,
    flip: frame.flip,
    onFlip: (flip) => set({ ...frame, flip }),
    onFit: () => set({ ...frame, zoom: 1, x: 0.5, y: 0.5 }),
    onFill: () => set({ ...frame, zoom: filled, x: 0.5, y: 0.5 }),
    onBackground: (b) =>
      set(
        b === 'blur' || b === 'image' ? { ...frame, background: b } : { ...frame, background: 'color', color: colour },
      ),
    //: A picture chosen, or taken off — the Image tab stays open to choose another.
    onBackgroundImage: (background_image) => set({ ...frame, background: 'image', background_image }),
    imageStretch: frame.image_stretch,
    onImageStretch: (image_stretch) => set({ ...frame, background: 'image', image_stretch }),
    onColour: (color) => set({ ...frame, background: 'color', color }),
    onBlur: (blur) => set({ ...frame, background: 'blur', blur }),
    onDim: (dim) => set({ ...frame, background: 'blur', dim }),
    onGlow: (glow) => set({ ...frame, glow }),
    onBorder: (border) => set({ ...frame, border }),
    //: Choosing a colour with no border yet gives it one, so the choice shows.
    onBorderColor: (border_color) =>
      set({ ...frame, border_color, border: frame.border || 30 }),
    onZoom: (zoom) => set({ ...frame, zoom }),
    panels: frame.panels,
    panelSize: frame.panel_size,
    topZoom: frame.top_zoom,
    bottomZoom: frame.bottom_zoom,
    onPanels: (panels) => set({ ...frame, panels }),
    onPanelSize: (panel_size) => set({ ...frame, panel_size }),
    onTopZoom: (top_zoom) => set({ ...frame, top_zoom }),
    onBottomZoom: (bottom_zoom) => set({ ...frame, bottom_zoom }),
    topShows: panelShows(frame, 'top'),
    bottomShows: panelShows(frame, 'bottom'),
    //: A new picture starts centred and unzoomed: the last one's crop says nothing about it.
    //: Back to the video, the panel keeps the crop it had.
    onPanelImage: (which, id) =>
      set({
        ...frame,
        [`${which}_image`]: id,
        [`${which}_none`]: false,
        ...(id ? { [`${which}_x`]: 0.5, [`${which}_y`]: 0.5, [`${which}_zoom`]: 1 } : {}),
      }),
    onPanelNone: (which) => set({ ...frame, [`${which}_none`]: true }),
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
  //: Fill is of the band the picture is framed in: the middle one with three panels.
  const filledFor = (f: Partial<Framing>) => (natural ? fillZoom(natural, ratio / bandsOf(f).mid) : 1)
  const stored = startingFraming(saved, narrating, filledFor(saved ?? {}))
  const storedKey = JSON.stringify([shape, stored])
  const [moving, setMoving] = useState<Framing | null>(null)
  useEffect(() => setMoving(null), [storedKey])
  const frame = moving ?? stored
  const filled = filledFor(frame)
  const box = framable && natural ? framedIn(natural, ratio, frame) : null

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
    if (!box) return
    //: Nothing to move along an axis the picture exactly spans — a fitted 16:9 picture in a
    //: 9:16 frame only travels up and down — and up and down only along the middle band with
    //: three panels.
    dragged(e, 1 - box.w, bandsOf(frame).mid - box.h, (f, x, y) => ({ ...f, x, y }), (f) => [f.x, f.y])
  }

  /** Drag a side panel's picture, as the main one is dragged, along what hangs past its band.
   *  `shown` is the shape of what the panel shows: the footage's, or its own picture's. */
  const grabPanel = (which: 'top' | 'bottom', shown: number | null) => (e: React.PointerEvent<HTMLElement>) => {
    if (!shown || !frame.panels) return
    const { side } = bandsOf(frame)
    const c = coverIn(shown, ratio / side, 0.5, 0.5, frame[`${which}_zoom`])
    dragged(
      e,
      1 - c.w,
      (1 - c.h) * side,
      (f, x, y) => ({ ...f, [`${which}_x`]: x, [`${which}_y`]: y }),
      (f) => [f[`${which}_x`], f[`${which}_y`]],
    )
  }

  /**
   * Follow the hand from a press on a picture: `shareX`/`shareY` are how far it travels across
   * the frame, in frame widths and heights, for a whole unit of its x/y; `put` sets them.
   */
  const dragged = (
    e: React.PointerEvent<HTMLElement>,
    shareX: number,
    shareY: number,
    put: (f: Framing, x: number, y: number) => Framing,
    at: (f: Framing) => [number, number],
  ) => {
    if (e.button !== 0 || !now.current) return
    const el = e.currentTarget
    const rect = (el.parentElement ?? el).getBoundingClientRect()
    const from = { x: e.clientX, y: e.clientY, f: frame }
    const [x0, y0] = at(frame)
    //: Pixels of travel per unit of x/y.
    const spanX = shareX * rect.width
    const spanY = shareY * rect.height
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
      last = put(
        from.f,
        Math.abs(spanX) > 0.5 ? clamp(x0 + (m.clientX - from.x) / spanX, 0, 1) : x0,
        Math.abs(spanY) > 0.5 ? clamp(y0 + (m.clientY - from.y) / spanY, 0, 1) : y0,
      )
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
      //: Over the picture itself — the footage, or a narration's still or clip — or over a
      //: side panel, which zooms that panel.
      if (!(e.target instanceof HTMLElement)) return
      const panel = e.target.closest<HTMLElement>('[data-panel]')?.dataset.panel
      if (!panel && !e.target.closest('[data-framed]')) return
      if (!now.current || e.ctrlKey || e.metaKey || viewNow.current > 1) return
      e.preventDefault()
      const f = latest.current
      const by = (z: number) => clamp(z * Math.exp(-e.deltaY * 0.0015), 1, MAX_ZOOM)
      if (panel === 'top') nudge({ ...f, top_zoom: by(f.top_zoom) })
      else if (panel === 'bottom') nudge({ ...f, bottom_zoom: by(f.bottom_zoom) })
      else nudge({ ...f, zoom: by(f.zoom) })
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [framable, nudge, viewNow])

  return { frame, moving, box, filled, controls, grab, grabPanel, stage, now }
}

//: How wide a side panel's canvas is drawn: a preview, not the export.
const PANEL_CANVAS = 480

/**
 * The side panels with three panels, as the export makes them (`ffmpeg._panels`): each band
 * a canvas, covered, zoomed and moved on its own (`coverIn`), by the same moment of the
 * footage or by the picture the creator put there. Laid over the picture, so what of the
 * picture hangs past the middle band is hidden, as the export crops it. The blur regions are
 * not drawn on the footage here; the exports draw them.
 */
export function usePanels(args: PanelArgs) {
  const { side, mid } = bandsOf(args.frame)
  const top = usePanelBand('top', args)
  const bottom = usePanelBand('bottom', args)
  if (!args.frame.panels || args.natural === null) return null
  const style = (at: number) => ({ insetInlineStart: 0, top: `${at * 100}%`, width: '100%', height: `${side * 100}%` })
  return {
    top: { ...top, style: style(0) },
    bottom: { ...bottom, style: style(side + mid) },
  }
}

type PanelArgs = {
  frame: Framing
  natural: number | null
  ratio: number
  source: () => HTMLVideoElement | HTMLImageElement | null
  sourceKey: string
  /** Where an upload is loaded from — the screen's, so this module stays free of the API. */
  urlOf: (assetId: string) => string
}

/** One side panel's canvas, drawn as `usePanels` says; `ratio` is what it shows' own shape. */
function usePanelBand(which: 'top' | 'bottom', { frame, natural, ratio, source, sourceKey, urlOf }: PanelArgs) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const shows = panelShows(frame, which)
  const image = frame.panels && shows === 'picture' ? frame[`${which}_image`] : null
  const empty = shows === 'none' ? panelFill(frame) : null
  //: The creator's picture for this panel, once it has loaded.
  const [picture, setPicture] = useState<HTMLImageElement | null>(null)
  useEffect(() => {
    setPicture(null)
    if (!image) return
    const img = new Image()
    //: In CORS mode with the session, as the browser's export fetches it: one cached copy
    //: fits both, and the canvas stays readable.
    img.crossOrigin = 'use-credentials'
    img.onload = () => setPicture(img)
    img.src = urlOf(image)
    return () => {
      img.onload = null
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the address follows the id
  }, [image])
  const shown = image ? (picture ? picture.naturalWidth / picture.naturalHeight : null) : natural
  const { side } = bandsOf(frame)
  const [x, y, zoom] = [frame[`${which}_x`], frame[`${which}_y`], frame[`${which}_zoom`]]
  const sourceNow = useRef(source)
  sourceNow.current = source
  useEffect(() => {
    const c = canvas.current
    const ctx = c?.getContext('2d')
    if (!frame.panels || !c || !ctx) return
    const band = ratio / side
    c.width = PANEL_CANVAS
    c.height = Math.max(2, Math.round(PANEL_CANVAS / band))
    //: Nothing in it: the background's colour, drawn once.
    if (empty) {
      ctx.fillStyle = empty
      ctx.fillRect(0, 0, c.width, c.height)
      return
    }
    const el = image ? picture : sourceNow.current()
    if (!el || !shown) return
    const draw = () => {
      if (el instanceof HTMLVideoElement && el.readyState < 2) return
      const p = coverIn(shown, band, x, y, zoom)
      const [l, t, w, h] = [p.left * c.width, p.top * c.height, p.w * c.width, p.h * c.height]
      ctx.setTransform(1, 0, 0, 1, 0, 0)
      if (image) {
        //: On black, never mirrored: the creator's own artwork, as the export lays it.
        ctx.fillStyle = '#000000'
        ctx.fillRect(0, 0, c.width, c.height)
      } else if (frame.flip) {
        //: Mirrored about its own middle, as the export draws a mirrored picture.
        ctx.setTransform(-1, 0, 0, 1, 2 * l + w, 0)
      }
      ctx.drawImage(el, l, t, w, h)
    }
    return drawnWith(el, draw)
    //: `natural` too: the canvas is only there once the footage's shape is known, and a
    //: picture from the cache was ready before it — drawn onto no canvas, the panel stayed
    //: blank after a reload.
  }, [frame.panels, frame.flip, empty, image, picture, shown, natural, ratio, side, x, y, zoom, sourceKey])
  //: An empty panel has nothing to drag.
  return { canvas, ratio: empty ? null : shown }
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
  //: Below `BACKDROP_SHARP_BELOW` drawn eight times as large, as the export makes it at full
  //: size (`backdropOf`): a 48-pixel backdrop is soft however little it is blurred.
  const sharp = frame.blur < BACKDROP_SHARP_BELOW
  const tall = sharp ? 384 : 48
  const backdropBlur = frame.blur <= 0 ? 0 : ((2 * frame.blur) / 40) * (tall / 48)
  //: A shift on the server, a scale here — the nearest a canvas filter comes (`worker.ts`).
  const dimmed = Math.max(0, 1 - frame.dim / 100)
  const sourceNow = useRef(source)
  sourceNow.current = source
  useEffect(() => {
    const c = canvas.current
    const el = sourceNow.current()
    if (!blurring || !c || !el || !natural) return
    const ctx = c.getContext('2d')
    if (!ctx) return
    c.height = tall
    c.width = Math.max(2, Math.round(tall * ratio))
    const draw = () => {
      if (!(el instanceof HTMLVideoElement) || el.readyState >= 2) {
        //: Cover, centred — the backdrop is never letterboxed itself.
        const scale = Math.max(c.width / natural, c.height / 1)
        const w = natural * scale
        const h = scale
        ctx.filter = `${backdropBlur > 0 ? `blur(${backdropBlur.toFixed(2)}px) ` : ''}brightness(${dimmed.toFixed(3)})`
        ctx.drawImage(el, (c.width - w) / 2, (c.height - h) / 2, w, h)
      }
    }
    return drawnWith(el, draw)
  }, [blurring, backdropBlur, dimmed, tall, natural, ratio, sourceKey])
  return { canvas, blurring }
}

/**
 * `draw` run whenever the picture it draws from changes, until the returned stop is called.
 *
 * A still is drawn once, when it has loaded. Footage every frame only while it plays — a blur
 * filter is not cheap, and it used to run every frame with the video paused, redrawing the
 * same picture. Once more on each seek, pause and load, so a paused frame is still the one
 * drawn.
 */
function drawnWith(el: HTMLVideoElement | HTMLImageElement, draw: () => void): () => void {
  if (!(el instanceof HTMLVideoElement)) {
    draw()
    el.addEventListener('load', draw)
    return () => el.removeEventListener('load', draw)
  }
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
}

//: How wide the glow's canvas is drawn: a halo is soft, and a small canvas blurs cheaply.
const GLOW_CANVAS = 192

/**
 * The picture as a card in the preview, as the export draws it (`ffmpeg.place`): its glow — the
 * picture drawn blurred on a canvas a little larger than it, behind it — and its border, a
 * plain box of its colour behind it. Both placed as the frame's percentages (`cardIn`).
 */
export function useCard({
  frame,
  box,
  ratio,
  source,
  sourceKey,
}: {
  frame: Framing
  box: { w: number; h: number; left: number; top: number } | null
  ratio: number
  source: () => HTMLVideoElement | HTMLImageElement | null
  sourceKey: string
}) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const card = cardIn(box, ratio, frame)
  const glow = card.glow
  const sourceNow = useRef(source)
  sourceNow.current = source
  //: Only what the drawing depends on — the box moves every drag, the canvas only on a resize.
  const shape = glow ? [glow.w, glow.h, glow.reach, glow.sigma].map((n) => n.toFixed(4)).join() : ''
  useEffect(() => {
    const c = canvas.current
    const el = sourceNow.current()
    if (!glow || !c || !el) return
    const ctx = c.getContext('2d')
    if (!ctx) return
    //: Canvas pixels per unit of the frame's short side.
    const k = GLOW_CANVAS / (glow.w + 2 * glow.reach)
    c.width = GLOW_CANVAS
    c.height = Math.max(2, Math.round((glow.h + 2 * glow.reach) * k))
    const draw = () => {
      if (el instanceof HTMLVideoElement && el.readyState < 2) return
      ctx.clearRect(0, 0, c.width, c.height)
      ctx.filter = `blur(${(glow.sigma * k).toFixed(2)}px)`
      ctx.drawImage(el, glow.reach * k, glow.reach * k, glow.w * k, glow.h * k)
    }
    return drawnWith(el, draw)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `shape` is the glow's own measures
  }, [shape, sourceKey])
  return { canvas, glow, border: card.border }
}
