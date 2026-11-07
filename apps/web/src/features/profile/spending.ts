/**
 * The credit history in a creator's words: what each charge was, which video it was for, and
 * the days it happened on — from the step and title the server reads off each charge's job.
 */
import type { LedgerEntryOut } from '@lumina/client'

/** What a step is called, by `LedgerEntryOut.step` (a stage, or `series.<step>`). */
const STEPS: Record<string, string> = {
  'series.research': 'Research',
  'series.write': 'Script',
  'series.board': 'Storyboard',
  'series.redraw': 'A picture drawn again',
  'series.animate': 'Animation',
  'series.reclip': 'A clip made again',
  'series.make': 'Voices, music and video',
  'series.cast': 'Cast sheets',
  'series.study': 'Reading your sample',
  episode: 'Final video',
  generate: 'A clip made',
  compose: 'Export',
  captions: 'Export',
  voice: 'Voice',
  speak: 'Voice',
  music: 'Music',
  audio: 'Listening to a video',
  translate: 'Translating',
  write: 'Writing',
}

/** What a hold taken without a job is called, by its reason. */
const REASONS: Record<string, string> = {
  listen: 'Listening to a video',
  'find moments': 'Finding the moments',
  'write script': 'Writing a narration',
  'write recap': 'Writing a recap',
  speech: 'Voice',
  scene: 'A scene',
}

/** Why credits came back, said short. */
const WHY_BACK: Record<string, string> = {
  policy_rejection: 'refused',
  project_deleted: 'video deleted',
  nothing_voiced: 'nothing to voice',
}

export type Described = {
  /** The step, or what came in. */
  what: string
  /** Which video, and for a refund why. */
  about: string | null
  delta: number
}

function stepName(e: LedgerEntryOut): string {
  const reason = e.reason ?? ''
  return (
    (e.step ? STEPS[e.step] : undefined) ??
    REASONS[reason] ??
    (reason.startsWith('translate') ? 'Translating' : 'Work in the Studio')
  )
}

/** One entry in words; null for a commit, which settles a hold already shown. */
export function describe(e: LedgerEntryOut): Described | null {
  const reason = e.reason ?? ''
  switch (e.kind) {
    case 'grant':
      return {
        what: reason === 'welcome' ? 'Welcome credits' : 'Credits added',
        about: reason && reason !== 'welcome' && reason !== 'grant' ? reason : null,
        delta: e.amount,
      }
    case 'reserve':
      return { what: stepName(e), about: e.about ?? null, delta: -e.amount }
    case 'refund': {
      const why = WHY_BACK[reason] ?? 'did not finish'
      return {
        what: `${stepName(e)} · refunded`,
        about: [e.about, why].filter(Boolean).join(' · '),
        delta: e.amount,
      }
    }
    default:
      return null
  }
}

export type Day = {
  key: string
  label: string
  /** Credits in, less credits out, that day. */
  total: number
  rows: { e: LedgerEntryOut; d: Described }[]
}

export function dayLabel(iso: string, now = new Date()): string {
  const d = new Date(iso)
  const yesterday = new Date(now)
  yesterday.setDate(now.getDate() - 1)
  if (d.toDateString() === now.toDateString()) return 'Today'
  if (d.toDateString() === yesterday.toDateString()) return 'Yesterday'
  return d.toLocaleDateString(undefined, {
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    ...(d.getFullYear() === now.getFullYear() ? {} : { year: 'numeric' }),
  })
}

/** Newest first, one group per local day, each with what it added up to. */
export function byDay(entries: LedgerEntryOut[], now = new Date()): Day[] {
  const days: Day[] = []
  for (const e of entries) {
    const d = describe(e)
    if (!d) continue
    const key = new Date(e.created_at).toDateString()
    let day = days.at(-1)
    if (!day || day.key !== key) {
      day = { key, label: dayLabel(e.created_at, now), total: 0, rows: [] }
      days.push(day)
    }
    day.rows.push({ e, d })
    day.total += d.delta
  }
  return days
}

/** The start of this month where the creator is, for the month's totals. */
export function monthStart(now = new Date()): string {
  return new Date(now.getFullYear(), now.getMonth(), 1).toISOString()
}

/** "+5", "−60": a real minus sign, and thousands grouped. */
export function signed(n: number): string {
  return `${n > 0 ? '+' : n < 0 ? '−' : ''}${Math.abs(n).toLocaleString()}`
}
