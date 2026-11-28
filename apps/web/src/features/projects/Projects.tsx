/**
 * Projects: everything the creator has made, and the way back into what is unfinished — the tasks'
 * videos, and the episodes made in Create and the Splits too (`Made`), as Home's week lists them.
 *
 * From the top: the counts, then the video to pick up (its steps, what is happening to it now, Continue), two more
 * still in progress, then the whole library — by task, searchable, newest or oldest first, this week apart from
 * earlier. Every card renames in place and deletes after asking on the card itself (there is no undo).
 * With only a few of their own (or none), the examples made with Lumina follow them (`Examples`), each
 * with "Make one like this", so the page is never a blank box.
 */
import { useMemo, useRef, useState, type CSSProperties } from 'react'

import type { ProjectOut } from '@lumina/client'

import {
  useDeleteProject,
  useEpisodes,
  useLanguages,
  useProjects,
  useRenameProject,
  useSplits,
} from '../../api/queries'
import type { Studio } from '../../app/live'
import { laneOfProject, openProject, reachedOf } from '../../app/steps'
import { ago } from '../../app/time'
import { Skeleton } from '../../ui/Img'
import { Examples } from '../home/Examples'
import { TASKS } from '../home/tasks'
import { itemsOf, mondayOf, TRACKS, type Item } from '../home/week'
import { MadeCard, stateOfItem } from './Made'
import { Poster } from './Poster'
import {
  lengthOf,
  preparing,
  progressOf,
  stateName,
  stateOf,
  touched,
  type State,
} from './progress'
import '../home/home.css'
import './projects.css'

const STATE_COLOURS: Record<State, string> = {
  exported: '#39c07f',
  preparing: '#ffc46b',
  failed: '#ff8a80',
  working: '#ffc46b',
  draft: 'rgba(255,255,255,0.45)',
}

/** A task's name, colour and icon, by the server's lane id. */
const taskOf = (recipe: string) => {
  const track = TRACKS.find((t) => t.recipe === recipe)
  const task = TASKS.find((t) => t.id === recipe)
  return {
    name: track?.name ?? task?.name ?? recipe,
    colour: track?.colour ?? '#9aa',
    Icon: task?.icon,
  }
}

/** Fewer of their own than this, and the examples made with Lumina follow them. */
const FEW = 6

export function Projects({ s }: { s: Studio }) {
  const projects = useProjects()
  const languages = useLanguages()
  const [tool, setTool] = useState('all')
  const [find, setFind] = useState('')
  const [oldest, setOldest] = useState(false)
  const episodes = useEpisodes()
  const splits = useSplits()
  const rows = useMemo(() => projects.data ?? [], [projects.data])
  //: Everything made, the tasks' videos and Create's alike. A list that fails to load (Series,
  //: Split) is left out rather than holding the page, as on Home.
  const items = useMemo(
    () => itemsOf(rows, episodes.data ?? [], splits.data ?? []),
    [rows, episodes.data, splits.data],
  )
  const open = (p: ProjectOut) =>
    openProject(s, p.id, laneOfProject(p), Boolean(p.exported?.length))
  //: A language in its own script ("မြန်မာ"), as the server names it.
  const own = (code: string) =>
    languages.data?.find((l) => l.code === code)?.name ?? code.toUpperCase()

  const unfinished = useMemo(
    () =>
      [...rows]
        .filter((p) => stateOf(p) !== 'exported')
        .sort((a, b) => touched(b).localeCompare(touched(a))),
    [rows],
  )
  const monthStart = new Date(new Date().getFullYear(), new Date().getMonth(), 1).getTime()
  const minutes = Math.round(
    rows
      .filter((p) => Date.parse(p.created_at) >= monthStart)
      .reduce((n, p) => n + (p.source_duration_ms ?? 0), 0) / 60000,
  )

  if (projects.isError && !projects.data) {
    return (
      <div className="pr">
        <Head s={s} />
        <div className="pr-trouble" role="alert">
          <b>Your videos could not be loaded.</b>
          <span>Check your connection, then try again.</span>
          <button type="button" className="ui-chip" onClick={() => projects.refetch()}>
            Try again
          </button>
        </div>
      </div>
    )
  }

  if (!projects.data || episodes.isPending || splits.isPending) {
    return (
      <div className="pr" aria-busy="true" aria-label="Loading your videos">
        <Head s={s} />
        <Skeleton className="pr-skel-feat" />
        <div className="pr-grid">
          {[0, 1, 2, 3].map((k) => (
            <Skeleton key={k} className="pr-skel-card" />
          ))}
        </div>
      </div>
    )
  }

  if (!items.length) {
    return (
      <div className="pr">
        <Head s={s} />
        <div className="pr-first">
          <b>Nothing here yet</b>
          <span>Every video you make shows up here, with the way back into it.</span>
          <button type="button" className="ui-go" onClick={() => s.go('home')}>
            Make your first video
          </button>
        </div>
        <Examples />
      </div>
    )
  }

  const tools = TRACKS.map((t) => ({
    ...t,
    count: items.filter((x) => x.lane === t.recipe).length,
  })).filter((t) => t.count)
  const on = tools.some((t) => t.recipe === tool) ? tool : 'all'
  const needle = find.trim().toLowerCase()
  const languageOf = (x: Item) =>
    x.kind === 'project' ? x.project.language : x.kind === 'episode' ? x.episode.language : ''
  const listed = items
    .filter((x) => on === 'all' || x.lane === on)
    .filter(
      (x) =>
        !needle ||
        `${x.title} ${taskOf(x.lane).name} ${languageOf(x) ? own(languageOf(x)) : ''}`
          .toLowerCase()
          .includes(needle),
    )
    .sort((a, b) => (oldest ? -1 : 1) * b.to.localeCompare(a.to))
  const monday = mondayOf(new Date()).getTime()
  const groups: [string, Item[]][] = [
    ['This week', listed.filter((x) => Date.parse(x.to) >= monday)],
    ['Earlier', listed.filter((x) => Date.parse(x.to) < monday)],
  ]
  //: Finished: exported, an episode ready to watch, a split cut.
  const done = items.filter((x) =>
    x.kind === 'project' ? stateOf(x.project) === 'exported' : stateOfItem(x) === 'exported',
  ).length
  if (oldest) groups.reverse()
  const [first, ...more] = unfinished

  return (
    <div className="pr">
      <Head
        s={s}
        stats={[
          [items.length, items.length === 1 ? 'video' : 'videos'],
          [items.length - done, 'in progress'],
          [done, 'finished'],
          ...(minutes ? ([[`${minutes} min`, 'of video this month']] as [string, string][]) : []),
        ]}
      />

      {first ? <Feature p={first} onOpen={() => open(first)} /> : null}
      {more.length ? (
        <div className="pr-also">
          {more.slice(0, 2).map((p) => (
            <Row key={p.id} p={p} onOpen={() => open(p)} />
          ))}
        </div>
      ) : null}

      <div className="pr-libhead">
        <h2>Your library</h2>
        <div className="pr-tools">
          <label className="pr-search">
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
              value={find}
              onChange={(e) => setFind(e.target.value)}
              placeholder="Search your videos"
              aria-label="Search your videos"
            />
          </label>
          <button type="button" className="pr-sort" onClick={() => setOldest((o) => !o)}>
            {oldest ? 'Oldest first' : 'Newest first'}
          </button>
        </div>
      </div>
      {tools.length > 1 ? (
        <div className="pr-tabs" role="group" aria-label="Task">
          <button type="button" aria-pressed={on === 'all'} onClick={() => setTool('all')}>
            All<b>{items.length}</b>
          </button>
          {tools.map((t) => {
            const { Icon } = taskOf(t.recipe)
            return (
              <button
                key={t.recipe}
                type="button"
                aria-pressed={on === t.recipe}
                onClick={() => setTool(t.recipe)}
              >
                {Icon ? <Icon /> : null}
                {t.name}
                <b>{t.count}</b>
              </button>
            )
          })}
        </div>
      ) : null}

      {listed.length ? (
        groups.map(([name, list]) =>
          list.length ? (
            <section key={name} aria-label={name}>
              <div className="pr-wk">
                <h2>{name}</h2>
                <span>{list.length === 1 ? '1 video' : `${list.length} videos`}</span>
              </div>
              <div className="pr-grid">
                {list.map((x) =>
                  x.kind === 'project' ? (
                    <Card
                      key={x.id}
                      p={x.project}
                      language={own(x.project.language)}
                      onOpen={() => open(x.project)}
                    />
                  ) : (
                    <MadeCard
                      key={`${x.kind}:${x.id}`}
                      x={x}
                      s={s}
                      task={taskOf(x.lane)}
                      colour={taskOf(x.lane).colour}
                      stateColour={(st) => STATE_COLOURS[st]}
                      language={languageOf(x) ? own(languageOf(x)) : ''}
                    />
                  ),
                )}
              </div>
            </section>
          ) : null,
        )
      ) : (
        <p className="pr-none">
          {needle ? `Nothing called “${find.trim()}”.` : 'No videos of this task yet.'}
        </p>
      )}

      {items.length < FEW ? <Examples /> : null}
    </div>
  )
}

function Head({ s, stats }: { s: Studio; stats?: [string | number, string][] }) {
  return (
    <div className="pr-head">
      <div>
        <span className="pr-eyebrow">Projects</span>
        <h1>Everything you&rsquo;ve made</h1>
        {stats ? (
          <div className="pr-stats">
            {stats.map(([n, what]) => (
              <span key={what}>
                <b>{n}</b> {what}
              </span>
            ))}
          </div>
        ) : null}
      </div>
      <button type="button" className="ui-go pr-new" onClick={() => s.go('home')}>
        New video
      </button>
    </div>
  )
}

function Steps({ steps, at }: { steps: string[]; at: number }) {
  return (
    <ol className="pr-steps" style={{ '--n': steps.length } as CSSProperties}>
      {steps.map((label, k) => (
        <li key={`${label}${k}`} data-state={k < at ? 'done' : k === at ? 'now' : undefined}>
          <span>{label}</span>
        </li>
      ))}
    </ol>
  )
}

/** What is happening to it now, in a sentence or two. */
function nextUp(p: ProjectOut, steps: string[], at: number): [string, string] {
  const state = stateOf(p)
  const prep = preparing(p)
  if (state === 'preparing') {
    return [
      'Lumina is getting it ready',
      prep
        ? `${prep.done} of ${prep.of} steps done. You can close the tab; it keeps going.`
        : 'You can close the tab; it keeps going.',
    ]
  }
  if (state === 'failed')
    return ['A step didn’t finish', 'Open it to see why, and try that step again.']
  if (state === 'draft') return ['Not started yet', 'Open it to give it what it needs.']
  return [`Next: ${steps[at] ?? 'Export'}`, 'Everything so far is saved.']
}

function Feature({ p, onOpen }: { p: ProjectOut; onOpen: () => void }) {
  const { steps, at } = progressOf(p, reachedOf(p.id))
  const [head, line] = nextUp(p, steps, at)
  const task = taskOf(laneOfProject(p))
  const state = stateOf(p)
  return (
    <article className="pr-feat" style={{ '--c': task.colour } as CSSProperties}>
      <div className="pr-feat-pic">
        <Poster project={p} eager />
        <span className="pr-pill" style={{ '--s': STATE_COLOURS[state] } as CSSProperties}>
          <i />
          {stateName(p)}
        </span>
      </div>
      <div className="pr-feat-body">
        <span className="pr-eyebrow">Pick up where you left off</span>
        <h3>{p.title || 'Untitled'}</h3>
        <div className="pr-sub">
          {[task.name, lengthOf(p.source_duration_ms), ago(touched(p))].filter(Boolean).join(' · ')}
        </div>
        <Steps steps={steps} at={at} />
        <div className="pr-next">
          <b>{head}</b>
          {line}
        </div>
        <div className="pr-acts">
          <button type="button" className="ui-go" onClick={onOpen}>
            Continue
          </button>
        </div>
      </div>
    </article>
  )
}

function Row({ p, onOpen }: { p: ProjectOut; onOpen: () => void }) {
  const { steps, at } = progressOf(p, reachedOf(p.id))
  const task = taskOf(laneOfProject(p))
  return (
    <button
      type="button"
      className="pr-row"
      onClick={onOpen}
      style={{ '--c': task.colour } as CSSProperties}
    >
      <Poster project={p} className="pr-row-pic" />
      <span className="pr-row-what">
        <b>{p.title || 'Untitled'}</b>
        <small>
          {task.name} · {stateName(p).toLowerCase()} · {ago(touched(p))}
        </small>
        <span
          className="pr-dots"
          aria-label={`Step ${Math.min(at + 1, steps.length)} of ${steps.length}`}
        >
          {steps.map((label, k) => (
            <i key={`${label}${k}`} data-state={k < at ? 'done' : k === at ? 'now' : undefined} />
          ))}
        </span>
      </span>
      <span className="ui-chip pr-row-go">Continue</span>
    </button>
  )
}

function Card({ p, language, onOpen }: { p: ProjectOut; language: string; onOpen: () => void }) {
  const remove = useDeleteProject()
  const [asking, setAsking] = useState(false)
  const task = taskOf(laneOfProject(p))
  const state = stateOf(p)
  const busy = remove.isPending
  return (
    <div
      className="pr-card"
      data-busy={busy || undefined}
      style={{ '--c': task.colour } as CSSProperties}
    >
      <span className="pr-card-v">
        <Poster project={p} />
        {task.Icon ? (
          <span className="pr-ring" title={task.name}>
            <task.Icon />
          </span>
        ) : null}
        {p.source_duration_ms ? (
          <span className="pr-len">{lengthOf(p.source_duration_ms)}</span>
        ) : null}
      </span>
      {/* Over the picture and the name, so either opens it; rename and delete paint above it. */}
      <button
        type="button"
        className="pr-card-open"
        onClick={onOpen}
        aria-label={`Open ${p.title}`}
      />
      <span className="pr-card-info">
        <Title p={p} />
        <small>
          {task.name} · {ago(touched(p))}
        </small>
        <span className="pr-card-foot">
          <span className="pr-state" style={{ '--s': STATE_COLOURS[state] } as CSSProperties}>
            <i />
            {stateName(p)}
          </span>
          <span className="pr-lang">{language}</span>
        </span>
      </span>
      <button
        type="button"
        className="pr-bin"
        onClick={() => setAsking((a) => !a)}
        aria-label={asking ? `Keep ${p.title}` : `Delete ${p.title}`}
        title="Delete"
      >
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3" />
        </svg>
      </button>
      {asking ? (
        <div className="pr-sure" role="alertdialog" aria-label={`Delete ${p.title}?`}>
          <b>Delete this video?</b>
          <small>It and everything made for it go. Credits it is holding come back.</small>
          <span>
            <button type="button" className="ui-chip" onClick={() => setAsking(false)}>
              Keep
            </button>
            <button
              type="button"
              className="ui-chip pr-delete"
              disabled={busy}
              onClick={() => remove.mutate(p.id, { onSettled: () => setAsking(false) })}
            >
              {busy ? 'Deleting…' : 'Delete'}
            </button>
          </span>
        </div>
      ) : null}
    </div>
  )
}

/** The name, renamed in place: the pencil opens a box; Enter or leaving keeps it, Escape puts it back. */
function Title({ p }: { p: ProjectOut }) {
  const rename = useRenameProject(p.id)
  const [draft, setDraft] = useState<string | null>(null)
  const settled = useRef(false)
  const done = (keep: boolean) => {
    if (settled.current || draft === null) return
    settled.current = true
    const title = draft.trim()
    if (keep && title && title !== p.title) rename.mutate(title)
    setDraft(null)
  }
  if (draft !== null) {
    return (
      <input
        className="pr-rename"
        aria-label="Video name"
        value={draft}
        maxLength={80}
        autoFocus
        onFocus={(e) => e.currentTarget.select()}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={() => done(true)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') done(true)
          if (e.key === 'Escape') done(false)
        }}
      />
    )
  }
  return (
    <span className="pr-title">
      <b>{p.title || 'Untitled'}</b>
      <button
        type="button"
        className="pr-pencil"
        aria-label={`Rename ${p.title}`}
        title="Rename"
        onClick={() => {
          settled.current = false
          setDraft(p.title)
        }}
      >
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <path d="M4 20h4L19 9l-4-4L4 16z" />
        </svg>
      </button>
    </span>
  )
}
