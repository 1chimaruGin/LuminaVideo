import { describe, expect, it } from 'vitest'

import type { StickerLayerIn, StickerOut } from '@lumina/client'

import {
  clampStickerSize,
  laneRows,
  newSticker,
  stickerClock,
  stickerDrawn,
  stickerSpot,
  stickersShowingAt,
} from './stickers'

//: The catalogue's own bar, as `stickers/index.json` lists it.
const bar: StickerOut = {
  key: 'like-comment-subscribe-bell/bar',
  kind: 'like-comment-subscribe-bell',
  style: 'bar',
  url: '/stickers/like-comment-subscribe-bell/bar.webm',
  animated: true,
  duration_ms: 3850,
  width: 640,
  height: 360,
  box: [24, 126, 588, 108],
}
const still: StickerOut = { ...bar, key: 'bell/red', animated: false, duration_ms: 0 }

const placed = (over: Partial<StickerLayerIn> = {}): StickerLayerIn => ({
  id: 's',
  sticker: bar.key,
  size: 1,
  loop: true,
  start_ms: 1000,
  end_ms: 9000,
  at: {},
  ...over,
})

describe('a sticker’s clock', () => {
  it('starts its file when its window opens and starts over when it runs out', () => {
    expect(stickerClock(placed(), bar, 1000)).toBe(0)
    expect(stickerClock(placed(), bar, 2000)).toBe(1000)
    expect(stickerClock(placed(), bar, 1000 + 3850 + 250)).toBe(250)
  })

  it('played once, it holds its last frame', () => {
    const once = placed({ loop: false })
    expect(stickerClock(once, bar, 2000)).toBe(1000)
    expect(stickerClock(once, bar, 8000)).toBe(3849)
  })

  it('a still has no clock', () => {
    expect(stickerClock(placed({ sticker: still.key }), still, 5000)).toBe(0)
  })
})

describe('on the picture', () => {
  it('is sized as the renderer sizes it: its visible part, even pixels', () => {
    // `Placed.drawn` on a 1080-short frame gives the bar 432 × 80.
    expect(stickerDrawn(bar, 1, 1080)).toEqual([432, 80])
    expect(stickerDrawn(bar, 2, 1080)).toEqual([864, 158])
  })

  it('shows from its start up to, not at, its end', () => {
    const layers = [placed({ id: 'a' }), placed({ id: 'b', start_ms: 0, end_ms: null })]
    expect(stickersShowingAt(layers, 500)).toBe('b')
    expect(stickersShowingAt(layers, 1000)).toBe('a b')
    expect(stickersShowingAt(layers, 9000)).toBe('b')
  })

  it('in a shape it was never placed in, sits where it sits in another', () => {
    expect(stickerSpot(placed({ at: { '16:9': { x: 0.2, y: 0.3 } } }), '9:16')).toEqual({ x: 0.2, y: 0.3 })
    expect(stickerSpot(placed(), '9:16')).toEqual({ x: 0.5, y: 0.8 })
  })

  it('keeps its size inside what the server accepts', () => {
    expect(clampStickerSize(9)).toBe(2.5)
    expect(clampStickerSize(0.01)).toBe(0.25)
    expect(clampStickerSize(1.033)).toBe(1.05)
  })
})

describe('a new sticker', () => {
  it('starts at the playhead and runs at least four seconds', () => {
    const s = newSticker(bar, 0, '9:16', 2000, 60_000)
    expect([s.start_ms, s.end_ms]).toEqual([2000, 6000])
    expect(s.loop).toBe(true)
    expect(s.at).toEqual({ '9:16': { x: 0.5, y: 0.8 } })
  })

  it('near the end, moves earlier rather than running past it', () => {
    const s = newSticker(bar, 0, '9:16', 59_000, 60_000)
    expect([s.start_ms, s.end_ms]).toEqual([56_000, 60_000])
  })

  it('each one a step above the last', () => {
    expect(newSticker(bar, 1, '9:16', 0, 60_000).at?.['9:16']?.y).toBeCloseTo(0.65)
  })
})

describe('the timeline lane', () => {
  it('stacks bars that overlap in time, and keeps those that follow on one row', () => {
    const { row, rows } = laneRows(
      [
        placed({ id: 'a', start_ms: 0, end_ms: 4000 }),
        placed({ id: 'b', start_ms: 2000, end_ms: 6000 }),
        placed({ id: 'c', start_ms: 4000, end_ms: 8000 }),
        placed({ id: 'd', start_ms: 6000, end_ms: null }),
      ],
      60_000,
    )
    expect(rows).toBe(2)
    expect([row.get('a'), row.get('b'), row.get('c'), row.get('d')]).toEqual([0, 1, 0, 1])
  })
})
