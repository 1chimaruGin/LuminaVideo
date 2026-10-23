/**
 * Finishing a generated video, inside the editor: the voice and music, the captions, the text
 * and logo on top, and how the scenes move and meet. The Edit screen's Video tab is made of
 * these, and its stage draws `Overlays` — the captions and text as they will burn in, dragged
 * into place on the picture.
 *
 * Every control changes what the export makes: captions and text are drawn by the renderer
 * from the same settings, the voice is rebuilt at its new pace, the music is mixed under it,
 * and the camera and transitions are read off the plan when the video is made.
 */
import { useEffect, useState, type ReactNode, type RefObject } from 'react'
import { useQueryClient } from '@tanstack/react-query'

import { assetUrl, currentToken } from '../../api/client'
import { messageOf, shortfallOf } from '../../api/errors'
import {
  keys,
  useChooseVoice,
  useMakeMusic,
  useSetMotion,
  useShowCaptions,
  useVoices,
} from '../../api/queries'
import type { FontsOut, TextLayerIn, TextStyleOut } from '@lumina/client'
import { wordTimings, type Scene } from '../data'
import type { Studio } from '../live'
import { IconPlus } from '../icons'
import { cssObject } from './Captions'
import markUrl from '../../assets/lumina-disc.png'

/** `0:07`. Seconds only — nothing here runs to an hour. */
export function clock(ms: number): string {
  const total = Math.max(0, Math.round(ms / 1000))
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}

/** The export's family stack for some words in a typeface, so the preview draws in its face. */
export function familyFor(
  fonts: FontsOut | undefined,
  text: string,
  typeface: string,
  fallback: string,
) {
  const langs = fonts?.languages ?? []
  const cp = [...text].map((c) => c.codePointAt(0) ?? 0)
  const code =
    langs.find((l) => l.ranges.some(([a, b]) => cp.some((x) => x >= a && x <= b)))?.code ?? fallback
  const stack = langs.find((l) => l.code === code)?.stacks[typeface]
  return stack ? stack.map((f) => `"${f}"`).join(', ') : undefined
}

/** One narration's loudness along its length, decoded once per track. */
const PEAKS = new Map<string, Promise<number[]>>()

export function usePeaks(url: string | null, n: number): number[] | null {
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

/* ---------------------------------------------------------------------------------- overlays */

type CapBox = { bottom: number; x: number; width: number; scale: number }

/**
 * The captions and the text layers over the picture, as they will burn in. The caption box
 * is dragged to move it and pulled at a corner to size it; a text layer is dragged to place
 * it. Each change is saved where the export reads it. `box` is the stage they sit in.
 */
export function Overlays({
  box,
  s,
  scene,
  sceneStart,
  now,
  aspect,
  styles,
  fonts,
  language,
  chosen,
  onChoose,
}: {
  box: RefObject<HTMLDivElement | null>
  s: Studio
  scene: Scene | undefined
  sceneStart: number
  now: number
  aspect: string
  styles: TextStyleOut[]
  fonts: FontsOut | undefined
  language: string
  chosen: string | null
  onChoose: (id: string) => void
}) {
  const [drag, setDrag] = useState<CapBox | null>(null)
  const cap: CapBox = drag ?? {
    bottom: s.captionBottom,
    x: s.captionX,
    width: s.captionWidth,
    scale: s.captionScale,
  }
  const caption = s.captionsShown ? scene?.caption || scene?.line || '' : ''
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
    <>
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
              : //: Each phrase in one box, as the export draws it (`captions.caption_html`): a
                //: line breaks at a space, never inside a Burmese word.
                caption.split(/( +)/).map((part, i) =>
                  part.trim() ? (
                    <span key={i} className="pv-phrase">
                      {part}
                    </span>
                  ) : (
                    part
                  ),
                )}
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
        //: As every export carries it, at the Identity kit's proportions of the frame: the
        //: orb and the word, or the creator's own logo — see `captions._brand`.
        <span
          className="pv-mark"
          aria-label="Logo"
          style={{
            right: short * 0.042,
            bottom: short * 0.042,
            gap: short * 0.022,
            fontSize: short * 0.037,
          }}
        >
          {s.watermark === 'own' && s.logoAssetId ? (
            <img
              className="own"
              src={assetUrl(s.logoAssetId)}
              alt=""
              style={{ height: short * 0.074, maxWidth: short * 0.237 }}
            />
          ) : (
            <>
              <img src={markUrl} alt="" style={{ width: short * 0.052, height: short * 0.052 }} />
              Lumina
            </>
          )}
        </span>
      ) : null}
    </>
  )
}

/* ---------------------------------------------------------------------------------- the Video tab */

type Part = 'voice' | 'captions' | 'text' | 'timing'

/** Everything that finishes the video, one part at a time. */
export function VideoPanel({
  s,
  aspect,
  language,
  styles,
  fonts,
  now,
  total,
  chosen,
  onChoose,
  motion,
}: {
  s: Studio
  aspect: string
  language: string
  styles: TextStyleOut[]
  fonts: FontsOut | undefined
  now: number
  total: number
  chosen: string | null
  onChoose: (id: string | null) => void
  motion: { camera?: string; transition?: string } | undefined
}) {
  const [part, setPart] = useState<Part>('voice')
  //: Touching a caption or a text on the picture opens its part.
  useEffect(() => {
    if (chosen === 'caption') setPart('captions')
    else if (chosen) setPart('text')
  }, [chosen])
  return (
    <div className="mg-video">
      <nav className="mg-subtabs" aria-label="Part">
        {(
          [
            ['voice', 'Voice & music'],
            ['captions', 'Captions'],
            ['text', 'Text & logo'],
            ['timing', 'Timing'],
          ] as const
        ).map(([id, name]) => (
          <button
            key={id}
            type="button"
            className={part === id ? 'on' : ''}
            aria-pressed={part === id}
            onClick={() => setPart(id)}
          >
            {name}
          </button>
        ))}
      </nav>
      <div className="pv-panel">
        {part === 'voice' ? (
          <VoiceTab s={s} language={language} />
        ) : part === 'captions' ? (
          <CaptionsTab s={s} styles={styles} fonts={fonts} />
        ) : part === 'text' ? (
          <TextTab
            s={s}
            aspect={aspect}
            now={now}
            total={total}
            chosen={chosen}
            onChoose={onChoose}
          />
        ) : (
          <TimingTab s={s} motion={motion} aspect={aspect} />
        )}
      </div>
    </div>
  )
}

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

export function VoiceTab({ s, language }: { s: Studio; language: string }) {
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
        <MadeMusic s={s} has={Boolean(mix.music)} current={mix.music?.asset_id ?? null} />
        {mix.music ? (
          <>
            <div className="pv-card">
              <span className="pv-ic" aria-hidden="true">
                ♪
              </span>
              <span>
                <b>{mix.music.name || 'Your music'}</b>
                <small>Under the voice, the whole video</small>
                <audio
                  className="pv-listen"
                  src={assetUrl(mix.music.asset_id)}
                  controls
                  preload="none"
                />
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
            <span>{s.addingMusic ? 'Adding…' : 'Or add your own'}</span>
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

export function CaptionsTab({
  s,
  styles,
  fonts,
}: {
  s: Studio
  styles: TextStyleOut[]
  fonts: FontsOut | undefined
}) {
  const show = useShowCaptions(s.projectId)
  const toggle = (
    <Toggle label="Subtitles on this video" on={s.captionsShown} onChange={(v) => show.mutate(v)} />
  )
  if (!s.captionsShown) {
    return (
      <>
        {toggle}
        <p className="mg-hint">
          No subtitles on this video. Turn them on to bring them back — the words are kept.
        </p>
      </>
    )
  }
  return (
    <>
      {toggle}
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
        label="Light up each word as it is said (off: words stay still)"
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

export function TextTab({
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

export function TimingTab({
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
          Pick more shapes when you post.
        </p>
      </Group>
      {setMotion.error ? <p className="mg-err">{messageOf(setMotion.error)}</p> : null}
    </>
  )
}

/**
 * Music made for this video by Lyria: one press, about twenty seconds, and it is under the
 * whole video. Shown above the creator's own track, which it replaces when pressed again.
 */
function MadeMusic({ s, has, current }: { s: Studio; has: boolean; current: string | null }) {
  const make = useMakeMusic(s.projectId)
  const [mood, setMood] = useState('')
  //: Making, until the plan's music is a different track from the one it was asked over.
  const [over, setOver] = useState<string | null | undefined>(undefined)
  const making = over !== undefined && current === over
  const qc = useQueryClient()
  useEffect(() => {
    if (over === undefined) return
    if (current !== over) {
      setOver(undefined)
      return
    }
    //: The music lands on the plan; nothing else is watching it change, so look every few
    //: seconds while it is being made.
    const look = setInterval(
      () => void qc.invalidateQueries({ queryKey: keys.plan(s.projectId ?? '') }),
      3_000,
    )
    const t = setTimeout(() => setOver(undefined), 150_000)
    return () => {
      clearInterval(look)
      clearTimeout(t)
    }
  }, [current, over, qc, s.projectId])
  const short = shortfallOf(make.error)
  return (
    <div className="pv-make">
      <input
        className="pv-mood"
        value={mood}
        maxLength={300}
        onChange={(e) => setMood(e.target.value)}
        placeholder="Mood, if you like — e.g. calm piano, or happy ukulele"
        aria-label="Music mood"
      />
      <button
        type="button"
        className="btn primary sm"
        disabled={making || make.isPending}
        onClick={() => make.mutate(mood, { onSuccess: () => setOver(current) })}
      >
        {making || make.isPending ? 'Making music…' : has ? 'New music · 6' : 'Make music · 6'}
      </button>
      <small>
        {making
          ? 'About 20 seconds. It plays under the whole video once it is here.'
          : 'Written for this video — it loops, and dips while the voice speaks.'}
      </small>
      {short ? (
        <small className="mg-err">{short.short_by} credits short.</small>
      ) : make.error ? (
        <small className="mg-err">{messageOf(make.error)}</small>
      ) : null}
    </div>
  )
}
