/**
 * Your videos.
 *
 * Series memory is the point: episodes belong to a channel and inherit its look, so they are
 * shown as a run of episodes rather than a folder of files.
 */
import { useState } from 'react'

import type { ProjectOut } from '@lumina/client'

import { useDeleteProject, useLanguages, useProjects } from '../../api/queries'
import { Cover } from '../Cover'
import { RECIPES, SHAPES, shapeOf } from '../data'
import { View } from '../Shell'
import { IconPlus, IconTrash } from '../icons'
import { LoadError } from '../Trouble'
import { ago } from '../time'
import { LANES } from './Start'
import { VideoTitle } from '../VideoTitle'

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
  const languages = useLanguages()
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
  /*
   * Which task: Subtitle, Dub, Recap… A creator with a hundred videos across tasks opens this
   * screen for one kind of work, and typing "subtitle" into the search was the only way to
   * say so. Only the tasks they have videos in, in New video's order, with a count each; a
   * menu rather than a row of chips, so the bar stays one line on a phone.
   */
  const [task, setTask] = useState('all')
  const tasks = [
    ...LANES.map((l) => l.id),
    ...rows.map((p) => p.recipe).filter((id) => !LANES.some((l) => l.id === id)),
  ]
    .filter((id, i, all) => all.indexOf(id) === i)
    .map((id) => ({ id, count: rows.filter((p) => p.recipe === id).length }))
    .filter((t) => t.count)
  //: A task whose last video was deleted is no longer offered, so it no longer filters.
  const taskOn = tasks.some((t) => t.id === task) ? task : 'all'
  //: Its language as a person names it — "Burmese", not "MY" — as Home's cards do.
  const languageName = (code: string) =>
    languages.data?.find((l) => l.code === code)?.english ?? code.toUpperCase()
  /*
   * What a search looks through: the name, and the task and language each card prints.
   *
   * The task is in it as well as in the task menu: a creator looking for their subtitle jobs
   * may type "subtitle", and the search box is where they already are.
   */
  const words = (p: ProjectOut) =>
    [p.title || '', laneName(p.recipe), languageName(p.language)].join(' ').toLowerCase()
  const shown = rows
    .filter((p) => taskOn === 'all' || p.recipe === taskOn)
    .filter((p) => !needle || words(p).includes(needle))
    .sort((a, b) => b.created_at.localeCompare(a.created_at))
  /*
   * One grid, newest first, as the design draws it; the switch above picks a status.
   *
   * Each card says on its picture whether it is exported, so the two kinds sit together and
   * the switch, not a pair of shelves, is what separates them.
   */
  const isDone = (p: ProjectOut) => Boolean(p.exported?.length)
  const working = shown.filter((p) => !isDone(p))
  const exported = shown.filter(isDone)
  const listed = status === 'working' ? working : status === 'exported' ? exported : shown
  const card = (p: ProjectOut) => (
    <Card
      key={p.id}
      project={p}
      language={languageName(p.language)}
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
              {tasks.length > 1 ? (
                <select
                  className="st-search st-task"
                  value={taskOn}
                  aria-label="Show videos of one task"
                  onChange={(e) => setTask(e.target.value)}
                >
                  <option value="all">All tasks</option>
                  {tasks.map((t) => (
                    <option key={t.id} value={t.id}>
                      {laneName(t.id)} · {t.count}
                    </option>
                  ))}
                </select>
              ) : null}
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

        {listed.length ? (
          <div className="st-shelf-grid">
            {listed.map(card)}
          </div>
        ) : null}

        {loaded && rows.length && !listed.length ? (
          <p className="st-none">
            {needle
              ? `Nothing called “${find.trim()}”.`
              : status === 'exported'
                ? taskOn === 'all'
                  ? 'Nothing exported yet.'
                  : `No ${laneName(taskOn)} video exported yet.`
                : taskOn === 'all'
                  ? 'Nothing in progress.'
                  : `No ${laneName(taskOn)} video in progress.`}
          </p>
        ) : null}
      </div>
    </View>
  )
}

/** A task by the name Home and New video give it — "Clip", not "Clip video". */
function laneName(id: string): string {
  return LANES.find((l) => l.id === id)?.name ?? RECIPES.find((r) => r.id === id)?.name ?? id
}

function Card({
  project,
  language,
  confirming,
  busy,
  onOpen,
  onAsk,
  onDelete,
}: {
  project: ProjectOut
  language: string
  confirming: boolean
  busy: boolean
  onOpen: () => void
  onAsk: () => void
  onDelete: () => void
}) {
  const planned = Boolean(project.current_plan_id)
  const order = SHAPES.map((x) => x.id)
  const shapes = [...(project.exported ?? [])].sort((a, b) => order.indexOf(a) - order.indexOf(b))

  //: Which shapes were exported, said on hover: the design's card is a picture, a name and one
  //: line, and a second line of formats pushed every exported name out of step with its row.
  const made = shapes
    .map((x) => (x === 'original' ? 'Original' : (shapeOf(x).post ?? x)))
    .join(' · ')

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
        ) : project.phases?.prepare?.status === 'running' ? (
          <span className="st-state">Preparing</span>
        ) : project.phases?.prepare?.status === 'failed' ? (
          <span className="st-state">Couldn&rsquo;t finish</span>
        ) : (
          <span className="st-state" data-tone={planned ? 'gold' : undefined}>
            {planned ? 'In progress' : 'Draft'}
          </span>
        )}
      </span>

      <span className="st-vid-what">
        <VideoTitle project={project} />
        <small>
          {laneName(project.recipe)} · {language} · {ago(project.created_at)}
        </small>
      </span>

      {/* Over the picture and the name both, so either opens it; the bin paints above it. */}
      <button
        className="card-open"
        onClick={onOpen}
        aria-label={`Open ${project.title}`}
        title={made ? `Exported as ${made}` : undefined}
      />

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
