import { describe, expect, it } from 'vitest'
import type { CaptionLineOut } from '@lumina/client'
import { shownAt } from './rows'

/**
 * The line the server sends for "We were going to drive into town together, but the car
 * would not start this morning." on one row (`test_one_row_shows_a_long_line_in_pieces…` in
 * the server's tests): two pieces, back to back, the first ending at its comma.
 */
const line: CaptionLineOut = {
  units: 'We were going to drive into town together, but the car would not start this morning.'.split(' '),
  at: [],
  breaks: {},
  spaces: [],
  also: [],
  pieces: [
    {
      start: 0,
      end: 0.5,
      units: ['We', 'were', 'going', 'to', 'drive', 'into', 'town', 'together,'],
      at: [0, 0.1, 0.2, 0.4, 0.5, 0.6, 0.7, 0.8],
      spaces: [],
      also: [],
    },
    {
      start: 0.5,
      end: 1,
      units: ['but', 'the', 'car', 'would', 'not', 'start', 'this', 'morning.'],
      at: [0, 0.1, 0.2, 0.3, 0.5, 0.6, 0.7, 0.8],
      spaces: [],
      also: [{ code: 'my', text: 'ဒီမနက် ကားစက်မနိုးဘူး။', family: 'sans-serif', line_height: 1.6 }],
    },
  ],
}

describe('shownAt', () => {
  it('draws the piece being said, timed on its own clock', () => {
    const early = shownAt(line, 0.25)
    expect(early.line?.units[0]).toBe('We')
    expect(early.share).toBeCloseTo(0.5)
    const late = shownAt(line, 0.75)
    expect(late.line?.units[0]).toBe('but')
    expect(late.share).toBeCloseTo(0.5)
  })

  it('moves to the next piece exactly where the first ends', () => {
    expect(shownAt(line, 0.4999).line?.units[0]).toBe('We')
    expect(shownAt(line, 0.5).line?.units[0]).toBe('but')
  })

  it('carries each piece its own share of the track under it, on one row', () => {
    const late = shownAt(line, 0.9).line
    expect(late?.also[0]?.text).toBe('ဒီမနက် ကားစက်မနိုးဘူး။')
    expect(late?.breaks).toEqual({})
  })

  it('keeps the last piece up at the very end of the line', () => {
    expect(shownAt(line, 1).line?.units[0]).toBe('but')
    expect(shownAt(line, 1).share).toBe(1)
  })

  it('draws a line with no pieces whole, as on two rows', () => {
    const whole = { ...line, pieces: [] }
    expect(shownAt(whole, 0.75)).toEqual({ line: whole, share: 0.75 })
    expect(shownAt(undefined, 0.2)).toEqual({ line: undefined, share: 0.2 })
  })
})
