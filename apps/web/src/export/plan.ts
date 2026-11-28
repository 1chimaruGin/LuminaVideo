/**
 * An export made in this browser: the arithmetic of the description the server wrote
 * (`compose.export_plan` on the server, `GET /renders/{id}/plan`), with nothing in it that
 * draws or encodes — so it is tested here against the server's own answers.
 *
 * Where the picture sits is the editor's `framed`, which is the server's `picture_rect`. The
 * backdrop, the mark and the timing follow `ffmpeg.place`, `captions.overlay._brand` and the
 * render's 30 frames a second.
 */
import type { BlurOut, ExportPlanOut, MarkOut, PlanStickerOut } from '@lumina/client'

import {
  backdropOf,
  backgroundPicture,
  bandsPx,
  cardPx,
  FITTED,
  framed,
  type Framing,
  panelFill,
  panelShows,
} from '../app/screens/captions/model'

export type Plan = ExportPlanOut
export type Rect = { x: number; y: number; w: number; h: number }

/** Even, as the server's `ceil(…/2)*2` makes a scaled side: H.264 wants even sides. */
const even = (n: number) => Math.max(2, Math.ceil(n / 2) * 2)

/** The picture's rectangle in the frame, in pixels — `ffmpeg.place`. */
export function pictureRect(plan: Plan, sourceW: number, sourceH: number): Rect {
  const f = framingOf(plan)
  //: Framed in the middle band with three panels, the whole frame without (`Framing.bands`).
  const { side, mid } = bandsPx(f, plan.height)
  const p = framed(sourceW / sourceH, plan.width / mid, f)
  const w = even(p.w * plan.width)
  const h = even(p.h * mid)
  return { x: Math.trunc((plan.width - w) * f.x), y: side + Math.trunc((mid - h) * f.y), w, h }
}

/** The server's framing, as the editor's kinds, with what an older server left out filled in. */
function framingOf(plan: Plan): Framing {
  const f = plan.framing
  return {
    ...FITTED,
    ...Object.fromEntries(Object.entries(f).filter(([, v]) => v != null)),
    background: f.background as Framing['background'],
    flip: f.flip === true,
    panels: f.panels === true,
  }
}

/**
 * The side panels with three panels, none without: each its band of the frame and where the
 * upload is drawn to cover it — `_panels`' `scale` then `crop`, in pixels. The picture hangs
 * past its band, so it is drawn clipped to it.
 */
export function sidePanels(
  plan: Plan,
  sourceW: number,
  sourceH: number,
  //: The pictures' own sizes, for a panel showing one in place of the footage.
  pictures: Partial<Record<'top' | 'bottom', { w: number; h: number }>> = {},
): { band: Rect; picture: Rect; image: string | null; fill: string | null }[] {
  const f = framingOf(plan)
  if (!f.panels) return []
  const { side, mid } = bandsPx(f, plan.height)
  const W = plan.width
  const one = (which: 'top' | 'bottom', top: number) => {
    const shows = panelShows(f, which)
    const image = shows === 'picture' ? f[`${which}_image`] : null
    const own = image ? pictures[which] : undefined
    const [iw, ih] = own ? [own.w, own.h] : [sourceW, sourceH]
    const s = Math.max(W / iw, side / ih) * f[`${which}_zoom`]
    const w = even(iw * s)
    const h = even(ih * s)
    return {
      band: { x: 0, y: top, w: W, h: side },
      picture: {
        x: 0 - Math.trunc((w - W) * f[`${which}_x`]),
        y: top - Math.trunc((h - side) * f[`${which}_y`]),
        w,
        h,
      },
      image,
      //: Nothing in it: the background's colour (`_panels`).
      fill: shows === 'none' ? panelFill(f) : null,
    }
  }
  return [one('top', 0), one('bottom', side + mid)]
}

/** Every upload the framing draws: the side panels' pictures and the background's. */
export function framePictures(plan: Plan): string[] {
  const behind = backgroundPicture(framingOf(plan))
  return [...new Set([...panelPictures(plan), ...(behind ? [behind] : [])])]
}

/** Whether the background picture is stretched to its space rather than cropped to cover it. */
export const pictureStretched = (plan: Plan): boolean => framingOf(plan).image_stretch === true

/** The background picture, as its asset's id, when that is the background. */
export const behindPicture = (plan: Plan): string | null => backgroundPicture(framingOf(plan))

/** The pictures put in the side panels, by their asset's id — none without panels. */
export function panelPictures(plan: Plan): string[] {
  const f = framingOf(plan)
  if (!f.panels) return []
  return (['top', 'bottom'] as const)
    .filter((which) => panelShows(f, which) === 'picture')
    .map((which) => f[`${which}_image`])
    .filter((id): id is string => Boolean(id))
}

/** The middle band, where the picture and its backdrop are: the whole frame without panels. */
export function middleBand(plan: Plan): Rect {
  const { side, mid } = bandsPx(framingOf(plan), plan.height)
  return { x: 0, y: side, w: plan.width, h: mid }
}

/** The picture as a card in this export: its glow's blur and its border's thickness, in pixels
 *  of the frame, as `Framing.glow_px` and `border_px` make them — 0 for none. */
export function card(plan: Plan): { glow: number; border: number; color: string } {
  const f = plan.framing
  return { ...cardPx(f, plan.width, plan.height), color: f.border_color ?? '#ffffff' }
}

/** The frame the backdrop is made at — an eighth, even, or the whole frame where it is blurred
 *  little enough to be sharp (`backdropOf`) — its blur, and how much it is darkened, as
 *  `ffmpeg.place` makes them. `filter` is the canvas filter that draws it. */
export function backdrop(plan: Plan): { w: number; h: number; sigma: number; filter: string } {
  const { shrink, sigma } = backdropOf(plan.framing.blur)
  //: Of the middle band, which `place` frames as a whole frame when there are panels.
  const band = middleBand(plan)
  const w = Math.max(2, Math.round(band.w / shrink / 2) * 2)
  const h = Math.max(2, Math.round(band.h / shrink / 2) * 2)
  //: `eq=brightness` on the server is a shift; a filter can only scale, and this is the
  //: nearest a canvas comes to it.
  const dim = Math.max(0, 1 - (plan.framing.dim ?? 12) / 100)
  const filter = `${sigma > 0 ? `blur(${sigma}px) ` : ''}brightness(${dim.toFixed(3)})`
  return { w, h, sigma, filter }
}

/** The part of the source that covers the backdrop's frame, centred — `scale` then `crop`. */
export function coverCrop(sourceW: number, sourceH: number, frameW: number, frameH: number): Rect {
  const scale = Math.max(frameW / sourceW, frameH / sourceH)
  const w = frameW / scale
  const h = frameH / scale
  return { x: (sourceW - w) / 2, y: (sourceH - h) / 2, w, h }
}

/** The mark's rectangle, for an image `imgW` by `imgH` — `captions.overlay._brand`. */
export function markRect(plan: Plan, mark: MarkOut, imgW: number, imgH: number): Rect {
  let w: number
  let h: number
  if (mark.height == null) {
    w = mark.width
    h = Math.round((imgH * w) / imgW)
  } else {
    const s = Math.min(mark.width / imgW, mark.height / imgH)
    w = Math.round(imgW * s)
    h = Math.round(imgH * s)
  }
  return { x: plan.width - w - mark.inset, y: plan.height - h - mark.inset, w, h }
}

/** Every frame of the finished video, in order: when it is shown (`at`), the moment of the
 *  video as laid out that it shows (`shown` — what the captions, text and stickers follow),
 *  and which piece and moment of its upload that is. At the render's fixed rate, as the
 *  server's `fps` filter makes it: a 25 frames-a-second upload has some of its frames shown
 *  twice. Inside a hold (`plan.holds`) the picture and everything on it stand still on the
 *  last frame before it, as the server's `tpad` holds it, while `at` runs on. */
export function frameTimes(plan: Plan): { piece: number; at: number; shown: number; source: number }[] {
  const out: { piece: number; at: number; shown: number; source: number }[] = []
  const step = 1000 / plan.fps
  const holds = [...(plan.holds ?? [])].sort((a, b) => a.at_ms - b.at_ms)
  const starts: number[] = []
  let laid = 0
  for (const p of plan.pieces) {
    starts.push(laid)
    laid += p.end_ms - p.start_ms
  }
  let piece = 0
  for (let n = 0; ; n++) {
    //: `n * 1000 / fps`, not `n * step`: a third of a millisecond times 60 is not 2000.
    const at = (n * 1000) / plan.fps
    if (at >= plan.duration_ms) break
    //: Back to the video as laid out: before a hold, less the holds already past; in one,
    //: half a frame before its moment — the last frame the cut keeps.
    let shown = at
    let past = 0
    for (const h of holds) {
      if (at < h.at_ms + past) break
      if (at < h.at_ms + past + h.ms) {
        shown = h.at_ms - step / 2 + past
        break
      }
      past += h.ms
    }
    shown -= past
    if (shown >= laid - 1e-6) break
    while (piece + 1 < plan.pieces.length && shown >= starts[piece + 1]! - 1e-6) piece++
    const p = plan.pieces[piece]!
    out.push({ piece, at, shown: Math.max(0, shown), source: p.start_ms + Math.max(0, shown - starts[piece]!) })
  }
  return out
}

/** The caption on screen at `ms` of the finished video, by its index, or -1: the captions are
 *  in order and do not overlap, so the search moves on from where the last one was found. */
export function captionAt(plan: Plan, ms: number, from = 0): number {
  return timedAt(plan.captions, ms, from)
}

/** The still on screen at `ms` in a timed track — the captions, the text layers — by index,
 *  or -1; the same search as `captionAt`. */
export function timedAt(track: readonly { start_ms: number; end_ms: number }[], ms: number, from = 0): number {
  for (let i = Math.max(0, from); i < track.length; i++) {
    const c = track[i]!
    if (ms < c.start_ms) return -1
    if (ms < c.end_ms) return i
  }
  return -1
}

/** A region's blur at full strength, as a share of the picture's short side — `BLUR_REACH`. */
const BLUR_REACH = 0.06
/** `GBLUR_PER_CSS`: the server's sigma is the editor's CSS radius times this. */
const GBLUR_PER_CSS = 1.5

/** A blur region where it is drawn: its rectangle in the frame, and the `blur()` radius in
 *  frame pixels — `ffmpeg.blur_chain`'s sigma, measured on the region's own picture. `on` is
 *  that picture's place in the frame (the frame itself, for the cover); `short` its short side
 *  in its own pixels.
 *
 *  The sigma itself, not the editor's CSS radius: a canvas's `blur(r)` is a Gaussian of
 *  standard deviation `r` pixels, as `gblur`'s is — the 1.5 between them is the editor's
 *  `backdrop-filter` on a scaled-down preview. Divided by it here, the cover came out visibly
 *  sharper than the server's (21 November). */
export function blurIn(b: BlurOut, on: Rect, short: number, scale: number): Rect & { radius: number } {
  const radius = Math.max(1, (b.strength / 100) * BLUR_REACH * short * GBLUR_PER_CSS) * scale
  return { x: on.x + b.x * on.w, y: on.y + b.y * on.h, w: b.w * on.w, h: b.h * on.h, radius }
}

/** Whether a region is blurred at `ms` of its own clock: from its start, to its end if it has
 *  one — `between`, ends included, as the server's `enable` reads. */
export const blurOn = (b: BlurOut, ms: number) => ms >= b.start_ms && (b.end_ms == null || ms <= b.end_ms)

/** Whether a sticker is on screen at `ms` of the finished video. */
export const stickerOn = (s: PlanStickerOut, ms: number) => ms >= s.start_ms && ms <= s.end_ms

/** The moment of a sticker's own file to show at `ms` of the finished video: from its start,
 *  over again when it loops, its last frame held when it does not. */
export function stickerMoment(s: PlanStickerOut, ms: number, fileMs: number): number {
  const local = Math.max(0, ms - s.start_ms)
  if (fileMs <= 0) return 0
  return s.loop ? local % fileMs : Math.min(local, fileMs - 1)
}

/** Why this export cannot be made here yet, in words for the creator — or null when it can. */
export function cannotMakeHere(plan: Plan): string | null {
  const reasons = [...plan.unsupported]
  if (!reasons.length) return null
  const list = reasons.length > 1 ? `${reasons.slice(0, -1).join(', ')} and ${reasons.at(-1)}` : reasons[0]
  return `This video has ${list}, which only our server can draw so far.`
}
