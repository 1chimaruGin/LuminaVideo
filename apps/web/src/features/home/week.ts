/**
 * This week, laid out: which videos were worked on, on which days, in which task's lane — the
 * tasks' projects, Series episodes and Splits alike.
 *
 * A video's bar runs from when it was started (or Monday, if earlier) to when it was last
 * worked on. A bar is at least most of a day wide, so its name has room, and two bars in the
 * same lane that would overlap go on separate rows. No React here — the tests beside this pin it.
 */
import type { EpisodeOut, ProjectOut, SplitSummaryOut } from '@lumina/client'

const DAY = 86_400_000
const WEEK = 7 * DAY
/** Narrowest bar, as a share of the week: a little over one day, so a name fits. */
const MIN_WIDTH = 0.16

/** The lanes, top to bottom, each with its colour. */
export const TRACKS: { recipe: string; name: string; colour: string }[] = [
  //: Series episodes, and the explainer projects Series made before it had episodes of its own.
  { recipe: 'series', name: 'Series', colour: '#ffb347' },
  { recipe: 'subtitle_only', name: 'Subtitle', colour: '#4fb5f0' },
  { recipe: 'dub', name: 'Dub', colour: '#9a76f0' },
  { recipe: 'recap', name: 'Recap', colour: '#ec6aa5' },
  { recipe: 'clip_long_video', name: 'Clip', colour: '#39c07f' },
  { recipe: 'narrate', name: 'Narrate', colour: '#ef7752' },
  { recipe: 'split', name: 'Split', colour: '#5fd3c6' },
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
      lane: p.recipe === 'explainer' ? 'series' : p.recipe,
      title: p.title || 'Untitled',
      from: p.created_at,
      to: touched(p),
      project: p,
    })),
    ...episodes.map((e): Item => ({
      kind: 'episode',
      id: e.id,
      lane: 'series',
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

export type Bar = {
  item: Item
  /** Where the bar starts and how wide it is, as shares of the week (0–1). */
  left: number
  width: number
  row: number
}

export type Track = { recipe: string; name: string; colour: string; rows: number; bars: Bar[] }

/** Monday, 00:00 local time, of the week `now` is in. */
export function mondayOf(now: Date): Date {
  const d = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7))
  return d
}

export { touched } from '../projects/progress'
import { touched } from '../projects/progress'

export function layWeek(items: readonly Item[], now: Date): Track[] {
  const start = mondayOf(now).getTime()
  const end = start + WEEK
  const tracks: Track[] = []
  for (const t of TRACKS) {
    const here = items
      .filter((x) => x.lane === t.recipe && Date.parse(x.to) >= start)
      .map((x) => {
        const from = Math.max(Date.parse(x.from), start)
        const to = Math.min(Math.max(Date.parse(x.to), from), end)
        let left = (from - start) / WEEK
        const width = Math.max((to - from) / WEEK, MIN_WIDTH)
        //: Kept inside the week: a bar that starts late on Sunday ends at the edge.
        left = Math.min(left, 1 - width)
        return { item: x, left, width, row: 0 }
      })
      .sort((a, b) => a.left - b.left)
    //: Each bar on the first row whose last bar has ended, with a small gap.
    const ends: number[] = []
    for (const bar of here) {
      let row = ends.findIndex((e) => e + 0.01 <= bar.left)
      if (row < 0) row = ends.push(0) - 1
      ends[row] = bar.left + bar.width
      bar.row = row
    }
    if (here.length) tracks.push({ ...t, rows: ends.length, bars: here })
  }
  return tracks
}

/** Where "now" is, as a share of the week. */
export function nowAt(now: Date): number {
  return (now.getTime() - mondayOf(now).getTime()) / WEEK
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
