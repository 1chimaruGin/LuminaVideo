import { describe, expect, it } from 'vitest'

import {
  checkWindow,
  clock,
  frameAt,
  lengthWords,
  matchingLength,
  lengthsFor,
  lengthLabel,
  openingCuts,
  readClock,
  titleFrom,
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

describe('a typed time', () => {
  it('reads what the clock writes back', () => {
    for (const ms of [0, 282_000, 616_000, 3_723_000]) expect(readClock(clock(ms))).toBe(ms)
  })
  it('takes seconds alone, and a tenth', () => {
    expect(readClock('245')).toBe(245_000)
    expect(readClock(' 10:16.5 ')).toBe(616_500)
  })
  it('refuses what is not a time', () => {
    for (const t of ['', 'ten', '10:75', '1:75:00', '4.5:00', '1:2:3:4', '-3']) expect(readClock(t)).toBeNull()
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

describe('lengths', () => {
  it('offers lengths that make 2 to 12 episodes of this video', () => {
    expect(lengthsFor(69_000).map(lengthLabel)).toEqual(['15 s', '30 s'])
    expect(lengthsFor(24 * 60_000).map(lengthLabel)).toEqual(['2 min', '3 min', '5 min', '10 min'])
    expect(lengthsFor(120 * 60_000).map(lengthLabel)).toEqual([
      '10 min',
      '15 min',
      '20 min',
      '30 min',
    ])
    expect(lengthsFor(15_000)).toEqual([])
  })
  it('opens a short video in the fewest episodes on offer', () => {
    const keyframes = Array.from({ length: 70 }, (_, i) => i * 1_000)
    expect(openingCuts(69_000, [], keyframes)).toEqual([34_000])
  })
  it('reads a file name as a title', () => {
    expect(titleFrom('ducks_episode1_my.mp4')).toBe('ducks episode1 my')
    expect(titleFrom('Night market.MOV')).toBe('Night market')
  })
})

describe('matchingLength', () => {
  const duration = 24 * 60_000
  const keyframes = Array.from({ length: 720 }, (_, i) => i * 2_000)
  const lengths = lengthsFor(duration)
  it('lights the chip whose cuts are on the bar', () => {
    const five = cutsFor({ everyMs: 5 * 60_000 }, duration, [], keyframes)
    expect(matchingLength(five, lengths, duration, [], keyframes)).toBe(5 * 60_000)
    expect(matchingLength([...five].reverse(), lengths, duration, [], keyframes)).toBe(5 * 60_000)
  })
  it('lights none once a cut is moved by hand, or with no cuts', () => {
    const five = cutsFor({ everyMs: 5 * 60_000 }, duration, [], keyframes)
    const moved = [five[0]! + 2_000, ...five.slice(1)]
    expect(matchingLength(moved, lengths, duration, [], keyframes)).toBe(null)
    expect(matchingLength([], lengths, duration, [], keyframes)).toBe(null)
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
