/**
 * Where a long video is cut into episodes — the server's rules (`domain/split.py`), kept here
 * so a dragged cut shows where it will really land, and a suggestion appears at once, with no
 * round trip. The server snaps every cut again when they are saved; `split.test.ts` pins these
 * answers to the server's own, case for case.
 *
 * A cut is a stream copy, which can only start on a keyframe, so every cut is one: the keyframe
 * inside a pause in speech near where it was aimed, so no episode starts mid-sentence.
 */

/** `domain.split.MIN_EPISODE_MS`. */
export const MIN_EPISODE_MS = 10_000
/** `domain.split.REACH_MS`: how far a suggested cut may move to land in a pause. */
export const REACH_MS = 60_000
/** `domain.split.GOOD_PAUSE_MS`: past this, a longer pause is no better than a nearer one. */
export const GOOD_PAUSE_MS = 2_000
/** `domain.split.CLEAR_MS`: how far inside a pause a cut keeps from the speech either side. */
export const CLEAR_MS = 500

export type Span = { startMs: number; endMs: number }

function lowerBound(xs: readonly number[], x: number): number {
  let lo = 0
  let hi = xs.length
  while (lo < hi) {
    const mid = (lo + hi) >> 1
    if (xs[mid]! < x) lo = mid + 1
    else hi = mid
  }
  return lo
}

/** The keyframe nearest `ms`, the earlier on a tie; `ms` itself when none are known. */
export function snap(ms: number, keyframes: readonly number[]): number {
  if (!keyframes.length) return ms
  const i = lowerBound(keyframes, ms)
  const near = [keyframes[i - 1], keyframes[i]].filter((k): k is number => k !== undefined)
  return near.reduce((best, k) =>
    Math.abs(k - ms) < Math.abs(best - ms) || (Math.abs(k - ms) === Math.abs(best - ms) && k < best)
      ? k
      : best,
  )
}

function inside(keyframes: readonly number[], a: number, b: number): number[] {
  return keyframes.slice(lowerBound(keyframes, a), lowerBound(keyframes, b + 1))
}

function aim(target: number, a: number, b: number): number {
  const clear = Math.min(CLEAR_MS, Math.floor((b - a) / 2))
  return Math.min(Math.max(target, a + clear), b - clear)
}

const nearest = (ks: readonly number[], to: number) =>
  ks.reduce((best, k) =>
    Math.abs(k - to) < Math.abs(best - to) || (Math.abs(k - to) === Math.abs(best - to) && k < best)
      ? k
      : best,
  )

/** Where one cut goes, given where it was aimed — `domain.split.place`. */
export function place(
  target: number,
  pauses: readonly (readonly number[])[],
  keyframes: readonly number[],
  reachMs: number = REACH_MS,
): number {
  const near = pauses
    .map(([a, b]) => [a!, b!] as const)
    .filter(([a, b]) => b >= target - reachMs && a <= target + reachMs && b > a)
  const away = (a: number, b: number) => Math.abs(aim(target, a, b) - target)
  const framed = near
    .map(([a, b]) => ({ a, b, ks: inside(keyframes, a, b) }))
    .filter((p) => p.ks.length)
  if (framed.length) {
    const score = (p: { a: number; b: number }) => [-Math.min(p.b - p.a, GOOD_PAUSE_MS), away(p.a, p.b)]
    const best = framed.reduce((x, y) => {
      const [sx, dx] = score(x)
      const [sy, dy] = score(y)
      return sy! < sx! || (sy === sx && dy! < dx!) ? y : x
    })
    const clear = Math.min(CLEAR_MS, Math.floor((best.b - best.a) / 2))
    const ks = inside(keyframes, best.a + clear, best.b - clear)
    return nearest(ks.length ? ks : best.ks, aim(target, best.a, best.b))
  }
  if (near.length) {
    const [a, b] = near.reduce((x, y) => (away(...y) < away(...x) ? y : x))
    return snap(aim(target, a, b), keyframes)
  }
  return snap(target, keyframes)
}

/**
 * Cuts for episodes of about `everyMs`, or for `parts` episodes — `domain.split.suggest`.
 * "About" shares the video evenly between as many as fit.
 */
export function suggest(
  durationMs: number,
  pauses: readonly (readonly number[])[],
  keyframes: readonly number[],
  ask: { everyMs: number } | { parts: number },
): number[] {
  let parts = 'parts' in ask ? ask.parts : Math.max(1, Math.round(durationMs / ask.everyMs))
  parts = Math.max(1, Math.min(parts, Math.floor(durationMs / MIN_EPISODE_MS) || 1))
  //: At most a quarter of an episode, as the server moves it.
  const reach = Math.min(REACH_MS, Math.floor(Math.floor(durationMs / parts) / 4))
  const cuts: number[] = []
  for (let i = 1; i < parts; i++) {
    const at = place(Math.floor((durationMs * i) / parts), pauses, keyframes, reach)
    const floor = (cuts.at(-1) ?? 0) + MIN_EPISODE_MS
    if (floor <= at && at <= durationMs - MIN_EPISODE_MS) cuts.push(at)
  }
  return cuts
}

/** The episodes between the cuts, or why they cannot be — `domain.split.episodes`. */
export function episodes(cuts: readonly number[], durationMs: number): Span[] | string {
  const marks = [...new Set(cuts.map(Math.round))].filter((c) => c > 0 && c < durationMs).sort((a, b) => a - b)
  const edges = [0, ...marks, durationMs]
  const spans = edges.slice(1).map((end, i) => ({ startMs: edges[i]!, endMs: end }))
  const short = spans.find((s) => s.endMs - s.startMs < MIN_EPISODE_MS)
  if (short) {
    return `An episode would be ${((short.endMs - short.startMs) / 1000).toFixed(1)} s long; each needs at least ${MIN_EPISODE_MS / 1000} s.`
  }
  return spans
}

/** "Episode 3", counted from one — `domain.split.default_name`. */
export const defaultName = (index: number) => `Episode ${index + 1}`
