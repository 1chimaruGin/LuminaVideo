/**
 * Sound in the Voice studio: one thing plays at a time, its wave fills as it plays, and every
 * play button says what it would play.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'

type Player = {
  /** What is playing — the key it was started with — or null. */
  playing: string | null
  /** How far through it is, 0 to 1. */
  at: number
  /** Plays `src` under `key`; pressed again, stops it. A source that is a promise is
   *  fetched first (a voice that is not on a public address). */
  toggle: (key: string, src: string | (() => Promise<string>)) => void
  /** Why the last thing could not be played, or null. */
  failed: string | null
}

const PlayerContext = createContext<Player | null>(null)

export function PlayerProvider({ children }: { children: ReactNode }) {
  const audio = useRef<HTMLAudioElement | null>(null)
  const [playing, setPlaying] = useState<string | null>(null)
  const [at, setAt] = useState(0)
  const [failed, setFailed] = useState<string | null>(null)

  const stop = useCallback(() => {
    audio.current?.pause()
    audio.current = null
    setPlaying(null)
    setAt(0)
  }, [])
  useEffect(() => stop, [stop])

  const toggle = useCallback(
    (key: string, src: string | (() => Promise<string>)) => {
      if (playing === key) {
        stop()
        return
      }
      stop()
      setFailed(null)
      setPlaying(key)
      void (async () => {
        let url: string
        try {
          url = typeof src === 'string' ? src : await src()
        } catch (err) {
          setPlaying((now) => (now === key ? null : now))
          setFailed(err instanceof Error ? err.message : 'That could not be played.')
          return
        }
        const el = new Audio(url)
        audio.current = el
        el.ontimeupdate = () => setAt(el.duration ? el.currentTime / el.duration : 0)
        el.onended = () => {
          if (audio.current === el) stop()
        }
        el.onerror = () => {
          if (audio.current !== el) return
          stop()
          setFailed('That could not be played.')
        }
        void el.play().catch(() => {
          if (audio.current === el) stop()
        })
      })()
    },
    [playing, stop],
  )

  const value = useMemo(() => ({ playing, at, toggle, failed }), [playing, at, toggle, failed])
  return <PlayerContext.Provider value={value}>{children}</PlayerContext.Provider>
}

export function usePlayer(): Player {
  const player = useContext(PlayerContext)
  if (!player) throw new Error('usePlayer outside PlayerProvider')
  return player
}

/** A round play button for one sound. */
export function Play({
  id,
  src,
  label,
  size = 'sm',
}: {
  id: string
  src: string | (() => Promise<string>)
  label: string
  size?: 'sm' | 'md' | 'big'
}) {
  const { playing, toggle } = usePlayer()
  const on = playing === id
  return (
    <button
      type="button"
      className={`vx-play vx-play-${size}`}
      aria-label={on ? `Stop ${label}` : `Play ${label}`}
      aria-pressed={on}
      onClick={() => toggle(id, src)}
    >
      {on ? (
        <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
          <rect x="6.5" y="5" width="4" height="14" rx="1.2" />
          <rect x="13.5" y="5" width="4" height="14" rx="1.2" />
        </svg>
      ) : (
        <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
          <path d="M8 5.5v13l11-6.5z" />
        </svg>
      )}
    </button>
  )
}

/**
 * A waveform shaped like speech — phrases that rise and fall, syllables inside them — drawn
 * from `seed`, so the same sound always has the same wave. It is a picture of a voice, not a
 * measurement of this one. While `id` plays, the part already heard is lit.
 */
export function Wave({
  id,
  bars = 40,
  height = 34,
  noisy = false,
}: {
  id: string
  bars?: number
  height?: number
  noisy?: boolean
}) {
  const { playing, at } = usePlayer()
  const shape = useMemo(() => waveShape(id, bars, noisy), [id, bars, noisy])
  const on = playing === id
  return (
    <span
      className="vx-wave"
      data-on={on || undefined}
      data-noisy={noisy || undefined}
      style={{ height }}
      aria-hidden="true"
    >
      {shape.map((a, k) => (
        <i
          key={k}
          style={{ height: `${a * 100}%` }}
          data-heard={(on && k / bars < at) || undefined}
        />
      ))}
    </span>
  )
}

export function waveShape(id: string, n: number, noisy = false): number[] {
  let s = 7
  for (const ch of id) s = (s * 31 + ch.charCodeAt(0)) % 2147483647
  s = s || 1
  const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647
  const raw = Array.from({ length: n }, () => rnd())
  const smooth = raw.map((v, k) => (raw[k - 1] ?? v) * 0.25 + v * 0.5 + (raw[k + 1] ?? v) * 0.25)
  const phase = rnd() * 6
  return smooth.map((r, k) => {
    if (noisy) return 0.22 + 0.6 * raw[k]!
    const phrase = Math.abs(Math.sin((k / n) * Math.PI * 3 + phase)) ** 0.7
    const syllable = 0.55 + 0.45 * Math.abs(Math.sin(k * 0.55 + phase))
    return Math.max(0.06, phrase * syllable * (0.55 + 0.45 * r))
  })
}
