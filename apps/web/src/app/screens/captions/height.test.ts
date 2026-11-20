import { describe, expect, it } from 'vitest'

import { TIME_MIN, TIME_MOST, timelineHeight } from './height'

describe('the timeline dragged to a height', () => {
  it('takes the height it is dragged to, in whole pixels', () => {
    expect(timelineHeight(180.4, 700)).toBe(180)
  })

  it('never hides the captions lane', () => {
    expect(timelineHeight(40, 700)).toBe(TIME_MIN)
  })

  it('never takes more than its share of the editor from the picture', () => {
    expect(timelineHeight(900, 700)).toBe(700 * TIME_MOST)
  })

  it('keeps the captions lane in an editor too short for its share', () => {
    expect(timelineHeight(150, 120)).toBe(TIME_MIN)
  })
})
