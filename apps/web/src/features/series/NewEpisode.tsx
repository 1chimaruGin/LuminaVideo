/**
 * A new episode (`research/ui/app` #episode): its topic, picked from the format's ideas or
 * typed. In a show, everything else is the show's — who "you" is, the look, the voice, the
 * languages — and the side card says so. On its own, "you" is chosen here; made like another
 * episode, it starts from that one's choices and only the topic is new.
 *
 * Autopilot makes it from the topic to the video on its own, stopping only where the creator is
 * needed (`execution.stages.autopilot`); the show remembers whether it was on, and the engine.
 */
import { useEffect, useMemo, useState } from 'react'

import type { EpisodeOut, FormatOut, ShowOut } from '@lumina/client'

import { assetUrl } from '../../api/client'
import { messageOf, shortfallOf } from '../../api/errors'
import {
  useEpisode,
  useSeriesFormats,
  useSeriesPrices,
  useShows,
  useStartEpisode,
} from '../../api/queries'
import { Select } from '../../ui/Select'
import { IconBack } from '../../ui/icons'
import { languageName } from './told'
import {
  characterIn,
  isCast,
  STICK,
  whoMissing,
  whoName,
  WhoPick,
  whoOf,
  useWhoPicture,
  type Who,
} from './who'

const OWN = 'own'
type Engine = 'standard' | 'premium' | 'ultra'
type Pilot = { on: boolean; engine: Engine }
const pilotOf = (show: ShowOut | null): Pilot => {
  const saved = (show?.character as { autopilot?: { on?: boolean; engine?: Engine } } | null)
    ?.autopilot
  return { on: Boolean(saved?.on), engine: saved?.engine ?? 'standard' }
}

export function NewEpisode({
  show,
  like,
  topic = '',
  onBack,
  onOpen,
  onEditShow,
}: {
  /** The show it is an episode of, or none (`own`) for one on its own. */
  show: string | null
  /** The episode it is made like: everything copied but the topic. */
  like?: string | null
  topic?: string
  onBack: () => void
  onOpen: (id: string) => void
  onEditShow: (id: string) => void
}) {
  const shows = useShows()
  const formats = useSeriesFormats()
  const likeEp = useEpisode(like ?? null)
  if (!shows.data || !formats.data || (like && !likeEp.data && !likeEp.isError))
    return (
      <div className="sr">
        <div className="sr-wait">
          {shows.isError || formats.isError ? messageOf(shows.error ?? formats.error) : 'Opening…'}
        </div>
      </div>
    )
  //: Made like an episode of a show: another episode of that show.
  const start = show === OWN ? OWN : show ? show : (likeEp.data?.show_id ?? (like ? OWN : null))
  return (
    <Form
      key={`${start ?? ''}${like ?? ''}`}
      shows={shows.data}
      formats={formats.data}
      start={start ?? shows.data[0]?.id ?? OWN}
      like={likeEp.data ?? null}
      topic={topic}
      onBack={onBack}
      onOpen={onOpen}
      onEditShow={onEditShow}
    />
  )
}

function Form({
  shows,
  formats,
  start,
  like,
  topic: initial,
  onBack,
  onOpen,
  onEditShow,
}: {
  shows: ShowOut[]
  formats: FormatOut[]
  start: string
  like: EpisodeOut | null
  topic: string
  onBack: () => void
  onOpen: (id: string) => void
  onEditShow: (id: string) => void
}) {
  const prices = useSeriesPrices()
  const begin = useStartEpisode()
  const [inShow, setInShow] = useState(start)
  const [topic, setTopic] = useState(initial)
  const [own, setOwn] = useState<Who>(like ? whoOf(like.character) : STICK)
  const show = shows.find((x) => x.id === inShow) ?? null
  const f =
    formats.find((x) => x.id === (show?.format ?? like?.format)) ?? formats.find((x) => x.ready)!
  const you = show ? whoOf(show.character) : own
  //: A series made like a sample: its recipe's ideas, its cast's first sheet, its roles.
  const made = show?.format === 'recipe' ? show : null
  const roles = (made?.roles ?? []) as { title: string; when: string; sheet?: string }[]
  const sheet = roles.map((r) => r.sheet).find(Boolean)
  const whoPicture = useWhoPicture(you)
  const picture = made ? (sheet ? assetUrl(sheet) : null) : whoPicture
  const n = show ? show.episodes + 1 : null
  const told = show ?? like
  const missing = topic.trim().length < 3 ? 'Pick or type a topic' : show ? null : whoMissing(own)
  //: Autopilot, as the show last had it.
  const [pilot, setPilot] = useState<Pilot>(() => pilotOf(show))
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => setPilot(pilotOf(show)), [show?.id])
  const moves = made ? made.motion !== 'stills' : false
  const engines = prices.data?.engines ?? []
  const whole = (() => {
    const p = prices.data
    if (!p) return null
    if (!made) return p.research + p.write + (isCast(characterIn(you)) ? p.make_cast : p.make)
    const share = { all: 1, some: 0.35, stills: 0 }[made.motion ?? 'all'] ?? 1
    const seconds = Math.ceil((made.seconds ?? 60) * share * (made.language === 'en' ? 1 : 1.45))
    const perS = engines.find((x) => x.id === pilot.engine)?.per_s ?? p.animate_per_s
    const others = (made.also ?? []).filter((x) => x !== made.language).length
    return p.research + p.write + p.board + seconds * perS + p.finish + others * p.language
  })()
  const where = useMemo(
    () => [
      {
        label: 'Your series',
        choices: shows.map((x) => ({ value: x.id, label: x.name, hint: `${x.episodes} made` })),
      },
      { choices: [{ value: OWN, label: 'On its own', hint: 'Not part of a series' }] },
    ],
    [shows],
  )
  const go = () => {
    if (missing || begin.isPending) return
    begin.mutate(
      {
        topic: topic.trim(),
        format: f.id as 'survive',
        show_id: show?.id ?? null,
        character: characterIn(you),
        autopilot: pilot.on,
        engine: pilot.engine,
        //: On its own, made like another: its voice and languages to start from.
        language: like?.language ?? 'en',
        voice: like?.voice ?? '',
        subtitles: like?.subtitles ?? null,
      },
      { onSuccess: (made) => onOpen(made.id) },
    )
  }
  const short = shortfallOf(begin.error)
  const cast = isCast(you.kind === 'stick' ? null : { kind: you.kind })
  return (
    <div className="sr sr-new">
      <button type="button" className="sr-back" onClick={onBack}>
        <IconBack />
        Series
      </button>
      <span className="sr-eyebrow">
        {show ? `${show.name} · Episode ${n}` : `${f.name} · An episode on its own`}
      </span>
      <h1 className="sr-h1">What&rsquo;s this episode about?</h1>
      <p className="sr-lede">
        {f.question} Lumina checks the facts first, then writes it
        {show ? ' in your show’s voice and look.' : '.'}
      </p>

      <div className="sr-new-grid">
        <div className="sr-new-main">
          <label className="sr-ask">
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              aria-hidden="true"
            >
              <circle cx="11" cy="11" r="7" />
              <path d="m20 20-3.5-3.5" />
            </svg>
            <input
              value={topic}
              maxLength={200}
              autoFocus
              placeholder={f.placeholder || 'Type a topic'}
              aria-label="Topic"
              onChange={(ev) => setTopic(ev.target.value)}
              onKeyDown={(ev) => ev.key === 'Enter' && go()}
            />
          </label>
          <div className="sr-sub">
            <h2>Ideas for this show</h2>
            <span>{f.name}</span>
          </div>
          <div className="sr-ideas2">
            {(made ? ((made.recipe as { ideas?: string[] }).ideas ?? []) : f.ideas).map((idea) => (
              <button
                key={idea}
                type="button"
                aria-pressed={topic === idea}
                onClick={() => setTopic(idea)}
              >
                <b>{idea}</b>
              </button>
            ))}
          </div>
          {!show ? (
            <section className="sr-step">
              <h3>
                Who is &ldquo;you&rdquo;?
                <small>
                  {like
                    ? 'As in the episode it is made like'
                    : 'Every picture is drawn in their look'}
                </small>
              </h3>
              <WhoPick value={own} onChange={setOwn} />
            </section>
          ) : null}
        </div>

        <aside className="sr-side">
          <div className="sr-side-pic">
            {picture ? <img src={picture} alt="" /> : <i aria-hidden="true">+</i>}
            <span>{f.name}</span>
          </div>
          {shows.length ? (
            <div className="tk-f">
              <span className="tk-l">Part of</span>
              <Select
                className="tk-selbtn"
                label="Part of"
                value={inShow}
                groups={where}
                onChange={setInShow}
              />
            </div>
          ) : null}
          <h3>{n ? `Episode ${n}` : 'New episode'}</h3>
          <div className="sr-topic">{topic.trim() || 'No topic yet'}</div>
          <div className="sr-checks">
            <div className={topic.trim().length >= 3 ? 'ok' : 'now'}>Topic</div>
            {made ? (
              <div className="ok">
                Cast: {roles.map((r) => r.title).join(', ')}
                <small>
                  {roles.some((r) => r.when === 'topic')
                    ? 'Those that change with the topic are drawn for this one'
                    : 'The same in every episode'}
                </small>
              </div>
            ) : (
              <div className="ok">
                You: {whoName(characterIn(you))}
                <small>
                  {show ? 'The show’s, the same in every episode' : 'Chosen for this one'}
                </small>
              </div>
            )}
            <div className="ok">
              {told ? `Spoken in ${languageName(told.language)}` : 'Voice and language'}
              <small>
                {told?.subtitles ? `${languageName(told.subtitles)} subtitles · ` : ''}
                {show ? 'The show’s voice' : told ? 'As before' : 'Chosen at the script'}
              </small>
            </div>
          </div>
          {show ? (
            <button type="button" className="sr-linkish" onClick={() => onEditShow(show.id)}>
              Change the show&rsquo;s settings
            </button>
          ) : null}
          <div className="sr-pilot">
            <button
              type="button"
              role="switch"
              aria-checked={pilot.on}
              className="sr-pilot-switch"
              onClick={() => setPilot({ ...pilot, on: !pilot.on })}
            >
              <i aria-hidden="true" />
              <span>
                <b>Autopilot</b>
                <small>
                  {pilot.on
                    ? 'Lumina makes it all the way to the video, and stops only if it needs you'
                    : 'You check the facts, the script and each step'}
                </small>
              </span>
            </button>
            {pilot.on && moves && engines.length ? (
              <div className="chips" role="radiogroup" aria-label="Moved with">
                {engines.map((x) => (
                  <button
                    key={x.id}
                    type="button"
                    className="ui-chip"
                    role="radio"
                    aria-checked={pilot.engine === x.id}
                    aria-pressed={pilot.engine === x.id}
                    title={`${x.model} · ${x.line}`}
                    onClick={() => setPilot({ ...pilot, engine: x.id as Engine })}
                  >
                    {x.name}
                  </button>
                ))}
              </div>
            ) : null}
          </div>
          {begin.error ? (
            <p className="tk-problem" role="alert">
              {short
                ? `This needs ${short.needed} credits and you have ${short.available}.`
                : messageOf(begin.error)}
            </p>
          ) : null}
          <small className="sr-cost">
            {missing ??
              (pilot.on && whole
                ? `Autopilot · about ${whole} credits for the whole episode, held step by step`
                : prices.data
                  ? made
                    ? `Facts · ${prices.data.research} credits now · each step after says its price`
                    : `Facts · ${prices.data.research} credits now · the video later · ${
                        cast ? prices.data.make_cast : prices.data.make
                      }`
                  : '')}
          </small>
          <button
            type="button"
            className="ui-go"
            disabled={Boolean(missing) || begin.isPending}
            onClick={go}
          >
            {begin.isPending
              ? 'Starting…'
              : pilot.on
                ? n
                  ? `Make episode ${n}`
                  : 'Make it'
                : n
                  ? `Start episode ${n}`
                  : 'Check the facts'}
          </button>
        </aside>
      </div>
    </div>
  )
}
