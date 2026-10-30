/**
 * The editor's arithmetic, against the server's.
 *
 * Each of these mirrors a server module on purpose — the edit (`domain/sequence.py`), framing
 * (`ffmpeg.place`), reading speed (`execution/timing.py`) — so what the editor shows is what the
 * export does. They have drifted apart before (a row flagged lines the server called fine), so
 * the reading-speed cases are the server's own answers, computed by `timing.reading_units` with
 * each language pack's `cps`, not values worked out here.
 */
import { describe, expect, it } from 'vitest'

import {
  burntIn,
  clipAt,
  type Cue,
  fillZoom,
  FITTED,
  framed,
  inside,
  lineIn,
  onFrame,
  onPicture,
  placedOf,
  placeIn,
  readableMs,
  rushedAt,
  shift,
} from './model'

const clip = (id: string, asset: string, inMs: number, outMs: number) => ({
  id,
  asset_id: asset,
  in_ms: inMs,
  out_ms: outMs,
})

describe('the edit', () => {
  //: Two stretches of upload A with B between them: 0–4 s of A, 0–2 s of B, 10–13 s of A.
  const placed = placedOf([clip('1', 'A', 0, 4000), clip('2', 'B', 0, 2000), clip('3', 'A', 10_000, 13_000)])

  it('lays clips end to end', () => {
    expect(placed.map((c) => c.at)).toEqual([0, 4000, 6000])
  })

  it('places a stretch of an upload every time it is used, and nowhere it was cut', () => {
    expect(placeIn(placed, 'A', 3000, 11_000).map((p) => p.span)).toEqual([
      [3000, 4000],
      [6000, 7000],
    ])
    expect(placeIn(placed, 'A', 5000, 9000)).toEqual([])
    expect(placeIn(placed, 'B', 500, 1500).map((p) => p.span)).toEqual([[4500, 5500]])
  })

  it('finds the clip playing at a moment, and the moment in its upload', () => {
    expect(clipAt(placed, 0)).toEqual({ index: 0, src: 0 })
    expect(clipAt(placed, 4500)).toEqual({ index: 1, src: 500 })
    expect(clipAt(placed, 6500)).toEqual({ index: 2, src: 10_500 })
  })

  it('holds the last frame past the end, and has nothing to play with no clips', () => {
    expect(clipAt(placed, 99_000)).toEqual({ index: 2, src: 12_999 })
    expect(clipAt([], 0)).toBeNull()
  })
})

describe('jumping into a window', () => {
  it('lands a few frames in, never on the edge', () => {
    expect(inside(1000, 3000)).toBe(1080)
    expect(inside(1000, 1100)).toBe(1050)
    expect(inside(1000, null)).toBe(1080)
  })
})

describe('framing', () => {
  it('fits a picture, and fills it at the zoom that covers the frame', () => {
    //: A 16:9 picture in a 9:16 frame: as wide as the frame, a third of its height.
    const wide = 16 / 9
    const tall = 9 / 16
    const fit = framed(wide, tall, FITTED)
    expect(fit.w).toBeCloseTo(1)
    expect(fit.h).toBeCloseTo(tall / wide)
    const filled = framed(wide, tall, { ...FITTED, zoom: fillZoom(wide, tall) })
    expect(filled.h).toBeCloseTo(1)
    expect(filled.w).toBeGreaterThan(1)
  })

  it('puts a caption back where it came from', () => {
    const p = framed(16 / 9, 9 / 16, FITTED)
    const there = onFrame(0.5, 0.2, p)
    const back = onPicture(there.x, there.bottom, p)
    expect(back.picX).toBeCloseTo(0.5)
    expect(back.picBottom).toBeCloseTo(0.2)
  })
})

describe('a line in a language', () => {
  const cue: Cue = {
    id: 's1',
    sceneId: 's1',
    clip: null,
    text: 'Hello',
    startMs: 0,
    endMs: 1000,
    translations: { my: 'မင်္ဂလာပါ', en: 'Hello there' },
    spokenLanguage: 'en',
  }

  it('is the scene text in the language spoken, and its translation in any other', () => {
    expect(lineIn(cue, 'en', 'en')).toBe('Hello')
    expect(lineIn(cue, 'my', 'en')).toBe('မင်္ဂလာပါ')
    expect(lineIn(cue, 'th', 'en')).toBe('Hello')
  })

  it('is measured in the words burnt in, not the transcript', () => {
    expect(burntIn(cue, 'my')).toBe('မင်္ဂလာပါ')
    expect(burntIn(cue, undefined)).toBe('Hello')
  })

  it('says how far a drag moved it', () => {
    expect(shift(400)).toBe('+0.4 s')
    expect(shift(-1250)).toBe('−1.3 s')
  })
})

describe('reading speed, as the server measures it', () => {
  //: [text, the pack's characters per second, the server's milliseconds]
  const server: [string, number, number][] = [
    ['Light is fast but not instant.', 17, 1765],
    //: Latin inside Burmese is read at Latin speed.
    ['ကျွန်တော် Computer ကို သုံးတယ်။', 10, 988],
    //: A virama-closed letter is not a syllable of its own, and "။" is punctuation.
    ['မင်္ဂလာပါ။ ဒီနေ့ ရာသီဥတု အရမ်းကောင်းတယ်။', 10, 1400],
    ['こんにちは、世界。今日はいい天気ですね。', 8.5, 2000],
    ['สวัสดีครับ วันนี้อากาศดีมาก', 13, 1462],
    //: Never less than 700 ms, however short.
    ['လည်းကောင်း', 10, 700],
  ]

  it.each(server)('%s needs what the server says', (text, cps, ms) => {
    expect(readableMs(text, cps)).toBe(ms)
  })

  it('calls a line rushed only past the server tolerance', () => {
    //: The English line needs 1765 ms; 8% of grace either way decides it, as on the server.
    expect(rushedAt('Light is fast but not instant.', 17, 1640)).toBe(false)
    expect(rushedAt('Light is fast but not instant.', 17, 1630)).toBe(true)
  })
})
