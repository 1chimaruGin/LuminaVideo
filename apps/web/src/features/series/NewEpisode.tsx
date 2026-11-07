/**
 * A new episode (`research/ui/app` #episode): its topic, picked from the format's ideas or
 * typed. In a show, everything else is the show's — who "you" is, the look, the voice, the
 * languages — and the side card says so. On its own, "you" is chosen here; made like another
 * episode, it starts from that one's choices and only the topic is new.
 *
 * Or the creator brings their own script ("Use my script", the way of "Your own story"): its
 * lines are told word for word, nothing is looked up, and the director plans a shot for each.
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
import { PILOT } from './pilots'
import { languageName } from './told'
import {
  characterIn,
  STICK,
  whoMissing,
  whoName,
  WhoPick,
  whoOf,
  useWhoPicture,
  type Who,
} from './who'

const OWN = 'own'
/** About how fast a narrator says a script, to tell its length before it is spoken. */
const WORDS_A_SECOND = 2.6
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
  format = null,
  topic = '',
  onBack,
  onOpen,
  onEditShow,
}: {
  /** The show it is an episode of, or none (`own`) for one on its own. */
  show: string | null
  /** The episode it is made like: everything copied but the topic. */
  like?: string | null
  /** On its own: the format it is an episode of (Could You Survive? unless said). */
  format?: string | null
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
      format={format}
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
  format,
  topic: initial,
  onBack,
  onOpen,
  onEditShow,
}: {
  shows: ShowOut[]
  formats: FormatOut[]
  start: string
  like: EpisodeOut | null
  format: string | null
  topic: string
  onBack: () => void
  onOpen: (id: string) => void
  onEditShow: (id: string) => void
}) {
  const prices = useSeriesPrices()
  const begin = useStartEpisode()
  const [inShow, setInShow] = useState(start)
  const [topic, setTopic] = useState(initial)
  const [script, setScript] = useState('')
  const [own, setOwn] = useState<Who>(like ? whoOf(like.character) : STICK)
  const show = shows.find((x) => x.id === inShow) ?? null
  //: On its own (an explainer), the creator picks the format; in a show, it is the show's.
  const [picked, setPicked] = useState(format)
  const f =
    formats.find((x) => x.id === (show?.format ?? like?.format ?? picked)) ??
    formats.find((x) => x.ready)!
  //: Origins and One Day As… draw whoever their topic needs, in their own look.
  const picksYou = f.who !== false
  //: "Your own story" is "Use my script"; one made like a sample belongs to its show.
  const choosable = formats.filter((x) => x.ready && x.id !== 'story' && x.id !== 'recipe')
  const you = show ? whoOf(show.character) : own
  //: A series made like a sample: its recipe's ideas, its cast's first sheet, its roles.
  const made = show?.format === 'recipe' ? show : null
  const roles = (made?.roles ?? []) as { title: string; when: string; sheet?: string }[]
  const sheet = roles.map((r) => r.sheet).find(Boolean)
  const whoPicture = useWhoPicture(you)
  const picture = made
    ? sheet
      ? assetUrl(sheet)
      : null
    : picksYou
      ? whoPicture
      : `/series/${PILOT[f.id] ?? 'survive'}.webp`
  const n = show ? show.episodes + 1 : null
  const told = show ?? like
  //: "Your own story" starts from a script; any other format can take one too.
  const [mode, setMode] = useState<'topic' | 'script'>(f.id === 'story' ? 'script' : 'topic')
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => setMode(f.id === 'story' ? 'script' : 'topic'), [f.id])
  const mine = mode === 'script'
  const words = script.split(/\s+/).filter(Boolean).length
  const missing = mine
    ? words < 5
      ? 'Paste your script'
      : show || !picksYou
        ? null
        : whoMissing(own)
    : topic.trim().length < 3
      ? 'Pick or type a topic'
      : show || !picksYou
        ? null
        : whoMissing(own)
  //: Autopilot, as the show last had it.
  const [pilot, setPilot] = useState<Pilot>(() => pilotOf(show))
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => setPilot(pilotOf(show)), [show?.id])
  //: Every episode is made the same way now; a built-in format's runs at its show's motion.
  const motionOf = (made ?? show)?.motion ?? 'some'
  const moves = motionOf !== 'stills'
  const engines = prices.data?.engines ?? []
  const whole = (() => {
    const p = prices.data
    if (!p) return null
    const share = { all: 1, some: 0.35, stills: 0 }[motionOf] ?? 1
    const language = (made ?? show ?? like)?.language ?? 'en'
    const length = mine ? Math.max(10, Math.ceil(words / WORDS_A_SECOND)) : (made?.seconds ?? 60)
    const seconds = Math.ceil(length * share * (language === 'en' ? 1 : 1.45))
    const perS = engines.find((x) => x.id === pilot.engine)?.per_s ?? p.animate_per_s
    const others = (made?.also ?? []).filter((x) => x !== language).length
    return (
      (mine ? 0 : p.research) + p.write + p.board + seconds * perS + p.finish + others * p.language
    )
  })()
  const where = useMemo(
    () => [
      {
        label: 'Your series',
        choices: shows.map((x) => ({ value: x.id, label: x.name, hint: `${x.episodes} made` })),
      },
      {
        choices: [
          { value: OWN, label: 'Just this video', hint: 'An explainer, not part of a series' },
        ],
      },
    ],
    [shows],
  )
  const go = () => {
    if (missing || begin.isPending) return
    begin.mutate(
      {
        topic: topic.trim(),
        script: mine ? script : '',
        format: f.id as 'survive' | 'origins' | 'one_day',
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
  return (
    <div className="sr sr-new">
      <button type="button" className="sr-back" onClick={onBack}>
        <IconBack />
        Series
      </button>
      <span className="sr-eyebrow">
        {show ? `${show.name} · Episode ${n}` : `Explainer · ${f.name}`}
      </span>
      <h1 className="sr-h1">
        {mine
          ? 'Your script'
          : show
            ? 'What’s this episode about?'
            : 'What’s your explainer about?'}
      </h1>
      <p className="sr-lede">
        {mine
          ? 'Paste your story. Every word stays as you wrote it: Lumina splits it into lines and a director plans a picture for each'
          : `${f.question} Lumina checks the facts first, then writes it`}
        {show ? ' in your show’s voice and look.' : '.'}
      </p>
      {!show && !like && choosable.length > 1 ? (
        <div className="sr-formats" role="radiogroup" aria-label="Format">
          {choosable.map((x) => (
            <button
              key={x.id}
              type="button"
              role="radio"
              aria-checked={x.id === f.id}
              onClick={() => {
                setPicked(x.id)
                setTopic('')
              }}
            >
              <img src={`/series/${PILOT[x.id] ?? 'survive'}.webp`} alt="" />
              <span>
                <b>{x.name}</b>
                <small>{x.line}</small>
              </span>
            </button>
          ))}
        </div>
      ) : null}
      <div className="chips sr-mode" role="radiogroup" aria-label="Who writes it">
        {(
          [
            ['topic', 'Lumina writes it'],
            ['script', 'Use my script'],
          ] as const
        ).map(([k, label]) => (
          <button
            key={k}
            type="button"
            className="ui-chip"
            role="radio"
            aria-checked={mode === k}
            aria-pressed={mode === k}
            onClick={() => setMode(k)}
          >
            {label}
          </button>
        ))}
      </div>

      <div className="sr-new-grid">
        <div className="sr-new-main">
          {mine ? (
            <>
              <label className="sr-field">
                <input
                  value={topic}
                  maxLength={200}
                  placeholder="Its title (or a first line starting with #)"
                  aria-label="Title"
                  onChange={(ev) => setTopic(ev.target.value)}
                />
              </label>
              <label className="sr-field">
                <textarea
                  className="sr-script"
                  value={script}
                  maxLength={6000}
                  rows={14}
                  autoFocus
                  placeholder={
                    'You die.\n\nAnd then… nothing.\n\nKo sits up in bed, his heart pounding…'
                  }
                  aria-label="Your script"
                  onChange={(ev) => setScript(ev.target.value)}
                />
              </label>
              <p className="tk-note">
                {words
                  ? `${words} words · about ${Math.ceil(words / WORDS_A_SECOND)} seconds in English (other languages run longer). Up to 40 lines, about three minutes.`
                  : 'A sentence becomes a line, and each line gets its own picture.'}
              </p>
            </>
          ) : (
            <>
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
                <h2>{show ? 'Ideas for this show' : 'Ideas'}</h2>
                <span>{f.name}</span>
              </div>
              <div className="sr-ideas2">
                {(made ? ((made.recipe as { ideas?: string[] }).ideas ?? []) : f.ideas).map(
                  (idea) => (
                    <button
                      key={idea}
                      type="button"
                      aria-pressed={topic === idea}
                      onClick={() => setTopic(idea)}
                    >
                      <b>{idea}</b>
                    </button>
                  ),
                )}
              </div>
            </>
          )}
          {!show && picksYou ? (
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
          <div className="sr-topic">{topic.trim() || (mine ? 'Untitled' : 'No topic yet')}</div>
          <div className="sr-checks">
            {mine ? (
              <div className={words >= 5 ? 'ok' : 'now'}>
                Your script
                <small>{words ? `${words} words, told as written` : 'Paste it on the left'}</small>
              </div>
            ) : (
              <div className={topic.trim().length >= 3 ? 'ok' : 'now'}>Topic</div>
            )}
            {made ? (
              <div className="ok">
                Cast: {roles.map((r) => r.title).join(', ')}
                <small>
                  {roles.some((r) => r.when === 'topic')
                    ? 'Those that change with the topic are drawn for this one'
                    : 'The same in every episode'}
                </small>
              </div>
            ) : !picksYou ? (
              <div className="ok">
                Cast: drawn for this topic
                <small>In the {f.name} look, the same in every picture</small>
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
                    : mine
                      ? 'You check the shots and each step'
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
                  ? mine
                    ? `Shots · ${prices.data.write} credits now · each step after says its price`
                    : `Facts · ${prices.data.research} credits now · each step after says its price`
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
                : mine
                  ? 'Plan the shots'
                  : n
                    ? `Start episode ${n}`
                    : 'Check the facts'}
          </button>
        </aside>
      </div>
    </div>
  )
}
