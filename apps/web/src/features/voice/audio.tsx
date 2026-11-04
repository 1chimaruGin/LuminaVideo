/**
 * Sound in the Voice studio: one thing plays at a time, its wave fills as it plays, and every
 * play button says what it would play.
 */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
} from 'react'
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

/** Bars this wide, this far apart, in CSS pixels: fine enough to read as one shape. */
const BAR = 2
const STEP = 4

/**
 * A sound's waveform: thin bars mirrored about the middle, read from the sound itself when
 * there is a file to read (`src`), or drawn from `id` until then — the same id, the same
 * shape. Quiet at rest, in the window's own grey; the part already heard lights up in the
 * studio's colours while it plays.
 */
export function Wave({ id, src, height = 34 }: { id: string; src?: string; height?: number }) {
  const { playing, at } = usePlayer()
  const box = useRef<HTMLSpanElement>(null)
  const [width, setWidth] = useState(0)
  const [seen, setSeen] = useState(false)
  const real = usePeaks(seen ? src : undefined)
  const gradient = `vx-wg-${useId().replace(/:/g, '')}`

  useEffect(() => {
    const el = box.current
    if (!el) return
    const size = new ResizeObserver(([e]) => setWidth(Math.floor(e!.contentRect.width)))
    size.observe(el)
    const view = new IntersectionObserver(([e]) => e!.isIntersecting && setSeen(true))
    view.observe(el)
    return () => {
      size.disconnect()
      view.disconnect()
    }
  }, [])

  const count = Math.max(0, Math.floor((width + STEP - BAR) / STEP))
  const bars = useMemo(() => (count ? fit(real ?? drawn(id, 160), count) : []), [real, id, count])
  const heard = playing === id ? at : 0

  return (
    <span className="vx-wave" ref={box} style={{ height }} aria-hidden="true">
      {count ? (
        <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`}>
          <defs>
            <linearGradient
              id={gradient}
              x1="0"
              x2={width}
              y1="0"
              y2="0"
              gradientUnits="userSpaceOnUse"
            >
              <stop offset="0" stopColor="#7fd8ff" />
              <stop offset="0.55" stopColor="#a99bff" />
              <stop offset="1" stopColor="#ff9fd8" />
            </linearGradient>
          </defs>
          {bars.map((a, k) => {
            const h = Math.max(BAR, Math.round(a * height))
            const lit = k < heard * count
            return (
              <rect
                key={k}
                x={k * STEP}
                y={(height - h) / 2}
                width={BAR}
                height={h}
                rx={BAR / 2}
                fill={lit ? `url(#${gradient})` : 'currentColor'}
                opacity={lit ? 1 : undefined}
              />
            )
          })}
        </svg>
      ) : null}
    </span>
  )
}

/** Peaks already read, by address, so a sound is fetched and decoded once a session. */
const PEAKS = new Map<string, Promise<number[] | null>>()

function usePeaks(src: string | undefined): number[] | null {
  const [peaks, setPeaks] = useState<number[] | null>(null)
  useEffect(() => {
    if (!src) return
    let live = true
    let found = PEAKS.get(src)
    if (!found) PEAKS.set(src, (found = readPeaks(src)))
    void found.then((p) => live && setPeaks(p))
    return () => {
      live = false
    }
  }, [src])
  return peaks
}

/** The loudness of a sound in 160 slices, 0 to 1, or null when it cannot be read. */
async function readPeaks(src: string): Promise<number[] | null> {
  try {
    const res = await fetch(src, { credentials: 'include' })
    if (!res.ok) return null
    const Ctx =
      window.OfflineAudioContext ??
      (window as unknown as { webkitOfflineAudioContext: typeof OfflineAudioContext })
        .webkitOfflineAudioContext
    const audio = await new Ctx(1, 1, 44_100).decodeAudioData(await res.arrayBuffer())
    const data = audio.getChannelData(0)
    const n = 160
    const size = Math.max(1, Math.floor(data.length / n))
    const out: number[] = []
    for (let k = 0; k < n; k++) {
      let sum = 0
      for (let i = k * size; i < Math.min(data.length, (k + 1) * size); i++)
        sum += data[i]! * data[i]!
      out.push(Math.sqrt(sum / size))
    }
    const top = Math.max(...out, 1e-6)
    //: A square root, so quiet syllables still show beside loud ones.
    return out.map((v) => Math.sqrt(v / top))
  } catch {
    return null
  }
}

/** `values` in `n` bars: the loudest of each stretch. */
function fit(values: number[], n: number): number[] {
  return Array.from({ length: n }, (_, k) => {
    const from = Math.floor((k * values.length) / n)
    const to = Math.max(from + 1, Math.floor(((k + 1) * values.length) / n))
    return Math.max(...values.slice(from, to))
  })
}

/** A speech-like shape drawn from `id`: phrases that rise and fall, syllables inside them. */
export function drawn(id: string, n: number): number[] {
  let s = 7
  for (const ch of id) s = (s * 31 + ch.charCodeAt(0)) % 2147483647
  s = s || 1
  const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647
  const raw = Array.from({ length: n }, () => rnd())
  const phase = rnd() * 6
  return raw.map((r, k) => {
    const phrase = Math.abs(Math.sin((k / n) * Math.PI * 4 + phase)) ** 0.6
    const syllable = 0.6 + 0.4 * Math.abs(Math.sin(k * 0.7 + phase))
    return 0.12 + 0.88 * phrase * syllable * (0.7 + 0.3 * r)
  })
}
