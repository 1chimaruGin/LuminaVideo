/**
 * The Split screen's own arithmetic: lengths as the creator reads them, which picture of the
 * filmstrip shows a moment, which length chip the cuts on the bar match, and the split named
 * in the address. The cut rules themselves are the server's, mirrored in `app/split.ts`.
 *
 * No React here — `view.test.ts` pins it.
 */
import { MIN_EPISODE_MS, suggest } from '../../app/split'

/** The episode lengths offered as chips, in minutes. */
export const MINUTES = [5, 10, 15, 20] as const

/** How many pictures the filmstrip holds: the server's most (`strip.FRAMES_MAX`). */
export const STRIP_FRAMES = 120

/** A video at least this long is offered for splitting first on Home's start bar. */
export const LONG_MS = 20 * 60_000

/** `1:02:03` past an hour, `4:05` under one. */
export function clock(ms: number): string {
  const total = Math.max(0, Math.round(ms / 1000))
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const sec = String(total % 60).padStart(2, '0')
  return h ? `${h}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`
}

/** "12 min", "1 h 05 min", "45 s": how long an episode is, said rather than clocked. */
export function lengthWords(ms: number): string {
  const s = Math.round(ms / 1000)
  if (s < 60) return `${s} s`
  const m = Math.round(s / 60)
  if (m < 60) return `${m} min`
  return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')} min`
}

/**
 * The filmstrip picture nearest a moment. Picture `k` is from `(k + ½) / frames` of the way
 * through (`strip.make`), so the moment's own share of the video, rounded down, finds it.
 */
export function frameAt(ms: number, durationMs: number, frames = STRIP_FRAMES): number {
  if (durationMs <= 0) return 0
  return Math.min(frames - 1, Math.max(0, Math.floor((ms / durationMs) * frames)))
}

export type Ask = { everyMs: number } | { parts: number }

/** What a chip asks for, and the cuts it gives on this video. */
export function cutsFor(
  ask: Ask,
  durationMs: number,
  pauses: readonly (readonly number[])[],
  keyframes: readonly number[],
): number[] {
  return suggest(durationMs, pauses, keyframes, ask)
}

/** The most episodes a video can hold: each needs `MIN_EPISODE_MS`. */
export const mostParts = (durationMs: number) =>
  Math.max(1, Math.floor(durationMs / MIN_EPISODE_MS))

const same = (a: readonly number[], b: readonly number[]) =>
  a.length === b.length && a.every((x, i) => x === b[i])

/**
 * Which length chip the cuts on the bar are, if any — so a chip is lit only while the bar
 * really shows its cuts. A dragged cut, or a cut added by hand, lights none.
 */
export function matchingMinutes(
  cuts: readonly number[],
  durationMs: number,
  pauses: readonly (readonly number[])[],
  keyframes: readonly number[],
): number | null {
  const sorted = [...cuts].sort((a, b) => a - b)
  for (const m of MINUTES) {
    if (same(sorted, cutsFor({ everyMs: m * 60_000 }, durationMs, pauses, keyframes))) return m
  }
  return null
}

/** The split an address names: `#/split?id=<uuid>`. */
export function splitIdFrom(hash: string): string | null {
  return /^#\/split\?(?:.*&)?id=([0-9a-f-]{36})(?:&|$)/.exec(hash)?.[1] ?? null
}

/** The address of a split, or of the Split page when none is open. */
export const splitHash = (id: string | null) => (id ? `#/split?id=${id}` : '#/split')

/**
 * How far the cutting has got: the episodes that already have their own file. Counted from
 * the server's answer, which records each as it is written.
 */
export const written = (episodes: readonly { asset_id?: string | null }[]) =>
  episodes.filter((e) => e.asset_id).length

/**
 * Where to play to check a cut: a few seconds either side, so the creator hears the last
 * words before it and the first after.
 */
export const CHECK_MS = 3_000
export function checkWindow(cutMs: number, durationMs: number): [number, number] {
  return [Math.max(0, cutMs - CHECK_MS), Math.min(durationMs, cutMs + CHECK_MS)]
}
