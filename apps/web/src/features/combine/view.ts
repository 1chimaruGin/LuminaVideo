/**
 * Combine's arithmetic, with no React in it: the order the videos play in, what each keeps,
 * where each sits in the combined video, how long they run together, and whether the server
 * will take them. The limits mirror `domain.combine` on the server, so a pick the server would
 * refuse is said here before anything is sent.
 */

/** One video in the order: where it came from, what it is called there, and what of it is kept. */
export type Pick = {
  /** Unique in the order, so the same video can be put in twice. */
  key: string
  assetId: string
  /** What the preview plays: its light copy where there is one, else the video itself. */
  playId: string
  title: string
  /** The whole video's length. */
  durationMs: number
  /** What the part keeps of it, trimmed on the lane: `0` to `durationMs` untrimmed. */
  inMs: number
  outMs: number
  /** `part`: already in the combined video being edited, wherever it first came from. */
  kind: 'upload' | 'episode' | 'combined' | 'device' | 'part'
}

/** `domain.combine.MIN_PARTS`, `MAX_PARTS`, `MAX_TOTAL_MS`, `MIN_PART_MS`. */
export const MIN_PARTS = 2
export const MAX_PARTS = 30
export const MAX_TOTAL_MS = 6 * 60 * 60 * 1000
export const MIN_PART_MS = 500

/** How long a part runs as trimmed. */
export const keptMs = (p: Pick) => p.outMs - p.inMs

/** Where each part starts in the combined video. */
export function startsOf(picks: readonly Pick[]): number[] {
  const out: number[] = []
  let at = 0
  for (const p of picks) {
    out.push(at)
    at += keptMs(p)
  }
  return out
}

/** Which part plays at `ms` of the combined video, and how far into its kept stretch — the
 *  last part's end for a moment past the end. Null with nothing in the order. */
export function locate(picks: readonly Pick[], ms: number): { index: number; offset: number } | null {
  if (!picks.length) return null
  const starts = startsOf(picks)
  for (let i = picks.length - 1; i >= 0; i--) {
    if (ms >= starts[i]!) return { index: i, offset: Math.min(ms - starts[i]!, keptMs(picks[i]!)) }
  }
  return { index: 0, offset: 0 }
}

/** `p` with one edge moved to `ms` of its own video: held inside the video, and to at least
 *  `MIN_PART_MS`, as the server holds it (`domain.combine.span`). */
export function trimmed(p: Pick, side: 'in' | 'out', ms: number): Pick {
  const at = Math.round(ms)
  return side === 'in'
    ? { ...p, inMs: Math.min(Math.max(0, at), p.outMs - MIN_PART_MS) }
    : { ...p, outMs: Math.max(Math.min(p.durationMs, at), p.inMs + MIN_PART_MS) }
}

/** What the server is sent for a part's trim: null when it is whole, which lets it be copied. */
export const spanOf = (p: Pick): [number, number] | null =>
  p.inMs <= 0 && p.outMs >= p.durationMs ? null : [p.inMs, p.outMs]

/** `picks` with the one at `i` moved by `by` places, held inside the list. */
export function moved<T>(picks: readonly T[], i: number, by: number): T[] {
  const to = Math.min(picks.length - 1, Math.max(0, i + by))
  if (to === i || i < 0 || i >= picks.length) return [...picks]
  const out = [...picks]
  const [one] = out.splice(i, 1)
  out.splice(to, 0, one!)
  return out
}

/** `picks` with the one at `from` taken out and put back at `to` — where it was dropped, counted
 *  in the list as it was before it was picked up. */
export function moveTo<T>(picks: readonly T[], from: number, to: number): T[] {
  return moved(picks, from, to - from)
}

/** Where something dragged over the row at `over` lands: before that row when over its first
 *  half, after it when over its second — so a row can be put last as well as first. Counted in
 *  the list as it is, with the dragged one still in it. */
export function dropAt(from: number, over: number, after: boolean): number {
  const at = after ? over + 1 : over
  return at > from ? at - 1 : at
}

/** How each kind of video is described under its name in the order. */
export function kindWords(kind: Pick['kind']): string {
  if (kind === 'device') return 'From your device'
  if (kind === 'part') return 'In this video'
  return KIND_NAME[kind].replace(/s$/, '')
}

export const totalMs = (picks: readonly Pick[]) => picks.reduce((n, p) => n + keptMs(p), 0)

/** Why these cannot be combined yet, in the creator's words — or null when they can. */
export function problem(picks: readonly Pick[]): string | null {
  if (picks.length < MIN_PARTS) return `Add at least ${MIN_PARTS} videos`
  if (picks.length > MAX_PARTS) return `Combine at most ${MAX_PARTS} videos at a time`
  if (totalMs(picks) > MAX_TOTAL_MS) return `Together these run over ${MAX_TOTAL_MS / 3_600_000} hours`
  return null
}

/** `domain.combine.default_title`: what the result is called when the creator names nothing. */
export const defaultTitle = (count: number) => `${count} videos combined`

/** One address for the page and one per combined video: `#/combine`, `#/combine?id=<id>`. */
export function combineIdFrom(hash: string): string | null {
  const [path, query] = hash.split('?')
  if (path !== '#/combine') return null
  return new URLSearchParams(query ?? '').get('id')
}
export const combineHash = (id: string | null) => (id ? `#/combine?id=${id}` : '#/combine')

/** What the picker's tabs call each kind of video. */
export const KIND_NAME: Record<Exclude<Pick['kind'], 'device' | 'part'>, string> = {
  episode: 'Episodes',
  upload: 'Uploads',
  combined: 'Combined',
}
