import { describe, expect, it } from 'vitest'

import { offersFor, readStart } from './start'

const file = (type: string) => new File(['x'], 'f', { type })

describe('readStart', () => {
  it('reads a dropped file by its type', () => {
    expect(readStart('', file('video/mp4')).kind).toBe('video')
    expect(readStart('', file('image/png')).kind).toBe('picture')
    expect(readStart('', file('application/pdf')).kind).toBe('unknown-file')
  })

  it('lets the file win over what was typed', () => {
    expect(readStart('Night market', file('video/mp4')).kind).toBe('video')
  })

  it('knows a link', () => {
    expect(readStart(' https://www.youtube.com/watch?v=abc ', null)).toEqual({
      kind: 'link',
      url: 'https://www.youtube.com/watch?v=abc',
    })
    expect(readStart('youtu.be/abc', null).kind).toBe('link')
  })

  it('takes one short line as a topic', () => {
    expect(readStart('Why gold always goes up', null)).toEqual({
      kind: 'topic',
      text: 'Why gold always goes up',
    })
    expect(readStart('Is bottled water purer?', null).kind).toBe('topic')
  })

  it('takes several sentences, or several lines, as a script', () => {
    expect(readStart('Gold is old. Everyone wants it. Here is why.', null).kind).toBe('script')
    expect(readStart('Line one\nLine two', null).kind).toBe('script')
    expect(readStart('ရွှေဈေး တက်တယ်။ ဘာကြောင့်လဲ။', null).kind).toBe('script')
  })

  it('is empty for whitespace', () => {
    expect(readStart('   ', null).kind).toBe('empty')
  })
})

describe('offersFor', () => {
  it('offers the four video tasks and a series like it for a video, Narrate for words, Explainer or Series for a topic', () => {
    expect(offersFor(readStart('', file('video/mp4')))).toEqual([
      'subtitle_only',
      'dub',
      'recap',
      'clip_long_video',
      'series_like',
      'split',
    ])
    expect(offersFor(readStart('One. Two.', null))).toEqual(['narrate'])
    expect(offersFor(readStart('Gold', null))).toEqual(['explainer', 'series'])
    expect(offersFor(readStart('https://x.com/a', null))).toEqual([])
  })

  it('offers splitting first for a long video, and last for a short one', () => {
    const video = readStart('', file('video/mp4'))
    expect(offersFor(video, 45 * 60_000)[0]).toBe('split')
    expect(offersFor(video, 3 * 60_000).at(-1)).toBe('split')
  })
})
