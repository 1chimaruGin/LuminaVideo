import { describe, expect, it } from 'vitest'

import { SPEECH_RATE, mono, soundName, wavOf } from './audio'

describe('the sound as the server hears it (stages.prepare_audio)', () => {
  it('is mono: each sample the channels averaged', () => {
    const left = new Float32Array([1, 0.5, -1])
    const right = new Float32Array([0, 0.5, 1])
    expect(Array.from(mono([left, right]))).toEqual([0.5, 0.5, 0])
    expect(mono([left])).toBe(left)
  })

  it('is a 16 kHz 16-bit one-channel WAV, as `speech.read_wav` takes it', () => {
    const wav = new DataView(wavOf(new Float32Array([0, 1, -1, 2])))
    const text = (at: number, n: number) =>
      String.fromCharCode(...Array.from({ length: n }, (_, i) => wav.getUint8(at + i)))
    expect(text(0, 4)).toBe('RIFF')
    expect(text(8, 4)).toBe('WAVE')
    expect(wav.getUint16(20, true)).toBe(1) //: PCM
    expect(wav.getUint16(22, true)).toBe(1) //: one channel
    expect(wav.getUint32(24, true)).toBe(SPEECH_RATE)
    expect(wav.getUint16(34, true)).toBe(16)
    expect(wav.getUint32(40, true)).toBe(8) //: four samples, two bytes each
    expect(wav.byteLength).toBe(44 + 8)
    //: Full scale either way, and past it held at full scale rather than wrapped.
    expect([1, 2, 3].map((i) => wav.getInt16(44 + i * 2, true))).toEqual([32767, -32768, 32767])
  })

  it('is named as its video', () => {
    expect(soundName('第50集.mp4')).toBe('第50集.wav')
    expect(soundName('clip')).toBe('clip.wav')
  })
})
