/**
 * A track's loudness along its length, for drawing it: the narration in Magic, the music bar
 * on the editor's timeline. Its own module because both screens use it, and the editor is
 * itself imported by Finish, where this was.
 */
import { useEffect, useState } from 'react'

import { currentToken } from '../api/client'

/** Decoded once per track and resolution. */
const PEAKS = new Map<string, Promise<number[]>>()

/**
 * `n` loudness values from 0 to 1, evenly along the track — null until it has been fetched and
 * decoded, and if it cannot be. `direct` for a signed link to storage (`MediaLink.direct`):
 * asked for with no session, which the store would refuse alongside its own signature.
 */
export function usePeaks(url: string | null, n: number, direct = false): number[] | null {
  const [peaks, setPeaks] = useState<number[] | null>(null)
  useEffect(() => {
    if (!url) {
      setPeaks(null)
      return
    }
    let live = true
    const key = `${n}|${url}`
    let job = PEAKS.get(key)
    if (!job) {
      job = (async () => {
        const token = direct ? null : currentToken()
        const res = await fetch(url, {
          headers: token ? { Authorization: `Bearer ${token}` } : {},
          credentials: direct ? 'omit' : 'include',
        })
        if (!res.ok) throw new Error(`audio ${res.status}`)
        const audio = await new OfflineAudioContext(1, 1, 44_100).decodeAudioData(
          await res.arrayBuffer(),
        )
        const data = audio.getChannelData(0)
        const step = Math.max(1, Math.floor(data.length / n))
        const out: number[] = []
        for (let i = 0; i < n; i++) {
          let peak = 0
          for (let j = i * step; j < (i + 1) * step && j < data.length; j += 8) {
            const v = Math.abs(data[j] ?? 0)
            if (v > peak) peak = v
          }
          out.push(peak)
        }
        const loudest = Math.max(...out) || 1
        return out.map((v) => Math.sqrt(v / loudest))
      })()
      PEAKS.set(key, job)
      job.catch(() => PEAKS.delete(key))
    }
    job.then((p) => live && setPeaks(p)).catch(() => live && setPeaks(null))
    return () => {
      live = false
    }
  }, [url, n, direct])
  return peaks
}
