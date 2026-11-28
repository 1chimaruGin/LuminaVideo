/**
 * The browser export's arithmetic, pinned to the server's answers: where `ffmpeg.place` puts
 * the picture, the size `place` blurs the backdrop at, where `_brand` puts the mark, and the
 * frames of a 30 frames-a-second render.
 */
import { describe, expect, it } from 'vitest'

import type { BlurOut, PlanStickerOut } from '@lumina/client'

import {
  backdrop,
  behindPicture,
  blurIn,
  blurOn,
  cannotMakeHere,
  card,
  captionAt,
  coverCrop,
  framePictures,
  frameTimes,
  markRect,
  middleBand,
  panelPictures,
  pictureRect,
  pictureStretched,
  sidePanels,
  stickerMoment,
  stickerOn,
  type Plan,
} from './plan'

function plan(over: Partial<Plan> = {}): Plan {
  return {
    width: 1080,
    height: 1920,
    fps: 30,
    bitrate: 4_000_000,
    duration_ms: 5000,
    framing: { x: 0.5, y: 0.5, zoom: 1, background: 'blur', color: '#000000', blur: 40 },
    pieces: [],
    captions: [],
    sound_asset_id: null,
    mark: null,
    unsupported: [],
    ...over,
  }
}

describe('pictureRect', () => {
  it('fits a wide upload across a tall frame, centred, as the server scales it', () => {
    //: s = min(1080/1280, 1920/720) = 0.84375: 1080 x 607.5, made even upward to 608.
    expect(pictureRect(plan(), 1280, 720)).toEqual({ x: 0, y: 656, w: 1080, h: 608 })
  })

  it('zoomed past the frame and moved, it hangs off the edge by the same amount', () => {
    const p = plan({ framing: { x: 0.2, y: 0.5, zoom: 1.5, background: 'black', color: '#000000', blur: 40 } })
    //: 1620 x 911.25 → 912; (1080 - 1620) * 0.2 = -108, the crop's x = 108 on the server.
    expect(pictureRect(p, 1280, 720)).toEqual({ x: -108, y: 504, w: 1620, h: 912 })
  })
})

describe('backdrop', () => {
  it('is an eighth of the frame, even, blurred as `Framing.backdrop_sigma`', () => {
    expect(backdrop(plan())).toEqual({ w: 136, h: 240, sigma: 6, filter: 'blur(6px) brightness(0.880)' })
  })

  it('is the whole frame, sharp, below `SHARP_BELOW`, as the server makes it', () => {
    const at = (blur: number) => backdrop(plan({ framing: { ...plan().framing, blur } }))
    //: 0 is the footage itself, zoomed: not blurred at all.
    expect(at(0)).toMatchObject({ w: 1080, h: 1920, sigma: 0, filter: 'brightness(0.880)' })
    //: 10 at an eighth is sigma 1.5; at full size, eight times that — the server's 12.00.
    expect(at(10)).toMatchObject({ w: 1080, h: 1920, sigma: 12 })
    expect(at(15)).toMatchObject({ w: 136, h: 240 })
  })

  it('is darkened as much as chosen', () => {
    const at = (dim: number) => backdrop(plan({ framing: { ...plan().framing, dim } })).filter
    expect(at(0)).toBe('blur(6px) brightness(1.000)')
    expect(at(50)).toBe('blur(6px) brightness(0.500)')
  })

  it('crops the middle of the upload that covers it', () => {
    //: A 1280x720 upload covering 136x240 is cut to its middle 405x720.
    const c = coverCrop(1280, 720, 136, 240)
    expect(c.h).toBe(720)
    expect(c.w).toBeCloseTo(408, 0)
    expect(c.x).toBeCloseTo((1280 - c.w) / 2, 6)
  })
})

describe('three panels', () => {
  const panels = (over: Partial<Plan['framing']> = {}) =>
    plan({ framing: { ...plan().framing, panels: true, panel_size: 25, ...over } })

  it('frames the picture in the middle band, as `ffmpeg.place` does', () => {
    //: Sides of 480 and a middle of 960: a 16:9 upload fitted is 1080x608, centred at 480+176.
    expect(pictureRect(panels(), 1920, 1080)).toEqual({ x: 0, y: 656, w: 1080, h: 608 })
    expect(middleBand(panels())).toEqual({ x: 0, y: 480, w: 1080, h: 960 })
  })

  it('makes the backdrop of the middle band', () => {
    expect(backdrop(panels())).toMatchObject({ w: 136, h: 120 })
  })

  it('covers each side band, zoomed and moved as `_panels` crops it', () => {
    const [top, bottom] = sidePanels(panels({ bottom_zoom: 2 }), 1920, 1080)
    expect(top).toEqual({
      band: { x: 0, y: 0, w: 1080, h: 480 },
      picture: { x: 0, y: -64, w: 1080, h: 608 },
      image: null,
      fill: null,
    })
    expect(bottom).toEqual({
      band: { x: 0, y: 1440, w: 1080, h: 480 },
      picture: { x: -540, y: 1440 - 368, w: 2160, h: 1216 },
      image: null,
      fill: null,
    })
  })

  it('covers a band with the picture put there, by the picture’s own shape', () => {
    const id = '0f5c2a8e-4b1d-4c3e-9a77-1d2e3f405162'
    const p = panels({ top_image: id })
    //: A square picture over a 1080x480 band covers it 1080 square, its middle kept.
    const [top, bottom] = sidePanels(p, 1920, 1080, { top: { w: 500, h: 500 } })
    expect(top).toEqual({
      band: { x: 0, y: 0, w: 1080, h: 480 },
      picture: { x: 0, y: -300, w: 1080, h: 1080 },
      image: id,
      fill: null,
    })
    expect(bottom!.image).toBeNull()
    expect(panelPictures(p)).toEqual([id])
    expect(panelPictures(plan({ framing: { ...plan().framing, top_image: id } }))).toEqual([])
  })

  it('fills an empty panel with the background’s colour, and fetches no picture for it', () => {
    const id = '0f5c2a8e-4b1d-4c3e-9a77-1d2e3f405162'
    const p = panels({ top_none: true, top_image: id, background: 'color', color: '#123456' })
    const [top, bottom] = sidePanels(p, 1920, 1080)
    expect([top!.fill, top!.image]).toEqual(['#123456', null])
    expect(bottom!.fill).toBeNull()
    expect(panelPictures(p)).toEqual([])
    expect(sidePanels(panels({ bottom_none: true }), 1920, 1080)[1]!.fill).toBe('#000000')
  })

  it('is no panels unless they are chosen', () => {
    expect(sidePanels(plan(), 1920, 1080)).toEqual([])
    expect(middleBand(plan())).toEqual({ x: 0, y: 0, w: 1080, h: 1920 })
  })
})

describe('framePictures', () => {
  const a = '0f5c2a8e-4b1d-4c3e-9a77-1d2e3f405162'
  const b = '1a2b3c4d-4b1d-4c3e-9a77-1d2e3f405162'

  it('fetches the background picture only when that is the background', () => {
    const f = { ...plan().framing, background: 'image', background_image: a }
    expect(framePictures(plan({ framing: f }))).toEqual([a])
    expect(behindPicture(plan({ framing: f }))).toBe(a)
    expect(framePictures(plan({ framing: { ...f, background: 'blur' } }))).toEqual([])
  })

  it('fetches nothing once the picture is taken off, and is stretched only when asked', () => {
    //: The server's "" for no picture (`FramingOut`).
    const f = { ...plan().framing, background: 'image', background_image: '' }
    expect(framePictures(plan({ framing: f }))).toEqual([])
    expect(behindPicture(plan({ framing: f }))).toBeNull()
    expect(pictureStretched(plan({ framing: { ...f, image_stretch: true } }))).toBe(true)
    expect(pictureStretched(plan())).toBe(false)
  })

  it('fetches a picture used twice once', () => {
    const f = { ...plan().framing, background: 'image', background_image: a, panels: true, top_image: a, bottom_image: b }
    expect(framePictures(plan({ framing: f }))).toEqual([a, b])
  })
})

describe('card', () => {
  it('is no card unless one is chosen', () => {
    expect(card(plan())).toEqual({ glow: 0, border: 0, color: '#ffffff' })
  })

  it('sizes the glow and border as `Framing.glow_px` and `border_px` do', () => {
    //: The server's answers for a 1080x1920 frame: round(1.0*0.05*1080), round(0.5*0.02*1080).
    const f = { ...plan().framing, glow: 100, border: 50, border_color: '#ffcc00' }
    expect(card(plan({ framing: f }))).toEqual({ glow: 54, border: 11, color: '#ffcc00' })
  })
})

describe('markRect', () => {
  it('our mark is a width and keeps its shape, bottom right', () => {
    const r = markRect(plan(), { asset_id: 'm', width: 225, height: null, inset: 45 }, 400, 100)
    expect(r).toEqual({ x: 1080 - 225 - 45, y: 1920 - 56 - 45, w: 225, h: 56 })
  })

  it('a creator’s logo fits inside its box', () => {
    const r = markRect(plan(), { asset_id: 'm', width: 256, height: 80, inset: 45 }, 300, 300)
    expect(r).toEqual({ x: 1080 - 80 - 45, y: 1920 - 80 - 45, w: 80, h: 80 })
  })
})

describe('frameTimes', () => {
  it('is 30 a second through the edit, each frame taken from its piece’s own time', () => {
    const p = plan({
      pieces: [
        { asset_id: 'red', start_ms: 1000, end_ms: 3000, blurs: [] },
        { asset_id: 'blue', start_ms: 0, end_ms: 2000, blurs: [] },
        { asset_id: 'red', start_ms: 3000, end_ms: 4000, blurs: [] },
      ],
    })
    const frames = frameTimes(p)
    expect(frames).toHaveLength(150)
    expect(frames[0]).toEqual({ piece: 0, at: 0, shown: 0, source: 1000 })
    expect(frames[60]).toEqual({ piece: 1, at: 2000, shown: 2000, source: 0 })
    expect(frames[120]!.piece).toBe(2)
    expect(frames[120]!.source).toBeCloseTo(3000, 6)
  })

  it('stops at the video’s length', () => {
    const p = plan({ duration_ms: 1000, pieces: [{ asset_id: 'a', start_ms: 0, end_ms: 4000, blurs: [] }] })
    expect(frameTimes(p)).toHaveLength(30)
  })

  it('stands still through a hold on the frame before it, then carries on where it stopped', () => {
    //: Four seconds laid out, held for two at 1s: six seconds in all.
    const p = plan({
      duration_ms: 6000,
      pieces: [{ asset_id: 'a', start_ms: 10_000, end_ms: 14_000, blurs: [] }],
      holds: [{ at_ms: 1000, ms: 2000 }],
    })
    const frames = frameTimes(p)
    expect(frames).toHaveLength(180)
    const held = frames.filter((f) => f.at >= 1000 && f.at < 3000)
    expect(held).toHaveLength(60)
    //: One picture, the last before the hold, with what was on it.
    expect(new Set(held.map((f) => f.source)).size).toBe(1)
    expect(held[0]!.shown).toBeLessThan(1000)
    expect(held[0]!.shown).toBeGreaterThan(1000 - 1000 / 30)
    //: After it, the video goes on from its moment: 3s out is 1s laid out.
    const after = frames.find((f) => f.at === 3000)!
    expect(after.shown).toBeCloseTo(1000, 6)
    expect(after.source).toBeCloseTo(11_000, 6)
    expect(frames.at(-1)!.shown).toBeLessThan(4000)
  })
})

describe('captionAt', () => {
  const p = plan({
    captions: [
      { asset_id: 'a', start_ms: 500, end_ms: 1500 },
      { asset_id: 'b', start_ms: 2500, end_ms: 3500 },
    ],
  })
  it('finds the caption on screen, and none between them', () => {
    expect(captionAt(p, 0)).toBe(-1)
    expect(captionAt(p, 500)).toBe(0)
    expect(captionAt(p, 1500)).toBe(-1)
    expect(captionAt(p, 3000, 1)).toBe(1)
  })
})

describe('cannotMakeHere', () => {
  it('names what only the server draws, and nothing when there is none', () => {
    expect(cannotMakeHere(plan())).toBeNull()
    //: Blurred regions are drawn here now: only what the server says it cannot hand over.
    const blurred = plan({
      unsupported: ['stickers', 'shapes'],
      pieces: [{ asset_id: 'a', start_ms: 0, end_ms: 1000, blurs: [region()] }],
    })
    expect(cannotMakeHere(blurred)).toBe('This video has stickers and shapes, which only our server can draw so far.')
  })
})

function region(over: Partial<BlurOut> = {}): BlurOut {
  return { x: 0.1, y: 0.8, w: 0.5, h: 0.1, shape: 'rect', strength: 40, start_ms: 0, end_ms: null, asset_id: null, ...over }
}

describe('blurIn', () => {
  it('is the region on its picture, its radius the server’s sigma, scaled to the frame', () => {
    //: A 1280x720 upload drawn 1080x608 at (0, 656): strength 40 is a `gblur` sigma of
    //: 0.4 x 0.06 x 720 x 1.5 = 25.92 on the upload, and 1080/1280 of that in the frame.
    const on = { x: 0, y: 656, w: 1080, h: 608 }
    const b = blurIn(region(), on, 720, 1080 / 1280)
    expect(b.x).toBeCloseTo(108, 6)
    expect(b.y).toBeCloseTo(656 + 0.8 * 608, 6)
    expect(b.w).toBeCloseTo(540, 6)
    expect(b.radius).toBeCloseTo(25.92 * (1080 / 1280), 6)
  })

  it('never blurs less than the server’s floor of a sigma of 1', () => {
    expect(blurIn(region({ strength: 0 }), { x: 0, y: 0, w: 100, h: 100 }, 100, 1).radius).toBe(1)
  })
})

describe('blurOn', () => {
  it('is on from its start, to its end when it has one, ends included', () => {
    expect(blurOn(region({ start_ms: 500, end_ms: 2500 }), 499)).toBe(false)
    expect(blurOn(region({ start_ms: 500, end_ms: 2500 }), 2500)).toBe(true)
    expect(blurOn(region({ start_ms: 500, end_ms: 2500 }), 2501)).toBe(false)
    expect(blurOn(region({ start_ms: 500 }), 99_000)).toBe(true)
  })
})

describe('stickerMoment', () => {
  const s: PlanStickerOut = {
    asset_id: 's', crop: [0, 0, 10, 10], x: 0, y: 0, w: 10, h: 10, start_ms: 1000, end_ms: 9000, loop: true, animated: true,
  }
  it('plays from its start, and over again when it loops', () => {
    expect(stickerMoment(s, 1000, 3850)).toBe(0)
    expect(stickerMoment(s, 1000 + 3850 + 100, 3850)).toBe(100)
  })
  it('holds its last frame when it plays once', () => {
    expect(stickerMoment({ ...s, loop: false }, 1000 + 5000, 3850)).toBe(3849)
  })
  it('is on screen through its window', () => {
    expect(stickerOn(s, 999)).toBe(false)
    expect(stickerOn(s, 9000)).toBe(true)
  })
})
