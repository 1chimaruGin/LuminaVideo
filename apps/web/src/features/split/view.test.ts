import { describe, expect, it } from 'vitest'

import {
  checkWindow,
  clock,
  frameAt,
  lengthWords,
  matchingMinutes,
  cutsFor,
  splitHash,
  splitIdFrom,
  written,
} from './view'

const ID = '0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0'

describe('clock and lengthWords', () => {
  it('reads minutes under an hour and hours past one', () => {
    expect(clock(0)).toBe('0:00')
    expect(clock(282_000)).toBe('4:42')
    expect(clock(3_723_000)).toBe('1:02:03')
  })
  it('says a length in words', () => {
    expect(lengthWords(45_000)).toBe('45 s')
    expect(lengthWords(282_000)).toBe('5 min')
    expect(lengthWords(3_900_000)).toBe('1 h 05 min')
  })
})

describe('frameAt', () => {
  it('finds the filmstrip picture nearest a moment, within the strip', () => {
    expect(frameAt(0, 1_440_000)).toBe(0)
    expect(frameAt(720_000, 1_440_000)).toBe(60)
    expect(frameAt(1_440_000, 1_440_000)).toBe(119)
    expect(frameAt(5_000, 0)).toBe(0)
  })
})

describe('matchingMinutes', () => {
  const duration = 24 * 60_000
  const keyframes = Array.from({ length: 720 }, (_, i) => i * 2_000)
  it('lights the chip whose cuts are on the bar', () => {
    const five = cutsFor({ everyMs: 5 * 60_000 }, duration, [], keyframes)
    expect(matchingMinutes(five, duration, [], keyframes)).toBe(5)
    //: In any order: a cut added at the end of the list is the same set.
    expect(matchingMinutes([...five].reverse(), duration, [], keyframes)).toBe(5)
  })
  it('lights none once a cut is moved by hand', () => {
    const five = cutsFor({ everyMs: 5 * 60_000 }, duration, [], keyframes)
    expect(matchingMinutes([five[0]! + 2_000, ...five.slice(1)], duration, [], keyframes)).toBe(
      null,
    )
  })
})

describe('the address', () => {
  it('reads and writes the split it names', () => {
    expect(splitIdFrom(`#/split?id=${ID}`)).toBe(ID)
    expect(splitIdFrom('#/split')).toBe(null)
    expect(splitIdFrom(`#/home?id=${ID}`)).toBe(null)
    expect(splitHash(ID)).toBe(`#/split?id=${ID}`)
    expect(splitHash(null)).toBe('#/split')
  })
})

describe('checking a cut and counting the written', () => {
  it('plays three seconds either side, inside the video', () => {
    expect(checkWindow(60_000, 120_000)).toEqual([57_000, 63_000])
    expect(checkWindow(1_000, 120_000)).toEqual([0, 4_000])
  })
  it('counts the episodes that have their own file', () => {
    expect(written([{ asset_id: 'a' }, { asset_id: null }, {}])).toBe(1)
  })
})
