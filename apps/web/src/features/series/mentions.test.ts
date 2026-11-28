import { describe, expect, it } from 'vitest'

import { mentioned, typing, withNames } from './mentions'

const people = [
  { name: 'Kichi', handle: 'kichi' },
  { name: 'The Boss', handle: 'theboss' },
  { name: 'မောင်မောင်', handle: 'မောင်မောင်' },
]

describe('@names', () => {
  it('finds the one being typed at the caret', () => {
    expect(typing('A day with @ki', 14)).toEqual({ from: 11, q: 'ki' })
    expect(typing('@', 1)).toEqual({ from: 0, q: '' })
    expect(typing('mail me@home', 12)).toBeNull()
    expect(typing('@kichi went', 11)).toBeNull()
  })

  it('finds each character named, once, whatever follows', () => {
    const text = '@Kichi meets @theboss, then @kichi. And @nobody. And @မောင်မောင်!'
    expect(mentioned(text, people).map((p) => p.name)).toEqual(['Kichi', 'The Boss', 'မောင်မောင်'])
  })

  it('gives the writer names, and leaves strangers as typed', () => {
    expect(withNames('@kichi and @theboss meet @nobody', people)).toBe(
      'Kichi and The Boss meet @nobody',
    )
    expect(withNames('write to me@kichi', people)).toBe('write to me@kichi')
  })
})
