/**
 * Where a video is, in the words its card and the home board both use: its state, its task's steps and how far
 * along them it has got, its length. No React here — the tests beside this pin it.
 */
import type { ProjectOut } from '@lumina/client'

import { GENERATE_STEPS, LANE_STEPS } from '../../app/steps'

export type State = 'exported' | 'preparing' | 'failed' | 'working' | 'draft'

/** When a video was last worked on: its last edit, or when it was made. */
export const touched = (p: ProjectOut) => p.edited_at ?? p.created_at

export function stateOf(p: ProjectOut): State {
  if (p.exported?.length || p.clip_asset_id) return 'exported'
  const prepare = p.phases?.prepare
  if (prepare?.status === 'running') return 'preparing'
  if (prepare?.status === 'failed') return 'failed'
  return p.current_plan_id ? 'working' : 'draft'
}

export const STATE_NAMES: Record<State, string> = {
  exported: 'Exported',
  preparing: 'Preparing',
  failed: 'Couldn’t finish',
  working: 'In progress',
  draft: 'Draft',
}

/** Its state in a word: a one-clip video that has landed is ready, not exported. */
export const stateName = (p: ProjectOut): string =>
  p.clip && p.clip_asset_id ? 'Ready' : STATE_NAMES[stateOf(p)]

/**
 * The task's steps, and the one it is on (every step done once exported).
 *
 * `reached` is the furthest step this browser saw the creator reach (`reachedOf`), or −1 when it never opened it
 * here; then a video with a plan has done its first step.
 */
export function progressOf(p: ProjectOut, reached: number): { steps: string[]; at: number } {
  const steps = p.clip
    ? ['Photo', 'Made']
    : (LANE_STEPS[p.recipe] ?? GENERATE_STEPS).map(([label]) => label)
  if (p.exported?.length || p.clip_asset_id) return { steps, at: steps.length }
  const at = reached >= 0 ? reached : p.current_plan_id ? 1 : 0
  return { steps, at: Math.min(at, steps.length - 1) }
}

/** The steps of the server's own preparation, done and in all. */
export function preparing(p: ProjectOut): { done: number; of: number } | null {
  const steps = p.phases?.prepare?.steps
  if (!steps?.length || p.phases?.prepare?.status === 'ready') return null
  return { done: steps.filter((s) => s.state === 'done').length, of: steps.length }
}

/** "3:05", "1:02:10", or "" when the length is not known. */
export function lengthOf(ms: number | null | undefined): string {
  if (!ms) return ''
  const s = Math.round(ms / 1000)
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = String(s % 60).padStart(2, '0')
  return h ? `${h}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`
}
