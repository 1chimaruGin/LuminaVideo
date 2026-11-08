/**
 * This week, day by day: which videos were worked on each day — the tasks' projects, Series
 * episodes and Splits alike — as a calendar's columns. Each video is in one column, the day it
 * was last worked on, newest first. No React here — the tests beside this pin it.
 */
import type { EpisodeOut, ProjectOut, SplitSummaryOut } from '@lumina/client'

const DAY = 86_400_000

/** Monday, 00:00 local time, of the week `now` is in. */
export function mondayOf(now: Date): Date {
  const d = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7))
  return d
}

export { touched } from '../projects/progress'
import { touched } from '../projects/progress'
import { laneOfProject } from '../../app/steps'

/** Each task's name and colour. */
export const TRACKS: { recipe: string; name: string; colour: string }[] = [
  //: One video from a topic: an episode of no show, and the old Generate tool's explainers.
  { recipe: 'explainer', name: 'Explainer', colour: '#ffd166' },
  //: A Series episode is shown as what it is — a Story, or one made like a video; a series is a
  //: choice inside them, not a kind of video of its own.
  { recipe: 'story', name: 'Story', colour: '#ffb347' },
  { recipe: 'like', name: 'Made like a video', colour: '#c4a1ff' },
  { recipe: 'subtitle_only', name: 'Subtitle', colour: '#4fb5f0' },
  { recipe: 'dub', name: 'Dub', colour: '#9a76f0' },
  { recipe: 'recap', name: 'Recap', colour: '#ec6aa5' },
  { recipe: 'clip_long_video', name: 'Clip', colour: '#39c07f' },
  { recipe: 'narrate', name: 'Narrate', colour: '#ef7752' },
  { recipe: 'split', name: 'Split', colour: '#5fd3c6' },
  { recipe: 'trend', name: 'Trends', colour: '#f472b6' },
  { recipe: 'avatar', name: 'Talking avatar', colour: '#7dd3fc' },
]

/** One thing worked on: a task's project, a Series episode, or a split. */
export type Item =
  | {
      kind: 'project'
      id: string
      lane: string
      title: string
      from: string
      to: string
      project: ProjectOut
    }
  | {
      kind: 'episode'
      id: string
      lane: string
      title: string
      from: string
      to: string
      episode: EpisodeOut
    }
  | {
      kind: 'split'
      id: string
      lane: string
      title: string
      from: string
      to: string
      split: SplitSummaryOut
    }

/** What an episode was made as: a Story (The Long Con is one), one made like a video, or else an
 *  explainer format (Could You Survive?, Origins, One Day As…) — in a series or not. */
export function laneOfEpisode(e: Pick<EpisodeOut, 'format'>): string {
  if (e.format === 'story' || e.format === 'long_con') return 'story'
  if (e.format === 'recipe') return 'like'
  return 'explainer'
}

/** Everything the creator has worked on, as items for the board. */
export function itemsOf(
  projects: readonly ProjectOut[],
  episodes: readonly EpisodeOut[] = [],
  splits: readonly SplitSummaryOut[] = [],
): Item[] {
  return [
    ...projects.map((p): Item => ({
      kind: 'project',
      id: p.id,
      lane: laneOfProject(p),
      title: p.title || 'Untitled',
      from: p.created_at,
      to: touched(p),
      project: p,
    })),
    ...episodes.map((e): Item => ({
      kind: 'episode',
      id: e.id,
      lane: laneOfEpisode(e),
      title: e.title || e.topic || 'Untitled',
      from: e.created_at,
      to: e.updated_at,
      episode: e,
    })),
    //: A split says only when it was last changed: it is drawn as that one moment.
    ...splits.map((x): Item => ({
      kind: 'split',
      id: x.id,
      lane: 'split',
      title: x.title.replace(/_+/g, ' '),
      from: x.updated_at,
      to: x.updated_at,
      split: x,
    })),
  ]
}

/** When an item was last worked on. */
export const lastOf = (item: Item) => item.to

/** A task's name and colour, for the dot on its videos. */
export const laneOf = (lane: string) =>
  TRACKS.find((t) => t.recipe === lane) ?? { recipe: lane, name: lane, colour: '#9aa0aa' }

/** This week's items, one list per day from Monday, each list newest first. */
export function byDay(items: readonly Item[], now: Date): Item[][] {
  const start = mondayOf(now).getTime()
  const days: Item[][] = Array.from({ length: 7 }, () => [])
  for (const x of items) {
    const at = Date.parse(x.to)
    const day = Math.floor((at - start) / DAY)
    if (day >= 0 && day < 7) days[day]!.push(x)
  }
  for (const d of days) d.sort((a, b) => b.to.localeCompare(a.to))
  return days
}

/** Where an item has got, in a word or two. */
export function stateOf(x: Item): string {
  if (x.kind === 'project') {
    if (x.project.clip) return x.project.clip_asset_id ? 'Ready' : 'Making…'
    return x.project.exported?.length ? 'Exported' : 'In progress'
  }
  if (x.kind === 'split') {
    return {
      scanning: 'Listening',
      ready: 'Not cut yet',
      cutting: 'Cutting',
      done: 'Cut',
      failed: 'Stopped',
    }[x.split.state]
  }
  if (
    x.episode.problem &&
    !['researching', 'writing', 'making', 'rendering'].includes(x.episode.state)
  ) {
    return 'Stopped'
  }
  return (
    {
      researching: 'Facts…',
      facts: 'Check facts',
      writing: 'Writing…',
      script: 'Check script',
      making: 'Making…',
      rendering: 'Rendering…',
      ready: 'Ready',
    }[x.episode.state] ?? 'Stopped'
  )
}

/** "3 – 9 Nov", or "27 Oct – 2 Nov" across a month. */
export function weekLabel(now: Date): string {
  const a = mondayOf(now)
  const b = new Date(a.getTime() + 6 * DAY)
  const month = (d: Date) => d.toLocaleDateString('en-GB', { month: 'short' })
  return a.getMonth() === b.getMonth()
    ? `${a.getDate()} – ${b.getDate()} ${month(b)}`
    : `${a.getDate()} ${month(a)} – ${b.getDate()} ${month(b)}`
}

/**
 * What a card says on its picture: only what asks for the creator — a check to make, a split
 * to cut, something that stopped — or that it is still being made. Finished work says nothing.
 */
export function needOf(x: Item): string | null {
  const said = stateOf(x)
  if (['Ready', 'Cut', 'Exported', 'In progress'].includes(said)) return null
  if (said.endsWith('…') || said === 'Listening' || said === 'Cutting') return 'Working…'
  return said
}
