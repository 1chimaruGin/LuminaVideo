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
  bandsOf,
  bandsPx,
  burntIn,
  cardIn,
  cardPx,
  clipAt,
  coverIn,
  framedIn,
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

describe('cardIn', () => {
  //: A picture filling the middle half of a 9:16 frame.
  const box = { w: 1, h: 0.5, left: 0, top: 0.25 }
  const ratio = 9 / 16

  it('draws nothing without a picture, or with no card chosen', () => {
    expect(cardIn(null, ratio, { glow: 50, border: 50 })).toEqual({ glow: null, border: null })
    expect(cardIn(box, ratio, { glow: 0, border: 0 })).toEqual({ glow: null, border: null })
  })

  it('grows the picture by the border on every side, in the frame’s short side', () => {
    //: Border 100 is 2% of the short side (the width): 2% each side across, 2%·9/16 down.
    const { border } = cardIn(box, ratio, { glow: 0, border: 100 })
    const s = border!.style
    expect(parseFloat(s.left)).toBeCloseTo(-2, 6)
    expect(parseFloat(s.width)).toBeCloseTo(104, 6)
    expect(parseFloat(s.top)).toBeCloseTo(25 - 2 * (9 / 16), 6)
    expect(parseFloat(s.height)).toBeCloseTo(50 + 4 * (9 / 16), 6)
  })

  it('reaches three blurs past the picture, as the server’s margin does', () => {
    const { glow } = cardIn(box, ratio, { glow: 100, border: 0 })
    expect(glow!.sigma).toBeCloseTo(0.05, 9)
    expect(glow!.reach).toBeCloseTo(0.15, 9)
    expect(parseFloat(glow!.style.left)).toBeCloseTo(-15, 6)
  })
})

describe('three panels', () => {
  const f = { ...FITTED, panels: true, panel_size: 25 }

  it('cuts the frame into bands as `Framing.bands` does', () => {
    //: The server's test frame, 90x160: sides of 40 and a middle of 80.
    expect(bandsPx(f, 160)).toEqual({ side: 40, mid: 80 })
    expect(bandsPx(FITTED, 160)).toEqual({ side: 0, mid: 160 })
    expect(bandsOf(f)).toEqual({ side: 0.25, mid: 0.5 })
  })

  it('puts the picture in the middle band, where `picture_rect` does', () => {
    //: A 16:9 picture fitted into 90x80 is 50.625 tall, from 40 + 14.6875.
    const b = framedIn(16 / 9, 90 / 160, f)
    expect(b.w).toBeCloseTo(1, 9)
    expect(b.h * 160).toBeCloseTo(50.625, 6)
    expect(b.top * 160).toBeCloseTo(54.6875, 6)
    expect(framedIn(16 / 9, 90 / 160, FITTED)).toEqual(framed(16 / 9, 90 / 160, FITTED))
  })

  it('covers a side band, zoomed and moved', () => {
    //: A 16:9 picture over a 90x40 band covers it 90 wide; at zoom 3 from the left edge.
    const c = coverIn(16 / 9, 90 / 40, 0, 0.5, 3)
    expect(c.w).toBeCloseTo(3, 9)
    expect(c.left).toBeCloseTo(0, 9)
    expect(c.h).toBeCloseTo(3 * (90 / 40) / (16 / 9), 9)
  })
})

describe('cardPx', () => {
  it('is the server’s `glow_px` and `border_px`', () => {
    expect(cardPx({ glow: 100, border: 50 }, 1080, 1920)).toEqual({ glow: 54, border: 11 })
    expect(cardPx({ glow: 0, border: 0 }, 1080, 1920)).toEqual({ glow: 0, border: 0 })
  })
})
