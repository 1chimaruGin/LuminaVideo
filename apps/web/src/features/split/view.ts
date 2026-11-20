/**
 * The Split screen's own arithmetic: lengths as the creator reads them, which picture of the
 * filmstrip shows a moment, which length chip the cuts on the bar match, and the split named
 * in the address. The cut rules themselves are the server's, mirrored in `app/split.ts`.
 *
 * No React here — `view.test.ts` pins it.
 */
import { MIN_EPISODE_MS, suggest } from '../../app/split'

/**
 * The episode lengths a chip can offer, smallest first: from a quarter minute, for a clip
 * cut into parts for short video, to an hour, for a film.
 */
const LENGTHS_S = [15, 30, 60, 120, 180, 300, 600, 900, 1200, 1800, 2700, 3600]

/**
 * The lengths worth offering for this video, in ms: those that make between 2 and 12
 * episodes, at most four. A 1-minute clip is offered 15 s and 30 s; 24 minutes, 2 to 10
 * minutes; a two-hour film, 10 to 30 minutes. Never one that makes a single episode.
 */
export function lengthsFor(durationMs: number): number[] {
  return LENGTHS_S.map((s) => s * 1000)
    .filter((ms) => ms >= MIN_EPISODE_MS && durationMs / ms >= 2 && durationMs / ms <= 12)
    .slice(0, 4)
}

/** "30 s", "5 min". */
export const lengthLabel = (ms: number) => (ms < 60_000 ? `${ms / 1000} s` : `${ms / 60_000} min`)

/**
 * The cuts to open a split with when the server's suggestion was one whole episode — a video
 * shorter than its ten-minute default. The longest length on offer: the fewest episodes.
 */
export function openingCuts(
  durationMs: number,
  pauses: readonly (readonly number[])[],
  keyframes: readonly number[],
): number[] {
  const longest = lengthsFor(durationMs).at(-1)
  return longest ? cutsFor({ everyMs: longest }, durationMs, pauses, keyframes) : []
}

/** Make a file's name read as a title: no extension, no underscores. */
export const titleFrom = (fileName: string) =>
  fileName
    .replace(/\.[^.]+$/, '')
    .replace(/[_]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()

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

/**
 * A time typed as `clock` shows it — `4:05`, `1:02:03` — read back to milliseconds. Seconds
 * alone (`245`) and a tenth (`4:05.5`) are taken too; anything else is `null`, so a slip of
 * the finger is refused rather than read as some other time.
 */
export function readClock(text: string): number | null {
  const parts = text.trim().split(':')
  const whole = parts.slice(0, -1).every((p) => /^\d+$/.test(p))
  if (parts.length > 3 || !whole || !/^\d+(\.\d+)?$/.test(parts.at(-1)!)) return null
  const [s, m = 0, h = 0] = parts.map(Number).reverse()
  if (parts.length > 1 && s! >= 60) return null
  if (parts.length > 2 && m >= 60) return null
  return Math.round(((h * 60 + m) * 60 + s!) * 1000)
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
 * really shows its cuts. A dragged cut, a cut added by hand, or no cut at all lights none.
 */
export function matchingLength(
  cuts: readonly number[],
  lengths: readonly number[],
  durationMs: number,
  pauses: readonly (readonly number[])[],
  keyframes: readonly number[],
): number | null {
  if (!cuts.length) return null
  const sorted = [...cuts].sort((a, b) => a - b)
  for (const ms of lengths) {
    if (same(sorted, cutsFor({ everyMs: ms }, durationMs, pauses, keyframes))) return ms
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
