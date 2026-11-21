/**
 * What is drawn on the picture: the caption as the export will burn it (`CaptionPage`), the
 * text layers and blur regions over it, the safe area, and the frame of the shape being
 * previewed — with the caption styles the renderer uses, so the preview is the export.
 */
import { Fragment, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { type Playhead, usePlayhead } from '../../playhead'
import type {
  BlurIn,
  CaptionLayoutOut,
  StickerLayerIn,
  StickerOut,
  StyleDefaults,
  TextLayerIn,
} from '@lumina/client'
import { API_BASE } from '../../../api/client'
import { clampSize, SIZE_MAX, SIZE_MIN, SIZE_STEPS, shapeOf } from '../../data'
import { NONE } from '../../ColorPick'
import { type Cue, type DraggedLine, clamp, zoomOf } from './model'
import { shownAt } from './rows'
import { clampStickerSize, stickerClock, stickerDrawn } from './stickers'

/** Where TikTok draws its buttons, name and caption over a 9:16 video. Things under these
 *  marks are hidden on the phone, so captions and text belong outside them. */
export function SafeArea() {
  return (
    <div className="ed2-safe" aria-hidden="true">
      <span className="ed2-safe-side">
        <i>Buttons</i>
      </span>
      <span className="ed2-safe-foot">
        <i>Name and caption</i>
      </span>
    </div>
  )
}

/*
 * Where a drag on the timeline is showing the picture — the moment, and the line where it
 * now is — held outside React's state. Set as the screen's clock, it redrew the whole editor
 * twenty times a second: on a 300-line video, a phone dropped to 45 frames a second while a
 * line was dragged. Only the caption on the picture listens (`PeekCaption`); the video is
 * moved directly, and the playhead and the voice lane by the timeline itself.
 */
export type Peek = { at: number; line: DraggedLine } | null
export function peekStore() {
  let now: Peek = null
  const listeners = new Set<() => void>()
  return {
    get: () => now,
    set: (next: Peek) => {
      now = next
      for (const l of listeners) l()
    },
    subscribe: (l: () => void) => {
      listeners.add(l)
      return () => {
        listeners.delete(l)
      }
    },
  }
}

/** The caption on the picture: the screen's own, or during a drag the one at the dragged moment. */
export function PeekCaption({
  store,
  cues,
  live,
  head,
  draw,
}: {
  store: ReturnType<typeof peekStore>
  cues: Cue[]
  live: Cue | null
  head: Playhead
  draw: (cue: Cue | null, at: number) => React.ReactNode
}) {
  const peek = useSyncExternalStore(store.subscribe, store.get)
  //: The one thing on the picture that moves with every frame (a karaoke caption fills as the
  //: line is said), so it follows the playhead itself rather than the whole editor doing so.
  const at = usePlayhead(head)
  if (!peek) return draw(live, at)
  const cue =
    cues.find((c) => {
      const t = c.id === peek.line.id ? peek.line : c
      return peek.at >= t.startMs && peek.at < t.endMs
    }) ?? null
  return draw(cue, peek.at)
}

/** The outlined styles' own thickness, in em of the text's size — `captions.STROKE_WIDTH`. */
export const STROKE_WIDTH = 0.055


/**
 * The caption block on the video, where it will burn in — and draggable.
 *
 * Height was a constant: 16% up from the bottom, which is right for a talking head and wrong
 * the moment the subject is standing in the lower third or the footage has its own titles
 * there. Whether a caption is in the way is a fact about *this* video, so it is answered by
 * dragging it on this video rather than by a preset.
 *
 * Pointer events rather than mouse: this has to work on the phone the brief says people are
 * editing on. Capture keeps the drag alive when the pointer leaves the small target, and the
 * position is only written on release — one save per drag rather than one per frame.
 */
/**
 * The blur regions on the preview, laid over the picture exactly where the video is drawn.
 *
 * In picture coordinates, because that is where the renderer blurs: a region moves with the
 * picture when it is zoomed or panned, as the blur in the export does — and when it is
 * mirrored, the layer is mirrored with it, so a region stays on what it covers.
 */
export function BlurArea({
  box,
  flip = false,
  regions,
  chosen,
  onPick,
  onChange,
}: {
  box: { w: number; h: number; left: number; top: number }
  /** The picture is mirrored (`Framing.flip`). */
  flip?: boolean
  regions: BlurIn[]
  chosen: string | null
  onPick: (id: string) => void
  onChange: (id: string, patch: Partial<BlurIn>) => void
}) {
  const area = useRef<HTMLDivElement>(null)
  const [px, setPx] = useState({ w: 0, h: 0 })
  useEffect(() => {
    const el = area.current
    if (!el) return
    //: The observer's own size, not `clientWidth`: reading layout forces it, and on a long
    //: project every forced layout is the whole editor's.
    setPx({ w: el.clientWidth, h: el.clientHeight })
    const watch = new ResizeObserver(([entry]) => {
      if (entry) setPx({ w: entry.contentRect.width, h: entry.contentRect.height })
    })
    watch.observe(el)
    return () => watch.disconnect()
  }, [])

  return (
    <div
      ref={area}
      className="ed-blurs"
      style={{
        width: `${box.w * 100}%`,
        height: `${box.h * 100}%`,
        left: `${box.left * 100}%`,
        top: `${box.top * 100}%`,
        ...(flip ? { transform: 'scaleX(-1)' } : {}),
      }}
    >
      {regions.map((r) => (
        <BlurBox
          key={r.id}
          region={r}
          px={px}
          flip={flip}
          chosen={chosen === r.id}
          onPick={() => onPick(r.id)}
          onChange={(patch) => onChange(r.id, patch)}
        />
      ))}
    </div>
  )
}

type Edge = 'move' | 'nw' | 'ne' | 'sw' | 'se'

/**
 * One blur region: drag it to move, drag a corner to resize. Its blur and its corner radius
 * are in pixels of the picture as drawn, from the same rules as the renderer's — a share of
 * the picture's short side — so the strength looks the same here as in the export.
 */
function BlurBox({
  region,
  px,
  flip,
  chosen,
  onPick,
  onChange,
}: {
  region: BlurIn
  px: { w: number; h: number }
  /** Drawn mirrored: a hand moving right moves toward the picture's left. */
  flip: boolean
  chosen: boolean
  onPick: () => void
  onChange: (patch: Partial<BlurIn>) => void
}) {
  const [live, setLive] = useState<Pick<BlurIn, 'x' | 'y' | 'w' | 'h'> | null>(null)
  const [moving, setMoving] = useState(false)
  const self = useRef<HTMLDivElement>(null)
  const r = live ?? region
  const MIN = 0.02
  //: A move is a transform until release; once `left`/`top` hold the new spot, drop it in
  //: the same frame so the box does not move twice.
  useLayoutEffect(() => {
    if (!moving && self.current) self.current.style.transform = ''
  }, [region.x, region.y, moving])

  const grab = (edge: Edge) => (e: React.PointerEvent<HTMLElement>) => {
    if (e.button !== 0 || !px.w || !px.h) return
    e.stopPropagation()
    onPick()
    const el = e.currentTarget
    const box = self.current
    el.setPointerCapture(e.pointerId)
    const from = { cx: e.clientX, cy: e.clientY, x: region.x, y: region.y, w: region.w, h: region.h }
    let last = { x: from.x, y: from.y, w: from.w, h: from.h }
    let raf = 0
    if (edge === 'move') setMoving(true)
    //: Written once a frame, not once per pointer event. A move is a transform — no layout,
    //: no re-render. A resize has to change the size (scaling would scale the blur and the
    //: corners with it), but an empty box is cheap to lay out.
    const paint = () => {
      raf = 0
      if (edge === 'move' && box) {
        box.style.transform = `translate(${(last.x - from.x) * px.w}px, ${(last.y - from.y) * px.h}px)`
      } else {
        setLive(last)
      }
    }
    //: The hand in the screen's pixels, the area's size in its own (`zoomOf`).
    const z = zoomOf(el)
    el.onpointermove = (m) => {
      const dx = ((flip ? -1 : 1) * (m.clientX - from.cx)) / (px.w * z)
      const dy = (m.clientY - from.cy) / (px.h * z)
      let { x, y, w, h } = from
      if (edge === 'move') {
        x = clamp(from.x + dx, 0, 1 - w)
        y = clamp(from.y + dy, 0, 1 - h)
      } else {
        if (edge === 'nw' || edge === 'sw') {
          x = clamp(from.x + dx, 0, from.x + from.w - MIN)
          w = from.x + from.w - x
        } else {
          w = clamp(from.w + dx, MIN, 1 - from.x)
        }
        if (edge === 'nw' || edge === 'ne') {
          y = clamp(from.y + dy, 0, from.y + from.h - MIN)
          h = from.y + from.h - y
        } else {
          h = clamp(from.h + dy, MIN, 1 - from.y)
        }
      }
      last = { x, y, w, h }
      if (!raf) raf = requestAnimationFrame(paint)
    }
    const done = () => {
      el.onpointermove = null
      el.onpointerup = null
      el.onpointercancel = null
      cancelAnimationFrame(raf)
      if (last.x !== from.x || last.y !== from.y || last.w !== from.w || last.h !== from.h) {
        onChange(last)
      }
      setLive(null)
      setMoving(false)
    }
    el.onpointerup = done
    el.onpointercancel = done
  }

  const short = Math.min(px.w, px.h)
  //: `ffmpeg.BLUR_REACH` — the renderer scales its own blur to look like this one.
  const blur = ((region.strength ?? 40) / 100) * 0.06 * short
  const boxW = r.w * px.w
  const boxH = r.h * px.h
  const radius =
    region.shape === 'ellipse' ? '50%' : region.shape === 'rounded' ? `${Math.min(boxW, boxH) * 0.25}px` : '0'

  return (
    <div
      ref={self}
      className="ed-blur-box"
      data-chosen={chosen}
      style={{
        left: `${r.x * 100}%`,
        top: `${r.y * 100}%`,
        width: `${r.w * 100}%`,
        height: `${r.h * 100}%`,
        borderRadius: radius,
        backdropFilter: `blur(${blur.toFixed(1)}px)`,
        WebkitBackdropFilter: `blur(${blur.toFixed(1)}px)`,
      }}
      onPointerDown={grab('move')}
    >
      {chosen
        ? (['nw', 'ne', 'sw', 'se'] as const).map((c) => (
            <i key={c} className="ed-blur-h" data-corner={c} onPointerDown={grab(c)} />
          ))
        : null}
    </div>
  )
}

/** A look for text on the video: its id, its name, and the CSS that draws it. */
export type Look = {
  id: string
  name: string
  style: Record<string, string | number>
  /** The preset's own fill, outline, plate and shadow — what the Format rows show. */
  defaults?: StyleDefaults
}

/** A multiplier as a size number: 1× is 12, 1.5× is 18. One decimal where it falls between. */
export function sizeStep(size: number): number {
  return Math.round(size * SIZE_STEPS * 10) / 10
}

/** Every whole size within the range, and the current one if it falls between them. */
export function sizeOptions([min, max]: [number, number], size: number): number[] {
  const out: number[] = []
  for (let n = Math.ceil(min * SIZE_STEPS); n <= Math.floor(max * SIZE_STEPS); n++) out.push(n)
  const now = sizeStep(size)
  if (!out.includes(now)) out.push(now)
  return out.sort((a, b) => a - b)
}

/** `captions.PLATE_OPACITY` and `captions.SHADOW_BLUR`: what a colour alone starts from. */
export const PLATE_OPACITY = 0.8
export const SHADOW_BLUR = 0.25

/** Everything a preset or ↺ puts back to the style's own. */
export const STYLE_DEFAULTS = {
  color: null,
  stroke: null,
  strokeWidth: null,
  background: null,
  backgroundOpacity: null,
  shadow: null,
  shadowBlur: null,
  ring: null,
  ringWidth: null,
  highlight: null,
} as const

/** `captions.RING_WIDTH`: a second outline's reach past the first when only its colour is set. */
export const RING_WIDTH = 0.08

/**
 * `captions._ring_css`, as a React style: the custom properties the second outline's rule
 * reads. Its reach is counted from outside the first outline — the creator's, else the
 * preset's own — so the band the creator sets is the band they see.
 */
export function ringStyle(
  ring: string | null,
  width: number | null,
  stroke: string | null,
  strokeWidth: number | null,
  own: StyleDefaults = {},
): Record<string, string> {
  if (!ring || !/^#[0-9a-fA-F]{6}$/.test(ring)) return {}
  const first =
    stroke === NONE
      ? 0
      : strokeWidth
        ? Math.min(0.4, Math.max(0.02, strokeWidth))
        : (own.stroke_width ?? (stroke ? STROKE_WIDTH : 0))
  const w = width ? Math.min(0.3, Math.max(0.02, width)) : RING_WIDTH
  return { '--ring-d': 'block', '--ring-c': ring, '--ring-w': `${(first + 2 * w).toFixed(3)}em` }
}

/**
 * `captions._plate_css`, as a React style. `base` is the preset's own style and `own` its
 * defaults: where the preset has a plate, only its colour changes and its shape stays — Red
 * tag's brush is redrawn in the colour, the same way the server redraws it.
 */
export function plateStyle(
  hex: string | null,
  opacity: number | null,
  base: Record<string, string | number> = {},
  own: StyleDefaults = {},
): Record<string, string> {
  if (hex === NONE) return { background: 'none', border: '0' }
  if (!hex || !/^#[0-9a-fA-F]{6}$/.test(hex)) return {}
  const a = (opacity ?? own.background_opacity ?? PLATE_OPACITY).toFixed(2)
  const drawn = /url\([^)]*\)/.exec(String(base.background ?? ''))?.[0]
  if (drawn) {
    //: `captions._brush` writes its colour as this exact `fill`/`fill-opacity` pair.
    const fill = `fill%3D%22%23${hex.slice(1).toLowerCase()}%22%20fill-opacity%3D%22${a}%22`
    return {
      backgroundImage: drawn.replace(/fill%3D%22%23[0-9a-f]{6}%22%20fill-opacity%3D%22[\d.]+%22/, fill),
    }
  }
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16))
  const rgba = `rgba(${r},${g},${b},${a})`
  if (own.background) return { backgroundColor: rgba }
  return { background: rgba, padding: '.22em .45em', borderRadius: '.18em' }
}

/** `captions._stroke_css`, as a React style. `scale` shrinks it for the small "Aa" swatch. */
export function strokeStyle(hex: string | null, width: number | null, scale = 1): Record<string, string> {
  if (hex === NONE) return { WebkitTextStroke: '0' }
  if (hex) {
    return {
      WebkitTextStroke: `${(width ?? STROKE_WIDTH) * scale}em ${hex}`,
      paintOrder: 'stroke fill',
    }
  }
  return width ? { WebkitTextStrokeWidth: `${width * scale}em` } : {}
}

/** `captions._shadow_css`, as a React style. */
export function shadowStyle(
  hex: string | null,
  blur: number | null,
  base: Record<string, string | number> = {},
): Record<string, string> {
  if (hex === NONE) return { textShadow: 'none' }
  if (!hex) return {}
  /*
   * `captions._shadow_css`: where the preset has its own shadow or glow, it is recoloured and
   * reblurred in place — offsets, strength and any shadow after it stay — so a glow stays a
   * glow. Only a preset with none gets a drop shadow.
   */
  const own = String(base.textShadow ?? '')
  const m =
    /^\s*(-?[\d.]+(?:em|px)?)\s+(-?[\d.]+(?:em|px)?)\s+([\d.]+)(?:em|px)?\s+(#[0-9a-fA-F]{3,6}\b|rgba?\([^)]*\))/.exec(
      own,
    )
  if (m && /^#[0-9a-fA-F]{6}$/.test(hex)) {
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16))
    const alpha = m[4]!.startsWith('#') ? 1 : Number(m[4]!.match(/[\d.]+/g)?.[3] ?? 1)
    const width = (blur ?? Number(m[3])).toFixed(2)
    const rest = own.slice(m[0].length)
    return { textShadow: `${m[1]} ${m[2]} ${width}em rgba(${r},${g},${b},${alpha.toFixed(2)})${rest}` }
  }
  return { textShadow: `0 .06em ${(blur ?? SHADOW_BLUR).toFixed(2)}em ${hex}` }
}

/**
 * Export size in pixels, for before the caption layout has arrived. Mirrors
 * `ffmpeg.size_for`: 1080 on the short side. "Original" waits for the layout, which knows
 * the footage's size; until then it is drawn wide.
 */
export function exportPx(id: string): [number, number] {
  const r = shapeOf(id).ratio ?? 16 / 9
  return r >= 1 ? [Math.round(1080 * r), 1080] : [1080, Math.round(1080 / r)]
}

/**
 * A layer exactly the size of the export, scaled down to the preview.
 *
 * Text laid out at preview size breaks lines differently from the same text at 1080px —
 * glyph widths round differently, and a balanced wrap tips the other way. Drawing at export
 * size and scaling the result is what makes the preview the export, not an approximation.
 */
export function ExportFrame({
  width,
  height,
  children,
}: {
  width: number
  height: number
  children: (short: number) => React.ReactNode
}) {
  const box = useRef<HTMLDivElement>(null)
  const [k, setK] = useState(0)
  useEffect(() => {
    const frame = box.current?.parentElement
    if (!frame) return
    //: The observer's own size, not `clientWidth` — see `BlurArea`.
    setK(frame.clientWidth / width)
    const watch = new ResizeObserver(([entry]) => {
      if (entry) setK(entry.contentRect.width / width)
    })
    watch.observe(frame)
    return () => watch.disconnect()
  }, [width])
  return (
    <div
      ref={box}
      className="ed-export"
      //: No language, as on the renderer's page: the app's `lang="en"` otherwise picks the
      //: line-breaking rules for every script drawn here.
      lang=""
      style={{ width: `${width}px`, height: `${height}px`, transform: `scale(${k})` }}
    >
      {k ? children(Math.min(width, height)) : null}
    </div>
  )
}

/** The narrowest and widest a caption box may be, as shares of the frame's width. */
export const BOX_MIN = 0.3
export const BOX_MAX = 0.96

/**
 * A caption box's left and right padding on a page `width` wide — `captions._sides` on the
 * server, so the preview's box is the export's: moved back inside the frame where it would
 * cross an edge.
 */
function boxSides(width: number, box: number, x: number): [number, number] {
  const w = Math.min(BOX_MAX, Math.max(BOX_MIN, box))
  const cx = Math.min(1, Math.max(0, x))
  const left = Math.min(1 - w, Math.max(0, cx - w / 2))
  return [Math.round(width * left), Math.round(width * (1 - w - left))]
}

/**
 * A line's units in the boxes the renderer puts them in (`captions.caption_html`): a script
 * written in runs has its units grouped between the writer's spaces and the line's breaks,
 * so a line breaks at a space; a script with a joiner has every unit on its own.
 */
function phrases(
  count: number,
  joiner: string,
  line: { breaks: Record<number, number>; spaces?: number[] } | undefined,
): number[][] {
  const out: number[][] = []
  for (let j = 0; j < count; j++) {
    const starts = j === 0 || joiner || line?.breaks[j] || line?.spaces?.includes(j)
    if (starts) out.push([j])
    else out[out.length - 1]!.push(j)
  }
  return out
}

/**
 * The caption, drawn by the renderer's own rules (`captions.caption_page`) and split the
 * renderer's way, lighting the unit the caption stage lights at this moment. Dragged up and
 * down to move it, as before.
 */
export function CaptionPage({
  layout,
  cue,
  at,
  karaoke,
  bottom,
  onPlace,
  box,
  scale,
  onScale,
  hint,
  chosen,
  onPick,
}: {
  layout: CaptionLayoutOut
  cue: Cue | null
  at: number
  karaoke: boolean
  bottom: number
  /** Moved: up and sideways together, as one save — each is saved with the other's spot. */
  onPlace: (v: { bottom?: number; x?: number }) => void
  /** How wide the caption runs before it wraps, and where its middle sits: frame shares. */
  box: { width: number; x: number }
  scale: number
  onScale: (v: number) => void
  hint: boolean
  /** Chosen, as a blur or a text box is: its outline and handles stay out, not only on hover. */
  chosen?: boolean
  /** Pressed anywhere on it, handles included: choose it and open its settings. */
  onPick?: () => void
}) {
  /*
   * Where the box is while a handle is held — drawn by React from state, a frame at a time.
   *
   * It used to be written to the page's style directly, but the editor re-renders this every
   * frame while the video plays (and once as a drag starts), and each render put the saved
   * padding back: the box flickered between where the hand was and where it had been. Now
   * every frame of a drag is the render, so there is only ever one place it can be.
   */
  type Box = { b: number; w: number; x: number; f: number }
  const [live, setLive] = useState<(Box & { snapped?: boolean; moving?: boolean }) | null>(null)
  //: Where it was let go, shown until the saved value arrives — otherwise it jumps back to the
  //: old place for the length of the save.
  const [held, setHeld] = useState<number | null>(null)
  const [heldBox, setHeldBox] = useState<{ width: number; x: number } | null>(null)
  //: A size set by a corner, drawn as a stretch until the layout at that size arrives.
  const [stretch, setStretch] = useState<number | null>(null)
  useEffect(() => setHeld(null), [bottom])
  useEffect(() => setHeldBox(null), [box.width, box.x])
  useEffect(() => setStretch(null), [layout.css])
  const rest: Box = {
    b: held ?? bottom,
    w: (heldBox ?? box).width,
    x: (heldBox ?? box).x,
    f: stretch ?? 1,
  }
  //: A move is drawn as a shift from where it rests — cheap, the text is not laid out again —
  //: and a resize as new padding, because the lines have to rewrap as the side moves.
  const sized = live && !live.moving ? live : rest
  const [padLeft, padRight] = boxSides(layout.width, sized.w, sized.x)
  const [restLeft] = boxSides(layout.width, rest.w, rest.x)
  const [liveLeft] = live?.moving ? boxSides(layout.width, live.w, live.x) : [restLeft]
  const shift = live?.moving
    ? `translate(${liveLeft - restLeft}px, ${Math.round((rest.b - live.b) * layout.height)}px)`
    : undefined
  const dragging = live != null
  //: The line, or on one row the piece of it being said, and how far through that it is.
  const { line, share } = shownAt(
    cue ? layout.lines[cue.sceneId] : undefined,
    cue ? (at - cue.startMs) / Math.max(1, cue.endMs - cue.startMs) : 0,
  )
  const units = line && line.units.length ? line.units : cue ? [cue.text] : []
  //: The unit lit now: the last one whose start has passed, as a share of what is shown.
  const lit = karaoke && line?.at.length ? line.at.filter((a) => a <= share + 1e-6).length - 1 : -1

  /**
   * Follow the pointer until it lets go. `step` turns the distance moved — as shares of the
   * frame, since the page is drawn at export size and shown scaled down — into where the box
   * is, drawn once a frame; `done` gets where it ended.
   */
  const follow = (
    e: React.PointerEvent<HTMLElement>,
    step: (dx: number, dy: number) => Box & { snapped?: boolean; moving?: boolean },
    done: (end: Box) => void,
  ) => {
    const page = e.currentTarget.closest('.ed-export')
    if (!page || e.button !== 0) return
    e.stopPropagation()
    e.preventDefault()
    const el = e.currentTarget
    el.setPointerCapture(e.pointerId)
    const rect = page.getBoundingClientRect()
    const from = { x: e.clientX, y: e.clientY }
    let frame = 0
    let last = { dx: 0, dy: 0 }
    setLive(step(0, 0))
    el.onpointermove = (m) => {
      last = { dx: (m.clientX - from.x) / rect.width, dy: (m.clientY - from.y) / rect.height }
      if (frame) return
      frame = requestAnimationFrame(() => {
        frame = 0
        setLive(step(last.dx, last.dy))
      })
    }
    el.onpointerup = el.onpointercancel = () => {
      el.onpointermove = null
      el.onpointerup = el.onpointercancel = null
      cancelAnimationFrame(frame)
      //: Let go and settled in one render: the held place replaces the live one in the same
      //: frame, so nothing jumps between them.
      done(step(last.dx, last.dy))
      setLive(null)
    }
  }

  //: The box itself: up and down sets the height, sideways where its middle sits — snapping
  //: to the centre, where most captions belong.
  const move = (e: React.PointerEvent<HTMLDivElement>) => {
    const w = rest.w
    const x0 = Math.min(1 - w / 2, Math.max(w / 2, rest.x))
    follow(
      e,
      (dx, dy) => {
        let x = Math.min(1 - w / 2, Math.max(w / 2, x0 + dx))
        const snapped = Math.abs(x - 0.5) < 0.012
        if (snapped) x = 0.5
        return { ...rest, b: clamp(rest.b - dy, 0.02, 0.85), x, moving: true, snapped }
      },
      (end) => {
        const up = Math.abs(end.b - rest.b) > 0.001
        const across = Math.abs(end.x - x0) > 0.001
        if (up) setHeld(end.b)
        if (across) setHeldBox({ width: w, x: end.x })
        if (up || across) onPlace({ ...(up ? { bottom: end.b } : {}), ...(across ? { x: end.x } : {}) })
      },
    )
  }

  //: The words themselves — what the outline and the corners sit on, as a text box's do.
  const capRef = useRef<HTMLDivElement>(null)
  //: How tall the caption on screen is drawn, at export size: a cover behind it reaches over
  //: it, as the export's does over its tallest caption (`captions.cover_box`).
  const [capTall, setCapTall] = useState(0)
  useLayoutEffect(() => {
    setCapTall(capRef.current?.parentElement?.offsetHeight ?? 0)
  })

  //: A corner: the words grow or shrink with it, as a text box's corner does — measured from
  //: the words' own width, so the corner stays under the hand.
  const grow = (outward: 1 | -1) => (e: React.PointerEvent<HTMLSpanElement>) => {
    const page = e.currentTarget.closest('.ed-export')
    const words = capRef.current
    const wide =
      page && words
        ? words.getBoundingClientRect().width / page.getBoundingClientRect().width / (rest.f || 1)
        : rest.w
    follow(
      e,
      (dx) => {
        const want = scale * ((wide + 2 * outward * dx) / wide)
        const next = Math.round(clamp(want, SIZE_MIN, SIZE_MAX) * 20) / 20
        return { ...rest, f: next / scale }
      },
      (end) => {
        const next = Math.round(scale * end.f * 20) / 20
        if (Math.abs(next - scale) > 0.01) {
          setStretch(end.f)
          onScale(next)
        }
      },
    )
  }

  return (
    <>
      <style>{layout.css}</style>
      <div
        className="cappage"
        style={
          {
            paddingBottom: `${Math.round(layout.height * rest.b)}px`,
            paddingLeft: `${padLeft}px`,
            paddingRight: `${padRight}px`,
            //: Handle and guide sizes, as a share of the frame: drawn at export size.
            '--cap-h': `${Math.round(layout.width * 0.045)}px`,
          } as React.CSSProperties
        }
      >
        {/* The frame's middle, shown while a moved caption is snapped to it. */}
        {live?.snapped ? <i className="ed-cap-guide" aria-hidden="true" /> : null}
        {/*
         * The blur hiding the footage's own subtitles, where the export puts it
         * (`captions.cover_box`): the caption box's width, a line tall or the caption's
         * height if more, moved with it.
         */}
        {layout.cover && cue ? (
          <i
            className="ed-cap-cover"
            aria-hidden="true"
            style={{
              left: `${padLeft}px`,
              right: `${padRight}px`,
              bottom: `${Math.round(layout.height * rest.b - layout.cover.below)}px`,
              height: `${Math.round(Math.max(layout.cover.height, capTall + 2 * layout.cover.below))}px`,
              //: A "rounded" blur region's corner (`ffmpeg.blur_chain`): a quarter of its short
              //: side, which here is always the height.
              borderRadius: `${Math.round(Math.max(layout.cover.height, capTall + 2 * layout.cover.below) * 0.25)}px`,
              backdropFilter: `blur(${layout.cover.blur.toFixed(1)}px)`,
              WebkitBackdropFilter: `blur(${layout.cover.blur.toFixed(1)}px)`,
              ...(shift ? { transform: shift } : {}),
            }}
          />
        ) : null}
        <div
          className={`stack ed-cap-grab${lit < 0 ? ' still' : ''}`}
          data-dragging={dragging || undefined}
          data-chosen={chosen || undefined}
          //: In the capture phase, so a press on a handle chooses it too before the handle
          //: takes the drag.
          onPointerDownCapture={(e) => {
            if (e.button === 0) onPick?.()
          }}
          style={
            {
              ...((live ?? rest).f !== 1 ? { '--cap-stretch': (live ?? rest).f } : {}),
              ...(shift ? { transform: shift } : {}),
            } as React.CSSProperties
          }
          onPointerDown={move}
          role="slider"
          aria-label="Caption position"
          aria-valuemin={2}
          aria-valuemax={85}
          aria-valuenow={Math.round(rest.b * 100)}
          tabIndex={0}
          onKeyDown={(e) => {
            if (e.key === 'ArrowUp') onPlace({ bottom: Math.min(0.85, bottom + 0.01) })
            else if (e.key === 'ArrowDown') onPlace({ bottom: Math.max(0.02, bottom - 0.01) })
            else if (e.key === 'ArrowLeft') onPlace({ x: Math.max(0, box.x - 0.01) })
            else if (e.key === 'ArrowRight') onPlace({ x: Math.min(1, box.x + 0.01) })
            else return
            e.preventDefault()
          }}
        >
          {cue ? (
            <>
              <div className="cap" ref={capRef}>
                {/*
                 * Its corners, as a text box's: on the words themselves, a corner drag sizes
                 * them. How wide the lines may run is the Captions panel's Width. Drawn at
                 * export size, so sized from the frame to stay grabbable.
                 */}
                {(['tl', 'tr', 'bl', 'br'] as const).map((h) => (
                  <span
                    key={h}
                    className="ed-cap-h"
                    data-h={h}
                    aria-hidden="true"
                    onPointerDown={grow(h.endsWith('r') ? 1 : -1)}
                  />
                ))}
                {/*
                 * The line three times, as `captions.caption_html` writes it: a copy that draws
                 * the second outline when there is one, a copy that draws the style's own
                 * outline, and the words' fill on top.
                 */}
                {['ln ring', 'ln edge', 'ln'].map((cls) => (
                  <div key={cls} className={cls} aria-hidden={cls !== 'ln' || undefined}>
                    {/*
                     * Fragments, not wrappers: the space between two units has to be a plain
                     * text node between their boxes, as the renderer writes it. Inside a
                     * `display: contents` wrapper, against the box that follows, Chromium laid
                     * it out at no width — so every space in a caption was there and invisible.
                     */}
                    {phrases(units.length, layout.joiner, line).map((run) => (
                      <Fragment key={run[0]}>
                        {line?.breaks[run[0]!]
                          ? Array.from({ length: line.breaks[run[0]!]! }, (_, n) => <br key={n} />)
                          : run[0]
                            ? //: As the renderer joins them: the script's own joiner, or the
                              //: space the writer put between two phrases of a running script.
                              layout.joiner || (line?.spaces?.includes(run[0]!) ? ' ' : '')
                            : ''}
                        {/*
                         * A phrase of a running script in one box, as `caption_html` writes
                         * it: a line breaks at the writer's space, never inside a word.
                         */}
                        {!layout.joiner && units.length > 1 ? (
                          <span className="run">
                            {run.map((j) => (
                              <span key={j} className={j === lit ? 'w on' : 'w'}>
                                {units[j]}
                              </span>
                            ))}
                          </span>
                        ) : (
                          <span className={run[0] === lit ? 'w on' : 'w'}>{units[run[0]!]}</span>
                        )}
                      </Fragment>
                    ))}
                  </div>
                ))}
              </div>
              {line?.also
                .filter((a) => a.text.trim())
                .map((a) => (
                  <div
                    key={a.code}
                    className="cap sub"
                    style={{ fontFamily: a.family, lineHeight: a.line_height }}
                  >
                    {a.text.trim().split('\n').map((part, n) => (
                      <span key={n}>
                        {n ? <br /> : null}
                        {part}
                      </span>
                    ))}
                  </div>
                ))}
            </>
          ) : hint ? (
            <div className="ed-cap-ghost">Drag to move the captions</div>
          ) : null}
        </div>
      </div>
    </>
  )
}

/** A style's CSS declarations as a React style object. */
export function cssObject(css: string): Record<string, string> {
  const out: Record<string, string> = {}
  for (const rule of css.split(';')) {
    const at = rule.indexOf(':')
    if (at < 0) continue
    const key = rule.slice(0, at).trim()
    const value = rule.slice(at + 1).trim()
    if (key && value) out[key.replace(/-([a-z])/g, (_, c: string) => c.toUpperCase())] = value
  }
  return out
}

/**
 * A text layer on the preview, drawn with the renderer's own CSS and dragged anywhere.
 *
 * Sized in `cqmin` — 5% of the frame's short side times the layer's size — which is exactly
 * how the renderer sizes it, so the preview is the export at any preview size.
 */
export function LayerBox({
  layer,
  spot,
  css,
  family,
  leading,
  shift,
  defaults,
  chosen,
  onPick,
  onMove,
  onSize,
  short,
}: {
  layer: TextLayerIn
  spot: { x: number; y: number }
  /** The export frame's short edge, in its pixels — what the renderer sizes text from. */
  short: number
  css: string
  family: string | undefined
  leading: number | undefined
  /** Em the words move down to sit in the middle of the plate — the pack's `ink_shift`. */
  shift: number
  /** The preset's own plate, so a new background colour keeps its shape. */
  defaults: StyleDefaults | undefined
  chosen: boolean
  onPick: () => void
  onMove: (spot: { x: number; y: number }) => void
  /** A corner let go: the text's new size, the multiplier A− and A+ step. */
  onSize: (size: number) => void
}) {
  const [dragging, setDragging] = useState(false)
  const self = useRef<HTMLDivElement>(null)
  //: The size while a corner is held, and after it is let go until the saved one arrives.
  const [sizing, setSizing] = useState<number | null>(null)
  useEffect(() => setSizing(null), [layer.size])
  const size = sizing ?? layer.size ?? 1

  /**
   * A corner, as a blur's are: drag it out to grow the text, in to shrink it. The text is
   * placed by its middle, so both sides move — the width changes by twice the hand's travel —
   * and the words scale rather than re-wrap, which is what a size is in the export.
   */
  const grow = (corner: 'nw' | 'ne' | 'sw' | 'se') => (e: React.PointerEvent<HTMLElement>) => {
    const el = self.current
    if (!el || e.button !== 0) return
    e.stopPropagation()
    onPick()
    const handle = e.currentTarget
    handle.setPointerCapture(e.pointerId)
    const from = { x: e.clientX, w: el.getBoundingClientRect().width, size: layer.size ?? 1 }
    const outward = corner === 'ne' || corner === 'se' ? 1 : -1
    let last = from.size
    let raf = 0
    setDragging(true)
    handle.onpointermove = (m) => {
      const f = (from.w + 2 * outward * (m.clientX - from.x)) / from.w
      last = clampSize(Math.round(from.size * Math.max(0.05, f) * 20) / 20)
      if (raf) return
      raf = requestAnimationFrame(() => {
        raf = 0
        setSizing(last)
      })
    }
    handle.onpointerup = handle.onpointercancel = () => {
      handle.onpointermove = null
      handle.onpointerup = handle.onpointercancel = null
      cancelAnimationFrame(raf)
      setDragging(false)
      if (last !== from.size) {
        setSizing(last)
        onSize(last)
      } else setSizing(null)
    }
  }
  //: The drag is a transform until release; once `left`/`top` hold the new spot, drop it in
  //: the same frame so the layer does not move twice.
  useLayoutEffect(() => {
    if (!dragging && self.current) self.current.style.transform = ''
  }, [spot.x, spot.y, dragging])

  const start = (e: React.PointerEvent<HTMLDivElement>) => {
    const frame = e.currentTarget.parentElement
    if (!frame || e.button !== 0) return
    e.stopPropagation()
    onPick()
    const el = e.currentTarget
    el.setPointerCapture(e.pointerId)
    const box = frame.getBoundingClientRect()
    //: The frame is laid out at export size and scaled down; the transform is in its pixels.
    const w = frame.clientWidth
    const h = frame.clientHeight
    //: Grabbed where the hand is, not snapped to the centre — the offset is kept.
    const dx = e.clientX - (box.left + spot.x * box.width)
    const dy = e.clientY - (box.top + spot.y * box.height)
    const at = (m: { clientX: number; clientY: number }) => ({
      x: clamp((m.clientX - dx - box.left) / box.width, 0.02, 0.98),
      y: clamp((m.clientY - dy - box.top) / box.height, 0.02, 0.98),
    })
    let last: { x: number; y: number } | null = null
    let raf = 0
    setDragging(true)
    //: Moved with a transform, written once a frame: `left`/`top` re-lay out and re-balance
    //: the text on every pointer event, which is what stuttered.
    el.onpointermove = (m) => {
      last = at(m)
      if (raf) return
      raf = requestAnimationFrame(() => {
        raf = 0
        if (!last) return
        const tx = (last.x - spot.x) * w
        const ty = (last.y - spot.y) * h
        el.style.transform = `translate(calc(-50% + ${tx}px), calc(-50% + ${ty}px))`
      })
    }
    el.onpointerup = el.onpointercancel = () => {
      el.onpointermove = null
      el.onpointerup = el.onpointercancel = null
      cancelAnimationFrame(raf)
      if (last && (last.x !== spot.x || last.y !== spot.y)) onMove(last)
      setDragging(false)
    }
  }

  return (
    <div
      ref={self}
      className="ed-layer-box"
      data-chosen={chosen}
      data-dragging={dragging}
      style={{
        ...cssObject(css),
        left: `${spot.x * 100}%`,
        top: `${spot.y * 100}%`,
        //: `captions.LAYER_SIZE`, rounded as the renderer rounds it.
        fontSize: `${Math.round(short * 0.05 * size)}px`,
        //: The handles' size, as a share of the frame: it is drawn at export size.
        ['--lh' as string]: `${Math.round(short * 0.04)}px`,
        ...(family ? { fontFamily: family } : {}),
        ...(leading ? { lineHeight: String(leading) } : {}),
        ...(layer.color ? { color: layer.color } : {}),
        ...(layer.bold ? { fontWeight: '900' } : {}),
        ...(layer.italic ? { fontStyle: 'italic' } : {}),
        //: `captions._plate_css` and `_shadow_css`, so they preview as they render.
        ...plateStyle(
          layer.background ?? null,
          layer.background_opacity ?? null,
          cssObject(css),
          defaults,
        ),
        ...shadowStyle(layer.shadow ?? null, layer.shadow_blur ?? null, cssObject(css)),
        ...ringStyle(
          layer.ring ?? null,
          layer.ring_width ?? null,
          layer.stroke ?? null,
          layer.stroke_width ?? null,
          defaults,
        ),
        //: `captions._stroke_css`, so the outline previews as it renders.
        ...strokeStyle(layer.stroke ?? null, layer.stroke_width ?? null),
      }}
      onPointerDown={start}
    >
      {/* On the words, not the box: the plate stays put and the ink moves inside it, as in
          `captions._layer_html`. */}
      {/* `data-t`: the copy a second outline is drawn from — `captions._layer_html`. */}
      <span style={{ top: `${shift}em` }} data-t={layer.text}>
        {layer.text}
      </span>
      {chosen
        ? (['nw', 'ne', 'sw', 'se'] as const).map((c) => (
            <i key={c} className="ed-layer-h" data-corner={c} onPointerDown={grow(c)} />
          ))
        : null}
    </div>
  )
}

/**
 * A sticker on the preview: the same file the export burns in, cropped to the same box and
 * drawn at the same size (`stickerDrawn`), centred on its spot. Dragged to move it, a corner to
 * size it.
 *
 * Its `<video>` follows the editor's playhead rather than its own clock: sought whenever it
 * drifts from where the export would be (`stickerClock`), and played only while the editor
 * plays. Left to run by itself it went on looping over a paused editor, and a seek showed a
 * moment the export never would.
 */
export function StickerBox({
  layer,
  sticker,
  spot,
  short,
  head,
  playing,
  chosen,
  onPick,
  onMove,
  onSize,
}: {
  layer: StickerLayerIn
  sticker: StickerOut
  spot: { x: number; y: number }
  /** The export frame's short edge, in its pixels — what the renderer sizes stickers from. */
  short: number
  head: Playhead
  playing: boolean
  chosen: boolean
  onPick: () => void
  onMove: (spot: { x: number; y: number }) => void
  onSize: (size: number) => void
}) {
  const self = useRef<HTMLDivElement>(null)
  const media = useRef<HTMLVideoElement>(null)
  const [dragging, setDragging] = useState(false)
  //: As a text layer's: the size while a corner is held, and until the saved one arrives.
  const [sizing, setSizing] = useState<number | null>(null)
  useEffect(() => setSizing(null), [layer.size])
  const size = sizing ?? layer.size ?? 1
  const [w, h] = stickerDrawn(sticker, size, short)
  const [bx, by, bw, bh] = sticker.box
  const kx = w / bw
  const ky = h / bh

  const loop = layer.loop ?? true
  const playingNow = useRef(playing)
  playingNow.current = playing
  useEffect(() => {
    const el = media.current
    if (!el) return
    const sync = () => {
      const want = stickerClock(layer, sticker, head.get()) / 1000
      //: A little drift is the two clocks ticking apart, not worth a seek's stutter.
      if (Math.abs(el.currentTime - want) > 0.15) el.currentTime = want
      const more = loop || want < sticker.duration_ms / 1000 - 0.05
      if (playingNow.current && el.paused && more) void el.play().catch(() => {})
    }
    sync()
    return head.subscribe(sync)
  }, [head, layer, sticker, loop])
  useEffect(() => {
    const el = media.current
    if (!el) return
    if (playing) void el.play().catch(() => {})
    else el.pause()
  }, [playing])

  //: As `LayerBox`'s corner: out grows it, in shrinks it, both sides moving.
  const grow = (corner: 'nw' | 'ne' | 'sw' | 'se') => (e: React.PointerEvent<HTMLElement>) => {
    const el = self.current
    if (!el || e.button !== 0) return
    e.stopPropagation()
    onPick()
    const handle = e.currentTarget
    handle.setPointerCapture(e.pointerId)
    const from = { x: e.clientX, w: el.getBoundingClientRect().width, size: layer.size ?? 1 }
    const outward = corner === 'ne' || corner === 'se' ? 1 : -1
    let last = from.size
    setDragging(true)
    handle.onpointermove = (m) => {
      const f = (from.w + 2 * outward * (m.clientX - from.x)) / from.w
      last = clampStickerSize(from.size * Math.max(0.05, f))
      setSizing(last)
    }
    handle.onpointerup = handle.onpointercancel = () => {
      handle.onpointermove = null
      handle.onpointerup = handle.onpointercancel = null
      setDragging(false)
      if (last !== from.size) onSize(last)
      else setSizing(null)
    }
  }
  //: As `LayerBox`: moved with a transform until release, then placed by `left`/`top`.
  useLayoutEffect(() => {
    if (!dragging && self.current) self.current.style.transform = ''
  }, [spot.x, spot.y, dragging])
  const start = (e: React.PointerEvent<HTMLDivElement>) => {
    const frame = e.currentTarget.parentElement
    if (!frame || e.button !== 0) return
    e.stopPropagation()
    onPick()
    const el = e.currentTarget
    el.setPointerCapture(e.pointerId)
    const box = frame.getBoundingClientRect()
    const fw = frame.clientWidth
    const fh = frame.clientHeight
    const dx = e.clientX - (box.left + spot.x * box.width)
    const dy = e.clientY - (box.top + spot.y * box.height)
    let last: { x: number; y: number } | null = null
    setDragging(true)
    el.onpointermove = (m) => {
      last = {
        x: clamp((m.clientX - dx - box.left) / box.width, 0.02, 0.98),
        y: clamp((m.clientY - dy - box.top) / box.height, 0.02, 0.98),
      }
      el.style.transform = `translate(calc(-50% + ${(last.x - spot.x) * fw}px), calc(-50% + ${(last.y - spot.y) * fh}px))`
    }
    el.onpointerup = el.onpointercancel = () => {
      el.onpointermove = null
      el.onpointerup = el.onpointercancel = null
      if (last && (last.x !== spot.x || last.y !== spot.y)) onMove(last)
      setDragging(false)
    }
  }

  const src = `${API_BASE}${sticker.url}`
  //: The whole file, scaled so its box is `w × h`, and moved so only the box shows.
  const fit = {
    width: `${sticker.width * kx}px`,
    height: `${sticker.height * ky}px`,
    left: `${-bx * kx}px`,
    top: `${-by * ky}px`,
  }
  return (
    <div
      ref={self}
      className="ed-sticker-box"
      data-chosen={chosen}
      data-dragging={dragging}
      data-sticker={sticker.key}
      style={{
        left: `${spot.x * 100}%`,
        top: `${spot.y * 100}%`,
        width: `${w}px`,
        height: `${h}px`,
        ['--lh' as string]: `${Math.round(short * 0.04)}px`,
      }}
      onPointerDown={start}
    >
      <span className="ed-sticker-crop">
        {sticker.animated ? (
          <video ref={media} src={src} muted playsInline loop={loop} preload="auto" style={fit} />
        ) : (
          <img src={src} alt="" draggable={false} style={fit} />
        )}
      </span>
      {chosen
        ? (['nw', 'ne', 'sw', 'se'] as const).map((c) => (
            <i key={c} className="ed-layer-h" data-corner={c} onPointerDown={grow(c)} />
          ))
        : null}
    </div>
  )
}

/**
 * The text layers, listed like the cues below them: add as many as you want, and give each
 * its own words, look, typeface, size, colour and time on screen.
 */
/**
 * A text layer's words, typed into a box that keeps its own draft.
 *
 * The box was the editor's state: every key rewrote the layer list and redrew the whole
 * editor before the letter could appear. Now the letter appears at once, and the words reach
 * the preview — and the save — when the typing pauses for a moment, or the box is left.
 */
export function LayerText({ text, onText }: { text: string; onText: (text: string) => void }) {
  const [draft, setDraft] = useState(text)
  const focused = useRef(false)
  const pending = useRef<string | null>(null)
  const timer = useRef<number | undefined>(undefined)
  const send = useRef(onText)
  send.current = onText
  const flush = () => {
    window.clearTimeout(timer.current)
    if (pending.current !== null) {
      send.current(pending.current)
      pending.current = null
    }
  }
  useEffect(() => () => flush(), [])
  //: Someone else's change — an undo, a reload — lands while the box is not being typed in.
  useEffect(() => {
    if (!focused.current) setDraft(text)
  }, [text])
  return (
    <textarea
      rows={1}
      value={draft}
      maxLength={300}
      placeholder="Text"
      onFocus={() => {
        focused.current = true
      }}
      onChange={(e) => {
        setDraft(e.target.value)
        pending.current = e.target.value
        window.clearTimeout(timer.current)
        //: Short — the words on the preview should keep up with the hands, near enough.
        timer.current = window.setTimeout(flush, 150)
      }}
      onBlur={() => {
        flush()
        focused.current = false
      }}
    />
  )
}

