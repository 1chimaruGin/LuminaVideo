/**
 * An Explainer's own steps (`research/ui/explain3`, approved 9 Nov 2026):
 *
 *   Facts → Script → Storyboard → Video     (a script of the creator's own skips Facts)
 *
 * The head names it the way it was told — "Explainer · Origins · Collage · M1, Burmese with
 * English subtitles" — over a step bar. Facts are a visible step of their own: every line the
 * script may use, each to change or drop, what Lumina will never say, and the sources they came
 * from, beside what writing the script costs.
 */
import { useEffect, useState } from 'react'

import type { EpisodeOut } from '@lumina/client'

import { messageOf, shortfallOf } from '../../api/errors'
import {
  useCredits,
  useEditEpisode,
  useEpisodeStep,
  useSeriesPrices,
  useVoices,
} from '../../api/queries'
import { IconBack, IconCheck, IconClose } from '../../ui/icons'
import { bareName } from '../voice/voices'
import { pageName, parse, print, site, type Sheet } from './facts'
import { languageName } from './told'
import { lookName } from './who'

type Plan = { explainer?: { angle?: string; name?: string }; look?: string; script?: unknown }

export function isExplainer(e: EpisodeOut | null): boolean {
  return Boolean(e && (e.format === 'explainer' || (e.character as Plan | null)?.explainer))
}

const STEPS = ['Facts', 'Script', 'Storyboard', 'Video']
/** A Story, or a script of the creator's own: nothing is looked up, so there is no Facts step. */
const NO_FACTS = ['Script', 'Storyboard', 'Video']
const OWN = ['Your script', 'Storyboard', 'Video']
/** An ad (Create → Ads): written from the creator's product, its shots drawn from their photo. */
const AD = ['Script', 'Shots', 'Video']

/** Which step it is at, by its state. */
function stepOf(e: EpisodeOut, facts: boolean): number {
  const at =
    {
      researching: 0,
      facts: 0,
      writing: 1,
      script: 1,
      drawing: 2,
      board: 2,
      animating: 3,
      clips: 3,
      rendering: 3,
      ready: 3,
    }[e.state] ?? 0
  return facts ? at : Math.max(0, at - 1)
}

const PEN = () => (
  <svg
    width="15"
    height="15"
    viewBox="0 0 16 16"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.5"
    aria-hidden="true"
  >
    <path d="M10.5 2.5l3 3L6 13H3v-3z" />
  </svg>
)

/** The head of every episode made in steps — a Story, an Explainer, The Long Con, one made like
 *  a video: its title, how it was made ("Story · Comedy · Caveman · M1, English"), and its steps. */
export function EpisodeHead({
  e,
  made,
  onBack,
}: {
  e: EpisodeOut
  /** What it was made as, as Create names it (`madeAs`). */
  made: string
  onBack: () => void
}) {
  const p = (e.character ?? {}) as Plan
  const own = Boolean(p.script)
  const facts = !own && e.format !== 'story' && e.format !== 'ad'
  const steps = own ? OWN : e.format === 'ad' ? AD : facts ? STEPS : NO_FACTS
  const at = stepOf(e, facts)
  //: The voice by its name; one no longer offered by what its id says, unless that is only an id.
  const voices = useVoices(e.language)
  const named = voices.data?.find((v) => v.id === e.voice)?.name
  const bare = e.voice ? bareName(e.voice) : ''
  const voice = named || (/^[A-Za-z0-9]{16,}$/.test(bare) ? null : bare)
  const look = lookName(p)
  const told = [
    made,
    //: Said once: The Long Con's look is its name.
    look && !made.includes(look) ? look : null,
    [
      voice,
      `${languageName(e.language)}${e.subtitles ? ` with ${languageName(e.subtitles)} subtitles` : ''}`,
    ]
      .filter(Boolean)
      .join(', '),
  ]
    .filter(Boolean)
    .join(' · ')
  return (
    <header className="ex-head">
      <button type="button" className="sr-back" onClick={onBack}>
        <IconBack />
        Create
      </button>
      <h1>{e.title || e.topic}</h1>
      <p className="ex-meta">{told}</p>
      <ol className="ex-steps" aria-label="Steps">
        {steps.map((name, i) => {
          const done = i < at || (e.state === 'ready' && i === at)
          return (
            <li
              key={name}
              data-at={done ? 'done' : i === at ? 'now' : undefined}
              aria-current={i === at && !done ? 'step' : undefined}
            >
              <i>{done ? <IconCheck /> : i + 1}</i>
              {name === 'Storyboard' ? (
                <>
                  <span className="ex-wide">Storyboard</span>
                  <span className="ex-narrow">Board</span>
                </>
              ) : name === 'Your script' ? (
                <>
                  <span className="ex-wide">Your script</span>
                  <span className="ex-narrow">Script</span>
                </>
              ) : (
                name
              )}
            </li>
          )
        })}
      </ol>
    </header>
  )
}

// ------------------------------------------------------------------ facts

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

export function ExplainerFacts({ e }: { e: EpisodeOut }) {
  const prices = useSeriesPrices()
  const credits = useCredits()
  const edit = useEditEpisode(e.id)
  const step = useEpisodeStep(e.id)
  const [sheet, setSheet] = useState(() => parse(e.facts))
  useEffect(() => setSheet(parse(e.facts)), [e.facts])
  const [open, setOpen] = useState<number | null>(null)
  const [draft, setDraft] = useState('')
  //: Every change is kept at once, so nothing is lost when the page is left.
  const keep = (next: Sheet) => {
    setSheet(next)
    edit.mutate({ facts: print(next) })
  }
  const done = () => {
    if (open === null) return
    const rows = sheet.rows.map((r, k) => (k === open ? { ...r, text: draft.trim() } : r))
    setOpen(null)
    keep({ ...sheet, rows: rows.filter((r) => r.text) })
  }
  const facts = sheet.rows.length
  const write = () => step.mutate('write')
  const n = e.sources.length
  return (
    <div className="ex-two">
      <section className="ex-card" aria-label="The facts">
        <div className="ex-ch">
          <h2>The facts</h2>
          <span>{n ? `checked against ${n} sources · ` : ''}change or drop any line</span>
          <button
            type="button"
            className="ex-add"
            onClick={() => {
              const rows = [...sheet.rows, { tag: 'Added', text: '' }]
              setSheet({ ...sheet, rows })
              setOpen(rows.length - 1)
              setDraft('')
            }}
          >
            + Add a fact
          </button>
        </div>
        {e.problem ? <p className="tk-problem">{e.problem}</p> : null}
        {sheet.rows.map((r, k) => (
          <div key={k} className="ex-fact" data-open={open === k || undefined}>
            <span className="ex-tag">{r.tag}</span>
            {open === k ? (
              <textarea
                autoFocus
                rows={Math.min(10, Math.ceil(draft.length / 60) + 1)}
                maxLength={800}
                value={draft}
                aria-label={`Fact ${k + 1}`}
                onChange={(ev) => setDraft(ev.target.value)}
                onKeyDown={(ev) => {
                  if (ev.key === 'Enter' && (ev.metaKey || ev.ctrlKey)) done()
                  if (ev.key === 'Escape') {
                    setOpen(null)
                    if (!r.text) setSheet({ ...sheet, rows: sheet.rows.filter((_, j) => j !== k) })
                  }
                }}
              />
            ) : (
              <p>{r.text}</p>
            )}
            <span className="ex-acts">
              {open === k ? (
                <button type="button" className="ex-ib" aria-label="Done" onClick={done}>
                  <IconCheck />
                </button>
              ) : (
                <button
                  type="button"
                  className="ex-ib"
                  aria-label={`Change fact ${k + 1}`}
                  onClick={() => {
                    setOpen(k)
                    setDraft(r.text)
                  }}
                >
                  <PEN />
                </button>
              )}
              <button
                type="button"
                className="ex-ib"
                aria-label={`Drop fact ${k + 1}`}
                onClick={() => {
                  setOpen(null)
                  keep({ ...sheet, rows: sheet.rows.filter((_, j) => j !== k) })
                }}
              >
                <IconClose />
              </button>
            </span>
          </div>
        ))}
        {sheet.never.length ? (
          <div className="ex-never">
            <b>Lumina will never say</b>
            <ul>
              {sheet.never.map((x, k) => (
                <li key={k}>
                  <span>{x}</span>
                  <button
                    type="button"
                    className="ex-ib"
                    aria-label={`Allow: ${x.slice(0, 40)}`}
                    title="Take this off the list"
                    onClick={() => keep({ ...sheet, never: sheet.never.filter((_, j) => j !== k) })}
                  >
                    <IconClose />
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </section>

      <div className="ex-side">
        {n ? (
          <section className="ex-card" aria-label="Sources">
            <div className="ex-ch">
              <h2>Sources</h2>
              <span>{n}</span>
            </div>
            <div className="ex-src">
              {e.sources.map((x) => {
                const where = site(x)
                return (
                  <a key={x} href={x} target="_blank" rel="noreferrer" title={x}>
                    <span className="ex-fav" aria-hidden="true">
                      {where.charAt(0).toUpperCase()}
                    </span>
                    <span>
                      <b>{pageName(x) ?? where}</b>
                      <small>{where}</small>
                    </span>
                  </a>
                )
              })}
            </div>
          </section>
        ) : null}
        <aside className="sx-plan ex-next" aria-label="Next">
          <span className="sx-plab">Next</span>
          <div className="sx-big">
            <b>{prices.data?.write ?? '…'}</b>
            <span>credits to write the script</span>
          </div>
          <div className="sx-bal">
            <span>Lumina writes only from these {facts} facts</span>
            {credits.data ? (
              <span>
                You have <b>{credits.data.available}</b>
              </span>
            ) : null}
          </div>
          <Problem error={edit.error ?? step.error} />
          <button
            type="button"
            className="ui-go sx-go"
            disabled={!facts || open !== null || step.isPending || edit.isPending}
            onClick={write}
          >
            {step.isPending ? 'Starting…' : 'Write the script'}
            {prices.data ? <em>{prices.data.write}</em> : null}
          </button>
          <button
            type="button"
            className="ui-chip ex-again"
            disabled={step.isPending}
            onClick={() => step.mutate('research')}
          >
            Look again for facts{prices.data ? ` · ${prices.data.research}` : ''}
          </button>
        </aside>
      </div>
    </div>
  )
}
