/**
 * What the editor works on, with no React in it: a line on the timeline (`Cue`), where the
 * picture sits in a shape (`Framing`), where a stretch of an upload lands in the edit
 * (`placedOf`, `placeIn`, `clipAt`), and how a line reads — its words in a language, and
 * whether it is on screen long enough to be read.
 *
 * Imported by every other part of the editor (`screens/captions/*`, `screens/Captions.tsx`) and
 * importing none of them.
 */
import type { ClipIn, VoiceOut, VoiceOver } from '@lumina/client'

/** Where the picture sits inside an export shape. Mirrors `ffmpeg.Framing` on the server. */
export type Framing = {
  x: number
  y: number
  /** Measured from fit: 1 shows the whole picture, larger grows it to fill and then crops. */
  zoom: number
  background: 'black' | 'blur' | 'color' | 'image'
  /** The fill when `background` is 'color'. */
  color: string
  /** How blurred the backdrop is when `background` is 'blur', 0–100; 40 is the old fixed one. */
  blur: number
  /** How much darker the backdrop is than the picture, 0–100; 12 is the old fixed one. */
  dim: number
  /** The picture as a card: a glow of its own colours past its edges, 0 (none) to 100. */
  glow: number
  /** And a border round it, 0 (none) to 100, in `border_color`. */
  border: number
  border_color: string
  /** Mirrored left to right — the footage and its backdrop, never the text over them. */
  flip: boolean
  /**
   * Three panels: a band above and below the picture, each the same moment covering it, zoomed
   * (from cover) and moved on its own. The picture is framed in the middle band by the rest.
   * `panel_size` is each band's percent of the frame's height.
   */
  panels: boolean
  panel_size: number
  top_x: number
  top_y: number
  top_zoom: number
  bottom_x: number
  bottom_y: number
  bottom_zoom: number
  /** A picture uploaded for a side panel, shown there in place of the footage: its asset id. */
  top_image: string | null
  bottom_image: string | null
  /** A side panel with nothing in it: the background's colour, or black. */
  top_none: boolean
  bottom_none: boolean
  /** The picture behind the footage when `background` is 'image': an upload's id. */
  background_image: string | null
  /** Stretched to the space it fills rather than cropped to cover it, centred. */
  image_stretch: boolean
}
export const FITTED: Framing = {
  x: 0.5,
  y: 0.5,
  zoom: 1,
  background: 'black',
  color: '#000000',
  blur: 40,
  dim: 12,
  glow: 0,
  border: 0,
  border_color: '#ffffff',
  flip: false,
  panels: false,
  panel_size: 25,
  top_x: 0.5,
  top_y: 0.5,
  top_zoom: 1,
  bottom_x: 0.5,
  bottom_y: 0.5,
  bottom_zoom: 1,
  top_image: null,
  bottom_image: null,
  top_none: false,
  bottom_none: false,
  background_image: null,
  image_stretch: false,
}

/** The picture behind the footage, when that is the background and one was chosen. */
export const backgroundPicture = (f: Pick<Framing, 'background' | 'background_image'>) =>
  f.background === 'image' ? f.background_image || null : null

/** What a side panel shows: nothing, the footage's same moment, or the creator's picture. */
export type PanelShows = 'none' | 'video' | 'picture'
export const panelShows = (f: Framing, which: 'top' | 'bottom'): PanelShows =>
  f[`${which}_none`] ? 'none' : f[`${which}_image`] ? 'picture' : 'video'

/** An empty band's fill — the background's colour, as `_panels` fills it. */
export const panelFill = (f: Pick<Framing, 'background' | 'color'>) =>
  f.background === 'color' ? f.color : '#000000'
export const MAX_ZOOM = 10
//: How tall a side panel can be, in percent of the frame — `Framing.PANEL_MIN`/`PANEL_MAX`.
export const PANEL_MIN = 10
export const PANEL_MAX = 40

type Panels = Pick<Framing, 'panels' | 'panel_size'>

/** Each side panel's height and the middle's, as shares of the frame's height. */
export function bandsOf(f: Partial<Panels>): { side: number; mid: number } {
  const side = f.panels ? (f.panel_size ?? 25) / 100 : 0
  return { side, mid: 1 - 2 * side }
}

/** The same in pixels of a frame `h` tall, even, as `Framing.bands` makes them. */
export function bandsPx(f: Partial<Panels>, h: number): { side: number; mid: number } {
  if (!f.panels) return { side: 0, mid: h }
  const side = Math.max(2, Math.floor((h * (f.panel_size ?? 25)) / 200 + 0.5) * 2)
  return { side, mid: h - 2 * side }
}

/**
 * The picture's box in the frame, in frame widths and heights: `framed` in the middle band
 * when there are panels — the whole frame when not — as `ffmpeg.picture_rect` places it.
 * `frame` is the whole frame's width over its height.
 */
export function framedIn(source: number, frame: number, f: Framing) {
  const { side, mid } = bandsOf(f)
  const b = framed(source, frame / mid, f)
  return { w: b.w, h: b.h * mid, left: b.left, top: side + b.top * mid }
}

/**
 * A side panel's picture, in its band's widths and heights: covering the band, zoomed and
 * placed at `x`/`y` along what hangs past it — the server's `scale` then `crop`. `band` is
 * the band's width over its height.
 */
export function coverIn(source: number, band: number, x: number, y: number, zoom: number) {
  const c = source > band ? { w: source / band, h: 1 } : { w: 1, h: band / source }
  const w = c.w * zoom
  const h = c.h * zoom
  return { w, h, left: (1 - w) * x, top: (1 - h) * y }
}

/**
 * The card frame's sizes at 100, as shares of the frame's short side — `Framing.GLOW_AT_100`
 * and `BORDER_AT_100` on the server, which the preview and the browser's export draw by.
 */
export const GLOW_AT_100 = 0.05
export const BORDER_AT_100 = 0.02

/** The card's glow (its blur) and border, in pixels of a `w`x`h` frame — `Framing.glow_px`. */
export function cardPx(f: { glow?: number | undefined; border?: number | undefined }, w: number, h: number) {
  const short = Math.min(w, h)
  return {
    glow: Math.round(((f.glow ?? 0) / 100) * GLOW_AT_100 * short),
    border: Math.round(((f.border ?? 0) / 100) * BORDER_AT_100 * short),
  }
}

type Box = { w: number; h: number; left: number; top: number }

/**
 * Where the card's glow and border go in the preview: each the picture's box grown by its
 * margin on every side, as the frame's percentages, so the picture lands inside them where it
 * is (`ffmpeg.place`'s `at`). The glow comes with its own sizes in the frame's short side —
 * the picture's, its reach (three blurs, past which nothing shows) and its blur — for the
 * canvas that draws it. `ratio` is the frame's width over its height.
 */
export function cardIn(box: Box | null, ratio: number, f: Pick<Framing, 'glow' | 'border'>) {
  if (!box) return { glow: null, border: null }
  //: The frame's sides in its short side, and the picture's box in them.
  const wu = Math.max(1, ratio)
  const hu = Math.max(1, 1 / ratio)
  const around = (m: number) => ({
    left: `${((box.left * wu - m) / wu) * 100}%`,
    top: `${((box.top * hu - m) / hu) * 100}%`,
    width: `${((box.w * wu + 2 * m) / wu) * 100}%`,
    height: `${((box.h * hu + 2 * m) / hu) * 100}%`,
  })
  const sigma = ((f.glow ?? 0) / 100) * GLOW_AT_100
  const border = ((f.border ?? 0) / 100) * BORDER_AT_100
  return {
    glow:
      sigma > 0
        ? { style: around(3 * sigma), reach: 3 * sigma, sigma, w: box.w * wu, h: box.h * hu }
        : null,
    border: border > 0 ? { style: around(border) } : null,
  }
}

/**
 * The backdrop as `ffmpeg.Framing` makes it: how many times smaller than the frame, and how
 * blurred at that size. Below `SHARP_BELOW` it is made at full size, so it can be the footage
 * itself, sharp and zoomed; from there up at an eighth, as it always was. The preview and the
 * browser's export draw it with these, so all three are one picture.
 */
export const BACKDROP_SHARP_BELOW = 15
export function backdropOf(blur: number): { shrink: number; sigma: number } {
  const shrink = blur < BACKDROP_SHARP_BELOW ? 1 : 8
  if (blur <= 0) return { shrink, sigma: 0 }
  return { shrink, sigma: (Math.max(0.3, (6 * blur) / 40) * 8) / shrink }
}

export const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v))

/**
 * How much smaller than the screen the editor is drawn (`--ed-zoom` in `editor.css`).
 *
 * Under CSS `zoom` the pointer and `getBoundingClientRect` are in the screen's pixels, while
 * `scrollLeft`, `offsetWidth`, `clientWidth` and a style's `px` are in the element's own. A
 * drag that adds one kind to the other lands short by the zoom: so many screen pixels are
 * this many of the element's own, divided by it. 1 where the browser has no CSS zoom.
 */
export const zoomOf = (el: Element): number => (el as HTMLElement).currentCSSZoom || 1

/**
 * A moment safely inside a window, for jumping the preview to it.
 *
 * Not the start itself: the player reports its time back as a float, and a seek to 1.500 that
 * comes back as 1.4999 lands on the line *before* — the preview shows the wrong caption for
 * the one the creator just picked. A few frames in is unambiguously inside.
 */
export const inside = (startMs: number, endMs: number | null | undefined) =>
  startMs + (endMs == null ? 80 : Math.min(80, Math.max(0, (endMs - startMs) / 2)))

/**
 * The picture's box inside the frame, in frame widths and heights.
 *
 * The same arithmetic as `ffmpeg.place`, which is the whole point: fit, multiply by the zoom,
 * then put it at the chosen share of whatever room is left — negative room once it overflows.
 * What the creator drags here is therefore exactly the export, not a CSS approximation of it.
 */
export function framed(source: number, frame: number, f: Framing) {
  const fit = source > frame ? { w: 1, h: frame / source } : { w: source / frame, h: 1 }
  const w = fit.w * f.zoom
  const h = fit.h * f.zoom
  return { w, h, left: (1 - w) * f.x, top: (1 - h) * f.y }
}

export type Picture = ReturnType<typeof framed>

/**
 * A caption pinned to the picture, as frame shares for this shape — `captions.on_frame` on
 * the server, so the preview is the export. A spot off the frame is brought back to its edge.
 */
export function onFrame(picX: number, picBottom: number, p: Picture) {
  const x = p.left + picX * p.w
  const bottom = 1 - (p.top + (1 - picBottom) * p.h)
  return { x: Math.min(1, Math.max(0, x)), bottom: Math.min(0.85, Math.max(0.02, bottom)) }
}

/** Where a caption placed in the frame is on the picture: `onFrame`, undone. */
export function onPicture(x: number, bottom: number, p: Picture) {
  return { picX: (x - p.left) / p.w, picBottom: 1 - (1 - bottom - p.top) / p.h }
}

/** The zoom at which a fitted picture just covers the frame — what "Fill" means. */
export const fillZoom = (source: number, frame: number) =>
  source > frame ? source / frame : frame / source

/*
 * The edit's arithmetic — the same as `domain/sequence.py` on the server, so what plays here
 * is what renders. A clip is a stretch [in, out) of one upload; `at` is where it starts in
 * the finished video.
 */
export type Placed = ClipIn & { at: number }

/** The edit as clips, without where each lands (`at`). */
const asClips = (placed: readonly Placed[]): ClipIn[] =>
  placed.map((x) => ({ id: x.id, asset_id: x.asset_id, in_ms: x.in_ms, out_ms: x.out_ms }))

//: How short a clip a split may leave: less is a sliver nobody meant to make.
const MIN_SPLIT_MS = 100

/**
 * The edit with clip `index` split at `src` of its upload, the second part named `id`; null
 * where that would leave a sliver under `MIN_SPLIT_MS` on either side.
 */
export function splitAt(placed: readonly Placed[], index: number, src: number, id: string): ClipIn[] | null {
  const c = placed[index]
  if (!c || src - c.in_ms < MIN_SPLIT_MS || c.out_ms - src < MIN_SPLIT_MS) return null
  return asClips(placed).flatMap((x, i) =>
    i === index ? [{ ...x, out_ms: src }, { id, asset_id: x.asset_id, in_ms: src, out_ms: x.out_ms }] : [x],
  )
}

/** The edit with clip `index` played again straight after itself, the copy named `id`. */
export const duplicated = (clips: readonly ClipIn[], index: number, id: string): ClipIn[] => [
  ...clips.slice(0, index + 1),
  { ...clips[index]!, id },
  ...clips.slice(index + 1),
]

/** The edit with clips `i` and `j` swapped. */
export function swapped(clips: readonly ClipIn[], i: number, j: number): ClipIn[] {
  const next = [...clips]
  ;[next[i], next[j]] = [next[j]!, next[i]!]
  return next
}

/**
 * A time in the finished video, as the time in a line's own upload — where a line's timing is
 * stored, so a cut before it does not move it. Kept inside the clip it is shown in.
 */
export const toSource = (cue: { clip: Placed | null }, ms: number) =>
  cue.clip ? clamp(cue.clip.in_ms + (ms - cue.clip.at), cue.clip.in_ms, cue.clip.out_ms) : ms

export function placedOf(clips: ClipIn[]): Placed[] {
  let at = 0
  return clips.map((c) => {
    const p = { ...c, at }
    at += c.out_ms - c.in_ms
    return p
  })
}

/** Where a stretch of one upload lands in the finished video — every time it does. */
export function placeIn(placed: Placed[], asset: string, start: number, end: number) {
  const out: { span: [number, number]; clip: Placed }[] = []
  for (const c of placed) {
    if (c.asset_id !== asset) continue
    const lo = Math.max(start, c.in_ms)
    const hi = Math.min(end, c.out_ms)
    if (hi > lo) out.push({ span: [c.at + lo - c.in_ms, c.at + hi - c.in_ms], clip: c })
  }
  return out
}

/** Which clip plays at a moment of the finished video, and the moment in its upload. Past the
 *  end is the last clip's last frame. */
export function clipAt(placed: Placed[], ms: number): { index: number; src: number } | null {
  if (!placed.length) return null
  for (let i = 0; i < placed.length; i++) {
    const c = placed[i]!
    if (ms < c.at + c.out_ms - c.in_ms) return { index: i, src: c.in_ms + Math.max(0, ms - c.at) }
  }
  const last = placed.length - 1
  return { index: last, src: placed[last]!.out_ms - 1 }
}

/**
 * What to do with the video at `t` ms into the upload playing, as clip `index` of the edit.
 *
 * - `at`: carry on; the playhead is at `ms` of the finished video.
 * - `next`: the clip is over — on to the next, at `src` of its upload (`sameUpload`: by
 *   seeking, else by switching source), the playhead at its start.
 * - `end`: the edit is over; stop, the playhead at its end.
 * - `back`: the element is well before the clip (a seek landed short); put it at its start.
 */
export type EditStep =
  | { kind: 'at'; ms: number }
  | { kind: 'next'; index: number; src: number; at: number; sameUpload: boolean }
  | { kind: 'end' }
  | { kind: 'back'; src: number }

//: How close to a clip's end counts as there: a time update or frame lands a little short.
const END_SLACK_MS = 10
//: How far before a clip the element may be before it is put back: a seek lands a little early.
const BEFORE_SLACK_MS = 150

export function stepEdit(list: readonly Placed[], index: number, t: number): EditStep {
  const c = list[Math.min(index, list.length - 1)]!
  if (t >= c.out_ms - END_SLACK_MS) {
    const next = list[index + 1]
    if (!next) return { kind: 'end' }
    return { kind: 'next', index: index + 1, src: next.in_ms, at: next.at, sameUpload: next.asset_id === c.asset_id }
  }
  if (t < c.in_ms - BEFORE_SLACK_MS) return { kind: 'back', src: c.in_ms }
  return { kind: 'at', ms: Math.round(c.at + Math.max(0, t - c.in_ms)) }
}

/**
 * The retime `[` (start here) or `]` (end here) asks for at `at`: on the line on screen, or in
 * a gap on the line coming up — so marking the start of a line you can hear approaching works
 * without selecting it first. Kept between the lines either side, and at least 200 ms long.
 */
export function markEdge(
  cues: readonly Cue[],
  live: Cue | null,
  at: number,
  edge: '[' | ']',
  duration: number,
): { id: string; startMs: number; durationMs: number } | null {
  const target = live ?? cues.find((c) => c.startMs >= at)
  if (!target) return null
  const i = cues.indexOf(target)
  if (edge === '[') {
    const floor = cues[i - 1]?.endMs ?? 0
    const start = Math.min(Math.max(at, floor), target.endMs - 200)
    return { id: target.id, startMs: start, durationMs: target.endMs - start }
  }
  const ceiling = cues[i + 1]?.startMs ?? duration
  const end = Math.max(Math.min(at, ceiling), target.startMs + 200)
  return { id: target.id, startMs: target.startMs, durationMs: end - target.startMs }
}

/** Times marked on lines and not saved yet, by line id. */
export type Marked = ReadonlyMap<string, { startMs: number; endMs: number }>

/**
 * The lines as last marked: each marked one at the times asked for, the rest as saved.
 *
 * A mark is saved by a plan refetch, and until it lands `cues` still has the old times. `]` at
 * 5 s then `[` at 3 s, a second apart, sent the start with the end as saved (6 s), and the 5 s
 * end was lost.
 */
export function withMarks(cues: readonly Cue[], marked: Marked): Cue[] {
  if (!marked.size) return [...cues]
  return cues.map((c) => {
    const m = marked.get(c.id)
    return m ? { ...c, startMs: m.startMs, endMs: m.endMs } : c
  })
}

/** One frame at 30 fps — what the arrow keys step. */
export const FRAME_MS = 1000 / 30

/** A cue as this screen thinks about it: text, and the window it is on screen for. */
export type Cue = {
  id: string
  /** The scene this is — `id` differs only when one line shows twice (a reused stretch). */
  sceneId: string
  /** The clip it is shown in, when the video has been edited. Its times map back through it. */
  clip: Placed | null
  text: string
  startMs: number
  endMs: number
  /** The same line in the other burnt-in languages. */
  translations: Record<string, string>
  /**
   * Which language this line is in, which is not always the project's source language: a
   * file can change language part way through, and the project records only the commonest.
   */
  spokenLanguage: string | null
}

/**
 * How a press on a word changes the selection, as text selection does everywhere: a click
 * selects that word alone, Shift extends from the last word clicked, Ctrl/⌘ adds or removes
 * one, and dragging selects the run from where the press began. Clicking toggled each word
 * on its own, so two clicks left two loose words selected rather than the stretch between.
 */
export type WordPick = 'only' | 'range' | 'toggle' | 'drag'

/**
 * The words selected after a press on word `id` (`how`), and the word the next run starts from.
 *
 * A run — Shift, or a drag — goes from the anchor, the word the last press started on, and
 * replaces what was selected, as dragging over text does; words already cut are skipped. A
 * toggle adds or takes away one word. A plain press selects that word alone, and a press on the
 * one word already selected lets it go.
 */
export function pickWords(
  was: ReadonlySet<string>,
  words: readonly { id: string }[],
  cut: ReadonlySet<string>,
  anchor: string | null,
  id: string,
  how: WordPick,
): { picked: ReadonlySet<string>; anchor: string | null } {
  if ((how === 'range' || how === 'drag') && anchor) {
    const a = words.findIndex((w) => w.id === anchor)
    const b = words.findIndex((w) => w.id === id)
    if (a >= 0 && b >= 0) {
      const next = new Set<string>()
      for (let i = Math.min(a, b); i <= Math.max(a, b); i++) {
        const w = words[i]!
        if (!cut.has(w.id)) next.add(w.id)
      }
      return { picked: next, anchor }
    }
  }
  if (how === 'toggle') {
    const next = new Set(was)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    return { picked: next, anchor: id }
  }
  return { picked: was.size === 1 && was.has(id) ? new Set<string>() : new Set([id]), anchor: id }
}

/** One spoken word as the transcript draws it. */
export type Token = {
  id: string
  text: string
  /** Taken out of the edit — drawn struck through. */
  cut: boolean
  /** Selected, ready to cut. */
  picked: boolean
  /** A hesitation still in the video — "um", "uh". */
  filler: boolean
  /** Measured by the engine rather than spread across the line. */
  timed: boolean
}

/** A line being dragged on the timeline, where it is now. */
export type DraggedLine = { id: string; startMs: number; endMs: number }

/** How far a drag has moved something, as the bubble over it says it: "+0.4 s". */
export const shift = (ms: number) => `${ms < 0 ? '−' : '+'}${(Math.abs(ms) / 1000).toFixed(1)} s`

/** This cue's line in one language. The primary is the scene's own text, not a translation. */
export function lineIn(cue: Cue, code: string, spoken: string | null): string {
  /*
   * Keyed off what was *spoken*, not off whichever track happens to be first.
   *
   * A scene's own text is the source language — the server's `_track` has always said so —
   * and every other language lives in `translations`. This used to compare against the
   * primary track instead, which was the same thing only while the primary track *was* the
   * source. The moment a project was a translation, the Burmese track asked for "the primary"
   * and got handed the English transcript, so the editor showed the original and no Burmese
   * appeared anywhere on the screen.
   */
  return code === spoken ? cue.text : (cue.translations[code] ?? cue.text)
}

/** The picture's place in the frame, as the framing puts it — or nothing, to cover it. */
export function placedIn(box: { w: number; h: number; left: number; top: number } | null, flip = false) {
  return box
    ? {
        width: `${box.w * 100}%`,
        height: `${box.h * 100}%`,
        left: `${box.left * 100}%`,
        top: `${box.top * 100}%`,
        //: Mirrored in its own box: the box is where the mirrored picture sits, as in `place`.
        ...(flip ? { transform: 'scaleX(-1)' } : {}),
      }
    : undefined
}

/**
 * How long a line needs to be on screen to be read.
 *
 * The same rule the server applies in `execution/timing.py`, so the count in the toolbar, the
 * marks on the rows and what "Fix the pace" actually does are all describing one thing. They
 * disagreed before: the row used a characters-per-second table baked into the client, at a
 * threshold of 75%, so a line the server would widen could show no mark at all.
 */
export function readableMs(text: string, cps: number): number {
  const [others, latin] = readingUnits(text)
  //: Latin text — letters, digits, spaces, punctuation — is read at Latin speed in any
  //: script: a brand name in a Burmese line reads as fast as in English (`timing.LATIN_CPS`).
  const ms = (others / cps + latin / Math.max(cps, LATIN_CPS)) * 1000
  return Math.max(700, Math.round(ms))
}

/** `timing.LATIN_CPS` on the server: English's own reading rate. */
const LATIN_CPS = 17

/**
 * The marks of canonical combining class 9 (virama) — Burmese ် and ္, the Indic viramas.
 * Listed because JavaScript cannot ask for a combining class; generated from Python's
 * `unicodedata.combining(ch) == 9`, which `timing.reading_units` asks directly.
 */
const VIRAMA =
  /[्্੍્୍்్್഻഼്්ฺ຺྄္်᜔᜕᜴្᩠᭄᮪᮫᯲᯳⵿꠆꠬꣄꥓꧀꫶꯭]/
const MARK = /\p{M}/u
const ASCII = /[\x20-\x7e]/

/**
 * What a reader spends time on: [letters of the line's own script, Latin characters].
 * `timing.reading_units` on the server, step for step — letters without their combining
 * marks, less a letter a virama-class mark closes ("လည်း" is one syllable, not two), a
 * non-Latin script's punctuation ("။"), and a space between two non-Latin letters.
 */
function readingUnits(text: string): [number, number] {
  const shown = [...text.trim()]
  let others = 0
  let latin = 0
  shown.forEach((ch, i) => {
    if (MARK.test(ch)) return
    for (let j = i + 1; j < shown.length && MARK.test(shown[j]!); j++) {
      if (VIRAMA.test(shown[j]!)) return
    }
    if (ASCII.test(ch)) {
      const between = ch === ' ' && i > 0 && i < shown.length - 1 && shown[i - 1]! > '~' && shown[i + 1]! > '~'
      if (!between) latin++
    } else if (!/\p{P}/u.test(ch)) {
      others++
    }
  })
  return [others, latin]
}

/**
 * `timing.TOLERANCE` on the server. Kept in step deliberately.
 *
 * Without it the two disagree in the worst direction: pressing "Fix the pace" widened
 * everything the server considered tight, and the screen still reported 32 lines too fast —
 * because the client was flagging cues that were a few milliseconds short of perfect. A
 * button that visibly does nothing is worse than no button.
 */
const PACE_TOLERANCE = 1.08

/**
 * The words that will be burnt onto the video, which are the words that have to be readable.
 *
 * `cue.text` is the scene's `script_line` — the transcript, in the language that was *spoken*.
 * On a translated video that is not what anyone sees, and measuring it against the target
 * language's reading rate compares an English sentence to a Burmese reading speed. It made the
 * editor report 32 lines too fast on a video the server had just fixed down to 3.
 */
export function burntIn(cue: Cue, language: string | undefined): string {
  if (!language) return cue.text
  return cue.translations?.[language] ?? cue.text
}

export function rushedAt(text: string, cps: number, windowMs: number): boolean {
  return windowMs * PACE_TOLERANCE < readableMs(text, cps)
}

/**
 * Where the creator's voice-overs are heard over the playing video, on the edit's clock,
 * merged as the export merges them (`ffmpeg.spoken_windows`, 250ms): what the video's sound
 * and the music dip under. One that freezes the picture is heard in its hold, not over it.
 */
/** The least a dub's line keeps of itself when the line before it is stretched over it. */
export const PUSHED_LEAST_MS = 500

/**
 * The latest line `i` may end. Never into the next line on a subtitled video: two captions
 * would be burnt in on top of each other. On a dub, up to all but `PUSHED_LEAST_MS` of it — the
 * next line is pushed along — because the voice is given its room by the next line's moment,
 * and that is how a line the voice is cut off in is given the time to be said whole.
 */
export function lineCeiling(cues: readonly Cue[], i: number, total: number, pushes: boolean): number {
  const next = cues[i + 1]
  if (!next) return total
  return pushes ? Math.max(next.startMs, next.endMs - PUSHED_LEAST_MS) : next.startMs
}

/** Where a voice being generated has got: the step running, and lines spoken of how many. */
export type VoiceProgress = { step: string | null; done: number | null; of: number | null }

/**
 * What a voice being generated is doing now, in a sentence: the count of lines spoken while
 * they are, else what the step is — or, before the server has said, the lines it will speak.
 */
export function voiceWorking(progress: VoiceProgress | null, lines: number): string {
  const plural = (n: number) => `${n} ${n === 1 ? 'line' : 'lines'}`
  if (progress?.step === 'separate') return 'Getting the video’s sound ready…'
  if (progress?.step === 'voice') return 'Putting the voice on the timeline…'
  if (progress?.of) return `Speaking ${Math.min(progress.done ?? 0, progress.of)} of ${plural(progress.of)}…`
  return `Speaking ${plural(lines)}…`
}

/**
 * The voice typed words are spoken in: the first of `wanted` that is there to use — the one
 * last spoken in, the video's own — else the creator's own, else the library's first.
 */
export function pickVoice(
  voices: readonly VoiceOut[],
  wanted: readonly (string | null | undefined)[],
): string | null {
  for (const id of wanted) if (id && voices.some((v) => v.id === id)) return id
  return (voices.find((v) => v.mine) ?? voices[0])?.id ?? null
}

export function voiceOverWindows(pieces: readonly VoiceOver[], total: number): [number, number][] {
  return mergeWindows(
    pieces
      .filter((p) => !p.freeze && (p.duration_ms ?? 0) > 0 && p.at_ms < total)
      .map((p) => [p.at_ms, Math.min(total, p.at_ms + (p.duration_ms ?? 0))] as [number, number]),
  )
}

/**
 * Stretches of time as the export joins them (`ffmpeg.spoken_windows`): in order, and any two
 * a breath apart (250ms or less) made one — a dub's lines and the creator's voice together.
 */
export function mergeWindows(spans: readonly (readonly [number, number])[]): [number, number][] {
  const out: [number, number][] = []
  for (const [a, b] of [...spans].sort((x, y) => x[0] - y[0])) {
    const last = out.at(-1)
    if (last && a - last[1] <= 250) last[1] = Math.max(last[1], b)
    else out.push([a, b])
  }
  return out
}

