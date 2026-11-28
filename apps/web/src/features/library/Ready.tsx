/**
 * What every Library has before the creator has made anything: the ready-made characters a
 * series can star (`series/who`), and the ready-made series, each shown by its approved pilot
 * (`series/pilots`). Nothing is stored; a click starts a series with them in Create.
 */
import type { FormatOut } from '@lumina/client'

import type { Studio } from '../../app/live'
import { openAt } from '../../app/steps'
import { Clip } from '../../ui/Img'
import { PILOT } from '../series/pilots'
import { WHO } from '../series/who'
import { Grid, Shelf } from './parts'

/** The ready-made characters: the ones with a picture of their own. */
export const READY_CAST = WHO.filter((w) => w.pic)
export type ReadyOne = (typeof READY_CAST)[number]

/** The format a ready-made character starts: the one where who "you" are is picked. */
const STARS = 'survive'

/** The ready-made series: built, listed, with a pilot, and not one the creator already has. */
export function readySeries(formats: FormatOut[], have: string[]): FormatOut[] {
  return formats.filter((f) => f.ready && f.listed !== false && PILOT[f.id] && !have.includes(f.id))
}

const pilot = (id: string) => `/series/${PILOT[id] ?? 'survive'}`
const startWith = (s: Studio, w: ReadyOne) =>
  openAt(s, 'series', `#/create?setup=${STARS}&who=${w.id}`)
const start = (s: Studio, f: FormatOut) => openAt(s, 'series', `#/create?setup=${f.id}`)

/** A ready-made character: their picture; a click starts a series starring them. */
export function ReadyCard({ w, s }: { w: ReadyOne; s: Studio }) {
  return (
    <button
      type="button"
      className="lx-card"
      aria-label={`Start a series starring ${w.name}`}
      onClick={() => startWith(s, w)}
    >
      <span className="lx-fr">
        <img src={`/series/who/${w.pic}.webp`} alt="" loading="lazy" />
      </span>
      <span className="lx-t">
        <b>{w.name}</b>
        <small>{w.line}</small>
      </span>
    </button>
  )
}

/** A ready-made series on the rail: its pilot's picture and name. */
export function ReadyRailItem({
  f,
  on,
  onPick,
}: {
  f: FormatOut
  on: boolean
  onPick: () => void
}) {
  return (
    <button type="button" className="lx-ri" aria-current={on} onClick={onPick}>
      <span className="lx-ri-st">
        <img src={`${pilot(f.id)}.webp`} alt="" />
      </span>
      <span className="lx-ri-t">
        <b>{f.name}</b>
      </span>
    </button>
  )
}

/** A ready-made series found by the search. */
export function ReadySeriesCard({ f, onOpen }: { f: FormatOut; onOpen: () => void }) {
  return (
    <button type="button" className="lx-card" onClick={onOpen}>
      <span className="lx-fr">
        <img src={`${pilot(f.id)}.webp`} alt="" loading="lazy" />
      </span>
      <span className="lx-t">
        <b>{f.name}</b>
        <small>Ready-made series</small>
      </span>
    </button>
  )
}

/**
 * A ready-made series as a kit: what it is, its pilot playing, who "you" can be in it (when the
 * format lets you pick), and how each episode of it is made, step by step.
 */
export function ReadyKit({ f, s }: { f: FormatOut; s: Studio }) {
  return (
    <>
      <section className="lx-kit lx-ready" aria-label={f.name}>
        <img className="lx-kit-bg lx-ready-bg" src={`${pilot(f.id)}.webp`} alt="" />
        <div className="lx-ready-x">
          <span className="lx-kick">Ready-made series</span>
          <h2>{f.name}</h2>
          <p>{f.line}</p>
          <div className="lx-kit-acts">
            <button type="button" className="ui-go" onClick={() => start(s, f)}>
              Start this series
            </button>
          </div>
        </div>
        <div className="lx-ready-phone">
          <Clip
            className="lx-ready-clip"
            poster={`${pilot(f.id)}.webp`}
            src={`${pilot(f.id)}.mp4`}
            tint="#111"
            playing
          />
          <span className="lx-len">The pilot</span>
        </div>
      </section>

      {f.who !== false ? (
        <Shelf title="Who “you” can be" note="Pick one and they star in every episode">
          <Grid>
            {READY_CAST.map((w) => (
              <ReadyCard key={w.id} w={w} s={s} />
            ))}
          </Grid>
        </Shelf>
      ) : null}

      {f.how?.length ? (
        <Shelf title="How each episode is made" note="You check every step">
          <ol className="lx-steps">
            {f.how.map((h, i) => (
              <li key={h.step}>
                <span className="lx-step-n">{i + 1}</span>
                <b>{h.step}</b>
                <span>{h.says}</span>
              </li>
            ))}
          </ol>
        </Shelf>
      ) : null}
    </>
  )
}
