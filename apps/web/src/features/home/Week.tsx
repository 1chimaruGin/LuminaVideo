/**
 * This week: what was worked on, day by day, in each task's lane — and, beside it, the video to
 * pick up, with its steps and a way straight back in.
 *
 * The board scrolls sideways on a phone with the lane names held at the left. While the list
 * loads it is drawn as its own shape, so nothing moves when the videos arrive.
 */
import { useMemo, useState, type CSSProperties } from 'react'

import type { ProjectOut } from '@lumina/client'

import { useLanguages, useProjects } from '../../api/queries'
import type { Studio } from '../../app/live'
import { openProject, reachedOf } from '../../app/steps'
import { ago } from '../../app/time'
import { Skeleton } from '../../ui/Img'
import { Poster } from '../projects/Poster'
import { progressOf } from '../projects/progress'
import { taskName } from './tasks'
import { layWeek, mondayOf, nowAt, touched, TRACKS, weekLabel } from './week'

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

export function Week({ s }: { s: Studio }) {
  const projects = useProjects()
  const [now] = useState(() => new Date())
  const list = projects.data
  const tracks = useMemo(() => (list ? layWeek(list, now) : []), [list, now])
  //: The video to pick up: the one last worked on, unfinished first.
  const latest = useMemo(() => {
    const all = [...(list ?? [])].sort((a, b) => touched(b).localeCompare(touched(a)))
    return all.find((p) => !p.exported?.length) ?? all[0] ?? null
  }, [list])
  const [chosen, setChosen] = useState<string | null>(null)
  const picked = list?.find((p) => p.id === chosen) ?? latest

  if (projects.isError && !list) {
    return (
      <section className="hm-week hm-week-alone">
        <div className="hm-board hm-trouble" role="alert">
          <b>Your videos could not be loaded.</b>
          <span>Check your connection, then try again.</span>
          <button type="button" className="ui-chip" onClick={() => projects.refetch()}>
            Try again
          </button>
        </div>
      </section>
    )
  }

  const today = (now.getDay() + 6) % 7
  return (
    <section className={`hm-week${picked || !list ? '' : ' hm-week-alone'}`} aria-label="This week">
      <div className="hm-board">
        <h2 className="hm-h">
          This week<span>{weekLabel(now)}</span>
        </h2>
        <div className="hm-scroll">
          <div className="hm-grid">
            <div className="hm-days">
              <span />
              {DAYS.map((d, i) => (
                <span key={d} className={i === today ? 'hm-today' : undefined}>
                  {i === today ? `${d} ${now.getDate()}` : d}
                </span>
              ))}
            </div>
            {!list ? (
              TRACKS.slice(0, 3).map((t, i) => (
                <div key={t.recipe} className="hm-track">
                  <Skeleton className="hm-skel-name" />
                  <div className="hm-lane">
                    <Skeleton
                      className="hm-skel-bar"
                      style={{ left: `${[4, 30, 52][i]}%`, width: `${[30, 22, 26][i]}%` }}
                    />
                  </div>
                </div>
              ))
            ) : tracks.length ? (
              tracks.map((t) => (
                <div
                  key={t.recipe}
                  className="hm-track"
                  style={{ '--c': t.colour } as CSSProperties}
                >
                  <b>{t.name}</b>
                  <div className="hm-lane" style={{ '--rows': t.rows } as CSSProperties}>
                    {t.bars.map((bar) => (
                      <button
                        key={bar.project.id}
                        type="button"
                        className="hm-bar"
                        aria-pressed={bar.project.id === picked?.id}
                        style={{
                          left: `${bar.left * 100}%`,
                          width: `${bar.width * 100}%`,
                          top: `calc(${bar.row} * var(--row) + 12px)`,
                        }}
                        onClick={() => setChosen(bar.project.id)}
                      >
                        <Poster project={bar.project} className="hm-bar-pic" />
                        <span>{bar.project.title || 'Untitled'}</span>
                      </button>
                    ))}
                  </div>
                </div>
              ))
            ) : (
              <p className="hm-empty">
                Nothing made this week yet. Drop a video above, or pick a task, and it shows up
                here.
              </p>
            )}
            <div className="hm-today-band" style={{ '--day': today } as CSSProperties} />
            <div className="hm-now" style={{ '--at': nowAt(now) } as CSSProperties} />
          </div>
        </div>
      </div>
      {!list ? (
        <aside className="hm-insp" aria-busy="true">
          <Skeleton className="hm-skel-pic" />
          <Skeleton className="hm-skel-line" />
          <Skeleton className="hm-skel-line short" />
        </aside>
      ) : picked ? (
        <Inspector s={s} project={picked} />
      ) : null}
    </section>
  )
}

/** One video: its picture, what it is, how far it has got, and the way back in. */
function Inspector({ s, project: p }: { s: Studio; project: ProjectOut }) {
  const languages = useLanguages()
  const language = languages.data?.find((l) => l.code === p.language)?.english ?? p.language
  const exported = Boolean(p.exported?.length)
  const { steps, at } = progressOf(p, reachedOf(p.id))
  const onWeek = Date.parse(touched(p)) >= mondayOf(new Date()).getTime()
  return (
    <aside className="hm-insp" aria-label="Pick up where you left off">
      {onWeek ? null : <small className="hm-insp-kick">Pick up where you left off</small>}
      <Poster project={p} className="hm-insp-pic" />
      <div>
        <h3>{p.title || 'Untitled'}</h3>
        <p className="hm-insp-sub">
          {taskName(p.recipe === 'explainer' ? 'series' : p.recipe)} · {language} ·{' '}
          {ago(touched(p))}
        </p>
      </div>
      <ol className="hm-checks">
        {steps.map((label, i) => (
          <li key={`${label}${i}`} data-state={i < at ? 'done' : i === at ? 'now' : undefined}>
            {label}
          </li>
        ))}
      </ol>
      <button
        type="button"
        className="ui-go hm-insp-go"
        onClick={() => openProject(s, p.id, p.recipe, exported)}
      >
        {exported ? 'Open' : 'Continue'}
      </button>
    </aside>
  )
}
