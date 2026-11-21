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
  /** Moves what is playing to this far through it, 0 to 1. */
  seek: (to: number) => void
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

  const seek = useCallback((to: number) => {
    const el = audio.current
    if (el?.duration) el.currentTime = Math.max(0, Math.min(1, to)) * el.duration
  }, [])

  const value = useMemo(
    () => ({ playing, at, toggle, failed, seek }),
    [playing, at, toggle, failed, seek],
  )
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
  /** `line`: a small outlined circle, for a row of many; the others are filled white. */
  size?: 'sm' | 'md' | 'big' | 'line'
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
 * How far a sound has played: one thin line, the heard part white. Where a waveform used to be
 * drawn — no waveform anywhere on the site (the user, 21 November 2026). `src` and `height` are
 * kept so the screens that pass them need not change.
 */
export function Wave({ id }: { id: string; src?: string; height?: number }) {
  const { playing, at, seek } = usePlayer()
  const heard = playing === id ? at : 0
  return (
    <span
      className="vx-line"
      aria-hidden="true"
      onClick={(e) => {
        if (playing !== id) return
        const r = e.currentTarget.getBoundingClientRect()
        seek((e.clientX - r.left) / r.width)
      }}
    >
      <i style={{ width: `${heard * 100}%` }} />
    </span>
  )
}
