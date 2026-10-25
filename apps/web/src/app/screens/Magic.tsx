/**
 * The editor for a generated video — where a Generate draft lands once its scenes are drawn.
 *
 * One scene on the stage, lit by its own colours, the whole video on the timeline under it,
 * and every change that can be made to that scene on one glass bar beneath the picture:
 * restyle it, let it say its line, make it dance, put a face in it, or make it move. The column
 * on the right holds whichever change is open — its one button carries the price, so nothing
 * is spent before it is seen — and, when none is, the ideas for this video.
 *
 * A change is shown against the picture it replaced — a line to drag across the two — until
 * the creator keeps it or puts the old one back. "+" between two scenes puts a new one there,
 * from words or from a photo.
 */
import { Fragment, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'

import { assetUrl } from '../../api/client'
import { messageOf, shortfallOf } from '../../api/errors'
import {
  useAddScene,
  useCastApply,
  useCastPrice,
  useEditLibraryItem,
  useFonts,
  useLibrary,
  useAnimate,
  useAnimatePrice,
  useIdeas,
  useMagic,
  useMagicPrice,
  usePlan,
  useRevert,
  useSettleMagic,
  useUpgrade,
  useTariff,
  useTextStyles,
  useUpload,
  useVoices,
} from '../../api/queries'
import type { CastOut, IdeaOut, LibraryItemOut, MagicIn, TextLayerIn } from '@lumina/client'
import { takePrice, type Scene } from '../data'
import { registerFonts } from '../fonts'
import type { Studio } from '../live'
import { IconCheck, IconClose, IconPlay, IconPlus, IconSpark, IconType } from '../icons'
import { Overlays, VideoPanel, clock as clockOf } from './Finish'
import { usePeaks } from '../peaks'

const PICS = '/generate'

type Change = MagicIn['effect'] | 'move'
type Look = NonNullable<MagicIn['look']>
/** What the panel beside the picture is showing. */
type Open = { change: Change; look?: Look | null } | { gap: number } | { more: true } | null

/** The bar under the picture, in the order creators reach for them. */
const TOOLS: Change[] = ['restyle', 'talk', 'dance', 'face_swap', 'move']
/** A story's bar: what a story needs. The trend tools stay a step away, under More. */
const STORY_TOOLS: Change[] = ['restyle', 'move']
const STORY_KINDS = new Set([
  'horror',
  'folk',
  'true',
  'motivation',
  'kids',
  'dhamma',
  'news',
  'explainer',
  'top5',
  'tutorial',
  'tips',
  'recipe',
  'promo',
  'script_video',
])
/** What each change's one button says — the verb, then its price. */
const VERB: Record<Change, string> = {
  restyle: 'Restyle',
  talk: 'Make it speak',
  dance: 'Make it dance',
  face_swap: 'Swap the face',
  move: 'Make it move',
}
/** Line drawings for the bar, on a 20-unit grid, drawn in the text colour. */
const GLYPH: Record<Change | 'more', ReactNode> = {
  restyle: (
    <>
      <path d="M10 2.5a7.5 7.5 0 1 0 0 15c1 0 1.5-.7 1.5-1.4 0-.9-.8-1.2-.8-2 0-.8.6-1.3 1.4-1.3H14a3.5 3.5 0 0 0 3.5-3.5C17.5 5.6 14.1 2.5 10 2.5z" />
      <circle cx="6.4" cy="9.2" r=".9" />
      <circle cx="8.8" cy="6.2" r=".9" />
      <circle cx="12.6" cy="6.6" r=".9" />
    </>
  ),
  talk: <path d="M3 10h.5M6 7.5v5M9 4.5v11M12 7v6M15 8.5v3M17.5 10h-.5" />,
  dance: (
    <>
      <circle cx="11.5" cy="3.6" r="1.5" />
      <path d="M7.5 18l2.7-5 2.6 2.1.9 3.4M10.2 13l.6-4.6 3.3 2 2.2-2M10.8 8.4L7.4 7 5 9.2" />
    </>
  ),
  face_swap: (
    <>
      <circle cx="7.4" cy="10" r="4.6" />
      <path d="M12.6 5.4a4.6 4.6 0 1 1 0 9.2M11.4 7.6a4.6 4.6 0 0 1 0 4.8" />
    </>
  ),
  move: (
    <>
      <rect x="2.8" y="4.6" width="14.4" height="10.8" rx="2.6" />
      <path d="M8.6 7.9l3.8 2.1-3.8 2.1z" />
    </>
  ),
  more: (
    <>
      <circle cx="5" cy="10" r=".9" />
      <circle cx="10" cy="10" r=".9" />
      <circle cx="15" cy="10" r=".9" />
    </>
  ),
}
function Glyph({ name, size = 20 }: { name: Change | 'more'; size?: number }) {
  return (
    <svg
      viewBox="0 0 20 20"
      width={size}
      height={size}
      fill="none"
      stroke="currentColor"
      strokeWidth={1.6}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {GLYPH[name]}
    </svg>
  )
}
const NAME: Record<Change, string> = {
  restyle: 'Restyle',
  talk: 'Lip sync',
  dance: 'Dance',
  face_swap: 'Face swap',
  move: 'Move',
}
const LOOKS: [Look, string, string][] = [
  ['anime', 'Anime', 'anime_inle'],
  ['manga', 'Manga', 'manga_bw'],
  ['old_film', 'Old film', 'old_family'],
  ['watercolour', 'Watercolour', 'watercolour'],
]
const LOOK_NAME: Record<string, string> = Object.fromEntries(LOOKS.map(([id, name]) => [id, name]))

/** The ways to fill a gap between two scenes. A photo can then be moved, made to talk or dance. */
const GAP: {
  id: 'words' | 'photo' | 'talk' | 'dance'
  name: string
  pic?: string
  pos?: string
}[] = [
  { id: 'words', name: 'From words' },
  { id: 'photo', name: 'Your photo', pic: 'man', pos: '50% 25%' },
  { id: 'talk', name: 'Presenter', pic: 'presenter', pos: '50% 18%' },
  { id: 'dance', name: 'Dance', pic: 'dance', pos: '50% 30%' },
]

/** `0:05`, as the timeline writes a moment. */
const clock = (ms: number) => {
  const s = Math.round(ms / 1000)
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}
const secs = (ms: number) => `${Math.max(1, Math.round(ms / 1000))} s`

/** What a pending change is called on the comparison: "Anime", "Lip sync". */
function changeName(magic: string | null): string {
  if (!magic) return ''
  const [kind, look] = magic.split(':')
  if (kind === 'restyle') return LOOK_NAME[look ?? ''] ?? 'Restyle'
  return NAME[kind as Change] ?? ''
}

export function MagicEditor({ s }: { s: Studio }) {
  const scenes = s.scenes
  const plan = usePlan(s.projectId)
  const [picked, setPicked] = useState<string | null>(null)
  const [open, setOpen] = useState<Open>(null)
  const [tab, setTab] = useState<'scene' | 'cast' | 'video' | 'ideas'>('ideas')
  //: A video drawn with a cast opens on it, once the plan says so.
  const castOnce = useRef(false)
  useEffect(() => {
    if (castOnce.current || !plan.data) return
    castOnce.current = true
    if (plan.data.cast?.length) setTab('cast')
  }, [plan.data])
  const scene = scenes.find((x) => x.id === picked) ?? scenes[0]
  const at = scene ? scenes.indexOf(scene) : -1
  const ideas = useIdeas(s.projectId, scenes.length > 0)
  const aspect = (plan.data?.aspect ?? '9:16').replace(':', ' / ')
  const voices = useVoices(plan.data?.language ?? null)
  const chosenVoice = voices.data?.find((v) => v.id === s.voiceId)
  const voiceName = s.voiceId ? chosenVoice?.name || chosenVoice?.character || s.voiceId : null
  const simple = Boolean(s.tool && STORY_KINDS.has(s.tool))
  const styles = useTextStyles()
  const fonts = useFonts()
  useEffect(() => {
    if (fonts.data) registerFonts(fonts.data)
  }, [fonts.data])

  /*
   * Playing the video: the narration is the clock when there is one, and the scene on the
   * stage is wherever it has got to; without one, a timer walks the scenes at their lengths.
   */
  const [now, setNow] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [chosen, setChosen] = useState<string | null>(null)
  const voiceEl = useRef<HTMLAudioElement>(null)
  const musicEl = useRef<HTMLAudioElement>(null)
  const stageRef = useRef<HTMLDivElement>(null)
  const narration = useMemo(() => {
    const ids = new Set(scenes.map((x) => x.voAssetId))
    const only = ids.size === 1 ? [...ids][0] : null
    return only ? assetUrl(only) : null
  }, [scenes])
  const tune = s.dubAudio.music ? assetUrl(s.dubAudio.music.asset_id) : null
  const peaks = usePeaks(narration, 700)
  const starts = useMemo(() => {
    let t = 0
    return scenes.map((x) => {
      const begins = t
      t += x.durationMs
      return begins
    })
  }, [scenes])
  const total = scenes.reduce((n, x) => n + x.durationMs, 0)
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
  //: While it plays, the stage follows the voice from scene to scene.
  useEffect(() => {
    if (!playing) return
    let i = 0
    for (let k = 0; k < starts.length; k += 1) if (now >= (starts[k] ?? 0)) i = k
    const id = scenes[i]?.id
    if (id) setPicked(id)
  }, [now, playing, starts, scenes])
  const mix = s.dubAudio.music
  useEffect(() => {
    const m = musicEl.current
    if (!m || !mix) return
    m.volume = Math.min(1, (mix.volume ?? 0.3) * (mix.duck !== false ? 0.6 : 1))
    if (playing) {
      m.currentTime = (nowRef.current / 1000) % (m.duration || Infinity)
      void m.play().catch(() => undefined)
    } else m.pause()
  }, [playing, mix])
  const seek = (ms: number) => {
    const t = Math.max(0, Math.min(Math.max(total - 1, 0), ms))
    setNow(t)
    if (voiceEl.current) voiceEl.current.currentTime = t / 1000
    if (musicEl.current) musicEl.current.currentTime = (t / 1000) % (musicEl.current.duration || 1)
  }
  const toggle = () => {
    if (voiceEl.current) {
      if (voiceEl.current.paused) {
        voiceEl.current.currentTime = nowRef.current / 1000
        void voiceEl.current.play()
      } else voiceEl.current.pause()
      return
    }
    setPlaying((p) => !p)
  }

  // Escape closes the panel, as it closes every other one in the Studio.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(null)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  if (!scene) return null

  const pick = (id: string) => {
    setPicked(id)
    //: The video goes to that scene too, so playing from here plays it.
    const k = scenes.findIndex((x) => x.id === id)
    if (k >= 0 && !playing) seek(starts[k] ?? 0)
    // The same change stays open on the next scene — unless that one has a change to decide on.
    const next = scenes.find((x) => x.id === id)
    setOpen((o) => (o && 'change' in o && !next?.beforeUrl ? { change: o.change } : null))
  }
  const deciding = Boolean(scene.beforeUrl) && !scene.busy
  //: The changes under the picture: a story's few, everything for the rest — and none for an
  //: explainer's shot, which is already real footage.
  const dock: Change[] =
    scene.pictureIsClip && s.tool === 'explainer' ? [] : simple ? STORY_TOOLS : TOOLS
  const panel =
    deciding && !(open && ('gap' in open || 'change' in open)) ? (
      <Decide key={`d-${scene.id}`} s={s} scene={scene} n={at + 1} onRetry={(c) => setOpen(c)} />
    ) : open && 'change' in open ? (
      <ChangePanel
        key={`${scene.id}-${open.change}-${open.look ?? ''}`}
        s={s}
        scene={scene}
        n={at + 1}
        change={open.change}
        look={open.look ?? null}
        onClose={() => setOpen(null)}
      />
    ) : open && 'gap' in open ? (
      <GapPanel
        key={`g-${open.gap}`}
        s={s}
        at={open.gap}
        planId={plan.data?.id ?? null}
        before={scenes[open.gap - 1] ?? null}
        after={scenes[open.gap] ?? null}
        startMs={scenes.slice(0, open.gap).reduce((t, x) => t + x.durationMs, 0)}
        onAdded={(id, next) => {
          setPicked(id)
          setOpen(next ? { change: next } : null)
        }}
        onClose={() => setOpen(null)}
      />
    ) : open && 'more' in open ? (
      <More
        s={s}
        scene={scene}
        n={at + 1}
        count={scenes.length}
        extra={simple ? TOOLS.filter((t) => !STORY_TOOLS.includes(t)) : []}
        onChange={(c) => setOpen({ change: c })}
        onClose={() => setOpen(null)}
      />
    ) : null

  const glow = scene.stillUrl ?? (scene.pictureIsClip ? null : scene.pictureUrl)
  const usable = (ideas.data ?? []).filter((idea) => {
    const x = scenes.find((y) => y.id === idea.scene_id)
    // Asked for once; a scene changed since is no longer waiting for this idea. A scene that is
    // already real moving footage has nothing to animate or redraw.
    return x && !x.busy && !x.beforeUrl && x.status !== 'final' && !x.pictureIsClip
  })
  const doIdea = (idea: IdeaOut) => {
    setPicked(idea.scene_id)
    setOpen({ change: idea.effect, look: (idea.look as Look | null) ?? null })
  }
  const prev = scenes[at - 1]
  const next = scenes[at + 1]
  //: Who from the library is in this video, and in this scene.
  const cast = plan.data?.cast ?? []
  const inScene = cast.filter((c) => c.scene_ids?.includes(scene.id))
  //: An open change always shows; otherwise the tab the creator chose.
  const shown = panel ? 'scene' : tab
  const stills = scenes.filter(
    (x) => !x.busy && x.status !== 'final' && x.loaded && !x.pictureIsClip,
  )
  const animatePrice = useAnimatePrice(s.projectId, stills.map((x) => x.id).join())
  const animate = useAnimate(s.projectId)
  const animateShort = shortfallOf(animate.error)

  return (
    <div className="mg">
      {narration ? (
        <audio
          ref={voiceEl}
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
      {tune ? <audio ref={musicEl} src={tune} preload="auto" loop /> : null}
      <div className="mg-main">
        <section className="mg-work" aria-label={`Scene ${at + 1}`}>
          {/* The scene's own colours, blurred, light the room it sits in. */}
          {glow ? (
            <div className="mg-glow" aria-hidden="true">
              <img src={glow} alt="" />
            </div>
          ) : null}
          {s.shortfall ? (
            <p className="mg-short" role="status">
              <span>
                {s.shortfall.short_by} credits short — you have {s.shortfall.available}.
              </span>
              <button
                type="button"
                className="btn sm"
                onClick={() => {
                  s.clearShortfall()
                  s.go('credits')
                }}
              >
                Get credits
              </button>
            </p>
          ) : null}
          <div className="mg-meta">
            <button
              type="button"
              className="mg-play"
              onClick={toggle}
              aria-label={playing ? 'Pause' : 'Play'}
            >
              {playing ? (
                <svg viewBox="0 0 20 20" width="13" height="13" aria-hidden="true">
                  <rect x="5.5" y="4.5" width="3" height="11" rx="1" fill="currentColor" />
                  <rect x="11.5" y="4.5" width="3" height="11" rx="1" fill="currentColor" />
                </svg>
              ) : (
                <IconPlay size={13} />
              )}
            </button>
            <span className="mg-time">
              <b>{clockOf(now)}</b> / {clockOf(total)}
            </span>
            <i className="mg-sep sm" aria-hidden="true" />
            <button
              type="button"
              onClick={() => prev && pick(prev.id)}
              disabled={!prev}
              aria-label="Previous scene"
            >
              ‹
            </button>
            <span>
              <b>Scene {at + 1}</b> of {scenes.length} · {(scene.durationMs / 1000).toFixed(1)} s
            </span>
            <button
              type="button"
              onClick={() => next && pick(next.id)}
              disabled={!next}
              aria-label="Next scene"
            >
              ›
            </button>
          </div>
          <Stage
            scene={scene}
            aspect={aspect}
            cast={inScene}
            boxRef={stageRef}
            onBlank={() => setChosen(null)}
            overlay={
              <Overlays
                box={stageRef}
                s={s}
                scene={scene}
                sceneStart={starts[at] ?? 0}
                now={now}
                aspect={plan.data?.aspect ?? '9:16'}
                styles={styles.data ?? []}
                fonts={fonts.data}
                language={plan.data?.language ?? 'en'}
                chosen={chosen}
                onChoose={(id) => {
                  setChosen(id || null)
                  if (id) {
                    setOpen(null)
                    setTab('video')
                  }
                }}
              />
            }
          />
          <nav className="mg-bar" aria-label="Change this scene">
            {dock.map((id) => {
              const on = open && 'change' in open && open.change === id && !deciding
              return (
                <button
                  key={id}
                  type="button"
                  className={on ? 'on' : ''}
                  aria-pressed={Boolean(on)}
                  onClick={() => setOpen(on ? null : { change: id })}
                  disabled={deciding}
                >
                  <Glyph name={id} />
                  {NAME[id]}
                </button>
              )
            })}
            {dock.length ? <i className="mg-sep" aria-hidden="true" /> : null}
            <button
              type="button"
              className={open && 'more' in open ? 'on' : ''}
              onClick={() => setOpen(open && 'more' in open ? null : { more: true })}
              aria-label="More for this scene"
            >
              <Glyph name="more" />
              More
            </button>
          </nav>
        </section>

        <aside className="mg-side" aria-label="This video">
          <nav className="mg-tabs" aria-label="Show">
            {(
              [
                ['scene', 'Scene'],
                ['cast', 'Cast'],
                ['video', 'Video'],
                ['ideas', 'Ideas'],
              ] as const
            ).map(([id, name]) => (
              <button
                key={id}
                type="button"
                className={shown === id ? 'on' : ''}
                aria-pressed={shown === id}
                onClick={() => {
                  if (id !== 'scene') setOpen(null)
                  setTab(id)
                }}
              >
                {name}
                {id === 'ideas' && usable.length ? <i>{usable.length}</i> : null}
              </button>
            ))}
          </nav>
          {shown === 'scene' ? (
            (panel ?? <SceneNote s={s} scene={scene} n={at + 1} cast={inScene} />)
          ) : shown === 'cast' ? (
            <CastTab s={s} cast={cast} scenes={scenes} onPick={pick} />
          ) : shown === 'video' ? (
            <VideoPanel
              s={s}
              aspect={plan.data?.aspect ?? '9:16'}
              language={plan.data?.language ?? 'en'}
              styles={styles.data ?? []}
              fonts={fonts.data}
              now={now}
              total={total}
              chosen={chosen}
              onChoose={setChosen}
              motion={plan.data?.motion}
            />
          ) : (
            <Ideas
              ideas={ideas.data ? usable : null}
              scenes={scenes}
              allMoving={
                scenes.length > 0 && scenes.every((x) => x.status === 'final' || x.pictureIsClip)
              }
              onDo={doIdea}
            />
          )}
        </aside>
      </div>

      <Timeline
        cast={cast}
        scenes={scenes}
        selected={scene.id}
        gap={open && 'gap' in open ? open.gap : null}
        voice={voiceName}
        action={
          stills.length && animatePrice.data?.shots ? (
            <button
              type="button"
              className="mg-animate"
              disabled={animate.isPending}
              onClick={() => animate.mutate(undefined)}
              title={
                animateShort
                  ? `${animateShort.short_by} credits short`
                  : 'Every still scene becomes a moving clip'
              }
            >
              <Glyph name="move" size={16} />
              {animate.isPending
                ? 'Starting…'
                : animateShort
                  ? `${animateShort.short_by} credits short`
                  : `Animate all ${animatePrice.data.shots} · ${animatePrice.data.price} credits`}
            </button>
          ) : null
        }
        now={now}
        peaks={peaks}
        music={s.dubAudio.music?.name ?? null}
        texts={s.textLayers}
        capsOff={!s.captionsShown}
        onSeek={seek}
        onPick={pick}
        onGap={(i) => setOpen({ gap: i })}
      />
    </div>
  )
}

/* ---------------------------------------------------------------------------------- stage */

function Stage({
  scene,
  aspect,
  cast,
  boxRef,
  overlay,
  onBlank,
}: {
  scene: Scene
  aspect: string
  cast: CastOut[]
  boxRef: React.RefObject<HTMLDivElement | null>
  /** The captions and text as they will burn in, dragged into place — see `Overlays`. */
  overlay: ReactNode
  onBlank: () => void
}) {
  const deciding = Boolean(scene.beforeUrl) && !scene.busy && !scene.failed
  return (
    <div
      ref={boxRef}
      className="mg-stage"
      style={{ aspectRatio: aspect }}
      data-busy={scene.busy || undefined}
      onPointerDown={onBlank}
    >
      {cast.length && !deciding ? (
        <span className="mg-who">
          {cast.map((c) => (
            <span key={c.id}>
              <img src={assetUrl(c.face_asset_id)} alt="" />
              {c.name}
            </span>
          ))}
        </span>
      ) : null}
      {deciding && scene.beforeUrl ? (
        <Compare
          before={scene.beforeUrl}
          after={scene.pictureUrl}
          afterIsClip={scene.pictureIsClip}
          label={changeName(scene.magic)}
        />
      ) : scene.pictureUrl ? (
        <Picture url={scene.pictureUrl} clip={scene.pictureIsClip} />
      ) : null}
      {!deciding && !scene.busy ? overlay : null}
      {scene.busy ? (
        <span className="mg-busy" role="status">
          <i aria-hidden="true" />
          {scene.magic ? `${changeName(scene.magic)} — making it` : 'Making it'}
          <small>About a minute. Carry on with other scenes meanwhile.</small>
        </span>
      ) : null}
      {scene.failed && !scene.busy ? (
        <span className="mg-failed" role="status">
          Did not finish{scene.error ? ` — ${scene.error}` : ''}.
        </span>
      ) : null}
    </div>
  )
}

function Picture({ url, clip }: { url: string; clip: boolean }) {
  return clip ? (
    <video className="mg-media" src={url} autoPlay muted loop playsInline />
  ) : (
    <img className="mg-media" src={url} alt="" />
  )
}

/**
 * The change against what it replaced: the old picture on the left of a line, the new one on
 * the right, and the line follows the pointer while it is held.
 */
function Compare({
  before,
  after,
  afterIsClip,
  label,
}: {
  before: string
  after: string | null
  afterIsClip: boolean
  label: string
}) {
  const [split, setSplit] = useState(50)
  const box = useRef<HTMLDivElement>(null)
  const follow = (x: number) => {
    const r = box.current?.getBoundingClientRect()
    if (r) setSplit(Math.min(100, Math.max(0, ((x - r.left) / r.width) * 100)))
  }
  return (
    <div
      ref={box}
      className="mg-compare"
      onPointerDown={(e) => {
        e.currentTarget.setPointerCapture(e.pointerId)
        follow(e.clientX)
      }}
      onPointerMove={(e) => {
        if (e.currentTarget.hasPointerCapture(e.pointerId)) follow(e.clientX)
      }}
    >
      {after ? <Picture url={after} clip={afterIsClip} /> : null}
      <img
        className="mg-media"
        src={before}
        alt=""
        style={{ clipPath: `inset(0 ${100 - split}% 0 0)` }}
      />
      <span className="mg-tag left">Before</span>
      <span className="mg-tag right">After{label ? ` · ${label}` : ''}</span>
      <span className="mg-line" style={{ left: `${split}%` }} aria-hidden="true">
        <i>‹ ›</i>
      </span>
      <input
        className="sr-only"
        type="range"
        min={0}
        max={100}
        value={Math.round(split)}
        onChange={(e) => setSplit(Number(e.target.value))}
        aria-label="Compare before and after"
      />
    </div>
  )
}

/* ---------------------------------------------------------------------------------- panels */

function Card({
  title,
  aside,
  onClose,
  children,
}: {
  title: string
  aside?: ReactNode
  onClose?: () => void
  children: ReactNode
}) {
  return (
    <section className="mg-card" aria-label={title}>
      <div className="mg-card-head">
        <b>{title}</b>
        {aside ? <small>{aside}</small> : null}
        {onClose ? (
          <button type="button" className="mg-x" onClick={onClose} aria-label="Close">
            <IconClose size={14} />
          </button>
        ) : null}
      </div>
      {children}
    </section>
  )
}

/** A short-of-credits refusal as a sentence and the way to more; anything else as a line. */
function Refused({ s, error }: { s: Studio; error: unknown }) {
  if (!error) return null
  const short = shortfallOf(error)
  return short ? (
    <p className="mg-err">
      {short.short_by} credits short.{' '}
      <button type="button" className="mg-link" onClick={() => s.go('credits')}>
        Get credits
      </button>
    </p>
  ) : (
    <p className="mg-err">{messageOf(error, 'That did not work. Try again.')}</p>
  )
}

type Picked = { id: string; url: string; ms?: number }

/** One file of the creator's: a photo or a video, uploaded as soon as it is chosen. */
function Slot({
  kind,
  label,
  hint,
  value,
  onPick,
}: {
  kind: 'image' | 'video'
  label: string
  hint: string
  value: Picked | null
  onPick: (p: Picked) => void
}) {
  const upload = useUpload()
  const add = async (file: File | undefined) => {
    if (!file) return
    const url = URL.createObjectURL(file)
    try {
      const out = await upload.mutateAsync(file)
      onPick({ id: out.asset_id, url, ms: out.duration_ms ?? 0 })
    } catch {
      URL.revokeObjectURL(url)
    }
  }
  return (
    <label className={`mg-slot${value ? ' has' : ''}`}>
      {value ? (
        kind === 'video' ? (
          <video src={value.url} muted playsInline />
        ) : (
          <img src={value.url} alt="" />
        )
      ) : (
        <i aria-hidden="true">
          <IconPlus size={16} />
        </i>
      )}
      <span>
        <b>{upload.isPending ? 'Adding…' : value ? 'Replace' : label}</b>
        <small>{upload.error ? messageOf(upload.error) : hint}</small>
      </span>
      <input
        type="file"
        accept={kind === 'video' ? 'video/*' : 'image/*'}
        hidden
        onChange={(e) => void add(e.target.files?.[0])}
      />
    </label>
  )
}

function Consent({ on, set }: { on: boolean; set: (v: boolean) => void }) {
  return (
    <label className="mg-consent">
      <input type="checkbox" checked={on} onChange={(e) => set(e.target.checked)} />
      <span>The faces are mine, or I have permission from the people in them.</span>
    </label>
  )
}

function LookTiles({ look, onLook }: { look: Look; onLook: (l: Look) => void }) {
  return (
    <div className="mg-looks" role="radiogroup" aria-label="Look">
      {LOOKS.map(([id, name, pic]) => (
        <button
          key={id}
          type="button"
          role="radio"
          aria-checked={look === id}
          className="mg-look"
          onClick={() => onLook(id)}
        >
          <img src={`${PICS}/${pic}.jpg`} alt="" />
          {look === id ? (
            <em aria-hidden="true">
              <IconCheck size={12} />
            </em>
          ) : null}
          <span>{name}</span>
        </button>
      ))}
    </div>
  )
}

function ChangePanel({
  s,
  scene,
  n,
  change,
  look: preset,
  onClose,
}: {
  s: Studio
  scene: Scene
  n: number
  change: Change
  look: Look | null
  onClose: () => void
}) {
  const magic = useMagic(s.projectId)
  const upgrade = useUpgrade(s.projectId)
  const [look, setLook] = useState<Look>(preset ?? 'anime')
  const [face, setFace] = useState<Picked | null>(null)
  const [moves, setMoves] = useState<Picked | null>(null)
  const [consent, setConsent] = useState(false)
  const price = useMagicPrice(scene.id, change, moves?.id ?? null, scene.line)
  const plan = usePlan(s.projectId)
  const voices = useVoices(plan.data?.language ?? 'my')
  const voice = voices.data?.find((v) => v.id === s.voiceId)
  const moving = scene.status === 'final'
  const pending = magic.isPending || upgrade.isPending

  const missing = scene.busy
    ? 'This scene is being made'
    : !scene.stillUrl
      ? 'This scene has no picture yet'
      : (change === 'restyle' || change === 'face_swap') && moving
        ? 'This scene moves now'
        : change === 'move' && moving
          ? 'Already moving'
          : change === 'face_swap' && !face
            ? 'Add a photo of the face'
            : change === 'dance' && !moves
              ? 'Add a dance video'
              : change === 'talk' && !scene.line.trim()
                ? 'Write what they say'
                : change === 'talk' && !s.voiceId
                  ? 'Pick a voice for this video first'
                  : change !== 'restyle' && change !== 'move' && !consent
                    ? 'Confirm the faces are yours'
                    : null

  const apply = () => {
    if (change === 'move') {
      upgrade.mutate({ sceneId: scene.id, tier: 'mid_video' }, { onSuccess: onClose })
      return
    }
    magic.mutate(
      {
        sceneId: scene.id,
        body: {
          effect: change,
          look: change === 'restyle' ? look : null,
          face_asset_id: face?.id ?? null,
          video_asset_id: moves?.id ?? null,
          consent,
        },
      },
      // Out of the way while it is made; the comparison takes its place when it lands.
      { onSuccess: onClose },
    )
  }

  return (
    <Card title={NAME[change]} aside={`Scene ${n} · ${secs(scene.durationMs)}`} onClose={onClose}>
      {change === 'restyle' ? (
        <>
          <p className="mg-hint">
            The same scene, drawn another way. You compare both before you keep it.
          </p>
          <LookTiles look={look} onLook={setLook} />
        </>
      ) : change === 'talk' ? (
        <>
          <textarea
            className="mg-words"
            rows={3}
            value={scene.line}
            onChange={(e) => s.setLine(scene.id, e.target.value)}
            aria-label="What they say"
          />
          <p className="mg-voice">
            <i aria-hidden="true" />
            {voice
              ? voice.name || voice.character
              : s.voiceId
                ? 'The video’s voice'
                : 'No voice chosen'}
          </p>
          <Consent on={consent} set={setConsent} />
        </>
      ) : change === 'dance' ? (
        <>
          <Slot
            kind="video"
            label="A dance video"
            hint="The moves to copy, up to 10 s"
            value={moves}
            onPick={setMoves}
          />
          <Consent on={consent} set={setConsent} />
        </>
      ) : change === 'face_swap' ? (
        <>
          <Slot
            kind="image"
            label="A photo of the face"
            hint="One person, facing the camera"
            value={face}
            onPick={setFace}
          />
          <Consent on={consent} set={setConsent} />
        </>
      ) : (
        <p className="mg-hint">The picture becomes a moving clip, made at full quality.</p>
      )}

      <div className="mg-foot">
        <Refused s={s} error={magic.error ?? upgrade.error} />
        <button
          type="button"
          className="btn primary mg-apply"
          onClick={apply}
          disabled={Boolean(missing) || pending || price.data === undefined}
          title={missing ?? undefined}
        >
          {pending ? (
            'Starting…'
          ) : missing && missing !== 'Confirm the faces are yours' ? (
            missing
          ) : (
            <>
              {VERB[change]}
              {price.data ? <span className="mg-price">· {price.data.price} credits</span> : null}
            </>
          )}
        </button>
        <p className="mg-note">Nothing is spent until you press it.</p>
      </div>
    </Card>
  )
}

/** A change has landed: keep it, try again, or put the picture from before it back. */
function Decide({
  s,
  scene,
  n,
  onRetry,
}: {
  s: Studio
  scene: Scene
  n: number
  onRetry: (open: Open) => void
}) {
  const settle = useSettleMagic(s.projectId)
  const magic = useMagic(s.projectId)
  const [kind, was] = (scene.magic ?? '').split(':') as [Change, Look | undefined]
  const [look, setLook] = useState<Look>(was ?? 'anime')
  const price = useMagicPrice(scene.id, kind === 'restyle' ? 'restyle' : null, null, '')
  const busy = settle.isPending || magic.isPending || scene.busy

  return (
    <Card
      title={NAME[kind] ?? 'Change'}
      aside={scene.failed ? `Scene ${n} · did not finish` : `Scene ${n} · ready`}
    >
      {kind === 'restyle' ? <LookTiles look={look} onLook={setLook} /> : null}
      <p className="mg-hint">
        {scene.failed
          ? 'Nothing was changed. Try again, or keep the picture as it was.'
          : 'Drag the line on the video to compare.'}
      </p>
      <div className="mg-foot">
        <Refused s={s} error={settle.error ?? magic.error} />
        <div className="mg-two">
          <button
            type="button"
            className="btn primary"
            disabled={busy || scene.failed}
            onClick={() => settle.mutate({ sceneId: scene.id, keep: true })}
          >
            Keep
          </button>
          <button
            type="button"
            className="btn"
            disabled={busy}
            onClick={() =>
              kind === 'restyle'
                ? magic.mutate({ sceneId: scene.id, body: { effect: 'restyle', look } })
                : onRetry({ change: kind })
            }
          >
            {kind === 'restyle' && price.data ? `Try again · ${price.data.price}` : 'Try again'}
          </button>
        </div>
        <button
          type="button"
          className="mg-link quiet"
          disabled={busy}
          onClick={() => settle.mutate({ sceneId: scene.id, keep: false })}
          title="What the change cost is not returned"
        >
          Put the old one back
        </button>
      </div>
    </Card>
  )
}

/** A new scene between two others: from words, or from a photo that can then move or talk. */
function GapPanel({
  s,
  at,
  planId,
  before,
  after,
  startMs,
  onAdded,
  onClose,
}: {
  s: Studio
  at: number
  planId: string | null
  before: Scene | null
  after: Scene | null
  startMs: number
  onAdded: (sceneId: string, next: Change | null) => void
  onClose: () => void
}) {
  const add = useAddScene(s.projectId)
  const [way, setWay] = useState<(typeof GAP)[number]['id']>('words')
  const [line, setLine] = useState('')
  const [photo, setPhoto] = useState<Picked | null>(null)
  const where = before ? `after scene ${at}` : after ? 'at the start' : 'at the end'
  const needsPhoto = way !== 'words'
  const missing =
    needsPhoto && !photo ? 'Add a photo' : !needsPhoto && !line.trim() ? 'Write a line' : null

  const go = () => {
    if (!planId) return
    add.mutate(
      {
        planId,
        index: at,
        script_line: line.trim(),
        picture_asset_id: photo?.id ?? null,
      },
      {
        onSuccess: (made) => {
          const scene = made as { id: string }
          // A line with no picture yet is drawn now, free — as every draft scene was.
          if (!needsPhoto) s.regen(scene.id)
          onAdded(scene.id, way === 'talk' ? 'talk' : way === 'dance' ? 'dance' : null)
        },
      },
    )
  }

  return (
    <Card title={`New · ${clock(startMs)}`} aside={where} onClose={onClose}>
      <div className="mg-ways" role="radiogroup" aria-label="Make it from">
        {GAP.map((g) => (
          <button
            key={g.id}
            type="button"
            role="radio"
            aria-checked={way === g.id}
            className="mg-way"
            onClick={() => setWay(g.id)}
          >
            <span className="mg-way-pic">
              {g.pic ? (
                <img src={`${PICS}/${g.pic}.jpg`} alt="" style={{ objectPosition: g.pos }} />
              ) : (
                <IconType size={18} />
              )}
            </span>
            {g.name}
          </button>
        ))}
      </div>
      {needsPhoto ? (
        <Slot
          kind="image"
          label={way === 'talk' ? 'The presenter' : 'A photo'}
          hint={
            way === 'photo' ? 'Shown as it is; Move brings it to life' : 'One person, clearly lit'
          }
          value={photo}
          onPick={setPhoto}
        />
      ) : null}
      <textarea
        className="mg-words"
        rows={2}
        value={line}
        onChange={(e) => setLine(e.target.value)}
        placeholder={way === 'talk' ? 'What they say' : 'What is said here'}
        aria-label="The line"
      />
      <div className="mg-foot">
        <Refused s={s} error={add.error} />
        <button
          type="button"
          className="btn primary mg-apply"
          disabled={Boolean(missing) || add.isPending || !planId}
          onClick={go}
        >
          {add.isPending
            ? 'Adding…'
            : (missing ??
              (way === 'words'
                ? 'Add · drawn free'
                : way === 'photo'
                  ? 'Add'
                  : 'Add, then set up'))}
        </button>
      </div>
    </Card>
  )
}

function More({
  s,
  scene,
  n,
  count,
  extra,
  onChange,
  onClose,
}: {
  s: Studio
  scene: Scene
  n: number
  count: number
  /** Changes kept off a story's bar, offered here. */
  extra: Change[]
  onChange: (c: Change) => void
  onClose: () => void
}) {
  const revert = useRevert(s.projectId)
  const tariff = useTariff()
  const [sure, setSure] = useState(false)
  return (
    <Card title={`Scene ${n}`} aside={secs(scene.durationMs)} onClose={onClose}>
      <div className="mg-menu">
        {extra.map((c) => (
          <button key={c} type="button" disabled={scene.busy} onClick={() => onChange(c)}>
            <b>{NAME[c]}</b>
            <small>
              {c === 'talk'
                ? 'The person in it says the line, lips in sync'
                : c === 'dance'
                  ? 'The picture copies the moves of a dance video'
                  : 'Your face, or a friend’s, in this scene'}
            </small>
          </button>
        ))}
        {scene.status === 'final' && scene.stillUrl ? (
          <button
            type="button"
            disabled={scene.busy || revert.isPending}
            onClick={() =>
              sure ? revert.mutate({ sceneId: scene.id }, { onSuccess: onClose }) : setSure(true)
            }
          >
            <b>{sure ? 'Drop the clip?' : 'Back to the picture'}</b>
            <small>
              {sure
                ? 'Press again. What the clip cost is not returned.'
                : 'Its still again, to restyle or swap a face'}
            </small>
          </button>
        ) : null}
        <button
          type="button"
          disabled={scene.busy}
          onClick={() => {
            s.regen(scene.id)
            onClose()
          }}
        >
          <b>New take</b>
          <small>
            {scene.pictureIsClip ? 'Film the shot again' : 'Draw the picture again'} ·{' '}
            {takePrice(scene, tariff.data)} credits
          </small>
        </button>
        <button
          type="button"
          onClick={() => {
            s.setOpenScene(scene.id)
            s.go('scene')
          }}
        >
          <b>Words and picture</b>
          <small>Change what is said and what it shows</small>
        </button>
        <button
          type="button"
          disabled={count < 2}
          onClick={() => {
            s.removeScene(scene.id)
            onClose()
          }}
        >
          <b>Delete scene</b>
          <small>{count < 2 ? 'A video needs one scene' : 'Take it out of the video'}</small>
        </button>
      </div>
    </Card>
  )
}

/* ---------------------------------------------------------------------------------- scene */

/** The Scene tab with no change open: what this scene says (fixed here), who is in it, and
 *  a fresh drawing of it. */
function SceneNote({ s, scene, n, cast }: { s: Studio; scene: Scene; n: number; cast: CastOut[] }) {
  const tariff = useTariff()
  const [text, setText] = useState(scene.line)
  useEffect(() => setText(scene.line), [scene.line])
  return (
    <div className="mg-note">
      <h2>Scene {n}</h2>
      <textarea
        className="mg-said"
        rows={3}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onBlur={() => {
          if (text.trim() && text !== scene.line) s.setLine(scene.id, text.trim())
        }}
        aria-label="What is said"
      />
      {cast.length ? (
        <div className="mg-in">
          {cast.map((c) => (
            <span key={c.id}>
              <img src={assetUrl(c.face_asset_id)} alt="" />
              {c.name}
            </span>
          ))}
        </div>
      ) : null}
      {scene.pictureIsClip ? null : (
        <button
          type="button"
          className="btn mg-apply"
          disabled={scene.busy || scene.status === 'final'}
          onClick={() => s.regen(scene.id)}
          title={scene.status === 'final' ? 'This scene moves now' : 'Draw this picture again'}
        >
          {scene.busy ? 'Drawing…' : `New take · ${takePrice(scene, tariff.data)}`}
        </button>
      )}
      <p className="mg-hint">
        Pick a change under the picture — or "+" on the timeline for a new scene.
      </p>
    </div>
  )
}

/* ---------------------------------------------------------------------------------- cast */

/**
 * Who and where from the library is in this video, and in which scenes — kept the same in all
 * of them. A picture changed in the library since offers to redraw their scenes from it; a
 * photo can replace it here; and more of the library can be brought in.
 */
function CastTab({
  s,
  cast,
  scenes,
  onPick,
}: {
  s: Studio
  cast: CastOut[]
  scenes: Scene[]
  onPick: (id: string) => void
}) {
  const library = useLibrary()
  const [adding, setAdding] = useState(false)
  const items = library.data ?? []
  const people = cast.filter((c) => c.kind === 'person')
  const places = cast.filter((c) => c.kind === 'place')
  const others = items.filter((x) => x.state === 'ready' && !cast.some((c) => c.id === x.id))
  const group = (label: string, list: CastOut[]) =>
    list.length ? (
      <>
        <span className="mg-group">{label}</span>
        {list.map((c) => (
          <Member
            key={c.id}
            s={s}
            member={c}
            item={items.find((x) => x.id === c.id) ?? null}
            scenes={scenes}
            onPick={onPick}
          />
        ))}
      </>
    ) : null
  return (
    <div className="mg-cast">
      <div className="mg-cast-head">
        <h2>Cast &amp; places</h2>
        <small>Same in every scene</small>
      </div>
      {cast.length ? (
        <>
          {group('PEOPLE', people)}
          {group('PLACES', places)}
        </>
      ) : (
        <p className="mg-hint">
          Nobody is kept the same across this video yet. Add someone from your library, and the
          scenes they are in are drawn from their picture.
        </p>
      )}
      {adding ? (
        <div className="mg-add-list">
          {others.length ? (
            others.map((x) => <Joiner key={x.id} s={s} item={x} onDone={() => setAdding(false)} />)
          ) : (
            <p className="mg-hint">
              {items.length
                ? 'Everyone in your library is in this video already.'
                : 'Your library is empty.'}{' '}
              <a href="#/generate?lib=person">Make a new character</a> and come back to add them.
            </p>
          )}
        </div>
      ) : (
        <button type="button" className="mg-add" onClick={() => setAdding(true)}>
          <IconPlus size={14} /> Add a person or a place
        </button>
      )}
    </div>
  )
}

function Member({
  s,
  member,
  item,
  scenes,
  onPick,
}: {
  s: Studio
  member: CastOut
  item: LibraryItemOut | null
  scenes: Scene[]
  onPick: (id: string) => void
}) {
  const upload = useUpload()
  const edit = useEditLibraryItem()
  const apply = useCastApply(s.projectId)
  const latest = item?.views[0] ?? null
  //: Their picture in the library is not the one these scenes were drawn from.
  const changed = Boolean(latest && latest !== member.face_asset_id && item?.state === 'ready')
  const price = useCastPrice(changed ? s.projectId : null, member.id, 'refresh', latest ?? '')
  const where = scenes
    .map((x, i) => (member.scene_ids?.includes(x.id) ? i : -1))
    .filter((i) => i >= 0)
  const usePhoto = async (file: File | undefined) => {
    if (!file) return
    try {
      const out = await upload.mutateAsync(file)
      edit.mutate({ id: member.id, body: { photo_asset_id: out.asset_id } })
    } catch {
      /* the reason shows under the card */
    }
  }
  return (
    <div className="mg-member">
      <span className={`mg-member-pic${member.kind === 'place' ? ' place' : ''}`}>
        <img src={assetUrl(latest ?? member.face_asset_id)} alt="" />
      </span>
      <span className="mg-member-text">
        <b>{member.name}</b>
        <small>
          {where.length ? 'Scenes ' : 'In no scene yet'}
          {where.map((i, k) => (
            <button key={i} type="button" onClick={() => onPick(scenes[i]!.id)}>
              {k ? ' · ' : ''}
              {i + 1}
            </button>
          ))}
        </small>
        <span className="mg-member-acts">
          <a href={`#/generate?lib=${member.id}`}>Redraw</a>
          <label>
            {upload.isPending || edit.isPending ? 'Adding…' : 'Use my photo'}
            <input
              type="file"
              accept="image/*"
              hidden
              onChange={(e) => void usePhoto(e.target.files?.[0])}
            />
          </label>
        </span>
      </span>
      {item?.state === 'drawing' ? (
        <p className="mg-member-note">Drawing their new picture…</p>
      ) : changed && price.data?.shots ? (
        <div className="mg-member-note">
          <span>
            New picture. Redraw their {price.data.shots}{' '}
            {price.data.shots === 1 ? 'scene' : 'scenes'} from it?
          </span>
          <button
            type="button"
            className="btn primary sm"
            disabled={apply.isPending}
            onClick={() => apply.mutate({ itemId: member.id, mode: 'refresh' })}
          >
            Redraw · {price.data.price}
          </button>
        </div>
      ) : null}
      <Refused s={s} error={apply.error ?? edit.error ?? upload.error} />
    </div>
  )
}

/** One of the library not yet in the video: tap to see which scenes it would join, and add. */
function Joiner({ s, item, onDone }: { s: Studio; item: LibraryItemOut; onDone: () => void }) {
  const [asked, setAsked] = useState(false)
  const apply = useCastApply(s.projectId)
  const price = useCastPrice(asked ? s.projectId : null, item.id, 'add', '')
  return (
    <div className="mg-joiner">
      <span className={`mg-member-pic sm${item.kind === 'place' ? ' place' : ''}`}>
        {item.views[0] ? <img src={assetUrl(item.views[0])} alt="" /> : null}
      </span>
      <b>{item.name}</b>
      {!asked ? (
        <button type="button" className="btn sm" onClick={() => setAsked(true)}>
          Add
        </button>
      ) : price.isLoading ? (
        <small>Finding their scenes…</small>
      ) : price.data ? (
        <button
          type="button"
          className="btn primary sm"
          disabled={apply.isPending}
          onClick={() => apply.mutate({ itemId: item.id, mode: 'add' }, { onSuccess: onDone })}
        >
          {price.data.shots
            ? `${price.data.shots} ${price.data.shots === 1 ? 'scene' : 'scenes'} · ${price.data.price}`
            : 'Add · in no scene'}
        </button>
      ) : null}
      <Refused s={s} error={apply.error ?? price.error} />
    </div>
  )
}

/* ---------------------------------------------------------------------------------- ideas */

function Ideas({
  ideas,
  scenes,
  allMoving,
  onDo,
}: {
  ideas: IdeaOut[] | null
  scenes: Scene[]
  allMoving: boolean
  onDo: (idea: IdeaOut) => void
}) {
  return (
    <div className="mg-ideas">
      <h2>
        <IconSpark size={15} /> Ideas for this video
      </h2>
      <p className="mg-hint">Pick a scene below, or start from one of these.</p>
      {ideas === null ? (
        <>
          <span className="mg-idea skel" />
          <span className="mg-idea skel" />
          <span className="mg-idea skel" />
        </>
      ) : ideas.length ? (
        ideas.map((idea) => {
          const scene = scenes.find((x) => x.id === idea.scene_id)
          return (
            <button
              key={`${idea.scene_id}-${idea.effect}`}
              type="button"
              className="mg-idea"
              onClick={() => onDo(idea)}
            >
              <span
                className="mg-idea-pic"
                style={
                  scene?.stillUrl ? { backgroundImage: `url("${scene.stillUrl}")` } : undefined
                }
              />
              <span className="mg-idea-text">
                <b>{idea.title}</b>
                <small>
                  Scene {scenes.indexOf(scene!) + 1} · {idea.price} credits
                </small>
              </span>
              <span className="mg-idea-go" aria-hidden="true">
                ›
              </span>
            </button>
          )
        })
      ) : (
        <p className="mg-hint">
          {allMoving
            ? 'Every scene already moves. Ideas come back when a scene has a picture to change.'
            : 'Nothing to suggest right now — every scene has its change.'}
        </p>
      )}
    </div>
  )
}

/* ---------------------------------------------------------------------------------- timeline */

function Timeline({
  cast,
  scenes,
  selected,
  gap,
  voice,
  action,
  now,
  peaks,
  music,
  texts,
  capsOff,
  onSeek,
  onPick,
  onGap,
}: {
  scenes: Scene[]
  selected: string
  gap: number | null
  voice: string | null
  action: ReactNode
  cast: CastOut[]
  now: number
  peaks: number[] | null
  music: string | null
  texts: TextLayerIn[]
  capsOff: boolean
  onSeek: (ms: number) => void
  onPick: (id: string) => void
  onGap: (at: number) => void
}) {
  const lanesRef = useRef<HTMLDivElement>(null)
  const NEW_MS = 3_000
  const total = scenes.reduce((t, x) => t + x.durationMs, 0) + (gap !== null ? NEW_MS : 0)
  //: Where each scene starts on the timeline, with room made for a new one being placed.
  const starts: number[] = []
  scenes.reduce((t, x, i) => {
    const at = t + (gap === i ? NEW_MS : 0)
    starts.push(at)
    return at + x.durationMs
  }, 0)
  const placeholder = (
    <span className="mg-new" style={{ flexGrow: NEW_MS }}>
      New
    </span>
  )
  const lane = (render: (x: Scene, i: number) => ReactNode) => (
    <>
      {scenes.map((x, i) => (
        <Fragment key={x.id}>
          {gap === i ? placeholder : null}
          {render(x, i)}
        </Fragment>
      ))}
      {gap === scenes.length ? placeholder : null}
    </>
  )

  return (
    <section className="mg-tl" aria-label="Timeline">
      <div className="mg-tl-top">
        <span className="mg-tc">{clock(total - (gap !== null ? NEW_MS : 0))}</span>
        <span className="mg-tl-end">
          <span>
            {scenes.length} scenes · {voice ? `Voice: ${voice}` : 'No voice yet'}
          </span>
          {action}
        </span>
      </div>
      <div
        ref={lanesRef}
        className="mg-lanes"
        onPointerDown={(e) => {
          //: Off a clip, the lanes are a scrubber.
          if ((e.target as HTMLElement).closest('button')) return
          const r = lanesRef.current?.getBoundingClientRect()
          if (r) onSeek(((e.clientX - r.left) / r.width) * total)
        }}
      >
        <div className="mg-lane video">
          {lane((x, i) => (
            <button
              type="button"
              className="mg-clip"
              style={{
                flexGrow: x.durationMs,
                backgroundImage: x.stillUrl ? `url("${x.stillUrl}")` : undefined,
              }}
              aria-pressed={x.id === selected}
              aria-label={`Scene ${i + 1}, ${secs(x.durationMs)}`}
              data-busy={x.busy || undefined}
              data-moves={x.status === 'final' || undefined}
              onClick={() => onPick(x.id)}
            >
              {!x.stillUrl && x.pictureIsClip && x.pictureUrl ? (
                //: A scene that is footage from the start has no still: a frame of it instead.
                <video
                  className="mg-clip-frame"
                  src={`${x.pictureUrl}#t=0.5`}
                  muted
                  preload="metadata"
                />
              ) : null}
              <em>{String(i + 1).padStart(2, '0')}</em>
              <small>{(x.durationMs / 1000).toFixed(1)}s</small>
              <span className="mg-faces">
                {cast
                  .filter((c) => c.scene_ids?.includes(x.id))
                  .map((c) => (
                    <img key={c.id} src={assetUrl(c.face_asset_id)} alt="" />
                  ))}
              </span>
            </button>
          ))}
          {/* The joins sit over the lane, so the clips line up with the lanes beneath them. */}
          {scenes.map((x, i) => (
            <Join
              key={x.id}
              at={i}
              // Before the room made for a new scene, when it is being made here.
              left={(((starts[i] ?? 0) - (gap === i ? NEW_MS : 0)) / total) * 100}
              onGap={onGap}
            />
          ))}
          <Join at={scenes.length} left={100} onGap={onGap} end />
        </div>
        <div
          className={`mg-lane caps${capsOff ? ' off' : ''}`}
          title={capsOff ? 'Subtitles off' : undefined}
        >
          {lane((x) => (
            <button
              type="button"
              className="mg-capline"
              style={{ flexGrow: x.durationMs }}
              aria-pressed={x.id === selected}
              onClick={() => onPick(x.id)}
            >
              {x.caption || x.line || '—'}
            </button>
          ))}
        </div>
        <div className="mg-lane voice">
          {peaks ? (
            <svg
              className="pv-wave"
              viewBox="0 0 1000 26"
              preserveAspectRatio="none"
              aria-hidden="true"
            >
              <defs>
                <linearGradient id="mg-wave" gradientUnits="userSpaceOnUse" x1="0" x2="1000">
                  <stop offset="0" stopColor="#3ee6ff" />
                  <stop offset="0.5" stopColor="#8b7bff" />
                  <stop offset="1" stopColor="#ff5fd2" />
                </linearGradient>
              </defs>
              <g fill="url(#mg-wave)">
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
            <span className="pv-empty">{voice ? 'Reading the voice…' : 'No voice yet'}</span>
          )}
        </div>
        <div className="mg-lane music">
          {music ? (
            <span className="pv-music">♪ {music} · dips under the voice</span>
          ) : (
            <span className="pv-empty">No music</span>
          )}
        </div>
        <div className="mg-lane pv-texts">
          {texts.map((l) => (
            <span
              key={l.id}
              style={{
                left: `${((l.start_ms ?? 0) / Math.max(total, 1)) * 100}%`,
                width: `${(((l.end_ms ?? total) - (l.start_ms ?? 0)) / Math.max(total, 1)) * 100}%`,
              }}
            >
              {l.text}
            </span>
          ))}
        </div>
        <span className="mg-head" style={{ left: `${(now / Math.max(total, 1)) * 100}%` }} />
      </div>
    </section>
  )
}

/** "+" on the join between two scenes — or after the last — for a new one there. */
function Join({
  at,
  left,
  onGap,
  end = false,
}: {
  at: number
  left: number
  onGap: (at: number) => void
  end?: boolean
}) {
  return (
    <span className={`mg-join${end ? ' end' : ''}`} style={{ left: `${left}%` }}>
      <button
        type="button"
        onClick={() => onGap(at)}
        aria-label={end ? 'Add a scene at the end' : `Add a scene before scene ${at + 1}`}
      >
        <IconPlus size={12} />
      </button>
    </span>
  )
}
