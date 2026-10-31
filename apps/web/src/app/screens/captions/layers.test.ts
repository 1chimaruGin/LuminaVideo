import { describe, expect, it } from 'vitest'

import type { BlurIn, TextLayerIn } from '@lumina/client'

import { blursShowingAt, newBlur, newLayer, spotIn, textShowingAt } from './layers'

const layer = (id: string, text: string, start: number, end: number | null): TextLayerIn => ({
  ...newLayer(0, '9:16', null),
  id,
  text,
  start_ms: start,
  end_ms: end,
})

describe('text on the video', () => {
  const layers = [
    layer('title', 'ရန်ကုန်မြို့ရဲ့ ဈေးများ', 0, 3000),
    layer('part', 'အပိုင်း ၂', 3000, null),
    layer('blank', '   ', 0, null),
  ]

  it('shows a layer from its start up to, not at, its end', () => {
    expect(textShowingAt(layers, 0)).toBe('title')
    expect(textShowingAt(layers, 2999)).toBe('title')
    expect(textShowingAt(layers, 3000)).toBe('part')
  })

  it('an open end runs to the end of the video', () => {
    expect(textShowingAt(layers, 3_600_000)).toBe('part')
  })

  it('a layer with no words is never shown', () => {
    expect(textShowingAt(layers, 5000).split(' ')).not.toContain('blank')
  })

  it('a new one goes above a fitted picture, each a step below the last', () => {
    expect(newLayer(0, '9:16', 0.3).at).toEqual({ '9:16': { x: 0.5, y: 0.15 } })
    expect(newLayer(1, '9:16', 0.3).at?.['9:16']?.y).toBeCloseTo(0.22)
    expect(newLayer(0, '9:16', null).at?.['9:16']?.y).toBe(0.15)
  })

  it('in a shape it was never placed in, sits where it sits in another', () => {
    const l = { ...layer('t', 'x', 0, null), at: { '16:9': { x: 0.3, y: 0.4 } } }
    expect(spotIn(l, '9:16')).toEqual({ x: 0.3, y: 0.4 })
    expect(spotIn({ ...l, at: {} }, '9:16')).toEqual({ x: 0.5, y: 0.15 })
  })
})

describe('blurs', () => {
  const blur = (id: string, asset: string | null, start: number, end: number | null): BlurIn => ({
    ...newBlur(asset),
    id,
    start_ms: start,
    end_ms: end,
  })

  it('shows only those on the upload playing, in that upload’s time', () => {
    const blurs = [blur('a', 'one', 0, null), blur('b', 'two', 0, null), blur('c', null, 1000, 2000)]
    expect(blursShowingAt(blurs, 1500, 'one', 'one')).toBe('a c')
    expect(blursShowingAt(blurs, 1500, 'two', 'one')).toBe('b')
    expect(blursShowingAt(blurs, 2000, 'one', 'one')).toBe('a')
  })

  it('a new one goes across the bottom of the picture', () => {
    expect(newBlur(null)).toMatchObject({ x: 0.1, y: 0.78, w: 0.8, h: 0.14, asset_id: null })
  })
})
