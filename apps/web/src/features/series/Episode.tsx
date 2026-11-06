/**
 * One episode's workspace, in the task pages' shell (`#make-<format>` in the design): its bar with
 * the steps, then the step it is at —
 *
 *   Topic → Facts (you check) → Script (you check) → Pictures & voice → Watch
 *
 * The topic is given on its own page (`NewEpisode`); from then on the episode is here. Its
 * format says how it is made, and its show, if it has one, names it.
 *
 * A step that runs shows the work card while it does; one that waits for the creator shows what
 * to check, editable, and the price of the next step on the button that starts it.
 */
import { useEffect, useState, type ReactNode } from 'react'

import type { EpisodeOut } from '@lumina/client'

import { assetUrl, downloadUrl } from '../../api/client'
import { messageOf, shortfallOf } from '../../api/errors'
import {
  useEditEpisode,
  useEpisode,
  useEpisodeStep,
  useMakeEpisode,
  useSeriesFormats,
  useSeriesPrices,
  useShows,
  WORKING,
} from '../../api/queries'
import type { Studio } from '../../app/live'
import { IconBack, IconCheck, IconSeries, IconSpark } from '../../ui/icons'
import { Board, Clips, RecipeScript, Versions } from './RecipeSteps'
import { languageName, ToldFields, useTold } from './told'
import { isCast, whoName } from './who'

const STEPS = ['Topic', 'Facts', 'Script', 'Pictures & voice', 'Watch'] as const
/** Made like a sample, the pictures are approved before anything moves (`RecipeSteps`). */
const LIKE_STEPS = ['Topic', 'Facts', 'Script', 'Storyboard', 'Animate', 'Watch'] as const

/** A series made like a sample is known by its look, not by who "you" is. */
/** Made in a recipe: a sample's, or a built-in format's (Could You Survive? since 6 Nov 2026). Episodes
 *  made before keep the old steps. */
export function madeLike(e: EpisodeOut): boolean {
  return e.format === 'recipe' || Boolean((e.character as { recipe?: unknown } | null)?.recipe)
}

function lookName(e: EpisodeOut): string {
  //: A built-in format's "you", picked on "Who is 'you'?".
  const you = (e.character as { you?: unknown } | null)?.you
  if (you) return whoName(you)
  const look = (e.character as { look?: string } | null)?.look ?? ''
  return (
    {
      sample: 'Like the sample',
      clay: '3D clay',
      water: 'Watercolour',
      minimal: 'Minimal hand-drawn',
      cave: 'Caveman',
      sketch: 'Stick',
      pop: 'Red Beanie',
      cozy: 'Cozy',
      history: 'Historical',
    }[look] ?? 'Made like your sample'
  )
}

/** Which step an episode is at, by its state. */
function stepOf(e: EpisodeOut | null): number {
  if (!e) return 0
  if (madeLike(e))
    return (
      {
        researching: 1,
        facts: 1,
        writing: 2,
        script: 2,
        drawing: 3,
        board: 3,
        animating: 4,
        clips: 4,
        rendering: 5,
        ready: 5,
      }[e.state] ?? (e.facts ? 1 : 0)
    )
  switch (e.state) {
    case 'researching':
    case 'facts':
      return 1
    case 'writing':
    case 'script':
      return 2
    case 'making':
    case 'rendering':
      return 3
    case 'ready':
      return 4
    default:
      return e.facts ? 1 : 0
  }
}

export function Episode({
  s,
  id,
  onBack,
  onLike,
}: {
  s: Studio
  id: string
  onBack: () => void
  /** Another episode like this one: everything the same but the topic. */
  onLike: (e: EpisodeOut) => void
}) {
  const episode = useEpisode(id)
  const stop = useEditEpisode(id)
  const formats = useSeriesFormats()
  const shows = useShows()
  const e = episode.data ?? null
  const at = stepOf(e)
  const working = e ? WORKING.has(e.state) : false
  const title = e ? e.title || e.topic : 'Opening…'
  const formatName = formats.data?.find((f) => f.id === e?.format)?.name ?? 'Series'
  const showName = e?.show_id ? shows.data?.find((x) => x.id === e.show_id)?.name : undefined

  return (
    <div className="tk sr-ep">
      <div className="tk-bar">
        <button type="button" className="tk-back" aria-label="Back to Series" onClick={onBack}>
          <IconBack />
        </button>
        <span className="tk-ico" aria-hidden="true">
          <IconSeries />
        </span>
        <span className="tk-name">
          <b>{title}</b>
          <small>
            {showName ?? formatName}
            {e
              ? ` · ${madeLike(e) ? lookName(e) : whoName(e.character)} · ${languageName(e.language)}`
              : ''}
          </small>
        </span>
        <nav className="tk-steps" aria-label="Steps">
          {((e ? madeLike(e) : false) ? LIKE_STEPS : STEPS).map((label, i) => {
            const done = i < at || (e?.state === 'ready' && i === at)
            return (
              <span key={label} className="tk-step">
                {i ? <i aria-hidden="true" /> : null}
                <button
                  type="button"
                  className={i === at ? 'now' : done ? 'done' : undefined}
                  aria-current={i === at ? 'step' : undefined}
                  disabled
                >
                  <span>{done ? <IconCheck /> : i + 1}</span>
                  {label}
                </button>
              </span>
            )
          })}
        </nav>
        {e ? (
          <span className="tk-saved" data-busy={working || undefined} role="status">
            <i aria-hidden="true" />
            {working ? 'Working…' : 'Saved'}
          </span>
        ) : null}
      </div>

      {e && (e.character as { autopilot?: unknown } | null)?.autopilot && e.state !== 'ready' ? (
        <div className="sr-pilot-on" role="status">
          <span>
            <b>Autopilot</b>{' '}
            {e.problem?.startsWith('Autopilot stopped')
              ? 'is waiting for you: see below. Fix it and press the step’s button to go on.'
              : 'is making this episode, all the way to the video.'}
          </span>
          <button
            type="button"
            className="ui-chip"
            disabled={stop.isPending}
            onClick={() => stop.mutate({ autopilot: false })}
          >
            Stop Autopilot
          </button>
        </div>
      ) : null}
      <div className="tk-body">
        {!e ? (
          <div className="sr-wait">{episode.isError ? messageOf(episode.error) : 'Opening…'}</div>
        ) : working ? (
          <Working e={e} />
        ) : e.state === 'facts' ? (
          <Facts e={e} />
        ) : e.state === 'script' && madeLike(e) ? (
          <RecipeScript e={e} />
        ) : e.state === 'script' ? (
          <Script s={s} e={e} />
        ) : e.state === 'board' ? (
          <Board e={e} />
        ) : e.state === 'clips' ? (
          <Clips e={e} />
        ) : e.state === 'ready' ? (
          <Watch s={s} e={e} formatName={showName ?? formatName} onLike={() => onLike(e)} />
        ) : (
          <Stopped e={e} />
        )}
      </div>
    </div>
  )
}

/** "nih.gov" from a page's address; an older episode's source is already just the site. */
function site(source: string): string {
  try {
    return new URL(source).hostname.replace(/^www\./, '')
  } catch {
    return source
  }
}

/** The step's card and, beside it, how the episode's format is made — as on the task pages. */
function Setup({ e, children }: { e: EpisodeOut; children: ReactNode }) {
  const formats = useSeriesFormats()
  const f = formats.data?.find((x) => x.id === e.format)
  return (
    <div className="tk-setup">
      <section className="tk-sheet">{children}</section>
      <aside className="tk-how">
        <span className="tk-l">How {f?.name ?? 'it'} is made</span>
        <ol>
          {(f?.how ?? []).map((h) => (
            <li key={h.step}>
              <b>{h.step}</b>
              <span>{h.says}</span>
            </li>
          ))}
        </ol>
        <p className="tk-note">
          Close the tab at any step: the work keeps going, and the episode waits in Series.
        </p>
      </aside>
    </div>
  )
}

function Problem({ error, fallback }: { error: unknown; fallback?: string }) {
  if (!error) return null
  const short = shortfallOf(error)
  return (
    <p className="tk-problem" role="alert">
      {short
        ? `This step needs ${short.needed} credits and you have ${short.available}.`
        : messageOf(error, fallback)}
    </p>
  )
}

// ---------------------------------------------------------------- working

const WORK: Record<string, { h: string; rows: [string, string][] }> = {
  researching: {
    h: 'Looking up the facts',
    rows: [
      ['Searching the web', 'Medical and science sources, agencies, encyclopedias'],
      ['Writing the fact sheet', 'Only what reliable sources agree on'],
    ],
  },
  writing: {
    h: 'Writing the script',
    rows: [
      ['Beats', 'The hook, the threats in time order, the twist, the verdict'],
      ['Shots', 'Stick’s pose, the clock and the health bar for every beat'],
    ],
  },
  making: {
    h: 'Drawing, voicing and scoring',
    rows: [
      ['Pictures', 'Sketchbook backgrounds and props'],
      ['Voice', 'Every line, in the voice you picked'],
      ['Music and subtitles', 'A score for the place, and the line underneath'],
    ],
  },
  rendering: {
    h: 'Putting the video together',
    rows: [['Every frame', 'Stick, the clock, the captions, the sound']],
  },
  drawing: {
    h: 'Drawing the storyboard',
    rows: [
      ['The cast', 'This topic’s characters, in the series’ look'],
      ['A picture for every line', 'Drawn from the cast’s sheets'],
      ['Checked against its line', 'A wrong one is drawn again'],
    ],
  },
  animating: {
    h: 'Recording the voice and moving the pictures',
    rows: [
      ['The voice', 'Every line, to time each shot'],
      ['The clips', 'Each picture moved for as long as its line'],
      ['Music', 'Quiet, under the voice'],
    ],
  },
}

function Working({ e }: { e: EpisodeOut }) {
  const w = WORK[e.state] ?? WORK.researching!
  const share = { researching: 0.2, writing: 0.45, making: 0.7, rendering: 0.9 }[e.state] ?? 0.1
  return (
    <div className="tk-work">
      <section className="tk-job" aria-live="polite">
        <span className="tk-ring" data-state="busy" aria-hidden="true">
          <IconSpark />
        </span>
        <h2>{w.h}</h2>
        <div className="tk-prog" role="progressbar" aria-label="Progress">
          <i style={{ transform: `scaleX(${share})` }} />
        </div>
        <small className="tk-pt">Charged only once it has worked</small>
        <ol className="tk-feed tk-rows">
          {w.rows.map(([b, n], i) => (
            <li key={b} data-at={i === 0 ? 'now' : 'waiting'}>
              <span className="tk-mark" aria-hidden="true" />
              <span>
                <b>{b}</b>
                <small>{n}</small>
              </span>
              <time />
            </li>
          ))}
        </ol>
        <p className="tk-note">You can close this tab. It carries on, and waits in Series.</p>
      </section>
    </div>
  )
}

// ------------------------------------------------------------------ facts

function Facts({ e }: { e: EpisodeOut }) {
  const prices = useSeriesPrices()
  const edit = useEditEpisode(e.id)
  const step = useEpisodeStep(e.id)
  const [sheet, setSheet] = useState(e.facts)
  useEffect(() => setSheet(e.facts), [e.facts])
  const changed = sheet.trim() !== e.facts.trim()
  const write = () => {
    if (changed) edit.mutate({ facts: sheet }, { onSuccess: () => step.mutate('write') })
    else step.mutate('write')
  }
  return (
    <Setup e={e}>
      <header>
        <h2>Check the facts</h2>
        <p>
          Only these numbers and claims go into the script. Correct anything that is wrong, or take
          out what you would rather not say, then write the script.
        </p>
      </header>
      {e.problem ? <p className="tk-problem">{e.problem}</p> : null}
      <label className="tk-f">
        <span className="tk-l">
          Fact sheet <small>{e.sources.length ? `from ${e.sources.length} sources` : ''}</small>
        </span>
        <textarea
          className="tk-script sr-facts"
          value={sheet}
          rows={14}
          onChange={(ev) => setSheet(ev.target.value)}
        />
      </label>
      {e.sources.length ? (
        <div className="sr-sources" aria-label="Sources">
          {e.sources.map((x) => (
            <a key={x} href={x} target="_blank" rel="noreferrer" title={x}>
              {site(x)}
            </a>
          ))}
        </div>
      ) : null}
      <Problem error={edit.error ?? step.error} />
      <footer>
        <span className="tk-cost">
          {prices.data ? `Writing the script · ${prices.data.write} credits` : ''}
        </span>
        <span className="sr-acts">
          <button
            type="button"
            className="ui-chip"
            disabled={step.isPending}
            onClick={() => step.mutate('research')}
          >
            Look up again
          </button>
          <button
            type="button"
            className="ui-go"
            disabled={!sheet.trim() || step.isPending || edit.isPending}
            onClick={write}
          >
            {step.isPending ? 'Starting…' : 'Write the script'}
          </button>
        </span>
      </footer>
    </Setup>
  )
}

// ----------------------------------------------------------------- script

/** The make step's price: a cast is drawn from a portrait, and costs more. */
function makePrice(e: EpisodeOut, prices: { make: number; make_cast: number }): number {
  return isCast(e.character) ? prices.make_cast : prices.make
}

type Shot = {
  clock?: string
  card?: { kicker: string; big: string; small?: string }
  stat?: { big: string; small: string }
  verdict?: string
  stick?: string
}

/** What is on screen at a beat, in a few words. */
function onScreen(shot: Shot | undefined): string {
  if (!shot) return ''
  const words = shot.card?.big ?? (shot.stat ? `${shot.stat.big} · ${shot.stat.small}` : '')
  return [
    shot.verdict ? `Verdict: ${shot.verdict}` : words,
    shot.stick ? `Stick: ${shot.stick}` : '',
  ]
    .filter(Boolean)
    .join(' · ')
}

type Film = {
  shots?: (Shot & { bg?: string })[]
  pictures?: { name: string; kind: string; prompt: string; you?: boolean }[]
}

/** The picture a line is shown over — and none when it shares the line before's. */
function pictureOf(film: Film, i: number) {
  const bg = film.shots?.[i]?.bg
  if (!bg || (i > 0 && film.shots?.[i - 1]?.bg === bg)) return null
  return film.pictures?.find((p) => p.name === bg) ?? null
}

function Script({ s, e }: { s: Studio; e: EpisodeOut }) {
  const prices = useSeriesPrices()
  const edit = useEditEpisode(e.id)
  const step = useEpisodeStep(e.id)
  const make = useMakeEpisode(e.id)
  const film = e.film as {
    beats?: string[]
    shots?: Shot[]
    pictures?: { name: string; kind: string; prompt: string }[]
  }
  const [beats, setBeats] = useState<string[]>(film.beats ?? [])
  useEffect(() => setBeats((e.film as { beats?: string[] }).beats ?? []), [e.film])
  const changed = JSON.stringify(beats) !== JSON.stringify(film.beats ?? [])

  return (
    <Setup e={e}>
      <header>
        <h2>Check the script</h2>
        <p>
          Every line is said as written. Change any of them; what is on screen follows the shot.
        </p>
      </header>
      {e.problem ? <p className="tk-problem">{e.problem}</p> : null}
      <ol className="sr-beats">
        {beats.map((b, i) => (
          <li key={i}>
            <time>{film.shots?.[i]?.clock ?? ''}</time>
            <span>
              <textarea
                value={b}
                rows={2}
                aria-label={`Line ${i + 1}`}
                onChange={(ev) => setBeats(beats.map((x, k) => (k === i ? ev.target.value : x)))}
              />
              <small>{onScreen(film.shots?.[i])}</small>
              {pictureOf(film, i) ? (
                <small className="sr-pic-line">
                  <b>{pictureOf(film, i)!.you ? 'Picture, with you' : 'Picture'}</b>{' '}
                  {pictureOf(film, i)!.prompt}
                </small>
              ) : null}
            </span>
          </li>
        ))}
      </ol>
      <Told
        s={s}
        e={e}
        cost={
          prices.data
            ? `Pictures, voice, music and the video · ${makePrice(e, prices.data)} credits`
            : ''
        }
        busy={make.isPending || edit.isPending}
        error={make.error ?? edit.error ?? step.error}
        extra={
          <button
            type="button"
            className="ui-chip"
            disabled={step.isPending}
            onClick={() => step.mutate('write')}
          >
            Write again
          </button>
        }
        onMake={(body) => {
          if (changed)
            edit.mutate(
              { beats: beats.map((b) => b.trim()) },
              { onSuccess: () => make.mutate(body) },
            )
          else make.mutate(body)
        }}
        canMake={beats.every((b) => b.trim())}
      />
    </Setup>
  )
}

/** How the episode is told — its language, voice and subtitles — and the button that makes it. */
function Told({
  s,
  e,
  cost,
  busy,
  error,
  extra,
  canMake,
  onMake,
}: {
  s: Studio
  e: EpisodeOut
  cost: string
  busy: boolean
  error: unknown
  extra?: ReactNode
  canMake: boolean
  onMake: (body: { language: string; voice: string; subtitles: string | null }) => void
}) {
  const t = useTold(
    { language: e.language, voice: e.voice || null, subtitles: e.subtitles ?? undefined },
    s.language,
  )
  const { language, voice, subtitles } = t.told
  return (
    <>
      <ToldFields t={t} />
      <Problem error={error} />
      <footer>
        <span className="tk-cost">{cost}</span>
        <span className="sr-acts">
          {extra}
          <button
            type="button"
            className="ui-go"
            disabled={!voice || busy || !canMake}
            onClick={() => voice && onMake({ language, voice, subtitles })}
          >
            {busy ? 'Starting…' : 'Make the video'}
          </button>
        </span>
      </footer>
    </>
  )
}

// ------------------------------------------------------------------ watch

function Watch({
  s,
  e,
  formatName,
  onLike,
}: {
  s: Studio
  e: EpisodeOut
  formatName: string
  onLike: () => void
}) {
  const [again, setAgain] = useState(false)
  const make = useMakeEpisode(e.id)
  const prices = useSeriesPrices()
  if (!e.video_asset_id) return <Stopped e={e} />
  const file = (e.title || 'episode').replace(/[^\w\- ]+/g, '').slice(0, 60) || 'episode'
  return (
    <div className="sr-watchpage">
      <video className="sr-player" src={assetUrl(e.video_asset_id)} controls playsInline />
      <section className="tk-sheet sr-done">
        <header>
          <h2>{e.title}</h2>
          <p>
            {formatName} · {languageName(e.language)}
            {e.subtitles ? ` with ${languageName(e.subtitles)} subtitles` : ''}
          </p>
        </header>
        <div className="sr-acts">
          <a className="ui-go" href={downloadUrl(e.video_asset_id, file)}>
            Download
          </a>
          <button
            type="button"
            className="ui-chip"
            title="A new episode with everything the same but the topic"
            onClick={onLike}
          >
            Make one like this
          </button>
          {madeLike(e) ? null : (
            <button type="button" className="ui-chip" onClick={() => setAgain((a) => !a)}>
              {again ? 'Keep this one' : 'Another voice or language'}
            </button>
          )}
        </div>
        {madeLike(e) ? <Versions e={e} /> : null}
        {again ? (
          <Told
            s={s}
            e={e}
            cost={
              prices.data
                ? `The voice and the video again · ${makePrice(e, prices.data)} credits`
                : ''
            }
            busy={make.isPending}
            error={make.error}
            canMake
            onMake={(body) => make.mutate(body)}
          />
        ) : null}
        {e.sources.length ? (
          <p className="tk-note">Facts from {[...new Set(e.sources.map(site))].join(', ')}.</p>
        ) : null}
      </section>
    </div>
  )
}

// ---------------------------------------------------------------- stopped

function Stopped({ e }: { e: EpisodeOut }) {
  const step = useEpisodeStep(e.id)
  return (
    <div className="tk-work">
      <section className="tk-job" aria-live="polite">
        <span className="tk-ring" data-state="bad" aria-hidden="true">
          <IconSpark />
        </span>
        <h2>This stopped before it was ready</h2>
        <small className="tk-pt">
          {e.problem ?? 'One of the steps did not finish.'} Nothing was charged for it.
        </small>
        <Problem error={step.error} />
        <div className="tk-again">
          <button
            type="button"
            className="ui-go"
            disabled={step.isPending}
            onClick={() => step.mutate('research')}
          >
            {step.isPending ? 'Trying again…' : 'Try again'}
          </button>
        </div>
      </section>
    </div>
  )
}
