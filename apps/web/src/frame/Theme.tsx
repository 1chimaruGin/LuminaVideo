/**
 * The Theme: what the Studio's glass window floats over. Only the creator sees it.
 *
 * Never a wait. A photo Theme paints its tiny thumbnail at once, blurred to fill the screen —
 * a picture of the right colours in the first frame — and the full photo fades in over it
 * once it has arrived and decoded. On a light connection the full photo is not fetched at all:
 * behind dark glass the blurred one is most of the effect for 2 KB instead of 300. Space is
 * drawn on the device and costs nothing to download.
 *
 * Kept in this browser. It is a preference about this screen, not about the account.
 */
import { useEffect, useRef, useState } from 'react'

import { prefersStill, useLight } from '../ui/connection'
import { IconTheme } from '../ui/icons'

type Theme = { id: string; name: string; photo?: boolean; paint?: string }

export const THEMES: Theme[] = [
  { id: 'space', name: 'Space' },
  {
    id: 'black',
    name: 'Black',
    paint:
      'radial-gradient(60% 45% at 50% -5%,rgba(150,160,190,.22),transparent 70%),radial-gradient(40% 40% at 92% 100%,rgba(120,110,170,.14),transparent 70%),#050506',
  },
  { id: 'lake', name: 'Blue hour lake', photo: true },
  { id: 'peaks', name: 'Snow peaks', photo: true },
  { id: 'ridges', name: 'Golden hills', photo: true },
  { id: 'sea', name: 'Glowing tide', photo: true },
  { id: 'fjord', name: 'Aurora fjord', photo: true },
  { id: 'mist', name: 'Pink mist', photo: true },
]

const SPACE_THUMB =
  'radial-gradient(1px 1px at 20% 30%,#fff,transparent),radial-gradient(1px 1px at 70% 20%,#fff,transparent),radial-gradient(1px 1px at 45% 70%,#fff,transparent),radial-gradient(60% 60% at 70% 40%,rgba(120,90,220,.55),transparent 70%),radial-gradient(50% 50% at 25% 75%,rgba(40,120,220,.35),transparent 70%),#04050b'

const KEY = 'lumina.theme'

function saved(): string {
  try {
    const id = localStorage.getItem(KEY)
    return THEMES.some((t) => t.id === id) ? id! : 'space'
  } catch {
    return 'space'
  }
}

export function useTheme() {
  const [theme, setTheme] = useState(saved)
  const choose = (id: string) => {
    setTheme(id)
    try {
      localStorage.setItem(KEY, id)
    } catch {
      // Not kept: the next visit opens on Space.
    }
  }
  return { theme, choose }
}

const thumb = (id: string) => `/themes/${id}-th.webp`
//: The large photo only for a screen that would show the small one soft.
const full = (id: string) =>
  `/themes/${id}${window.innerWidth * (window.devicePixelRatio || 1) > 1600 ? '' : '-sm'}.webp`

/** Behind everything: the Theme, cross-fading when it changes. */
export function Backdrop({ theme }: { theme: string }) {
  const light = useLight()
  const t = THEMES.find((x) => x.id === theme) ?? THEMES[0]!
  //: Every Theme shown so far stays drawn under the current one, so changing Theme
  //: cross-fades from the old picture instead of cutting to black first.
  const [seen, setSeen] = useState<string[]>([t.id])
  useEffect(() => setSeen((was) => (was.includes(t.id) ? was : [...was, t.id])), [t.id])
  //: The full photos that have arrived, by Theme — so a slow photo for a Theme the creator
  //: has already left lands on its own layer, unseen, and never over the new one.
  const [sharp, setSharp] = useState<Record<string, string>>({})
  useEffect(() => {
    if (!t.photo || light || sharp[t.id]) return
    const src = full(t.id)
    const img = new Image()
    img.decoding = 'async'
    img.src = src
    void img
      .decode()
      .then(() => setSharp((was) => ({ ...was, [t.id]: src })))
      .catch(() => {})
  }, [t.id, t.photo, light, sharp])

  return (
    <div className="fr-bg" aria-hidden="true">
      {THEMES.filter((x) => seen.includes(x.id)).map((x) => (
        <div key={x.id} className="fr-bg-layer" data-on={x.id === t.id || undefined}>
          {x.id === 'space' ? (
            <Space />
          ) : x.paint ? (
            <div className="fr-bg-fill" style={{ background: x.paint }} />
          ) : (
            <>
              <img className="fr-bg-soft" src={thumb(x.id)} alt="" />
              {sharp[x.id] ? <img className="fr-bg-sharp" src={sharp[x.id]} alt="" /> : null}
            </>
          )}
        </div>
      ))}
      <div className="fr-bg-shade" />
    </div>
  )
}

/**
 * Space, painted for this screen: two faint nebulae and a field of stars, from a fixed seed so
 * it is the same sky every visit. Repainted when the window changes size, once it settles.
 */
function Space() {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const paint = () => {
      const c = ref.current
      if (!c) return
      const dpr = Math.min(window.devicePixelRatio || 1, 2)
      const w = (c.width = Math.round(window.innerWidth * dpr))
      const h = (c.height = Math.round(window.innerHeight * dpr))
      const g = c.getContext('2d')
      if (!g) return
      g.fillStyle = '#03040a'
      g.fillRect(0, 0, w, h)
      const glow = (x: number, y: number, r: number, colour: string) => {
        const gr = g.createRadialGradient(x, y, 0, x, y, r)
        gr.addColorStop(0, colour)
        gr.addColorStop(1, 'rgba(0,0,0,0)')
        g.fillStyle = gr
        g.fillRect(0, 0, w, h)
      }
      glow(w * 0.78, h * 0.22, w * 0.45, 'rgba(110,80,210,.30)')
      glow(w * 0.2, h * 0.8, w * 0.4, 'rgba(30,110,210,.22)')
      glow(w * 0.55, h * 0.55, w * 0.3, 'rgba(230,120,170,.10)')
      glow(w * 0.92, h * 0.05, w * 0.25, 'rgba(255,175,95,.12)')
      let seed = 7
      const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647
      const n = Math.round((w * h) / (2600 * dpr))
      for (let k = 0; k < n; k++) {
        const x = rnd() * w
        const y = rnd() * h
        const r = (rnd() ** 3 * 1.3 + 0.35) * dpr
        g.globalAlpha = 0.25 + rnd() * 0.75
        g.fillStyle = rnd() > 0.85 ? '#cfe0ff' : rnd() > 0.9 ? '#ffe2c4' : '#fff'
        g.beginPath()
        g.arc(x, y, r, 0, Math.PI * 2)
        g.fill()
      }
      g.globalAlpha = 1
    }
    paint()
    let wait = 0
    const resized = () => {
      window.clearTimeout(wait)
      wait = window.setTimeout(paint, 300)
    }
    window.addEventListener('resize', resized)
    return () => {
      window.clearTimeout(wait)
      window.removeEventListener('resize', resized)
    }
  }, [])
  return (
    <>
      <canvas ref={ref} className="fr-bg-fill" />
      {prefersStill() ? null : <Twinkle />}
    </>
  )
}

/** A few stars that breathe, over the painted ones. Placed once; the CSS does the rest. */
function Twinkle() {
  const [stars] = useState(() =>
    Array.from({ length: 36 }, () => ({
      left: `${(Math.random() * 100).toFixed(2)}%`,
      top: `${(Math.random() * 100).toFixed(2)}%`,
      animationDelay: `${(-Math.random() * 3.2).toFixed(2)}s`,
      animationDuration: `${(2 + Math.random() * 3).toFixed(2)}s`,
    })),
  )
  return (
    <div className="fr-stars">
      {stars.map((style, i) => (
        <i key={i} style={style} />
      ))}
    </div>
  )
}

/** The Theme button in the top bar, and the picker it opens. */
export function ThemePicker({
  theme,
  onChoose,
}: {
  theme: string
  onChoose: (id: string) => void
}) {
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const outside = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false)
    }
    const key = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', key)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('keydown', key)
    }
  }, [open])
  return (
    <div className="fr-theme" ref={root}>
      <button
        type="button"
        className="ui-chip fr-theme-btn"
        aria-expanded={open}
        aria-controls="fr-theme-pop"
        onClick={() => setOpen((o) => !o)}
      >
        <IconTheme />
        <span>Theme</span>
      </button>
      {open ? (
        <div className="fr-pop" id="fr-theme-pop" role="dialog" aria-label="Theme">
          <b>Theme</b>
          <small>Behind your studio. Only you see it.</small>
          <div className="fr-themes">
            {THEMES.map((t) => (
              <button
                key={t.id}
                type="button"
                aria-pressed={t.id === theme}
                onClick={() => onChoose(t.id)}
              >
                <i
                  style={{
                    background:
                      t.id === 'space'
                        ? SPACE_THUMB
                        : (t.paint ?? `url(${thumb(t.id)}) center/cover`),
                  }}
                />
                {t.name}
              </button>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  )
}
