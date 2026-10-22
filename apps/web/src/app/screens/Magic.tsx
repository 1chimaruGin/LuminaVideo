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
import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'

import { assetUrl, currentToken } from '../../api/client'
import { messageOf, shortfallOf } from '../../api/errors'
import {
  useAddScene,
  useAnimate,
  useAnimatePrice,
  useIdeas,
  useMagic,
  useMagicPrice,
  usePlan,
  useRevert,
  useSettleMagic,
  useUpgrade,
  useUpload,
  useVoices,
} from '../../api/queries'
import type { IdeaOut, MagicIn } from '@lumina/client'
import type { Scene } from '../data'
import type { Studio } from '../live'
import { IconCheck, IconClose, IconPlus, IconSpark, IconType } from '../icons'

const PICS = '/generate'

type Change = MagicIn['effect'] | 'move'
type Look = NonNullable<MagicIn['look']>
/** What the panel beside the picture is showing. */
type Open = { change: Change; look?: Look | null } | { gap: number } | { more: true } | null

/** The bar under the picture, in the order creators reach for them. */
const TOOLS: Change[] = ['restyle', 'talk', 'dance', 'face_swap', 'move']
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
  const scene = scenes.find((x) => x.id === picked) ?? scenes[0]
  const at = scene ? scenes.indexOf(scene) : -1
  const ideas = useIdeas(s.projectId, scenes.length > 0)
  const aspect = (plan.data?.aspect ?? '9:16').replace(':', ' / ')
  const voices = useVoices(plan.data?.language ?? null)
  const chosenVoice = voices.data?.find((v) => v.id === s.voiceId)
  const voiceName = s.voiceId ? chosenVoice?.name || chosenVoice?.character || 'On' : null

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
    // The same change stays open on the next scene — unless that one has a change to decide on.
    const next = scenes.find((x) => x.id === id)
    setOpen((o) => (o && 'change' in o && !next?.beforeUrl ? { change: o.change } : null))
  }
  const deciding = Boolean(scene.beforeUrl) && !scene.busy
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
      <More s={s} scene={scene} n={at + 1} count={scenes.length} onClose={() => setOpen(null)} />
    ) : null

  const glow = scene.stillUrl ?? (scene.pictureIsClip ? null : scene.pictureUrl)
  const usable = (ideas.data ?? []).filter((idea) => {
    const x = scenes.find((y) => y.id === idea.scene_id)
    // Asked for once; a scene changed since is no longer waiting for this idea.
    return x && !x.busy && !x.beforeUrl && x.status !== 'final'
  })
  const doIdea = (idea: IdeaOut) => {
    setPicked(idea.scene_id)
    setOpen({ change: idea.effect, look: (idea.look as Look | null) ?? null })
  }
  const prev = scenes[at - 1]
  const next = scenes[at + 1]
  const stills = scenes.filter(
    (x) => !x.busy && x.status !== 'final' && x.loaded && !x.pictureIsClip,
  )
  const animatePrice = useAnimatePrice(s.projectId, stills.map((x) => x.id).join())
  const animate = useAnimate(s.projectId)
  const animateShort = shortfallOf(animate.error)

  return (
    <div className="mg">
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
          <Stage scene={scene} aspect={aspect} />
          <nav className="mg-bar" aria-label="Change this scene">
            {TOOLS.map((id) => {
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
            <i className="mg-sep" aria-hidden="true" />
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

        <aside className="mg-side" aria-label={panel ? 'This scene' : 'Ideas for this video'}>
          {panel ? (
            <>
              {usable.length ? (
                <button type="button" className="mg-ideas-row" onClick={() => setOpen(null)}>
                  <IconSpark size={16} />
                  <span>
                    {usable.length} {usable.length === 1 ? 'idea' : 'ideas'} for this video
                    <small>{usable.map((i) => i.title).join(' · ')}</small>
                  </span>
                  <b aria-hidden="true">›</b>
                </button>
              ) : null}
              {panel}
            </>
          ) : (
            <Ideas ideas={ideas.data ? usable : null} scenes={scenes} onDo={doIdea} />
          )}
        </aside>
      </div>

      <Timeline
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
        onPick={pick}
        onGap={(i) => setOpen({ gap: i })}
      />
    </div>
  )
}

/* ---------------------------------------------------------------------------------- stage */

function Stage({ scene, aspect }: { scene: Scene; aspect: string }) {
  const deciding = Boolean(scene.beforeUrl) && !scene.busy && !scene.failed
  const caption = scene.caption || scene.line
  return (
    <div className="mg-stage" style={{ aspectRatio: aspect }} data-busy={scene.busy || undefined}>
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
      {caption && !deciding ? <span className="mg-cap">{caption}</span> : null}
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
  onClose,
}: {
  s: Studio
  scene: Scene
  n: number
  count: number
  onClose: () => void
}) {
  const revert = useRevert(s.projectId)
  const [sure, setSure] = useState(false)
  return (
    <Card title={`Scene ${n}`} aside={secs(scene.durationMs)} onClose={onClose}>
      <div className="mg-menu">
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
          <small>Draw the picture again · free</small>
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

/* ---------------------------------------------------------------------------------- ideas */

function Ideas({
  ideas,
  scenes,
  onDo,
}: {
  ideas: IdeaOut[] | null
  scenes: Scene[]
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
        <p className="mg-hint">Nothing to suggest right now — every scene has its change.</p>
      )}
    </div>
  )
}

/* ---------------------------------------------------------------------------------- timeline */

/** Each narration's loudness, once per track: decoding a minute of audio is not free. */
const PEAKS = new Map<string, Promise<number[]>>()

/**
 * How loud the narration is along its length, `n` steps from 0 to 1 — read from the audio
 * itself, so the lane shows the voice as it really is: where each line starts, where it
 * stops, which words carry.
 */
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

/** The narration as fine mirrored lines, cyan to pink along the video. */
function Wave({ peaks, place }: { peaks: number[]; place: (fraction: number) => number }) {
  const H = 16
  const bars = peaks.map((p, i) => {
    const h = Math.max(0.6, p * H)
    return (
      <rect
        key={i}
        x={place(i / peaks.length) * 1000}
        y={H - h}
        width={1.1}
        height={h * 2}
        rx={0.55}
      />
    )
  })
  return (
    <svg
      className="mg-wave"
      viewBox={`0 0 1000 ${H * 2}`}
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
      <g fill="url(#mg-wave)">{bars}</g>
    </svg>
  )
}

function Timeline({
  scenes,
  selected,
  gap,
  voice,
  action,
  onPick,
  onGap,
}: {
  scenes: Scene[]
  selected: string
  gap: number | null
  voice: string | null
  action: ReactNode
  onPick: (id: string) => void
  onGap: (at: number) => void
}) {
  //: The one narration track the scenes share, when they share one.
  const tracks = new Set(scenes.map((x) => x.voAssetId))
  const only = tracks.size === 1 ? [...tracks][0] : null
  const peaks = usePeaks(voice && only ? assetUrl(only) : null, 700)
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
      <div className="mg-lanes">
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
              <em>{String(i + 1).padStart(2, '0')}</em>
              <small>{(x.durationMs / 1000).toFixed(1)}s</small>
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
        <div className="mg-lane caps">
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
        {peaks ? (
          <Wave
            peaks={peaks}
            // Along the narration, onto the timeline: past the room made for a new scene.
            place={(f) => {
              const spoken = total - (gap !== null ? NEW_MS : 0)
              const ms = f * spoken
              const opens =
                gap !== null && gap < scenes.length ? (starts[gap] ?? 0) - NEW_MS : Infinity
              return (ms + (gap !== null && ms >= opens ? NEW_MS : 0)) / total
            }}
          />
        ) : null}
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
