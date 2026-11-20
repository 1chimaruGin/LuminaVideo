/**
 * The browser export's arithmetic, pinned to the server's answers: where `ffmpeg.place` puts
 * the picture, the size `place` blurs the backdrop at, where `_brand` puts the mark, and the
 * frames of a 30 frames-a-second render.
 */
import { describe, expect, it } from 'vitest'

import { backdrop, cannotMakeHere, captionAt, coverCrop, frameTimes, markRect, pictureRect, type Plan } from './plan'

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
    expect(backdrop(plan())).toEqual({ w: 136, h: 240, sigma: 6 })
    expect(backdrop(plan({ framing: { ...plan().framing, blur: 0 } })).sigma).toBe(0.3)
  })

  it('crops the middle of the upload that covers it', () => {
    //: A 1280x720 upload covering 136x240 is cut to its middle 405x720.
    const c = coverCrop(1280, 720, 136, 240)
    expect(c.h).toBe(720)
    expect(c.w).toBeCloseTo(408, 0)
    expect(c.x).toBeCloseTo((1280 - c.w) / 2, 6)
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
    expect(frames[0]).toEqual({ piece: 0, at: 0, source: 1000 })
    expect(frames[60]).toEqual({ piece: 1, at: 2000, source: 0 })
    expect(frames[120]!.piece).toBe(2)
    expect(frames[120]!.source).toBeCloseTo(3000, 6)
  })

  it('stops at the video’s length', () => {
    const p = plan({ duration_ms: 1000, pieces: [{ asset_id: 'a', start_ms: 0, end_ms: 4000, blurs: [] }] })
    expect(frameTimes(p)).toHaveLength(30)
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
    const blurred = plan({
      unsupported: ['stickers'],
      pieces: [
        {
          asset_id: 'a',
          start_ms: 0,
          end_ms: 1000,
          blurs: [{ x: 0, y: 0, w: 0.1, h: 0.1, shape: 'rect', strength: 40, start_ms: 0, end_ms: null, asset_id: null }],
        },
      ],
    })
    expect(cannotMakeHere(blurred)).toBe('This video has stickers and blurred regions, which only our server can draw so far.')
  })
})
