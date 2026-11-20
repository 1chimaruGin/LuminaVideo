/**
 * A video's sound, taken out in the browser: mono 16 kHz 16-bit WAV — what listening decodes
 * a video to on the server (`stages.prepare_audio`), so the server never has to.
 *
 * It is a twentieth of the video's size, so it is sent first and a Subtitle or a Dub starts
 * from it while the video is still uploading (`RecipeSpec.hears_ahead`). The browser's own
 * decoder does the work (`decodeAudioData` on an `OfflineAudioContext` at 16 kHz, which
 * resamples as it decodes). It needs the whole file in memory, so a very large file is left
 * to the server, as is any file this browser cannot decode: `speechOf` answers null, and the
 * upload goes the way it always did.
 */

/** What every speech model takes. */
export const SPEECH_RATE = 16_000

/** The largest file decoded here. The whole file is read into memory to decode it, and a
 *  phone or an older laptop runs out well before two gigabytes. */
export const DECODE_MOST = 1024 ** 3

/** The channels of a recording as one: their average, sample by sample. */
export function mono(channels: readonly Float32Array[]): Float32Array {
  if (channels.length === 1) return channels[0]!
  const length = Math.min(...channels.map((c) => c.length))
  const out = new Float32Array(length)
  for (const c of channels) {
    for (let i = 0; i < length; i++) out[i]! += c[i]! / channels.length
  }
  return out
}

/** Samples from -1 to 1 as a 16-bit PCM WAV file, one channel. */
export function wavOf(samples: Float32Array, rate = SPEECH_RATE): ArrayBuffer {
  const bytes = samples.length * 2
  const out = new ArrayBuffer(44 + bytes)
  const view = new DataView(out)
  const text = (at: number, s: string) => {
    for (let i = 0; i < s.length; i++) view.setUint8(at + i, s.charCodeAt(i))
  }
  text(0, 'RIFF')
  view.setUint32(4, 36 + bytes, true)
  text(8, 'WAVE')
  text(12, 'fmt ')
  view.setUint32(16, 16, true) //: the format block's length
  view.setUint16(20, 1, true) //: PCM
  view.setUint16(22, 1, true) //: one channel
  view.setUint32(24, rate, true)
  view.setUint32(28, rate * 2, true) //: bytes a second
  view.setUint16(32, 2, true) //: bytes a sample
  view.setUint16(34, 16, true) //: bits a sample
  text(36, 'data')
  view.setUint32(40, bytes, true)
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]!))
    view.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true)
  }
  return out
}

/** The WAV's name: the video's, as `.wav`. */
export const soundName = (video: string) => `${video.replace(/\.[^.]+$/, '') || 'video'}.wav`

/**
 * The video's sound as a WAV file to upload, or null when it cannot be taken out here — too
 * large, a browser with no audio decoding, a format it cannot read, or a video with no sound.
 * Null is never an error: the server decodes the video as it always did.
 */
export async function speechOf(video: File): Promise<File | null> {
  if (video.size > DECODE_MOST || typeof OfflineAudioContext === 'undefined') return null
  try {
    const data = await video.arrayBuffer()
    //: Length 1: the context is only used to decode, never to render.
    const context = new OfflineAudioContext(1, 1, SPEECH_RATE)
    const decoded = await context.decodeAudioData(data)
    if (!decoded.length || decoded.sampleRate !== SPEECH_RATE) return null
    const channels = Array.from({ length: decoded.numberOfChannels }, (_, i) =>
      decoded.getChannelData(i),
    )
    return new File([wavOf(mono(channels))], soundName(video.name), { type: 'audio/wav' })
  } catch {
    //: A format this browser cannot decode, or a video with no sound: the server's turn.
    return null
  }
}
