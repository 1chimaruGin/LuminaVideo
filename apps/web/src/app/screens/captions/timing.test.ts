import { describe, expect, it } from 'vitest'

import { type Cue, toSource } from './model'
import { landed, lastStarted } from './timing'

const cue = (id: string, startMs: number, endMs: number): Cue =>
  ({ id, sceneId: id, clip: null, text: id, startMs, endMs, translations: {} }) as unknown as Cue

//: As the screen test's subtitle file: lines at 1–3 s, 4–6 s and 7–9 s.
const cues = [cue('a', 1000, 3000), cue('b', 4000, 6000), cue('c', 7000, 9000)]

describe('the line the inspector is about', () => {
  it('is the line on screen', () => {
    expect(lastStarted(cues, 4500)).toBe('b')
  })

  it('in a gap, is the line just before it', () => {
    expect(lastStarted(cues, 3980)).toBe('a')
  })

  it('before the first line, is none', () => {
    expect(lastStarted(cues, 500)).toBeNull()
  })
})

describe('a held step', () => {
  it('is over once its line comes back at the times asked for', () => {
    expect(landed({ id: 'b', startMs: 4000, endMs: 6000 }, cues)).toBe(true)
  })

  it('holds while the line is still at its old times', () => {
    expect(landed({ id: 'b', startMs: 3900, endMs: 6000 }, cues)).toBe(false)
  })

  it('is over when its line has gone', () => {
    expect(landed({ id: 'gone', startMs: 0, endMs: 1000 }, cues)).toBe(true)
  })

  it('there being none, there is nothing to let go', () => {
    expect(landed(null, cues)).toBe(false)
  })
})

describe('a finished-video time, in the upload it was said in', () => {
  const clip = { asset_id: 'v', in_ms: 10_000, out_ms: 20_000, at: 5000 }

  it('is unchanged when the video has not been edited', () => {
    expect(toSource({ clip: null }, 1234)).toBe(1234)
  })

  it('maps through the clip the line is shown in', () => {
    expect(toSource({ clip } as Parameters<typeof toSource>[0], 7000)).toBe(12_000)
  })

  it('stays inside that clip', () => {
    expect(toSource({ clip } as Parameters<typeof toSource>[0], 0)).toBe(10_000)
    expect(toSource({ clip } as Parameters<typeof toSource>[0], 99_000)).toBe(20_000)
  })
})
