import { describe, expect, it } from 'vitest'

import { mergeWindows, pickVoice, voiceOverWindows, voiceWorking } from './model'

const piece = (at_ms: number, duration_ms: number) => ({
  id: `${at_ms}`,
  asset_id: 'a',
  at_ms,
  duration_ms,
})

describe('where the creator’s voice-overs are heard', () => {
  it('is each piece from its moment for its length, in order', () => {
    expect(voiceOverWindows([piece(5000, 1000), piece(1000, 2000)], 10_000)).toEqual([
      [1000, 3000],
      [5000, 6000],
    ])
  })

  it('merges pieces a breath apart, as the export does (`spoken_windows`, 250ms)', () => {
    expect(voiceOverWindows([piece(0, 1000), piece(1200, 500)], 10_000)).toEqual([[0, 1700]])
  })

  it('leaves out a piece that freezes the picture: it is heard in its hold, not over the video', () => {
    expect(
      voiceOverWindows([{ ...piece(1000, 2000), freeze: true }, piece(5000, 1000)], 10_000),
    ).toEqual([[5000, 6000]])
  })

  it('leaves out a piece still being spoken the first time: it has no sound yet', () => {
    expect(voiceOverWindows([{ ...piece(1000, 0), asset_id: null, job: 'j' }], 10_000)).toEqual([])
  })

  it('ends at the end of the video, and drops a piece past it or with no length', () => {
    expect(
      voiceOverWindows([piece(9000, 3000), piece(12_000, 1000), piece(2000, 0)], 10_000),
    ).toEqual([[9000, 10_000]])
  })
})

describe('where the music dips on a dub with the creator’s voice over it', () => {
  it('is under the dub’s lines and the creator’s pieces alike, joined a breath apart', () => {
    const dub: [number, number][] = [
      [0, 1000],
      [4000, 5000],
    ]
    const mine = voiceOverWindows([piece(1200, 800), piece(8000, 1000)], 10_000)
    expect(mergeWindows([...dub, ...mine])).toEqual([
      [0, 2000],
      [4000, 5000],
      [8000, 9000],
    ])
  })
})

describe('what a voice being generated says it is doing', () => {
  it('counts the lines spoken while they are', () => {
    expect(voiceWorking({ step: 'speak', done: 47, of: 134 }, 134)).toBe(
      'Speaking 47 of 134 lines…',
    )
    expect(voiceWorking({ step: 'speak', done: 0, of: 1 }, 1)).toBe('Speaking 0 of 1 line…')
  })

  it('names the step when there is nothing to count, and the lines before the server says', () => {
    expect(voiceWorking({ step: 'voice', done: null, of: null }, 9)).toBe(
      'Putting the voice on the timeline…',
    )
    expect(voiceWorking({ step: 'speak', done: null, of: null }, 9)).toBe('Speaking 9 lines…')
    expect(voiceWorking(null, 1)).toBe('Speaking 1 line…')
  })
})

describe('the voice typed words are spoken in', () => {
  const voice = (id: string, mine = false) => ({ id, character: id, mine })
  const library = [voice('brian'), voice('mine', true), voice('ava')]

  it('is the first one asked for that is there to use', () => {
    expect(pickVoice(library, [null, 'ava'])).toBe('ava')
    expect(pickVoice(library, ['gone', 'brian'])).toBe('brian')
  })

  it('is the creator’s own when none asked for is there, else the library’s first', () => {
    expect(pickVoice(library, ['gone'])).toBe('mine')
    expect(pickVoice([voice('brian')], [])).toBe('brian')
    expect(pickVoice([], ['brian'])).toBeNull()
  })
})
