/**
 * The screen's copy of the cut rules gives the server's answers — the same cases as
 * `services/lumina/tests/domain/test_split.py`, the same numbers.
 */
import { describe, expect, it } from 'vitest'

import { MIN_EPISODE_MS, defaultName, episodes, place, snap, suggest } from './split'

const EVERY_2S = Array.from({ length: 300 }, (_, i) => i * 2_000)

describe('snap', () => {
  it('is the nearest keyframe, and the earlier one on a tie', () => {
    expect(snap(4_900, [0, 2_000, 4_000, 6_000])).toBe(4_000)
    expect(snap(5_100, [0, 2_000, 4_000, 6_000])).toBe(6_000)
    expect(snap(5_000, [0, 2_000, 4_000, 6_000])).toBe(4_000)
    expect(snap(99_000, [0, 2_000])).toBe(2_000)
    expect(snap(1_234, [])).toBe(1_234)
  })
})

describe('place', () => {
  it('puts a cut on a keyframe inside the pause near its target', () => {
    expect(place(300_000, [[290_000, 293_000]], EVERY_2S)).toBe(292_000)
  })
  it('takes a longer pause over a nearer short one, clear of the speech', () => {
    expect(place(300_000, [[300_900, 301_500], [330_000, 334_000]], EVERY_2S)).toBe(332_000)
  })
  it('counts pauses past a good length as equal, so the nearer wins', () => {
    expect(place(300_000, [[250_000, 262_000], [296_000, 299_000]], EVERY_2S)).toBe(298_000)
  })
  it('stays near the target inside a long pause, and clear of speech', () => {
    expect(place(300_000, [[250_000, 340_000]], EVERY_2S)).toBe(300_000)
    expect(place(345_000, [[250_000, 340_000]], EVERY_2S)).toBe(338_000)
  })
  it('pulls toward a pause with no keyframe in it', () => {
    const sparse = Array.from({ length: 60 }, (_, i) => i * 10_000)
    expect(place(300_000, [[312_000, 313_000]], sparse)).toBe(310_000)
  })
  it('falls back to the keyframe nearest the target', () => {
    expect(place(300_500, [[10_000, 12_000]], EVERY_2S)).toBe(300_000)
  })
})

describe('suggest', () => {
  const second = (ms: number) => Array.from({ length: ms / 1_000 }, (_, i) => i * 1_000)
  it('shares the video evenly between episodes of about the length asked', () => {
    expect(suggest(1_440_000, [], second(1_440_000), { everyMs: 600_000 })).toEqual([720_000])
  })
  it('rounds halfway up, as the server does', () => {
    expect(suggest(1_500_000, [], second(1_500_000), { everyMs: 600_000 })).toEqual([
      500_000, 1_000_000,
    ])
  })
  it('makes as many parts as asked', () => {
    expect(suggest(900_000, [], second(900_000), { parts: 3 })).toEqual([300_000, 600_000])
  })
  it('moves a cut at most a quarter of an episode to find a pause', () => {
    expect(suggest(40_000, [[18_000, 22_000]], second(40_000), { parts: 3 })).toEqual([13_000, 27_000])
  })
  it('never makes an episode shorter than the least', () => {
    const spans = episodes(suggest(35_000, [], [0, 5_000, 30_000], { parts: 3 }), 35_000)
    expect(typeof spans).not.toBe('string')
    for (const s of spans as { startMs: number; endMs: number }[]) {
      expect(s.endMs - s.startMs).toBeGreaterThanOrEqual(MIN_EPISODE_MS)
    }
  })
})

describe('episodes', () => {
  it('run from start to end between the cuts', () => {
    expect(episodes([300_000, 120_000, 300_000, -5, 900_000], 600_000)).toEqual([
      { startMs: 0, endMs: 120_000 },
      { startMs: 120_000, endMs: 300_000 },
      { startMs: 300_000, endMs: 600_000 },
    ])
  })
  it('refuses one too short, in words', () => {
    expect(episodes([100_000, 105_000], 600_000)).toMatch(/at least 10 s/)
  })
  it('are named from one', () => {
    expect(defaultName(0)).toBe('Episode 1')
    expect(defaultName(11)).toBe('Episode 12')
  })
})
