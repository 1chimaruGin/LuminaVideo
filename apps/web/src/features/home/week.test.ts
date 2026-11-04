import { describe, expect, it } from 'vitest'

import type { ProjectOut } from '@lumina/client'

import { layWeek, mondayOf, nowAt, weekLabel } from './week'

const project = (id: string, recipe: string, created: string, edited?: string): ProjectOut =>
  ({
    id,
    title: id,
    recipe,
    language: 'en',
    current_plan_id: null,
    created_at: created,
    edited_at: edited ?? null,
  }) as ProjectOut

// Thursday 5 Nov 2026, noon local time.
const now = new Date(2026, 10, 5, 12)

describe('mondayOf', () => {
  it('is the Monday of the same week, at midnight', () => {
    expect(mondayOf(now)).toEqual(new Date(2026, 10, 2))
  })
  it('counts Sunday as the end of the week, not the start', () => {
    expect(mondayOf(new Date(2026, 10, 8, 23))).toEqual(new Date(2026, 10, 2))
  })
})

describe('layWeek', () => {
  it('leaves out videos last worked on before this week', () => {
    const old = project('a', 'dub', new Date(2026, 9, 20).toISOString())
    expect(layWeek([old], now)).toEqual([])
  })

  it('starts a video begun last week on Monday', () => {
    const p = project(
      'a',
      'dub',
      new Date(2026, 9, 28).toISOString(),
      new Date(2026, 10, 4).toISOString(),
    )
    const [track] = layWeek([p], now)
    expect(track!.bars[0]!.left).toBe(0)
    expect(track!.bars[0]!.width).toBeCloseTo(2 / 7)
  })

  it('gives a short session room for its name', () => {
    const p = project('a', 'dub', new Date(2026, 10, 3, 9).toISOString())
    expect(layWeek([p], now)[0]!.bars[0]!.width).toBeCloseTo(0.16)
  })

  it('puts overlapping bars of one lane on separate rows', () => {
    const a = project(
      'a',
      'dub',
      new Date(2026, 10, 2).toISOString(),
      new Date(2026, 10, 4).toISOString(),
    )
    const b = project('b', 'dub', new Date(2026, 10, 3).toISOString())
    const c = project('c', 'dub', new Date(2026, 10, 6).toISOString())
    const [track] = layWeek([a, b, c], now)
    expect(track!.rows).toBe(2)
    expect(track!.bars.map((x) => x.row)).toEqual([0, 1, 0])
  })

  it('keeps the lanes in their fixed order and skips empty ones', () => {
    const dub = project('a', 'dub', new Date(2026, 10, 3).toISOString())
    const sub = project('b', 'subtitle_only', new Date(2026, 10, 3).toISOString())
    expect(layWeek([dub, sub], now).map((t) => t.name)).toEqual(['Subtitle', 'Dub'])
  })

  it('keeps a bar that starts late on Sunday inside the week', () => {
    const p = project('a', 'dub', new Date(2026, 10, 8, 22).toISOString())
    const bar = layWeek([p], now)[0]!.bars[0]!
    expect(bar.left + bar.width).toBeLessThanOrEqual(1)
  })
})

describe('nowAt and weekLabel', () => {
  it('puts Thursday noon a little past halfway', () => {
    expect(nowAt(now)).toBeCloseTo(3.5 / 7)
  })
  it('names the week', () => {
    expect(weekLabel(now)).toBe('2 – 8 Nov')
    expect(weekLabel(new Date(2026, 9, 29))).toBe('26 Oct – 1 Nov')
  })
})
