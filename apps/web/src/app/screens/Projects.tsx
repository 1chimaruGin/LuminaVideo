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
import { Head, View } from '../Shell'
import { IconPlus, IconTrash } from '../icons'
import { LoadError } from '../Trouble'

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
  const shown = lane === 'all' ? rows : rows.filter((p) => p.recipe === lane)
  /*
   * Two shelves: what is still being worked on, and what has been exported.
   *
   * One list mixed a video posted last week with one abandoned half-way through, and the
   * question a creator opens this screen with is one or the other — "where was I" or "where
   * is that file". Exported means a finished file in at least one shape, newest export first.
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

  return (
    <View
      action={
        <button className="btn primary block" onClick={onNew}>
          <IconPlus size={19} />
          New video
        </button>
      }
    >
      <Head
        kicker="Your videos"
        //: Neither "the series" nor "nothing here" until the list has answered.
        title={
          projects.isLoading || failed
            ? 'Your videos'
            : rows.length
              ? 'The series so far'
              : 'Nothing here yet'
        }
        lede={
          projects.isLoading || failed
            ? undefined
            : rows.length
              ? 'Every new one inherits the voice, palette and caption style from these.'
              : 'Make your first video and it will show up here.'
        }
      />

      {failed ? (
        <LoadError
          error={projects.error}
          onRetry={() => projects.refetch()}
          what="Your videos could not be loaded."
        />
      ) : null}

      {projects.isLoading ? (
        <div className="gallery" aria-busy="true" aria-label="Loading your videos">
          {[0, 1, 2, 3, 4, 5].map((i) => (
            <div key={i} className="skel skel-card" />
          ))}
        </div>
      ) : null}

      {/* Only once there is more than one kind: a filter over a single lane is furniture. */}
      {tally.length > 1 ? (
        <div className="chips" role="group" aria-label="Filter by task">
          <button className="chip" aria-pressed={lane === 'all'} onClick={() => setLane('all')}>
            All <small>{rows.length}</small>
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

      {working.length ? (
        <section className="shelf" aria-label="In progress">
          <h2 className="label">
            In progress <small>{working.length}</small>
          </h2>
          <div className="gallery">{working.map(card)}</div>
        </section>
      ) : null}

      {exported.length ? (
        <section className="shelf" aria-label="Exported">
          <h2 className="label">
            Exported <small>{exported.length}</small>
          </h2>
          <div className="gallery">{exported.map(card)}</div>
        </section>
      ) : null}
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
    <div
      className="frame card-project"
      data-busy={busy}
      style={{ backgroundImage: plate(project.id), aspectRatio: '4 / 5' }}
    >
      {/* First, so the open button, the title and the bin all paint over it. */}
      <Cover project={project} />
      <button className="card-open" onClick={onOpen} aria-label={`Open ${project.title}`} />

      <span className="veil">
        <p className="line">{project.title}</p>
        <span className="tc">
          {lane?.name ?? project.recipe} · {project.language.toUpperCase()}
        </span>
        {shapes.length ? (
          <span className="tc">
            {shapes
              .map((x) => (x === 'original' ? 'Original' : (shapeOf(x).post ?? x)))
              .join(' · ')}
          </span>
        ) : null}
      </span>

      <span style={{ position: 'absolute', top: 10, left: 10 }}>
        {shapes.length ? (
          <span className="tag good">Exported</span>
        ) : (
          <span className="tag">{planned ? 'In progress' : 'Draft'}</span>
        )}
      </span>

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
