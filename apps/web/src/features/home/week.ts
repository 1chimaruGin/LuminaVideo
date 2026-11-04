/**
 * This week, laid out: which videos were worked on, on which days, in which task's lane.
 *
 * A video's bar runs from when it was started (or Monday, if earlier) to when it was last
 * worked on. A bar is at least most of a day wide, so its name has room, and two bars in the
 * same lane that would overlap go on separate rows. No React here — the tests beside this pin it.
 */
import type { ProjectOut } from '@lumina/client'

const DAY = 86_400_000
const WEEK = 7 * DAY
/** Narrowest bar, as a share of the week: a little over one day, so a name fits. */
const MIN_WIDTH = 0.16

/** The lanes, top to bottom, each with its colour. */
export const TRACKS: { recipe: string; name: string; colour: string }[] = [
  { recipe: 'explainer', name: 'Series', colour: '#ffb347' },
  { recipe: 'subtitle_only', name: 'Subtitle', colour: '#4fb5f0' },
  { recipe: 'dub', name: 'Dub', colour: '#9a76f0' },
  { recipe: 'recap', name: 'Recap', colour: '#ec6aa5' },
  { recipe: 'clip_long_video', name: 'Clip', colour: '#39c07f' },
  { recipe: 'narrate', name: 'Narrate', colour: '#ef7752' },
]

export type Bar = {
  project: ProjectOut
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

export function layWeek(projects: readonly ProjectOut[], now: Date): Track[] {
  const start = mondayOf(now).getTime()
  const end = start + WEEK
  const tracks: Track[] = []
  for (const t of TRACKS) {
    const here = projects
      .filter((p) => p.recipe === t.recipe && Date.parse(touched(p)) >= start)
      .map((p) => {
        const from = Math.max(Date.parse(p.created_at), start)
        const to = Math.min(Math.max(Date.parse(touched(p)), from), end)
        let left = (from - start) / WEEK
        const width = Math.max((to - from) / WEEK, MIN_WIDTH)
        //: Kept inside the week: a bar that starts late on Sunday ends at the edge.
        left = Math.min(left, 1 - width)
        return { project: p, left, width, row: 0 }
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
