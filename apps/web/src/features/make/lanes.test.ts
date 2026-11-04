import { describe, expect, it } from 'vitest'

import type { TariffOut } from '@lumina/client'

import {
  accepts,
  AUTO,
  doneShare,
  estimate,
  priceLine,
  scriptLines,
  type Sent,
  sizeOf,
  workSteps,
} from './lanes'

const tariff = {
  included_minutes: 2,
  listen_per_minute: 1,
  translate_per_minute: 1,
  find_moments: 3,
  write_script: 3,
  recap_per_minute: 6,
  recap_watch_per_minute: 2,
} as TariffOut

const given = (extra: Partial<Parameters<typeof estimate>[2]> = {}) => ({
  length: 5 * 60_000,
  words: false,
  spoken: 'my',
  into: 'my',
  look: 'frames' as const,
  ...extra,
})

describe('estimate', () => {
  it('charges listening past the included minutes, and nothing to read a subtitle file', () => {
    expect(estimate('subtitle_only', tariff, given())).toEqual({ sure: 3, maybe: 0 })
    expect(estimate('subtitle_only', tariff, given({ words: true }))).toEqual({ sure: 0, maybe: 0 })
  })
  it('adds translating when the languages differ, and as a maybe while the spoken one is unknown', () => {
    expect(estimate('dub', tariff, given({ into: 'th' }))).toEqual({ sure: 6, maybe: 0 })
    expect(estimate('dub', tariff, given({ spoken: AUTO, into: 'th' }))).toEqual({
      sure: 3,
      maybe: 3,
    })
  })
  it('prices a recap from the first minute, and more when the video is watched', () => {
    expect(estimate('recap', tariff, given({ words: true }))).toEqual({ sure: 30, maybe: 0 })
    expect(estimate('recap', tariff, given({ words: true, look: 'watch' }))).toEqual({
      sure: 40,
      maybe: 0,
    })
  })
  it('adds finding the moments to a clip, and gives narrate its one price', () => {
    expect(estimate('clip_long_video', tariff, given())).toEqual({ sure: 6, maybe: 0 })
    expect(estimate('narrate', tariff, given({ length: null }))).toEqual({ sure: 3, maybe: 0 })
  })
  it('knows nothing until the price list and the length are in', () => {
    expect(estimate('dub', undefined, given())).toBeNull()
    expect(estimate('dub', tariff, given({ length: null }))).toEqual({ sure: 0, maybe: 0 })
  })
})

describe('priceLine', () => {
  it('says the estimate, a range, nothing to pay, or the rates', () => {
    expect(priceLine('dub', tariff, { sure: 3, maybe: 3 }, true)).toBe(
      'About 3–6 credits for this step',
    )
    expect(priceLine('dub', tariff, { sure: 0, maybe: 0 }, true)).toBe(
      'Nothing to pay for this step',
    )
    expect(priceLine('subtitle_only', tariff, { sure: 0, maybe: 0 }, false)).toBe(
      'First 2 minutes included · then 1 credit a minute',
    )
  })
})

const sent = (extra: Partial<Sent> = {}): Sent => ({
  phase: 'working',
  preparation: null,
  file: { name: 'night.mp4', size: 40 * 1024 ** 2 },
  shots: [],
  reused: null,
  words: null,
  script: '',
  spoken: null,
  into: 'Thai',
  translating: false,
  narrator: 'third',
  ...extra,
})

describe('workSteps', () => {
  it('names the server’s steps, folding the ones nobody would name into the row before', () => {
    const steps = workSteps('dub', sent({ translating: true }))
    expect(steps.map((x) => x.name)).toEqual(['Uploaded', 'Listening', 'Translating to Thai'])
    expect(steps[2]!.note).toBe('Only if it is not already in Thai')
    expect(steps[1]!.at).toBe('now')
  })
  it('follows the server once the project exists', () => {
    const preparation = {
      status: 'running' as const,
      steps: [
        { stage: 'audio', state: 'done' as const },
        { stage: 'transcribe', state: 'now' as const },
        { stage: 'plan', state: 'todo' as const },
        { stage: 'translate', state: 'todo' as const },
      ],
    }
    const steps = workSteps('subtitle_only', sent({ preparation }))
    expect(steps.map((x) => [x.name, x.at])).toEqual([
      ['Uploaded', 'done'],
      ['Listening', 'now'],
      ['Timing the lines', 'todo'],
    ])
  })
  it('says the subtitle file is read, and the upload while it goes', () => {
    const steps = workSteps('subtitle_only', sent({ phase: 'sending', words: 'night.srt' }))
    expect(steps[0]).toEqual({ name: 'Uploading', note: '40 MB', at: 'now' })
    expect(steps[1]).toMatchObject({ name: 'Reading your subtitle file', at: 'todo' })
  })
  it('reads a script and counts its lines', () => {
    const steps = workSteps('narrate', sent({ file: null, script: 'One. Two!\nThree' }))
    expect(steps[0]).toMatchObject({ name: 'Reading your script', note: '3 lines' })
  })
})

describe('the small sums', () => {
  it('counts a running row as half done', () => {
    expect(
      doneShare([
        { name: 'a', note: '', at: 'done' },
        { name: 'b', note: '', at: 'now' },
      ]),
    ).toBe(0.75)
  })
  it('splits a script where the server does', () => {
    expect(scriptLines('မင်္ဂလာပါ။ ဒီည ညဈေး။')).toBe(2)
    expect(scriptLines('\n\n')).toBe(0)
  })
  it('checks a file against accept, and writes a size', () => {
    expect(accepts({ type: 'video/mp4' }, 'video/*')).toBe(true)
    expect(accepts({ type: 'image/png' }, 'video/*')).toBe(false)
    expect(sizeOf(1.5 * 1024 ** 3)).toBe('1.5 GB')
    expect(sizeOf(2048)).toBe('2 KB')
  })
})
