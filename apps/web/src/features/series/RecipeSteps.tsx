/**
 * The steps of an episode made like a sample (`research/ui/app` #make-monkey), after its facts:
 *
 *   Script      every line, in the show's language and as written, with what its picture shows
 *               and what will move in it
 *   Storyboard  a picture for every line, drawn from the cast's sheets and checked against its
 *               line; any of them drawn again with a change — nothing moves yet, so it is cheap
 *   Clips       every picture that moves, moved; any of them made again
 *   Watch       the video, in the show's language and each of its others
 */
import { useEffect, useState, type ReactNode } from 'react'

import type { EpisodeOut } from '@lumina/client'

import { assetUrl, downloadUrl } from '../../api/client'
import { messageOf, shortfallOf } from '../../api/errors'
import {
  useEditEpisode,
  useEpisodeStep,
  useMakeEpisode,
  useRecipeStep,
  useSeriesPrices,
  useVoices,
} from '../../api/queries'
import { VoicePick } from '../voice/voices'
import { isExplainer } from './ExplainerSteps'
import { languageName } from './told'

type Shot = {
  say: string
  /** Who says the line aloud: '' for the narrator, a character's id in a Story. */
  speaker?: string
  who: string[]
  picture: string
  motion: string
  moves?: boolean
  size?: string
  move?: string
}
type Outline = {
  people: { id: string; name: string; job: string }[]
  thing: string
  chain: string[]
  ending: string
  retell: string
}
type Review = {
  retell: string
  who: string
  lost: { shot: number; what: string }[]
  better?: { shot: number; what: string }[]
  ok: boolean
}
type Film = {
  title?: string
  shots?: Shot[]
  spoken?: string[]
  cast?: { id: string; description: string }[]
  outline?: Outline | null
  director?: Review | null
  /** Told in the creator's own words: the lines are theirs, the shots the director's. */
  own?: boolean
}
type Check = { ok?: boolean; why?: string; redrawn?: boolean }

const film = (e: EpisodeOut) => (e.film ?? {}) as Film
type Engine = 'standard' | 'premium' | 'ultra'
const plan = (e: EpisodeOut) =>
  (e.character ?? {}) as {
    engine?: Engine
    motion?: string
    seconds?: number
    also?: string[]
    roles?: { id: string; title: string }[]
  }

function Problem({ error }: { error: unknown }) {
  if (!error) return null
  const short = shortfallOf(error)
  return (
    <p className="tk-problem" role="alert">
      {short
        ? `This step needs ${short.needed} credits and you have ${short.available}.`
        : messageOf(error)}
    </p>
  )
}

function Foot({ cost, children }: { cost: string; children: ReactNode }) {
  return (
    <footer className="rc-foot">
      <span className="tk-cost">{cost}</span>
      <span className="sr-acts">{children}</span>
    </footer>
  )
}

/** Whether a shot stays a picture: none move, or only those the writer marked do. */
function stillShot(e: EpisodeOut, s: Shot): boolean {
  const m = plan(e).motion ?? 'all'
  return m === 'stills' || (m === 'some' && s.moves === false)
}

const SIZE: Record<string, string> = { wide: 'Wide', medium: 'Medium', close: 'Close-up' }
const MOVE: Record<string, string> = {
  still: 'camera still',
  push_in: 'pushes in',
  pull_out: 'pulls back',
  pan_left: 'pans left',
  pan_right: 'pans right',
  tilt_up: 'tilts up',
  tilt_down: 'tilts down',
}

/** The story before its lines, and what the director heard in them: read first, because a
 *  story a viewer cannot follow is not saved by its pictures. */
function Story({ f }: { f: Film }) {
  const o = f.outline
  const d = f.director
  if (f.own)
    return (
      <section className="rc-story">
        <div className="rc-outline">
          <span className="tk-l">Your script</span>
          <p>
            Every line is yours, word for word. The director planned a shot for each: who is in it,
            what moves and how the camera goes. Change any line before the storyboard.
          </p>
        </div>
      </section>
    )
  if (!o && !d) return null
  return (
    <section className="rc-story">
      {o ? (
        <div className="rc-outline">
          <span className="tk-l">The story</span>
          <p>{o.retell}</p>
          <ul className="rc-people">
            {o.people.map((x) => (
              <li key={x.id}>
                <b>{x.name}</b> {x.job}
              </li>
            ))}
          </ul>
          <ol className="rc-chain">
            {o.chain.map((x, k) => (
              <li key={k}>{x}</li>
            ))}
          </ol>
          <small>
            <b>Ends</b> {o.ending}
          </small>
        </div>
      ) : null}
      {d ? (
        <div className="rc-director" data-ok={d.ok || undefined}>
          <span className="tk-l">
            {d.ok ? 'The director followed it' : 'The director still has notes'}
          </span>
          <p>
            <b>Heard once, it’s:</b> {d.retell}
          </p>
          {d.lost.length ? (
            <ul>
              {d.lost.map((n, k) => (
                <li key={k}>
                  {n.shot ? <b>Line {n.shot}</b> : null} {n.what}
                </li>
              ))}
            </ul>
          ) : null}
          {d.better?.length ? (
            <>
              <small>Could be better</small>
              <ul className="rc-better">
                {d.better.map((n, k) => (
                  <li key={k}>
                    {n.shot ? <b>Line {n.shot}</b> : null} {n.what}
                  </li>
                ))}
              </ul>
            </>
          ) : null}
        </div>
      ) : null}
    </section>
  )
}

/** A Story's voices, by who speaks: changed here, before they are recorded. A character left
 *  without one gets one of their own when the voices are made. */
function Voices({ e }: { e: EpisodeOut }) {
  const voices = useVoices(e.language)
  const edit = useEditEpisode(e.id)
  const all = (voices.data ?? []).filter((v) => !v.unavailable)
  const p = (e.character ?? {}) as {
    roles?: { id: string; title: string }[]
    voices?: Record<string, string>
    story?: { narrator?: boolean }
  }
  const speaking = new Set((film(e).shots ?? []).map((s) => s.speaker ?? ''))
  const who: [string, string][] = [
    ...(speaking.has('') ? [['', 'Narrator'] as [string, string]] : []),
    ...(p.roles ?? [])
      .filter((r) => speaking.has(r.id))
      .map((r) => [r.id, r.title] as [string, string]),
  ]
  return (
    <div className="rc-voices">
      {who.map(([id, name]) => (
        <div key={id || 'narrator'} className="tk-f">
          <span className="tk-l">{name}</span>
          <VoicePick
            voices={all}
            value={id ? (p.voices?.[id] ?? null) : e.voice || null}
            language={e.language}
            onPick={(v) => edit.mutate({ voices: { [id]: v } })}
          />
          {id && !p.voices?.[id] ? <small>Chosen for them</small> : null}
        </div>
      ))}
      <Problem error={edit.error} />
    </div>
  )
}

export function RecipeScript({ e }: { e: EpisodeOut }) {
  const prices = useSeriesPrices()
  const step = useEpisodeStep(e.id)
  const draw = useRecipeStep(e.id)
  const edit = useEditEpisode(e.id)
  const f = film(e)
  const roles = Object.fromEntries((plan(e).roles ?? []).map((r) => [r.id, r.title]))
  //: A Story's characters talk: each line says who says it.
  const talks = (f.shots ?? []).some((s) => s.speaker)
  const cast = Object.fromEntries((f.cast ?? []).map((c) => [c.id, c.id]))
  //: The lines as they are said, in the show's language: the creator's to change.
  const said = (x: Film) => (x.shots ?? []).map((s, k) => x.spoken?.[k] ?? s.say)
  const [lines, setLines] = useState<string[]>(() => said(f))
  useEffect(() => setLines(said(film(e))), [e.film])
  const changed = JSON.stringify(lines) !== JSON.stringify(said(f))
  const drawIt = () => draw.mutate({ step: 'board' })
  return (
    <div className="rc">
      <header className="rc-head">
        {/* An Explainer's title is already over its steps. */}
        <h2>{isExplainer(e) ? 'The script' : f.title || 'The script'}</h2>
        <p>
          {f.shots?.length ?? 0} lines, each with its picture
          {plan(e).motion === 'some'
            ? `; ${(f.shots ?? []).filter((x) => !stillShot(e, x)).length} of them move, the rest are stills`
            : ''}
          . Change any line as you like, then the storyboard is drawn. Nothing moves until you
          approve the pictures.
        </p>
      </header>
      {e.problem ? <p className="tk-problem">{e.problem}</p> : null}
      <Story f={f} />
      {talks ? <Voices e={e} /> : null}
      {f.cast?.length ? (
        <div className="rc-cast">
          {f.cast.map((c) => (
            <span key={c.id}>
              <b>{roles[c.id] ?? c.id}, for this topic</b>
              {c.description}
            </span>
          ))}
        </div>
      ) : null}
      <ol className="rc-lines">
        {(f.shots ?? []).map((s, k) => (
          <li key={k}>
            <span className="rc-n">{k + 1}</span>
            <div>
              {talks ? (
                <b className="rc-speaker" data-narrator={!s.speaker || undefined}>
                  {s.speaker ? (roles[s.speaker] ?? cast[s.speaker] ?? s.speaker) : 'Narrator'}
                </b>
              ) : null}
              <textarea
                className="rc-said"
                lang={e.language}
                rows={2}
                maxLength={300}
                value={lines[k] ?? ''}
                aria-label={`Line ${k + 1}`}
                onChange={(ev) => setLines(lines.map((x, j) => (j === k ? ev.target.value : x)))}
              />
              {f.spoken?.[k] && f.spoken[k] !== s.say ? <small>{s.say}</small> : null}
              <small className="rc-pic">
                <b>Picture</b>
                {s.size
                  ? ` ${SIZE[s.size] ?? s.size}, ${MOVE[s.move ?? ''] ?? 'camera still'}. `
                  : ' '}
                {s.picture}
              </small>
              {stillShot(e, s) ? (
                <small className="rc-pic">
                  <b>Still</b> A picture with a slow camera move
                </small>
              ) : (
                <small className="rc-pic">
                  <b>Moves</b> {s.motion}
                </small>
              )}
            </div>
          </li>
        ))}
      </ol>
      <Problem error={draw.error ?? edit.error ?? step.error} />
      <Foot cost={prices.data ? `The storyboard · ${prices.data.board} credits` : ''}>
        <button
          type="button"
          className="ui-chip"
          disabled={step.isPending}
          onClick={() => step.mutate('write')}
        >
          Write again
        </button>
        <button
          type="button"
          className="ui-go"
          disabled={draw.isPending || edit.isPending || lines.some((x) => !x.trim())}
          onClick={() =>
            changed
              ? edit.mutate({ lines: lines.map((x) => x.trim()) }, { onSuccess: drawIt })
              : drawIt()
          }
        >
          {draw.isPending || edit.isPending ? 'Starting…' : 'Draw the storyboard'}
        </button>
      </Foot>
    </div>
  )
}

export function Board({ e }: { e: EpisodeOut }) {
  const prices = useSeriesPrices()
  const ask = useRecipeStep(e.id)
  const [open, setOpen] = useState<number | null>(null)
  const [change, setChange] = useState('')
  const f = film(e)
  const files = (e.files ?? {}) as Record<string, string>
  const checks = (e.board ?? []) as Check[]
  const again = checks.filter((c) => c && c.ok === false).length
  //: Seconds of video that will move, exactly as the server holds them.
  const seconds = e.moving_seconds ?? 0
  const moves = plan(e).motion !== 'stills'
  const engines = prices.data?.engines ?? []
  const [engine, setEngine] = useState<Engine>(plan(e).engine ?? 'standard')
  const chosen = engines.find((x) => x.id === engine)
  return (
    <div className="rc">
      <header className="rc-head">
        <h2>{f.shots?.length ?? 0} pictures, one for each line</h2>
        <p>
          Nothing moves yet, so changing a picture here costs little.{' '}
          {again ? `${again} were drawn again after the check. ` : ''}
          {plan(e).motion === 'some'
            ? 'When they’re right, the shots marked to move are animated; the stills stay as they are.'
            : plan(e).motion === 'stills'
              ? 'When they’re right, the voice is recorded and each picture gets a slow camera move.'
              : 'When they’re right, every shot is animated.'}
        </p>
      </header>
      {e.problem ? <p className="tk-problem">{e.problem}</p> : null}
      <ol className="rc-board">
        {(f.shots ?? []).map((s, k) => (
          <li key={k} data-again={checks[k]?.ok === false || undefined}>
            <span className="rc-pic9">
              {files[`pic_${k}`] ? (
                <img src={assetUrl(files[`pic_${k}`]!)} alt="" loading="lazy" />
              ) : null}
              <b>{k + 1}</b>
              {checks[k]?.ok === false ? <i title={checks[k]?.why}>Drawn again</i> : null}
              {stillShot(e, s) ? <em>Still</em> : null}
            </span>
            <p lang={e.language}>{f.spoken?.[k] ?? s.say}</p>
            <small>{s.motion}</small>
            {open === k ? (
              <div className="rc-change">
                <input
                  value={change}
                  autoFocus
                  maxLength={300}
                  placeholder="What to change, e.g. “he looks worried”"
                  onChange={(ev) => setChange(ev.target.value)}
                />
                <button
                  type="button"
                  className="ui-go"
                  disabled={ask.isPending}
                  onClick={() =>
                    ask.mutate(
                      { step: 'redraw', shot: k, body: { change } },
                      {
                        onSuccess: () => {
                          setOpen(null)
                          setChange('')
                        },
                      },
                    )
                  }
                >
                  Draw again{prices.data ? ` · ${prices.data.redraw}` : ''}
                </button>
              </div>
            ) : (
              <button type="button" className="ui-chip" onClick={() => setOpen(k)}>
                Redraw
              </button>
            )}
          </li>
        ))}
      </ol>
      {moves && engines.length ? (
        <section className="rc-engines" aria-label="What moves the pictures">
          <span className="tk-l">Moved with</span>
          <div className="rc-engine-list">
            {engines.map((x) => (
              <button
                key={x.id}
                type="button"
                className="rc-engine"
                aria-pressed={engine === x.id}
                onClick={() => setEngine(x.id as Engine)}
              >
                <b>{x.name}</b>
                <small>{x.model}</small>
                <span>{x.line}</span>
                <em>about {seconds * x.per_s} credits</em>
              </button>
            ))}
          </div>
        </section>
      ) : null}
      <Problem error={ask.error} />
      <Foot
        cost={
          moves && chosen
            ? `Moving the pictures · ${chosen.name} · about ${seconds * chosen.per_s} credits for ${seconds} s`
            : ''
        }
      >
        <button
          type="button"
          className="ui-go"
          disabled={ask.isPending}
          onClick={() => ask.mutate({ step: 'animate', engine })}
        >
          {ask.isPending
            ? 'Starting…'
            : plan(e).motion === 'stills'
              ? 'Record the voice'
              : 'Animate the shots'}
        </button>
      </Foot>
    </div>
  )
}

export function Clips({ e }: { e: EpisodeOut }) {
  const prices = useSeriesPrices()
  const ask = useRecipeStep(e.id)
  const make = useMakeEpisode(e.id)
  const f = film(e)
  const files = (e.files ?? {}) as Record<string, string>
  const others = (plan(e).also ?? []).filter((x) => x !== e.language)
  const lengths = e.lengths ?? []
  const perS =
    prices.data?.engines?.find((x) => x.id === (plan(e).engine ?? 'standard'))?.per_s ??
    prices.data?.animate_per_s
  return (
    <div className="rc">
      <header className="rc-head">
        <h2>Every shot, moving</h2>
        <p>Each picture moves for as long as its line. Hover to play. Make any of them again.</p>
      </header>
      {e.problem ? <p className="tk-problem">{e.problem}</p> : null}
      <ol className="rc-board">
        {(f.shots ?? []).map((s, k) => (
          <li key={k}>
            <span className="rc-pic9">
              {files[`clip_${k}`] ? (
                <video
                  src={assetUrl(files[`clip_${k}`]!)}
                  poster={files[`pic_${k}`] ? assetUrl(files[`pic_${k}`]!) : undefined}
                  muted
                  loop
                  playsInline
                  preload="none"
                  onPointerEnter={(ev) => void ev.currentTarget.play().catch(() => {})}
                  onPointerLeave={(ev) => ev.currentTarget.pause()}
                />
              ) : files[`pic_${k}`] ? (
                <img src={assetUrl(files[`pic_${k}`]!)} alt="" loading="lazy" />
              ) : null}
              <b>{k + 1}</b>
            </span>
            <p lang={e.language}>{f.spoken?.[k] ?? s.say}</p>
            {files[`clip_${k}`] ? (
              <button
                type="button"
                className="ui-chip"
                disabled={ask.isPending}
                onClick={() => ask.mutate({ step: 'reclip', shot: k })}
              >
                Make again
                {perS && lengths[k] ? ` · ${Math.ceil(lengths[k]! + 0.4) * perS}` : ''}
              </button>
            ) : (
              <small>A picture with a slow camera move</small>
            )}
          </li>
        ))}
      </ol>
      <Problem error={ask.error ?? make.error} />
      <Foot
        cost={
          prices.data
            ? `The video · ${prices.data.finish + others.length * prices.data.language} credits${others.length ? `, in ${others.length + 1} languages` : ''}`
            : ''
        }
      >
        <button
          type="button"
          className="ui-go"
          disabled={make.isPending}
          onClick={() =>
            make.mutate({ language: e.language, voice: e.voice || 'auto', subtitles: null })
          }
        >
          {make.isPending ? 'Starting…' : 'Make the video'}
        </button>
      </Foot>
    </div>
  )
}

/** The other languages it was made in, each to watch and download. */
export function Versions({ e }: { e: EpisodeOut }) {
  const versions = Object.entries((e.versions ?? {}) as Record<string, string>).filter(
    ([lang]) => lang !== e.language,
  )
  const waiting = (plan(e).also ?? []).filter((x) => x !== e.language && !(e.versions ?? {})[x])
  if (!versions.length && !waiting.length) return null
  const file = (e.title || 'episode').replace(/[^\w\- ]+/g, '').slice(0, 50) || 'episode'
  return (
    <div className="rc-versions">
      <span className="tk-l">Also in</span>
      {versions.map(([lang, id]) => (
        <a key={lang} className="ui-chip" href={downloadUrl(id, `${file} (${lang})`)}>
          {languageName(lang)} · Download
        </a>
      ))}
      {waiting.map((lang) => (
        <span key={lang} className="ui-chip" aria-disabled="true">
          {languageName(lang)} · on its way
        </span>
      ))}
    </div>
  )
}
