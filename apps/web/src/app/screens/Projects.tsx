/**
 * Your videos.
 *
 * Series memory is the point: episodes belong to a channel and inherit its look, so they are
 * shown as a run of episodes rather than a folder of files.
 */
import { useMemo, useState } from 'react'

import type { ProjectOut } from '@lumina/client'

import { useDeleteProject, useProjects } from '../../api/queries'
import { Cover } from '../Cover'
import { RECIPES, SHAPES, shapeOf } from '../data'
import { View } from '../Shell'
import { IconPlus, IconTrash } from '../icons'
import { LoadError } from '../Trouble'
import { ago } from '../time'

/**
 * A plate per project.
 *
 * Derived from the id rather than stored: it has to be stable across reloads, and a random
 * colour that changes every render makes the gallery impossible to scan. It sits behind the
 * card's `Cover` and shows only while that loads, or when there is no picture yet — and none
 * is invented, which would be a lie about what is finished.
 */
export function plate(id: string): string {
  const hue = [...id].reduce((n, ch) => (n * 31 + ch.charCodeAt(0)) % 360, 7)
  return `linear-gradient(150deg, hsl(${hue} 42% 26%), hsl(${(hue + 40) % 360} 38% 9%) 72%)`
}

export function Projects({
  onOpen,
  onNew,
}: {
  onOpen: (projectId: string, recipe: string, exported: boolean) => void
  onNew: () => void
}) {
  const projects = useProjects()
  const remove = useDeleteProject()
  const rows = projects.data ?? []
  //: The list could not be fetched — which is not the same as there being nothing in it.
  const failed = projects.isError && !projects.data
  /*
   * Deleting asks first, on the card itself.
   *
   * A confirm step because there is no undo — the project, its plan and its renders go — and
   * inline rather than in a dialog because the thing being confirmed is *which* one, and a
   * modal takes that off screen at the moment it matters most.
   */
  const [confirming, setConfirming] = useState<string | null>(null)

  /**
   * Which task's videos to show.
   *
   * Five lanes make five kinds of thing, and by the time there are more than a screenful the
   * list is not one list — a creator looking for a subtitle job is not scanning past their
   * explainers to find it. Counted from what is actually there, so a lane nobody has used
   * does not offer an empty filter.
   */
  const [lane, setLane] = useState('all')
  const tally = useMemo(() => {
    const counts = new Map<string, number>()
    for (const p of rows) counts.set(p.recipe, (counts.get(p.recipe) ?? 0) + 1)
    return RECIPES.filter((r) => counts.has(r.id)).map((r) => ({
      id: r.id,
      name: r.name,
      n: counts.get(r.id) ?? 0,
    }))
  }, [rows])
  /*
   * Where it is, and what it is called.
   *
   * Status first, because that is the question this screen is opened with — "where was I" or
   * "where is that file" — and then the name, typed, for the creator who has more videos than
   * fit on a screen and remembers the one they want by what they called it.
   */
  const [status, setStatus] = useState<'all' | 'working' | 'exported'>('all')
  const [find, setFind] = useState('')
  const needle = find.trim().toLowerCase()
  const shown = rows.filter(
    (p) =>
      (lane === 'all' || p.recipe === lane) &&
      (!needle || (p.title || '').toLowerCase().includes(needle)),
  )
  /*
   * Two shelves: what is still being worked on, and what has been exported.
   *
   * One list mixed a video posted last week with one abandoned half-way through, and the
   * question a creator opens this screen with is one or the other. Exported means a finished
   * file in at least one shape, newest export first.
   */
  const working = shown.filter((p) => !p.exported?.length)
  const exported = shown
    .filter((p) => p.exported?.length)
    .sort((a, b) => (b.exported_at ?? '').localeCompare(a.exported_at ?? ''))
  const card = (p: ProjectOut) => (
    <Card
      key={p.id}
      project={p}
      confirming={confirming === p.id}
      busy={remove.isPending && remove.variables === p.id}
      onOpen={() => onOpen(p.id, p.recipe, Boolean(p.exported?.length))}
      onAsk={() => setConfirming(confirming === p.id ? null : p.id)}
      onDelete={() => {
        setConfirming(null)
        remove.mutate(p.id)
      }}
    />
  )
  const counts = {
    all: shown.length,
    working: working.length,
    exported: exported.length,
  }
  const loaded = !projects.isLoading && !failed

  return (
    // No action bar: New video is in the top bar on a desktop and the tab bar on a phone, and
    // a second white pill under the shelves said the same thing louder.
    <View wide>
      <div className="st-videos">
        <div className="st-videos-head">
          <div className="st-title">
            <h1 className="big">Your videos</h1>
            {/* Neither "the series" nor "nothing here" until the list has answered. */}
            {loaded ? (
              <p className="lede">
                {rows.length
                  ? 'A new episode carries the voice, look and captions of the one before it.'
                  : 'Make your first video and it will show up here.'}
              </p>
            ) : null}
          </div>

          {loaded && rows.length ? (
            <div className="st-videos-tools">
              <div className="st-seg" role="group" aria-label="Show">
                {(
                  [
                    ['all', 'All'],
                    ['working', 'In progress'],
                    ['exported', 'Exported'],
                  ] as const
                ).map(([id, name]) => (
                  <button
                    key={id}
                    type="button"
                    aria-pressed={status === id}
                    onClick={() => setStatus(id)}
                  >
                    {name} <small>{counts[id]}</small>
                  </button>
                ))}
              </div>
              <input
                className="st-search"
                type="search"
                value={find}
                placeholder="Search"
                aria-label="Search your videos by name"
                onChange={(e) => setFind(e.target.value)}
              />
            </div>
          ) : null}
        </div>

        {failed ? (
          <LoadError
            error={projects.error}
            onRetry={() => projects.refetch()}
            what="Your videos could not be loaded."
          />
        ) : null}

        {projects.isLoading ? (
          <div className="st-shelf-grid" aria-busy="true" aria-label="Loading your videos">
            {[0, 1, 2, 3, 4, 5].map((i) => (
              <div key={i} className="skel st-skel-vid" />
            ))}
          </div>
        ) : null}

        {loaded && !rows.length ? (
          <button className="btn primary st-videos-first" onClick={onNew}>
            <IconPlus size={19} />
            New video
          </button>
        ) : null}

        {/* Only once there is more than one kind: a filter over a single lane is furniture. */}
        {tally.length > 1 ? (
          <div className="chips st-lane-chips" role="group" aria-label="Filter by task">
            <button className="chip" aria-pressed={lane === 'all'} onClick={() => setLane('all')}>
              Every task <small>{rows.length}</small>
            </button>
            {tally.map((t) => (
              <button
                key={t.id}
                className="chip"
                aria-pressed={lane === t.id}
                onClick={() => setLane(t.id)}
              >
                {t.name} <small>{t.n}</small>
              </button>
            ))}
          </div>
        ) : null}

        {status !== 'exported' && working.length ? (
          <section className="st-shelf" aria-label="In progress">
            <h2>
              In progress <small>{working.length}</small>
            </h2>
            <div className="st-shelf-grid">{working.map(card)}</div>
          </section>
        ) : null}

        {status !== 'working' && exported.length ? (
          <section className="st-shelf" aria-label="Exported">
            <h2>
              Exported <small>{exported.length}</small>
            </h2>
            <div className="st-shelf-grid">{exported.map(card)}</div>
          </section>
        ) : null}

        {loaded &&
        rows.length &&
        !(status !== 'exported' && working.length) &&
        !(status !== 'working' && exported.length) ? (
          <p className="st-none">
            {needle ? `Nothing called “${find.trim()}”.` : 'Nothing here with these filters.'}
          </p>
        ) : null}
      </div>
    </View>
  )
}

function Card({
  project,
  confirming,
  busy,
  onOpen,
  onAsk,
  onDelete,
}: {
  project: ProjectOut
  confirming: boolean
  busy: boolean
  onOpen: () => void
  onAsk: () => void
  onDelete: () => void
}) {
  const lane = RECIPES.find((r) => r.id === project.recipe)
  const planned = Boolean(project.current_plan_id)
  const order = SHAPES.map((x) => x.id)
  const shapes = [...(project.exported ?? [])].sort((a, b) => order.indexOf(a) - order.indexOf(b))

  return (
    // A div, not a button: it holds buttons, and a button inside a button is invalid markup
    // that browsers resolve by dropping one of them.
    <div className="st-vid card-project" data-busy={busy}>
      <span className="st-still" style={{ backgroundImage: plate(project.id) }}>
        <Cover project={project} />
        {shapes.length ? (
          <span className="st-state" data-tone="good">
            Exported
          </span>
        ) : (
          <span className="st-state" data-tone={planned ? 'gold' : undefined}>
            {planned ? 'In progress' : 'Draft'}
          </span>
        )}
      </span>

      <span className="st-vid-what">
        <b>{project.title}</b>
        <small>
          {lane?.name ?? project.recipe} · {project.language.toUpperCase()} ·{' '}
          {ago(project.created_at)}
        </small>
        {shapes.length ? (
          <small>
            {shapes
              .map((x) => (x === 'original' ? 'Original' : (shapeOf(x).post ?? x)))
              .join(' · ')}
          </small>
        ) : null}
      </span>

      {/* Over the picture and the name both, so either opens it; the bin paints above it. */}
      <button className="card-open" onClick={onOpen} aria-label={`Open ${project.title}`} />

      <button
        className="card-bin"
        onClick={onAsk}
        aria-label={confirming ? `Cancel deleting ${project.title}` : `Delete ${project.title}`}
        title="Delete"
      >
        <IconTrash size={15} />
      </button>

      {confirming ? (
        <div className="card-sure">
          <b>Delete this?</b>
          <small>It and everything made for it go. Credits it is holding come back.</small>
          <span>
            <button onClick={onAsk}>Keep</button>
            <button data-bad onClick={onDelete} disabled={busy}>
              Delete
            </button>
          </span>
        </div>
      ) : null}
    </div>
  )
}
