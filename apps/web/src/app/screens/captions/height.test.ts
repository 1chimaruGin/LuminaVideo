import { describe, expect, it } from 'vitest'

import { FIT_BELOW, fitHeight, fittedHeight, PICTURE_LEAST, TIME_MIN, TIME_MOST, timelineHeight } from './height'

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

describe('the timeline sized to its lanes', () => {
  it('reaches past the last lane by the scrollbar and a little room, in whole pixels', () => {
    expect(fitHeight(242, 8)).toBe(242 + 8 + FIT_BELOW)
    expect(fitHeight(242.2, 0)).toBe(243 + FIT_BELOW)
  })

  it('grows past its dragged share to show every lane, leaving the picture its least', () => {
    //: A short editor, 500 tall: held to its 60%, 300, lanes 330 tall were cut off.
    expect(fittedHeight(330, 500)).toBe(330)
    expect(fittedHeight(330, 500)).toBeGreaterThan(timelineHeight(330, 500))
    expect(fittedHeight(400, 500)).toBe(500 - PICTURE_LEAST)
    expect(fittedHeight(300, 200)).toBe(TIME_MIN)
  })
})
