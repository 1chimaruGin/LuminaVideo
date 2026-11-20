import { describe, expect, it } from 'vitest'

import {
  MAX_PARTS,
  MIN_PART_MS,
  combineHash,
  locate,
  spanOf,
  startsOf,
  trimmed,
  combineIdFrom,
  defaultTitle,
  dropAt,
  moveTo,
  moved,
  problem,
  totalMs,
  type Pick,
} from './view'

const pick = (n: number, ms = 60_000): Pick => ({
  key: `k${n}`,
  assetId: `a${n}`,
  playId: `a${n}`,
  title: `Ep ${n}`,
  durationMs: ms,
  inMs: 0,
  outMs: ms,
  kind: 'episode',
})

describe('trimming on the lane (domain.combine.span)', () => {
  it('keeps each edge inside the video, and the part at least half a second', () => {
    const p = pick(1, 10_000)
    expect(trimmed(p, 'in', 2_000)).toMatchObject({ inMs: 2_000, outMs: 10_000 })
    expect(trimmed(p, 'in', -300).inMs).toBe(0)
    expect(trimmed(p, 'in', 9_900).inMs).toBe(10_000 - MIN_PART_MS)
    expect(trimmed(p, 'out', 20_000).outMs).toBe(10_000)
    expect(trimmed({ ...p, inMs: 3_000 }, 'out', 3_100).outMs).toBe(3_000 + MIN_PART_MS)
  })

  it('sends a whole part as whole, so it can be joined without re-encoding', () => {
    const p = pick(1, 10_000)
    expect(spanOf(p)).toBeNull()
    expect(spanOf(trimmed(p, 'in', 1_000))).toEqual([1_000, 10_000])
  })

  it('runs as long as what each part keeps, and finds the part under a moment', () => {
    const two = [trimmed(pick(1, 10_000), 'in', 4_000), pick(2, 5_000)]
    expect(totalMs(two)).toBe(11_000)
    expect(startsOf(two)).toEqual([0, 6_000])
    expect(locate(two, 1_000)).toEqual({ index: 0, offset: 1_000 })
    expect(locate(two, 6_500)).toEqual({ index: 1, offset: 500 })
    expect(locate(two, 99_000)).toEqual({ index: 1, offset: 5_000 })
    expect(locate([], 0)).toBeNull()
  })
})

describe('the order', () => {
  const three = [pick(1), pick(2), pick(3)]

  it('moves a video up and down, and no further than the ends', () => {
    expect(moved(three, 2, -1).map((p) => p.key)).toEqual(['k1', 'k3', 'k2'])
    expect(moved(three, 0, 1).map((p) => p.key)).toEqual(['k2', 'k1', 'k3'])
    expect(moved(three, 0, -1).map((p) => p.key)).toEqual(['k1', 'k2', 'k3'])
    expect(moved(three, 2, 5).map((p) => p.key)).toEqual(['k1', 'k2', 'k3'])
  })

  it('puts a dragged video where it is dropped', () => {
    const four = [pick(1), pick(2), pick(3), pick(4)]
    const keys = (list: Pick[]) => list.map((p) => p.key)
    //: The last one dropped on the first half of the first row: first.
    expect(keys(moveTo(four, 3, dropAt(3, 0, false)))).toEqual(['k4', 'k1', 'k2', 'k3'])
    //: The first one dropped on the second half of the last row: last.
    expect(keys(moveTo(four, 0, dropAt(0, 3, true)))).toEqual(['k2', 'k3', 'k4', 'k1'])
    //: The second dropped on the first half of the fourth: just before it.
    expect(keys(moveTo(four, 1, dropAt(1, 3, false)))).toEqual(['k1', 'k3', 'k2', 'k4'])
    //: Dropped on itself, either half: where it was.
    expect(keys(moveTo(four, 2, dropAt(2, 2, false)))).toEqual(['k1', 'k2', 'k3', 'k4'])
    expect(keys(moveTo(four, 2, dropAt(2, 2, true)))).toEqual(['k1', 'k2', 'k3', 'k4'])
  })

  it('never changes the list it was given', () => {
    moved(three, 0, 1)
    expect(three.map((p) => p.key)).toEqual(['k1', 'k2', 'k3'])
  })

  it('runs as long as its videos together', () => {
    expect(totalMs([pick(1, 1_500), pick(2, 2_500)])).toBe(4_000)
  })
})

describe('what the server will take (domain.combine)', () => {
  it('needs two videos at least', () => {
    expect(problem([pick(1)])).toBe('Add at least 2 videos')
    expect(problem([pick(1), pick(2)])).toBeNull()
  })

  it('takes no more than the server does', () => {
    const many = Array.from({ length: MAX_PARTS + 1 }, (_, i) => pick(i, 1_000))
    expect(problem(many)).toMatch(/at most 30/)
  })

  it('refuses more than six hours together', () => {
    expect(problem([pick(1, 4 * 3_600_000), pick(2, 2 * 3_600_000 + 1)])).toMatch(/6 hours/)
  })

  it('names a result as the server does', () => {
    expect(defaultTitle(3)).toBe('3 videos combined')
  })
})

describe('the address', () => {
  it('names the combined video open, so a reload comes back to it', () => {
    expect(combineHash('abc')).toBe('#/combine?id=abc')
    expect(combineIdFrom('#/combine?id=abc')).toBe('abc')
    expect(combineIdFrom(combineHash(null))).toBeNull()
    expect(combineIdFrom('#/split?id=abc')).toBeNull()
  })
})
