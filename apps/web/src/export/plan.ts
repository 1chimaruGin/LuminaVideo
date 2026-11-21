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

import { framed, type Framing } from '../app/screens/captions/model'

export type Plan = ExportPlanOut
export type Rect = { x: number; y: number; w: number; h: number }

/** Even, as the server's `ceil(…/2)*2` makes a scaled side: H.264 wants even sides. */
const even = (n: number) => Math.max(2, Math.ceil(n / 2) * 2)

/** The picture's rectangle in the frame, in pixels — `ffmpeg.place`. */
export function pictureRect(plan: Plan, sourceW: number, sourceH: number): Rect {
  const f = plan.framing
  //: The server's string, as the editor's kinds: only where it sits and how far zoomed are read.
  const p = framed(sourceW / sourceH, plan.width / plan.height, {
    ...f,
    background: f.background as Framing['background'],
    flip: f.flip === true,
  })
  const w = even(p.w * plan.width)
  const h = even(p.h * plan.height)
  return { x: Math.trunc((plan.width - w) * f.x), y: Math.trunc((plan.height - h) * f.y), w, h }
}

/** The small frame the backdrop is blurred at — an eighth, even — and its blur, as
 *  `ffmpeg.place` makes them: the same picture for a sixty-fourth of the work. */
export function backdrop(plan: Plan): { w: number; h: number; sigma: number } {
  const w = Math.max(2, Math.round(plan.width / 8 / 2) * 2)
  const h = Math.max(2, Math.round(plan.height / 8 / 2) * 2)
  return { w, h, sigma: Math.max(0.3, (6 * plan.framing.blur) / 40) }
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

/** Every frame of the finished video, in order: when it is shown, and which piece and moment
 *  of its upload it shows. At the render's fixed rate, as the server's `fps` filter makes it:
 *  a 25 frames-a-second upload has some of its frames shown twice. */
export function frameTimes(plan: Plan): { piece: number; at: number; source: number }[] {
  const out: { piece: number; at: number; source: number }[] = []
  const step = 1000 / plan.fps
  let start = 0
  plan.pieces.forEach((p, piece) => {
    const length = p.end_ms - p.start_ms
    //: Not below 0: `ceil` of a hair under 0 is -0, which would stamp the first frame at -0.
    const first = Math.max(0, Math.ceil((start - 1e-6) / step))
    for (let n = first; n * step < start + length - 1e-6; n++) {
      //: `n * 1000 / fps`, not `n * step`: a third of a millisecond times 60 is not 2000.
      const at = (n * 1000) / plan.fps
      if (at >= plan.duration_ms) break
      out.push({ piece, at, source: p.start_ms + (at - start) })
    }
    start += length
  })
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
