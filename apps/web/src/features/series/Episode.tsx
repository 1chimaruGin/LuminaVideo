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
  WAITING,
  useBeginNow,
  useEditEpisode,
  useEpisode,
  useEpisodeStep,
  useSeriesFormats,
  useSeriesPrices,
  useShows,
  WORKING,
} from '../../api/queries'
import { IconBack, IconCheck, IconSeries, IconSpark } from '../../ui/icons'
import { ConBoard, ConMake, ConScript, isLongCon } from './ConSteps'
import { madeAs } from './Create'
import { EpisodeHead, ExplainerFacts, isExplainer } from './ExplainerSteps'
import { Board, Clips, RecipeScript, Versions } from './RecipeSteps'
import { languageName } from './told'
import { whoName } from './who'

const STEPS = ['Topic', 'Facts', 'Script', 'Pictures & voice', 'Watch'] as const
/** Made like a sample, the pictures are approved before anything moves (`RecipeSteps`). */
const LIKE_STEPS = ['Topic', 'Facts', 'Script', 'Storyboard', 'Animate', 'Watch'] as const
/** Told in the creator's own words: nothing is looked up, the director plans the shots. */
const OWN_STEPS = ['Your script', 'Shots', 'Storyboard', 'Animate', 'Watch'] as const
/** The Long Con: nothing moves; the pictures approved, everyone is recorded in their voice. */
const CON_STEPS = ['Topic', 'Facts', 'Script', 'Storyboard', 'Voices', 'Watch'] as const

/** Made from the creator's own script (`recipe.stage`), not a topic. */
export function ownScript(e: EpisodeOut): boolean {
  return Boolean((e.character as { script?: unknown } | null)?.script)
}

/** A series made like a sample is known by its look, not by who "you" is. */
/** Made in a recipe: a sample's, or a built-in format's (Could You Survive? since 6 Nov 2026). Episodes
 *  made before keep the old steps. */
export function madeLike(e: EpisodeOut): boolean {
  return (
    e.format === 'recipe' ||
    e.format === 'long_con' ||
    Boolean((e.character as { recipe?: unknown } | null)?.recipe)
  )
}

/** Which step an episode is at, by its state. */
function stepOf(e: EpisodeOut | null): number {
  if (!e) return 0
  if (madeLike(e) && ownScript(e)) {
    const at = { writing: 1, script: 1, drawing: 2, board: 2, animating: 3, clips: 3 }[e.state]
    return at ?? (['rendering', 'ready'].includes(e.state) ? 4 : 0)
  }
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
  id,
  onBack,
  onLike,
}: {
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
  const angle = (e?.character as { explainer?: { name?: string } } | null)?.explainer?.name
  const formatName = isExplainer(e)
    ? ['Explainer', angle].filter(Boolean).join(' · ')
    : (formats.data?.find((f) => f.id === e?.format)?.name ?? 'Series')
  const showName = e?.show_id ? shows.data?.find((x) => x.id === e.show_id)?.name : undefined
  //: Made in steps (a Story, an Explainer, The Long Con, one made like a video): the shared head.
  //: The older formats keep their bar.
  const stepped = Boolean(e && (isExplainer(e) || madeLike(e)))

  return (
    <div className={`tk sr-ep${stepped ? ' ex' : ''}`}>
      {e && stepped ? (
        <EpisodeHead e={e} made={madeAs(e, showName)} onBack={onBack} />
      ) : (
        <div className="tk-bar">
          <button type="button" className="tk-back" aria-label="Back to Create" onClick={onBack}>
            <IconBack />
          </button>
          <span className="tk-ico" aria-hidden="true">
            <IconSeries />
          </span>
          <span className="tk-name">
            <b>{title}</b>
            <small>
              {showName ?? formatName}
              {e ? ` · ${whoName(e.character)} · ${languageName(e.language)}` : ''}
            </small>
          </span>
          <nav className="tk-steps" aria-label="Steps">
            {(e && ownScript(e)
              ? OWN_STEPS
              : e && isLongCon(e)
                ? CON_STEPS
                : e && madeLike(e)
                  ? LIKE_STEPS
                  : STEPS
            ).map((label, i) => {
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
      )}

      {e && (e.character as { autopilot?: unknown } | null)?.autopilot && e.state !== 'ready' ? (
        <div className="sr-pilot-on" role="status">
          <span>
            <b>Autopilot</b>{' '}
            {e.state === WAITING
              ? 'will make this episode when the one before it is ready.'
              : e.problem?.startsWith('Autopilot stopped')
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
        ) : e.state === WAITING ? (
          <Waiting e={e} />
        ) : ownScript(e) && ['facts', 'failed'].includes(e.state) ? (
          <Stopped e={e} />
        ) : e.state === 'facts' && isExplainer(e) ? (
          <ExplainerFacts e={e} />
        ) : e.state === 'facts' ? (
          <Facts e={e} />
        ) : e.state === 'script' && isLongCon(e) ? (
          <ConScript e={e} />
        ) : e.state === 'script' && madeLike(e) ? (
          <RecipeScript e={e} />
        ) : e.state === 'board' && isLongCon(e) ? (
          <ConBoard e={e} />
        ) : e.state === 'board' ? (
          <Board e={e} />
        ) : e.state === 'clips' && isLongCon(e) ? (
          <ConMake e={e} />
        ) : e.state === 'clips' ? (
          <Clips e={e} />
        ) : e.state === 'ready' ? (
          <Watch
            e={e}
            formatName={stepped ? madeAs(e, showName) : (showName ?? formatName)}
            onLike={() => onLike(e)}
          />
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
          Close the tab at any step: the work keeps going, and the episode waits in Create.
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
      ['Searching the web', 'Official and expert sources, encyclopedias, newspapers'],
      ['Writing the fact sheet', 'Only what reliable sources agree on'],
    ],
  },
  writing: {
    h: 'Writing the script',
    rows: [
      ['The story', 'One point, told step by step, only from the facts'],
      ['Lines and shots', 'A line for every picture, and what each one shows'],
    ],
  },
  making: {
    h: 'Drawing, voicing and scoring',
    rows: [
      ['Pictures', 'Every shot, in the look you picked'],
      ['Voice', 'Every line, in the voice you picked'],
      ['Music and subtitles', 'Quiet music under the voice, and the words underneath'],
    ],
  },
  rendering: {
    h: 'Putting the video together',
    rows: [['Every frame', 'The pictures, the voice, the subtitles and the music']],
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

/** The creator's own script: the words stay, the director plans the shots. */
const PLANNING = {
  h: 'Planning the shots',
  rows: [
    ['Your lines', 'Kept word for word, a shot for each'],
    ['The shots', 'Who is in each picture, what moves, and the camera'],
  ] as [string, string][],
}

function Working({ e }: { e: EpisodeOut }) {
  const w = e.state === 'writing' && ownScript(e) ? PLANNING : (WORK[e.state] ?? WORK.researching!)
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
        <p className="tk-note">You can close this tab. It carries on, and waits in Create.</p>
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

// ------------------------------------------------------------------ watch

function Watch({
  e,
  formatName,
  onLike,
}: {
  e: EpisodeOut
  formatName: string
  onLike: () => void
}) {
  if (!e.video_asset_id) return <Stopped e={e} />
  const file = (e.title || 'episode').replace(/[^\w\- ]+/g, '').slice(0, 60) || 'episode'
  return (
    <div className="sr-watchpage">
      <video className="sr-player" src={assetUrl(e.video_asset_id)} controls playsInline />
      <section className="tk-sheet sr-done">
        <header>
          {/* The title is in the head above (`EpisodeHead`) for one made in steps. */}
          <h2>{madeLike(e) || isExplainer(e) ? 'Your video is ready' : e.title}</h2>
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
        </div>
        {madeLike(e) ? <Versions e={e} /> : null}
        {e.sources.length ? (
          <p className="tk-note">Facts from {[...new Set(e.sources.map(site))].join(', ')}.</p>
        ) : null}
      </section>
    </div>
  )
}

// ---------------------------------------------------------------- stopped

/** One of several asked for at once, waiting for the one before it; or started now. */
function Waiting({ e }: { e: EpisodeOut }) {
  const begin = useBeginNow(e.id)
  const prices = useSeriesPrices().data
  //: Nothing is looked up for a story, an ad or the creator's own script: it starts at its script.
  const facts = !ownScript(e) && !(e.character as { story?: unknown } | null)?.story
  const price = prices ? (facts ? prices.research : prices.write) : null
  return (
    <div className="tk-work">
      <section className="tk-job" aria-live="polite">
        <span className="tk-ring" aria-hidden="true">
          <IconSpark />
        </span>
        <h2>Waiting its turn</h2>
        <small className="tk-pt">
          {e.problem ??
            'Autopilot makes your episodes one after another. Start this one now if you don’t want to wait.'}
        </small>
        <Problem error={begin.error} />
        <div className="tk-again">
          <button
            type="button"
            className="ui-go"
            disabled={begin.isPending}
            onClick={() => begin.mutate()}
          >
            {begin.isPending ? 'Starting…' : 'Start it now'}
          </button>
        </div>
        {price !== null ? (
          <p className="tk-note">
            {facts ? 'Facts' : 'Script'} · {price} credits now · each step after says its price
          </p>
        ) : null}
      </section>
    </div>
  )
}

function Stopped({ e }: { e: EpisodeOut }) {
  const step = useEpisodeStep(e.id)
  //: Nothing was looked up for the creator's own script: it starts again at its shots.
  const first = ownScript(e) ? 'write' : 'research'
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
            onClick={() => step.mutate(first)}
          >
            {step.isPending ? 'Trying again…' : 'Try again'}
          </button>
        </div>
      </section>
    </div>
  )
}
