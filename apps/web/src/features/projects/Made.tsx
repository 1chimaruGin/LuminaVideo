/**
 * What Projects lists besides the tasks' own videos: the episodes made in Create (Explainers,
 * Stories, ones made like a video, Ads) and the Splits, as Home's week already shows them
 * (`home/week`). Each is a card like a project's: its picture, what it is, how far it got, and
 * delete after asking on the card. They are renamed where they are made, not here.
 */
import { useState, type CSSProperties, type ReactNode } from 'react'

import { assetUrl } from '../../api/client'
import { useDeleteEpisode, useDeleteSplit, WORKING } from '../../api/queries'
import type { Studio } from '../../app/live'
import { openAt } from '../../app/steps'
import { ago } from '../../app/time'
import { Still } from '../../ui/Still'
import { IconSeries } from '../../ui/icons'
import { PILOT } from '../series/pilots'
import { stateLine } from '../series/state'
import type { Item } from '../home/week'
import type { State } from './progress'

type Other = Exclude<Item, { kind: 'project' }>

/** How far it got, in the same five words a project's card uses. */
export function stateOfItem(x: Item): State | null {
  if (x.kind === 'project') return null
  if (x.kind === 'split') {
    const s = x.split.state
    return s === 'done' ? 'exported' : s === 'failed' ? 'failed' : 'working'
  }
  const e = x.episode
  if (e.state === 'ready') return 'exported'
  if (e.problem && !WORKING.has(e.state)) return 'failed'
  return WORKING.has(e.state) ? 'preparing' : 'working'
}

/** Its state in words: the episode's own step, or the split's. */
function stateWords(x: Other): string {
  if (x.kind === 'episode') return x.episode.state === 'ready' ? 'Ready' : stateLine(x.episode)
  switch (x.split.state) {
    case 'scanning':
      return 'Listening for the pauses…'
    case 'ready':
      return 'Cuts ready for your check'
    case 'cutting':
      return 'Cutting…'
    case 'done':
      return 'Cut'
    default:
      return 'Stopped · open to try again'
  }
}

export function openItem(s: Studio, x: Other) {
  if (x.kind === 'episode') openAt(s, 'series', `#/create?e=${x.episode.id}`)
  else openAt(s, 'split', `#/split?id=${x.split.id}`)
}

export function MadeCard({
  x,
  s,
  task,
  colour,
  stateColour,
  language,
}: {
  x: Other
  s: Studio
  task: { name: string; Icon?: () => ReactNode }
  colour: string
  stateColour: (state: State) => string
  language: string
}) {
  const dropEpisode = useDeleteEpisode()
  const dropSplit = useDeleteSplit()
  const [asking, setAsking] = useState(false)
  const busy = dropEpisode.isPending || dropSplit.isPending
  const state = stateOfItem(x)!
  //: A task with no icon of its own (Explainer, Story…): Series' mark.
  const Icon = task.Icon ?? (x.kind === 'episode' ? IconSeries : undefined)
  const remove = () => {
    const done = { onSettled: () => setAsking(false) }
    if (x.kind === 'episode') dropEpisode.mutate(x.episode.id, done)
    else dropSplit.mutate(x.split.id, done)
  }
  const video = x.kind === 'episode' ? x.episode.video_asset_id : x.split.source_asset_id
  const at = x.kind === 'episode' ? 2 : (x.split.duration_ms * 0.3) / 1000
  //: Not made yet: its format's pilot, dimmed, so the card is still a picture.
  const pilot = x.kind === 'episode' ? PILOT[x.episode.format] : undefined
  return (
    <div
      className="pr-card"
      data-busy={busy || undefined}
      style={{ '--c': colour } as CSSProperties}
    >
      <span className="pr-card-v">
        {video ? (
          <Still src={assetUrl(video)} at={at} className="pr-made-pic" />
        ) : pilot ? (
          <img className="pr-made-pilot" src={`/series/${pilot}.webp`} alt="" loading="lazy" />
        ) : (
          <span className="pr-made-pic pr-made-none" aria-hidden="true">
            <IconSeries />
          </span>
        )}
        {Icon ? (
          <span className="pr-ring" title={task.name}>
            <Icon />
          </span>
        ) : null}
      </span>
      <button
        type="button"
        className="pr-card-open"
        onClick={() => openItem(s, x)}
        aria-label={`Open ${x.title}`}
      />
      <span className="pr-card-info">
        <span className="pr-title">
          <b>{x.title}</b>
        </span>
        <small>
          {task.name} · {ago(x.to)}
        </small>
        <span className="pr-card-foot">
          <span
            className="pr-state pr-made-state"
            style={{ '--s': stateColour(state) } as CSSProperties}
          >
            <i />
            <span>{stateWords(x)}</span>
          </span>
          {language ? <span className="pr-lang">{language}</span> : null}
        </span>
      </span>
      <button
        type="button"
        className="pr-bin"
        onClick={() => setAsking((a) => !a)}
        aria-label={asking ? `Keep ${x.title}` : `Delete ${x.title}`}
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
        <div className="pr-sure" role="alertdialog" aria-label={`Delete ${x.title}?`}>
          <b>Delete this {x.kind === 'episode' ? 'video' : 'split'}?</b>
          <small>It and everything made for it go.</small>
          <span>
            <button type="button" className="ui-chip" onClick={() => setAsking(false)}>
              Keep
            </button>
            <button type="button" className="ui-chip pr-delete" disabled={busy} onClick={remove}>
              {busy ? 'Deleting…' : 'Delete'}
            </button>
          </span>
        </div>
      ) : null}
    </div>
  )
}
