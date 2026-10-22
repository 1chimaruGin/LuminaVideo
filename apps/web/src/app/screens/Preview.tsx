/**
 * Preview: the generated video playing, and everything that finishes it.
 *
 * The storyboard decided what each scene shows; this screen is where it becomes a video to
 * post. The picture plays as the export will — the narration as the clock, each still drifting
 * the way the render moves it, the captions drawn in their real style where they will burn in
 * — and the four things a finished video is made of sit in one column beside it: the voice and
 * music, the captions, the text and logo on top, and how the scenes move and meet. A timeline
 * underneath shows all of it at once: the scenes, their words, the real voice, the music and
 * the text, with the playhead where the picture is.
 *
 * Every control changes what the export makes: captions and text are drawn by the renderer
 * from the same settings, the voice is rebuilt at its new pace, the music is mixed under it,
 * and the camera and transitions are read off the plan when the video is made.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'

import { assetUrl, currentToken } from '../../api/client'
import { messageOf } from '../../api/errors'
import {
  useChooseVoice,
  useFonts,
  usePlan,
  useSetMotion,
  useTextStyles,
  useVoices,
} from '../../api/queries'
import type { FontsOut, TextLayerIn, TextStyleOut } from '@lumina/client'
import { wordTimings, type Scene } from '../data'
import { registerFonts } from '../fonts'
import type { Studio } from '../live'
import { HeaderAction, View } from '../Shell'
import { IconPlay, IconPlus } from '../icons'
import { cssObject } from './Captions'

type Tab = 'voice' | 'captions' | 'text' | 'timing'

/** `0:07`. Seconds only — nothing here runs to an hour. */
function clock(ms: number): string {
  const total = Math.max(0, Math.round(ms / 1000))
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}

/** The export's family stack for some words in a typeface, so the preview draws in its face. */
function familyFor(fonts: FontsOut | undefined, text: string, typeface: string, fallback: string) {
  const langs = fonts?.languages ?? []
  const cp = [...text].map((c) => c.codePointAt(0) ?? 0)
  const code =
    langs.find((l) => l.ranges.some(([a, b]) => cp.some((x) => x >= a && x <= b)))?.code ?? fallback
  const stack = langs.find((l) => l.code === code)?.stacks[typeface]
  return stack ? stack.map((f) => `"${f}"`).join(', ') : undefined
}

/** One narration's loudness along its length, decoded once per track. */
const PEAKS = new Map<string, Promise<number[]>>()

function usePeaks(url: string | null, n: number): number[] | null {
  const [peaks, setPeaks] = useState<number[] | null>(null)
  useEffect(() => {
    if (!url) {
      setPeaks(null)
      return
    }
    let live = true
    let job = PEAKS.get(url)
    if (!job) {
      job = (async () => {
        const token = currentToken()
        const res = await fetch(url, {
          headers: token ? { Authorization: `Bearer ${token}` } : {},
          credentials: 'include',
        })
        if (!res.ok) throw new Error(`voice ${res.status}`)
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
      PEAKS.set(url, job)
      job.catch(() => PEAKS.delete(url))
    }
    job.then((p) => live && setPeaks(p)).catch(() => live && setPeaks(null))
    return () => {
      live = false
    }
  }, [url, n])
  return peaks
}

export function Preview({ s }: { s: Studio }) {
  const scenes = s.scenes
  const plan = usePlan(s.projectId)
  const styles = useTextStyles()
  const fonts = useFonts()
  useEffect(() => {
    if (fonts.data) registerFonts(fonts.data)
  }, [fonts.data])
  const [tab, setTab] = useState<Tab>('voice')
  const [now, setNow] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [chosen, setChosen] = useState<string | null>(null)
  const voice = useRef<HTMLAudioElement>(null)
  const music = useRef<HTMLAudioElement>(null)
  const aspect = plan.data?.aspect ?? '9:16'
  const language = plan.data?.language ?? 'en'

  const starts = useMemo(() => {
    let t = 0
    return scenes.map((x) => {
      const begins = t
      t += x.durationMs
      return begins
    })
  }, [scenes])
  const total = scenes.reduce((n, x) => n + x.durationMs, 0)
  let at = 0
  for (let i = 0; i < starts.length; i += 1) if (now >= (starts[i] ?? 0)) at = i
  const current = scenes[at]

  //: The one narration the scenes share, when they share one: the clock while it plays.
  const narration = useMemo(() => {
    const ids = new Set(scenes.map((x) => x.voAssetId))
    const only = ids.size === 1 ? [...ids][0] : null
    return only ? assetUrl(only) : null
  }, [scenes])
  const tune = s.dubAudio.music ? assetUrl(s.dubAudio.music.asset_id) : null

  //: Without a narration, a timer moves the scenes at their lengths.
  const nowRef = useRef(now)
  nowRef.current = now
  useEffect(() => {
    if (!playing || narration) return
    const started = performance.now() - nowRef.current
    let frame = 0
    const tick = () => {
      const t = performance.now() - started
      if (t >= total) {
        setPlaying(false)
        setNow(0)
        return
      }
      setNow(t)
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [playing, narration, total])

  //: The music follows the voice: started, paused and moved with it, quieter under it.
  const mix = s.dubAudio.music
  useEffect(() => {
    const m = music.current
    if (!m || !mix) return
    m.volume = Math.min(1, (mix.volume ?? 0.3) * (mix.duck !== false ? 0.6 : 1))
    if (playing) {
      m.currentTime = (nowRef.current / 1000) % (m.duration || Infinity)
      void m.play().catch(() => undefined)
    } else m.pause()
  }, [playing, mix])

  const seek = useCallback(
    (ms: number) => {
      const t = Math.max(0, Math.min(total - 1, ms))
      setNow(t)
      if (voice.current) voice.current.currentTime = t / 1000
      if (music.current) music.current.currentTime = (t / 1000) % (music.current.duration || 1)
    },
    [total],
  )
  const toggle = () => {
    if (voice.current) {
      if (voice.current.paused) {
        voice.current.currentTime = now / 1000
        void voice.current.play()
      } else voice.current.pause()
      return
    }
    setPlaying((p) => !p)
  }

  if (!scenes.length) {
    return (
      <View mid>
        <p className="muted">Nothing to watch yet — the storyboard is empty.</p>
      </View>
    )
  }

  const glow = current?.stillUrl ?? (current?.pictureIsClip ? null : current?.pictureUrl)
  return (
    <View full>
      <HeaderAction>
        <button className="btn primary sm" onClick={() => s.go('deliver')}>
          Export · {s.exportCredits}
        </button>
      </HeaderAction>
      <h1 className="sr-only">{s.project} — preview</h1>
      {narration ? (
        <audio
          ref={voice}
          src={narration}
          preload="auto"
          onTimeUpdate={(e) => setNow(e.currentTarget.currentTime * 1000)}
          onPlay={() => setPlaying(true)}
          onPause={() => setPlaying(false)}
          onEnded={() => {
            setPlaying(false)
            setNow(0)
          }}
        />
      ) : null}
      {tune ? <audio ref={music} src={tune} preload="auto" loop /> : null}

      <div className="pv">
        <div className="pv-main">
          <section className="pv-work" aria-label="The video">
            {glow ? (
              <div className="pv-glow" aria-hidden="true">
                <img src={glow} alt="" />
              </div>
            ) : null}
            <Stage
              s={s}
              scene={current}
              sceneStart={starts[at] ?? 0}
              now={now}
              playing={playing}
              aspect={aspect}
              styles={styles.data ?? []}
              fonts={fonts.data}
              language={language}
              chosen={chosen}
              onChoose={(id) => {
                setChosen(id || null)
                if (id === 'caption') setTab('captions')
                else if (id) setTab('text')
              }}
            />
            <div className="pv-trans">
              <button
                type="button"
                className="pv-play"
                onClick={toggle}
                aria-label={playing ? 'Pause' : 'Play'}
              >
                {playing ? <PauseMark /> : <IconPlay size={14} />}
              </button>
              <span>
                <b>{clock(now)}</b> / {clock(total)}
              </span>
              <button
                type="button"
                className="pv-bar"
                aria-label="Move through the video"
                onClick={(e) => {
                  const r = e.currentTarget.getBoundingClientRect()
                  seek(((e.clientX - r.left) / r.width) * total)
                }}
              >
                <i style={{ width: `${(now / Math.max(total, 1)) * 100}%` }} />
              </button>
              <span>Scene {at + 1}</span>
            </div>
          </section>

          <aside className="pv-side" aria-label="Finish the video">
            <nav className="mg-tabs" aria-label="Edit">
              {(
                [
                  ['voice', 'Voice'],
                  ['captions', 'Captions'],
                  ['text', 'Text'],
                  ['timing', 'Timing'],
                ] as const
              ).map(([id, name]) => (
                <button
                  key={id}
                  type="button"
                  className={tab === id ? 'on' : ''}
                  aria-pressed={tab === id}
                  onClick={() => setTab(id)}
                >
                  {name}
                </button>
              ))}
            </nav>
            <div className="pv-panel">
              {tab === 'voice' ? (
                <VoiceTab s={s} language={language} />
              ) : tab === 'captions' ? (
                <CaptionsTab s={s} styles={styles.data ?? []} fonts={fonts.data} />
              ) : tab === 'text' ? (
                <TextTab
                  s={s}
                  aspect={aspect}
                  now={now}
                  total={total}
                  chosen={chosen}
                  onChoose={setChosen}
                />
              ) : (
                <TimingTab s={s} motion={plan.data?.motion} aspect={aspect} />
              )}
            </div>
          </aside>
        </div>

        <Timeline
          s={s}
          scenes={scenes}
          total={total}
          now={now}
          at={at}
          narration={narration}
          onSeek={seek}
        />
      </div>
    </View>
  )
}

function PauseMark() {
  return (
    <svg viewBox="0 0 20 20" width="14" height="14" aria-hidden="true">
      <rect x="5.5" y="4.5" width="3" height="11" rx="1" fill="currentColor" />
      <rect x="11.5" y="4.5" width="3" height="11" rx="1" fill="currentColor" />
    </svg>
  )
}

/* ---------------------------------------------------------------------------------- stage */

type CapBox = { bottom: number; x: number; width: number; scale: number }

/**
 * The picture, with the captions and the text layers drawn over it as they will burn in. The
 * caption box is dragged to move it and pulled at a corner to size it; a text layer is
 * dragged to place it. Each change is saved where the export reads it.
 */
function Stage({
  s,
  scene,
  sceneStart,
  now,
  playing,
  aspect,
  styles,
  fonts,
  language,
  chosen,
  onChoose,
}: {
  s: Studio
  scene: Scene | undefined
  sceneStart: number
  now: number
  playing: boolean
  aspect: string
  styles: TextStyleOut[]
  fonts: FontsOut | undefined
  language: string
  chosen: string | null
  onChoose: (id: string) => void
}) {
  const box = useRef<HTMLDivElement>(null)
  const [drag, setDrag] = useState<CapBox | null>(null)
  const cap: CapBox = drag ?? {
    bottom: s.captionBottom,
    x: s.captionX,
    width: s.captionWidth,
    scale: s.captionScale,
  }
  const caption = scene?.caption || scene?.line || ''
  const words = scene ? wordTimings(caption, scene.durationMs) : []
  const into = now - sceneStart
  const style = styles.find((x) => x.id === s.captionStyle)
  const css = style ? cssObject(style.css) : {}
  const family = familyFor(fonts, caption, s.captionTypeface, language)
  const short = box.current ? Math.min(box.current.clientWidth, box.current.clientHeight) : 300

  /** Follow the pointer from where it was pressed, as a move or as a resize from a corner. */
  const start = (e: React.PointerEvent, mode: 'move' | 'size') => {
    e.preventDefault()
    e.stopPropagation()
    onChoose('caption')
    const r = box.current?.getBoundingClientRect()
    if (!r) return
    const from = { px: e.clientX, py: e.clientY, ...cap }
    let last: CapBox = cap
    const move = (ev: PointerEvent) => {
      const dx = (ev.clientX - from.px) / r.width
      const dy = (ev.clientY - from.py) / r.height
      last =
        mode === 'move'
          ? {
              ...last,
              x: Math.min(1, Math.max(0, from.x + dx)),
              bottom: Math.min(0.85, Math.max(0.02, from.bottom - dy)),
            }
          : {
              ...last,
              width: Math.min(0.96, Math.max(0.3, from.width + dx * 2)),
              scale: Math.min(32 / 12, Math.max(5 / 12, from.scale * (1 + dy * 2.2))),
            }
      setDrag(last)
    }
    const up = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      if (mode === 'move') {
        s.setCaptionBottom(last.bottom)
        s.setCaptionBox({ x: last.x })
      } else {
        s.setCaptionBox({ width: last.width })
        s.setCaptionScale(last.scale)
      }
      setDrag(null)
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }

  const layers = s.textLayers.filter(
    (l) => (l.start_ms ?? 0) <= now && (l.end_ms == null || now < l.end_ms),
  )
  const moveLayer = (e: React.PointerEvent, l: TextLayerIn) => {
    e.preventDefault()
    e.stopPropagation()
    onChoose(l.id)
    const r = box.current?.getBoundingClientRect()
    if (!r) return
    const el = e.currentTarget as HTMLElement
    const spot = l.at?.[aspect] ?? { x: 0.5, y: 0.15 }
    const from = { px: e.clientX, py: e.clientY, ...spot }
    let last = spot
    const move = (ev: PointerEvent) => {
      last = {
        x: Math.min(1, Math.max(0, from.x + (ev.clientX - from.px) / r.width)),
        y: Math.min(1, Math.max(0, from.y + (ev.clientY - from.py) / r.height)),
      }
      el.style.left = `${last.x * 100}%`
      el.style.top = `${last.y * 100}%`
    }
    const up = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      s.setTextLayers(
        s.textLayers.map((x) => (x.id === l.id ? { ...x, at: { ...x.at, [aspect]: last } } : x)),
      )
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }

  return (
    <div
      ref={box}
      className="pv-stage"
      style={{ aspectRatio: aspect.replace(':', ' / ') }}
      onPointerDown={() => onChoose('')}
    >
      {scene?.pictureIsClip && scene.pictureUrl ? (
        <video
          key={scene.id}
          className="pv-media"
          src={scene.pictureUrl}
          autoPlay
          muted
          loop
          playsInline
        />
      ) : scene?.pictureUrl ? (
        <img
          key={`${scene.id}-${playing}`}
          className={`pv-media${playing ? ' drift' : ''}`}
          src={scene.pictureUrl}
          alt=""
          style={{ animationDuration: `${scene.durationMs}ms` }}
        />
      ) : null}

      {caption ? (
        <div
          className={`pv-cap${chosen === 'caption' ? ' chosen' : ''}`}
          style={{
            left: `${(cap.x - cap.width / 2) * 100}%`,
            width: `${cap.width * 100}%`,
            bottom: `${cap.bottom * 100}%`,
          }}
          onPointerDown={(e) => start(e, 'move')}
        >
          <span
            className="pv-cap-text"
            style={{
              ...css,
              fontFamily: family ?? css.fontFamily,
              fontSize: `${short * 0.05 * cap.scale}px`,
              ...(s.captionColor ? { color: s.captionColor } : {}),
              ...(s.captionBold ? { fontWeight: 700 } : {}),
              ...(s.captionItalic ? { fontStyle: 'italic' } : {}),
            }}
          >
            {s.captionKaraoke
              ? words.map(([w, t], i) => (
                  <span
                    key={i}
                    className={into >= t ? 'said' : ''}
                    style={
                      into >= t && s.captionHighlight ? { color: s.captionHighlight } : undefined
                    }
                  >
                    {w}{' '}
                  </span>
                ))
              : caption}
          </span>
          {chosen === 'caption' ? (
            <>
              <i className="pv-h nw" />
              <i className="pv-h ne" />
              <i className="pv-h sw" />
              <i className="pv-h se" onPointerDown={(e) => start(e, 'size')} />
              <em>Drag to move · pull a corner to resize</em>
            </>
          ) : null}
        </div>
      ) : null}

      {layers.map((l) => {
        const spot = l.at?.[aspect] ?? { x: 0.5, y: 0.15 }
        const look = styles.find((x) => x.id === (l.style ?? 'title'))
        return (
          <div
            key={l.id}
            className={`pv-layer${chosen === l.id ? ' chosen' : ''}`}
            style={{ left: `${spot.x * 100}%`, top: `${spot.y * 100}%` }}
            onPointerDown={(e) => moveLayer(e, l)}
          >
            <span
              style={{
                ...(look ? cssObject(look.css) : {}),
                fontFamily: familyFor(fonts, l.text ?? '', l.typeface ?? 'sans', language),
                fontSize: `${short * 0.05 * (l.size ?? 1)}px`,
                ...(l.color ? { color: l.color } : {}),
              }}
            >
              {l.text}
            </span>
          </div>
        )
      })}

      {s.watermark !== 'none' ? (
        <span className="pv-mark" aria-label="Logo">
          {s.watermark === 'own' && s.logoAssetId ? (
            <img src={assetUrl(s.logoAssetId)} alt="" />
          ) : (
            <b>Lumina</b>
          )}
        </span>
      ) : null}
    </div>
  )
}

/* ---------------------------------------------------------------------------------- tabs */

function Group({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="pv-group">
      <span className="mg-group">{label}</span>
      {children}
    </div>
  )
}

/** A slider that saves when it is let go, not on every step it passes. */
function Slider({
  label,
  value,
  min,
  max,
  step,
  show,
  onChange,
}: {
  label: string
  value: number
  min: number
  max: number
  step: number
  show: (v: number) => string
  onChange: (v: number) => void
}) {
  const [draft, setDraft] = useState<number | null>(null)
  const settle = () => {
    if (draft !== null) onChange(draft)
    setDraft(null)
  }
  return (
    <label className="pv-slider">
      <span>{label}</span>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={draft ?? value}
        onChange={(e) => setDraft(Number(e.target.value))}
        onPointerUp={settle}
        onKeyUp={settle}
      />
      <em>{show(draft ?? value)}</em>
    </label>
  )
}

function Toggle({
  label,
  on,
  onChange,
}: {
  label: string
  on: boolean
  onChange: (v: boolean) => void
}) {
  return (
    <button
      type="button"
      className={`pv-toggle${on ? ' on' : ''}`}
      role="switch"
      aria-checked={on}
      onClick={() => onChange(!on)}
    >
      <span>{label}</span>
      <i aria-hidden="true" />
    </button>
  )
}

function Chips<T extends string>({
  value,
  options,
  onChange,
}: {
  value: T
  options: readonly (readonly [T, string])[]
  onChange: (v: T) => void
}) {
  return (
    <div className="pv-chips" role="radiogroup">
      {options.map(([id, name]) => (
        <button
          key={id}
          type="button"
          role="radio"
          aria-checked={value === id}
          className={value === id ? 'on' : ''}
          onClick={() => onChange(id)}
        >
          {name}
        </button>
      ))}
    </div>
  )
}

function VoiceTab({ s, language }: { s: Studio; language: string }) {
  const voices = useVoices(language)
  const choose = useChooseVoice(s.projectId ?? '')
  const [picking, setPicking] = useState(false)
  const voice = voices.data?.find((v) => v.id === s.voiceId)
  const mix = s.dubAudio
  const set = (patch: Partial<typeof mix>) => s.setDubAudio({ ...mix, ...patch })
  const stale = s.voiceState === 'stale'
  return (
    <>
      <Group label="VOICE">
        <div className="pv-card">
          <span className="pv-av" aria-hidden="true" />
          <span>
            <b>{voice ? voice.name || voice.character : (s.voiceId ?? 'No voice')}</b>
            <small>
              {voice ? [voice.gender, voice.quality].filter(Boolean).join(' · ') : 'Narrator'}
            </small>
          </span>
          <button type="button" className="pv-go" onClick={() => setPicking((p) => !p)}>
            {picking ? 'Close' : 'Change'}
          </button>
        </div>
        {picking ? (
          <div className="pv-list">
            {(voices.data ?? [])
              .filter((v) => !v.unavailable)
              .map((v) => (
                <button
                  key={v.id}
                  type="button"
                  className={v.id === s.voiceId ? 'on' : ''}
                  disabled={choose.isPending}
                  onClick={() =>
                    choose.mutate(v.id, {
                      onSuccess: () => {
                        setPicking(false)
                        s.generateVoice()
                      },
                    })
                  }
                >
                  <b>{v.name || v.character}</b>
                  <small>{[v.gender, v.quality].filter(Boolean).join(' · ')}</small>
                </button>
              ))}
          </div>
        ) : null}
        <Slider
          label="Speed"
          value={mix.speed}
          min={0.5}
          max={2}
          step={0.05}
          show={(v) => `${v.toFixed(2)}×`}
          onChange={(v) => set({ speed: v })}
        />
        <Slider
          label="Volume"
          value={mix.voice_volume}
          min={0}
          max={2}
          step={0.05}
          show={(v) => `${Math.round(v * 100)}%`}
          onChange={(v) => set({ voice_volume: v })}
        />
        {stale || s.generatingVoice ? (
          <div className="pv-note">
            <span>
              {s.generatingVoice ? 'Speaking it again…' : 'The voice is behind these settings.'}
            </span>
            {!s.generatingVoice ? (
              <button type="button" className="btn primary sm" onClick={s.generateVoice}>
                Update the voice
              </button>
            ) : null}
          </div>
        ) : null}
        {s.voiceProblem ? <p className="mg-err">{s.voiceProblem}</p> : null}
        {choose.error ? <p className="mg-err">{messageOf(choose.error)}</p> : null}
      </Group>

      <Group label="MUSIC">
        {mix.music ? (
          <>
            <div className="pv-card">
              <span className="pv-ic" aria-hidden="true">
                ♪
              </span>
              <span>
                <b>{mix.music.name || 'Your music'}</b>
                <small>Under the voice, the whole video</small>
              </span>
              <button type="button" className="pv-go" onClick={() => set({ music: null })}>
                Remove
              </button>
            </div>
            <Slider
              label="Music"
              value={mix.music.volume ?? 0.3}
              min={0}
              max={1}
              step={0.05}
              show={(v) => `${Math.round(v * 100)}%`}
              onChange={(v) => set({ music: { ...mix.music!, volume: v } })}
            />
            <Toggle
              label="Quieter under the voice"
              on={mix.music.duck !== false}
              onChange={(v) => set({ music: { ...mix.music!, duck: v } })}
            />
          </>
        ) : (
          <label className="pv-drop">
            <IconPlus size={16} />
            <span>{s.addingMusic ? 'Adding…' : 'Add music'}</span>
            <small>An MP3 or M4A of yours — it loops, and dips while the voice speaks.</small>
            <input
              type="file"
              accept="audio/*"
              hidden
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f) void s.addMusic(f)
              }}
            />
          </label>
        )}
      </Group>
    </>
  )
}

const SWATCHES = ['#ffffff', '#ffd166', '#f2b65a', '#8b7bff', '#5fd3a0', '#ff5fd2']

function CaptionsTab({
  s,
  styles,
  fonts,
}: {
  s: Studio
  styles: TextStyleOut[]
  fonts: FontsOut | undefined
}) {
  return (
    <>
      <Group label="STYLE">
        <div className="pv-styles">
          {styles.slice(0, 8).map((st) => (
            <button
              key={st.id}
              type="button"
              className={s.captionStyle === st.id ? 'on' : ''}
              aria-pressed={s.captionStyle === st.id}
              onClick={() => s.setCaptionFormat({ style: st.id })}
            >
              <span style={{ ...cssObject(st.css), fontSize: '13px', lineHeight: 1.2 }}>
                {st.name}
              </span>
            </button>
          ))}
        </div>
      </Group>
      <Toggle
        label="Light up each word as it is said"
        on={s.captionKaraoke}
        onChange={s.setCaptionKaraoke}
      />
      <Group label="FONT">
        <Chips
          value={s.captionTypeface}
          options={(fonts?.typefaces ?? []).map((t) => [t.id, t.name] as const)}
          onChange={(id) => s.setCaptionTypeface(id)}
        />
      </Group>
      <Group label="COLOUR">
        <div className="pv-swatches">
          {SWATCHES.map((c) => (
            <button
              key={c}
              type="button"
              aria-label={c}
              className={(s.captionColor ?? '#ffffff') === c ? 'on' : ''}
              style={{ background: c }}
              onClick={() => s.setCaptionColor(c === '#ffffff' ? null : c)}
            />
          ))}
        </div>
      </Group>
      <Slider
        label="Size"
        value={s.captionScale}
        min={5 / 12}
        max={32 / 12}
        step={1 / 12}
        show={(v) => `${Math.round(v * 12)}`}
        onChange={s.setCaptionScale}
      />
      <Slider
        label="Height"
        value={s.captionBottom}
        min={0.02}
        max={0.85}
        step={0.01}
        show={(v) => `${Math.round(v * 100)}%`}
        onChange={s.setCaptionBottom}
      />
      <p className="mg-hint">Or drag the captions on the video, and pull a corner to resize.</p>
    </>
  )
}

const STICKERS = ['NEW', '★', '→', '♥', '!', 'SALE']

function TextTab({
  s,
  aspect,
  now,
  total,
  chosen,
  onChoose,
}: {
  s: Studio
  aspect: string
  now: number
  total: number
  chosen: string | null
  onChoose: (id: string) => void
}) {
  const add = (text: string, style: TextLayerIn['style'], y: number, length: number) => {
    const layer: TextLayerIn = {
      id: Math.random().toString(36).slice(2, 10),
      text,
      style,
      size: text.length <= 4 ? 1.4 : 1.6,
      start_ms: Math.round(now),
      end_ms: Math.min(total, Math.round(now) + length),
      at: { [aspect]: { x: 0.5, y } },
    }
    s.setTextLayers([...s.textLayers, layer])
    onChoose(layer.id)
  }
  const patch = (id: string, p: Partial<TextLayerIn>) =>
    s.setTextLayers(s.textLayers.map((l) => (l.id === id ? { ...l, ...p } : l)))
  return (
    <>
      <div className="pv-row">
        <button
          type="button"
          className="btn primary sm"
          onClick={() => add('Your title', 'title', 0.15, 4000)}
        >
          <IconPlus size={13} /> Text
        </button>
      </div>
      <Group label="ON THIS VIDEO">
        {s.textLayers.length ? (
          <div className="pv-items">
            {s.textLayers.map((l) => (
              <div key={l.id} className={`pv-item${chosen === l.id ? ' on' : ''}`}>
                <input
                  value={l.text ?? ''}
                  onFocus={() => onChoose(l.id)}
                  onChange={(e) => patch(l.id, { text: e.target.value })}
                  aria-label="Text"
                />
                <small>
                  {clock(l.start_ms ?? 0)}–{l.end_ms == null ? 'end' : clock(l.end_ms)}
                </small>
                <button
                  type="button"
                  aria-label="Remove"
                  onClick={() => s.setTextLayers(s.textLayers.filter((x) => x.id !== l.id))}
                >
                  ×
                </button>
              </div>
            ))}
          </div>
        ) : (
          <p className="mg-hint">Nothing on top yet. Add a title, a sticker, or your logo.</p>
        )}
      </Group>
      <Group label="STICKERS">
        <div className="pv-stickers">
          {STICKERS.map((t) => (
            <button key={t} type="button" onClick={() => add(t, 'tag', 0.3, 3000)}>
              {t}
            </button>
          ))}
        </div>
      </Group>
      <Group label="LOGO">
        <Chips
          value={s.watermark as 'lumina' | 'own' | 'none'}
          options={
            [
              ['lumina', 'Lumina'],
              ['own', 'My logo'],
              ['none', 'None'],
            ] as const
          }
          onChange={s.setWatermark}
        />
        {s.watermark === 'own' ? (
          <label className="pv-drop">
            <IconPlus size={16} />
            <span>{s.logoAssetId ? 'Replace my logo' : 'Add my logo'}</span>
            <small>A PNG with a clear background sits best.</small>
            <input
              type="file"
              accept="image/*"
              hidden
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f) void s.setLogo(f)
              }}
            />
          </label>
        ) : null}
      </Group>
      <p className="mg-hint">Drag text on the video to place it.</p>
    </>
  )
}

function TimingTab({
  s,
  motion,
  aspect,
}: {
  s: Studio
  motion: { camera?: string; transition?: string } | undefined
  aspect: string
}) {
  const setMotion = useSetMotion(s.projectId)
  const camera = (motion?.camera ?? 'push') as 'push' | 'still'
  const transition = (motion?.transition ?? 'cut') as 'cut' | 'fade'
  return (
    <>
      <Group label="INTO THE NEXT SCENE">
        <Chips
          value={transition}
          options={
            [
              ['cut', 'Cut'],
              ['fade', 'Fade'],
            ] as const
          }
          onChange={(t) => setMotion.mutate({ camera, transition: t })}
        />
      </Group>
      <Group label="CAMERA">
        <Chips
          value={camera}
          options={
            [
              ['push', 'Slow push'],
              ['still', 'Still'],
            ] as const
          }
          onChange={(c) => setMotion.mutate({ camera: c, transition })}
        />
      </Group>
      <Group label="SCENE LENGTH">
        <p className="mg-hint">
          Each scene lasts as long as its line is spoken. Change the voice&apos;s speed to make the
          whole video faster or slower.
        </p>
      </Group>
      <Group label="SHAPE">
        <p className="mg-hint">
          Made in{' '}
          {aspect === '16:9' ? 'YouTube 16:9' : aspect === '1:1' ? 'Square 1:1' : 'TikTok 9:16'}.
          Pick more shapes when you export.
        </p>
      </Group>
      {setMotion.error ? <p className="mg-err">{messageOf(setMotion.error)}</p> : null}
    </>
  )
}

/* ---------------------------------------------------------------------------------- timeline */

function Timeline({
  s,
  scenes,
  total,
  now,
  at,
  narration,
  onSeek,
}: {
  s: Studio
  scenes: Scene[]
  total: number
  now: number
  at: number
  narration: string | null
  onSeek: (ms: number) => void
}) {
  const peaks = usePeaks(narration, 700)
  const lanes = useRef<HTMLDivElement>(null)
  const every = total <= 40_000 ? 5_000 : total <= 120_000 ? 10_000 : 30_000
  const ticks = Array.from({ length: Math.floor(total / every) + 1 }, (_, i) => i * every)
  const pct = (ms: number) => `${(ms / Math.max(total, 1)) * 100}%`
  const music = s.dubAudio.music
  return (
    <section className="pv-tl" aria-label="Timeline">
      <div className="pv-names" aria-hidden="true">
        <span />
        <span>Video</span>
        <span>Captions</span>
        <span>Voice</span>
        <span>Music</span>
        <span>Text</span>
      </div>
      <div
        ref={lanes}
        className="pv-lanes"
        onPointerDown={(e) => {
          const r = lanes.current?.getBoundingClientRect()
          if (r) onSeek(((e.clientX - r.left) / r.width) * total)
        }}
      >
        <div className="pv-ruler">
          {ticks.map((t) => (
            <span key={t} style={{ left: pct(t) }}>
              {clock(t)}
            </span>
          ))}
        </div>
        <div className="pv-lane">
          {scenes.map((x, i) => (
            <span
              key={x.id}
              className={`pv-clip${i === at ? ' on' : ''}`}
              style={{
                flexGrow: x.durationMs,
                backgroundImage: x.stillUrl ? `url("${x.stillUrl}")` : undefined,
              }}
            />
          ))}
        </div>
        <div className="pv-lane">
          {scenes.map((x, i) => (
            <span
              key={x.id}
              className={`pv-capline${i === at ? ' on' : ''}`}
              style={{ flexGrow: x.durationMs }}
            >
              {x.caption || x.line}
            </span>
          ))}
        </div>
        <div className="pv-lane">
          {peaks ? (
            <svg
              className="pv-wave"
              viewBox="0 0 1000 26"
              preserveAspectRatio="none"
              aria-hidden="true"
            >
              <defs>
                <linearGradient id="pv-wave" gradientUnits="userSpaceOnUse" x1="0" x2="1000">
                  <stop offset="0" stopColor="#3ee6ff" />
                  <stop offset="0.5" stopColor="#8b7bff" />
                  <stop offset="1" stopColor="#ff5fd2" />
                </linearGradient>
              </defs>
              <g fill="url(#pv-wave)">
                {peaks.map((p, i) => {
                  const h = Math.max(0.6, p * 13)
                  return (
                    <rect
                      key={i}
                      x={(i / peaks.length) * 1000}
                      y={13 - h}
                      width={1.1}
                      height={h * 2}
                      rx={0.55}
                    />
                  )
                })}
              </g>
            </svg>
          ) : (
            <span className="pv-empty">{narration ? 'Reading the voice…' : 'No voice yet'}</span>
          )}
        </div>
        <div className="pv-lane">
          {music ? (
            <span className="pv-music">
              ♪ {music.name || 'Your music'} ·{' '}
              {music.duck !== false ? 'dips under the voice' : 'steady'}
            </span>
          ) : (
            <span className="pv-empty">No music</span>
          )}
        </div>
        <div className="pv-lane pv-texts">
          {s.textLayers.map((l) => (
            <span
              key={l.id}
              style={{
                left: pct(l.start_ms ?? 0),
                width: pct((l.end_ms ?? total) - (l.start_ms ?? 0)),
              }}
            >
              {l.text}
            </span>
          ))}
        </div>
        <span className="pv-head" style={{ left: pct(now) }} />
      </div>
    </section>
  )
}
