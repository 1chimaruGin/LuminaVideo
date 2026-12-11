import { describe, expect, it } from 'vitest'

import { savedLayer, titlesFrom } from './titles'

describe('the saved titles in the identity kit', () => {
  it('keeps what is well formed and leaves the rest out', () => {
    const got = titlesFrom([
      { id: 't1', name: 'Drama', layer: { text: 'A' }, auto: ['dub', 3] },
      { id: 't2', layer: { text: 'B' } },
      { name: 'no layer' },
      'junk',
    ])
    expect(got).toEqual([
      { id: 't1', name: 'Drama', layer: { text: 'A' } },
      { id: 't2', name: 'Title', layer: { text: 'B' } },
    ])
    expect(titlesFrom(undefined)).toEqual([])
  })

  it('saves a layer without its id, so each copy gets its own', () => {
    expect(savedLayer({ id: 'x', text: 'A', style: 'gold' })).toEqual({ text: 'A', style: 'gold' })
  })
})
