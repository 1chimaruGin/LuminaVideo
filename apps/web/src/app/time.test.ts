/**
 * Times on screen. A length rounds and a position counts down — the difference is the point:
 * a playhead 4.6 s in has not reached 0:05, though a 4.6 s video is "0:05" long.
 */
import { describe, expect, it } from 'vitest'

import { formatLength, formatPosition, formatTimecode } from './time'

describe('a length', () => {
  it('rounds to the second', () => {
    expect(formatLength(4600)).toBe('0:05')
    expect(formatLength(4400)).toBe('0:04')
    expect(formatLength(61_000)).toBe('1:01')
    expect(formatLength(3_599_600)).toBe('60:00')
  })

  it('is never negative', () => {
    expect(formatLength(-2000)).toBe('0:00')
  })
})

describe('a position', () => {
  it('reads as the second it is in', () => {
    expect(formatPosition(4600)).toBe('0:04')
    expect(formatPosition(59_999)).toBe('0:59')
    expect(formatPosition(60_000)).toBe('1:00')
  })

  it('shows tenths where a cue timing needs them', () => {
    expect(formatPosition(4650, true)).toBe('0:04.7')
    expect(formatPosition(125_300, true)).toBe('2:05.3')
  })
})

describe('a timecode', () => {
  it('reads to the hundredth, or fewer digits', () => {
    expect(formatTimecode(4567)).toBe('0:04.57')
    expect(formatTimecode(65_000)).toBe('1:05.00')
    expect(formatTimecode(4567, 1)).toBe('0:04.6')
  })

  it('is never negative', () => {
    expect(formatTimecode(-10)).toBe('0:00.00')
  })
})
