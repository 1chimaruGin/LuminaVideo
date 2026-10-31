import { describe, expect, it } from 'vitest'

import { duplicated, pickWords, placedOf, splitAt, swapped } from './model'

describe('picking words in the transcript', () => {
  const words = ['a', 'b', 'c', 'd', 'e'].map((id) => ({ id }))
  const none = new Set<string>()

  it('a press selects that word alone, and becomes where a run starts', () => {
    expect(pickWords(new Set(['a', 'b']), words, none, null, 'c', 'only')).toEqual({
      picked: new Set(['c']),
      anchor: 'c',
    })
  })

  it('a press on the one word selected lets it go', () => {
    expect(pickWords(new Set(['c']), words, none, 'c', 'c', 'only').picked).toEqual(new Set())
  })

  it('a run goes from where the last press started, either way, skipping words already cut', () => {
    expect(pickWords(new Set(['b']), words, new Set(['c']), 'b', 'e', 'range')).toEqual({
      picked: new Set(['b', 'd', 'e']),
      anchor: 'b',
    })
    expect(pickWords(none, words, none, 'd', 'b', 'drag').picked).toEqual(new Set(['b', 'c', 'd']))
  })

  it('a run with nowhere to start from selects the one word', () => {
    expect(pickWords(none, words, none, null, 'b', 'range')).toEqual({ picked: new Set(['b']), anchor: 'b' })
  })

  it('a toggle adds or takes away one word', () => {
    expect(pickWords(new Set(['a']), words, none, 'a', 'c', 'toggle').picked).toEqual(new Set(['a', 'c']))
    expect(pickWords(new Set(['a', 'c']), words, none, 'a', 'a', 'toggle').picked).toEqual(new Set(['c']))
  })
})

describe('editing the clips', () => {
  const clips = [
    { id: 'one', asset_id: 'v', in_ms: 0, out_ms: 3000 },
    { id: 'two', asset_id: 'v', in_ms: 6000, out_ms: 12_000 },
  ]

  it('a split makes two clips that meet where it was made', () => {
    expect(splitAt(placedOf(clips), 1, 8000, 'new')).toEqual([
      clips[0],
      { id: 'two', asset_id: 'v', in_ms: 6000, out_ms: 8000 },
      { id: 'new', asset_id: 'v', in_ms: 8000, out_ms: 12_000 },
    ])
  })

  it('a split that would leave a sliver is not made', () => {
    expect(splitAt(placedOf(clips), 0, 50, 'new')).toBeNull()
    expect(splitAt(placedOf(clips), 0, 2950, 'new')).toBeNull()
  })

  it('a duplicate plays straight after the clip it copies', () => {
    expect(duplicated(clips, 0, 'copy').map((c) => c.id)).toEqual(['one', 'copy', 'two'])
    expect(duplicated(clips, 0, 'copy')[1]).toMatchObject({ in_ms: 0, out_ms: 3000 })
  })

  it('a move swaps a clip with its neighbour', () => {
    expect(swapped(clips, 0, 1).map((c) => c.id)).toEqual(['two', 'one'])
  })
})
