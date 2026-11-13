/**
 * Editing by the transcript, on words with their own times — what the screen tests cannot
 * reach, having no engine to time the words of their clip.
 */
import { describe, expect, it } from 'vitest'

import type { ClipIn } from '@lumina/client'

import { type Span, type Spoken, captionsAfter, cleanupMarks, cleanupNote, cleanupOf, pauseKey, spansFor, without } from './cut'

/** A word of line `scene`, said from `startMs` to `endMs` of upload "v". */
const word = (scene: string, n: number, text: string, startMs: number, endMs: number, timed = true): Spoken => ({
  id: `${scene}:${n}`,
  sceneId: scene,
  asset: 'v',
  text,
  startMs,
  endMs,
  timed,
  filler: text === 'um',
})

//: "So um this is the market" — then, after a long silence, "Come back next week".
const words = [
  word('a', 0, 'So', 0, 300),
  word('a', 1, 'um', 350, 700),
  word('a', 2, 'this', 750, 1000),
  word('a', 3, 'is', 1050, 1200),
  word('a', 4, 'the', 1250, 1400),
  word('a', 5, 'market', 1450, 2000),
  word('b', 0, 'Come', 4000, 4300),
  word('b', 1, 'back', 4350, 4600),
  word('b', 2, 'next', 4650, 4900),
  word('b', 3, 'week', 4950, 5400),
]
const whole: ClipIn[] = [{ id: 'all', asset_id: 'v', in_ms: 0, out_ms: 6000 }]
const scenes = [
  { id: 'a', line: 'So um this is the market' },
  { id: 'b', line: 'Come back next week' },
]
const cutting = (ids: string[]) => without(whole, spansFor(words, new Set(ids)))

describe('the captions a cut rewrites', () => {
  it('drop the words cut from a line that says exactly what was said', () => {
    expect(captionsAfter(scenes, words, whole, cutting(['a:1']), true)).toEqual({
      edits: [['a', 'So this is the market']],
      undo: [['a', 'So um this is the market']],
    })
  })

  it('leave a line the creator has reworded as they wrote it', () => {
    const reworded = [{ id: 'a', line: 'So, this is the market!' }, scenes[1]!]
    expect(captionsAfter(reworded, words, whole, cutting(['a:1']), true).edits).toEqual([])
  })

  it('leave a caption in another language alone', () => {
    expect(captionsAfter(scenes, words, whole, cutting(['a:1']), false).edits).toEqual([])
  })

  it('leave a line whose words were estimated, not heard', () => {
    const estimated = words.map((w) => (w.sceneId === 'a' ? { ...w, timed: false } : w))
    expect(captionsAfter(scenes, estimated, whole, cutting(['a:1']), true).edits).toEqual([])
  })

  it('leave a line cut to nothing with its words, rather than empty', () => {
    const all = words.filter((w) => w.sceneId === 'b').map((w) => w.id)
    expect(captionsAfter(scenes, words, whole, cutting(all), true).edits).toEqual([])
  })

  it('join words with no space in a script written without them', () => {
    const burmese = [word('m', 0, 'မင်္ဂလာ', 0, 400), word('m', 1, 'um', 450, 700), word('m', 2, 'ပါ', 750, 1000)]
    const next = without(whole, spansFor(burmese, new Set(['m:1'])))
    expect(captionsAfter([{ id: 'm', line: 'မင်္ဂလာumပါ' }], burmese, whole, next, true).edits).toEqual([
      ['m', 'မင်္ဂလာပါ'],
    ])
  })
})

describe('the clean-up', () => {
  const none = new Set<string>()

  it('finds the fillers still playing, and the long silences between words', () => {
    const found = cleanupOf(words, none, whole, null, none)
    expect(found.fillers.map((w) => w.text)).toEqual(['um'])
    //: 2.0 s to 4.0 s, less a breath at each side.
    expect(found.pauses).toEqual([{ asset: 'v', startMs: 2220, endMs: 3780 }])
  })

  it('leaves out the ones ticked to keep', () => {
    const silence = cleanupOf(words, none, whole, null, none).pauses[0]!
    const found = cleanupOf(words, none, whole, null, new Set(['a:1', pauseKey(silence)]))
    expect(found.fillers).toEqual([])
    expect(found.pauses).toEqual([])
    expect(found.spans).toEqual([])
    //: Still found, so the card can list them as kept.
    expect(found.foundFillers).toHaveLength(1)
    expect(found.foundPauses).toHaveLength(1)
  })

  it('finds nothing in the film’s own words on a recap, whose silences are the film', () => {
    const found = cleanupOf(words, none, whole, [], none)
    expect([found.foundFillers, found.foundPauses]).toEqual([[], []])
  })

  it('on a recap, cuts where its voice is silent for long, keeping a breath each side', () => {
    const silent: Span[] = [
      { asset: 'v', startMs: 1000, endMs: 2000 }, //: a beat, kept
      { asset: 'v', startMs: 3000, endMs: 5900 }, //: dead air
      { asset: 'w', startMs: 0, endMs: 5000 }, //: in an upload the edit does not play
    ]
    const found = cleanupOf(words, none, whole, silent, none)
    expect(found.foundFillers).toEqual([])
    expect(found.pauses).toEqual([{ asset: 'v', startMs: 3200, endMs: 5700, key: 'v:3000' }])
    expect(found.spans).toEqual(found.pauses)
  })

  it('on a recap, cuts by the creator’s shortest silence and breath, and keeps what they kept', () => {
    const silent: Span[] = [
      { asset: 'v', startMs: 1000, endMs: 2000 },
      { asset: 'v', startMs: 3000, endMs: 5900 },
    ]
    const tight = cleanupOf(words, none, whole, silent, none, { longerThanMs: 800, keepMs: 100 })
    expect(tight.pauses.map((p) => [p.startMs, p.endMs])).toEqual([
      [1100, 1900],
      [3100, 5800],
    ])
    //: Kept by where its silence starts, so moving the breath does not lose the tick.
    const kept = new Set([pauseKey(tight.pauses[1]!)])
    const wider = cleanupOf(words, none, whole, silent, kept, { longerThanMs: 800, keepMs: 300 })
    expect(wider.pauses.map((p) => [p.startMs, p.endMs])).toEqual([[1300, 1700]])
    //: A breath as wide as the silence leaves nothing to cut there.
    expect(cleanupOf(words, none, whole, silent, none, { longerThanMs: 500, keepMs: 500 }).pauses).toHaveLength(1)
  })

  it('does not find again what has already been cut', () => {
    expect(cleanupOf(words, new Set(['a:1']), whole, null, none).fillers).toEqual([])
  })

  it('lists them in the order they play, by where the edit plays them', () => {
    const found = cleanupOf(words, none, whole, null, none)
    const marks = cleanupMarks(found.foundFillers, found.foundPauses, (_asset, startMs) => startMs)
    expect(marks.map((m) => [m.ms, m.what])).toEqual([
      [350, '“um”'],
      [2220, 'pause 1.6 s'],
    ])
    //: One the edit no longer plays is not listed.
    expect(cleanupMarks(found.foundFillers, found.foundPauses, () => null)).toEqual([])
  })

  it('says what it removed', () => {
    expect(cleanupNote(3, 1, 2400)).toBe('Removed 3 fillers and 1 long pause · 2.4 s')
    expect(cleanupNote(1, 0, 350)).toBe('Removed 1 filler · 0.3 s')
  })
})
