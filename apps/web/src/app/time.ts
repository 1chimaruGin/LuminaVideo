/*
 * Times on screen, three ways — one each, here, rather than a `clock` per screen.
 *
 * A length and a position differ by one rounding, and it matters: a 4.6 s video is "0:05"
 * long, but a playhead 4.6 s in has not reached 0:05 yet, and showing it there makes the
 * timecode disagree with the line under it.
 */

/** How long something is — a video, a clip, a voice — as `m:ss`, to the nearest second. */
export function formatLength(ms: number): string {
  const total = Math.max(0, Math.round(ms / 1000))
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}

/** Where something is on the timeline, as `m:ss` — or `m:ss.s` where tenths matter, as cue
 *  timings do. Counted down, so a moment reads as the second it is in. */
export function formatPosition(ms: number, tenths = false): string {
  const total = Math.max(0, ms) / 1000
  const m = Math.floor(total / 60)
  const s = total - m * 60
  return tenths
    ? `${m}:${s.toFixed(1).padStart(4, '0')}`
    : `${m}:${String(Math.floor(s)).padStart(2, '0')}`
}

/** `m:ss.cc` — the playhead's own reading, to the hundredth (or fewer `digits`). */
export function formatTimecode(ms: number, digits = 2): string {
  const total = Math.max(0, ms) / 1000
  const m = Math.floor(total / 60)
  return `${m}:${(total - m * 60).toFixed(digits).padStart(digits + 3, '0')}`
}

/** How long ago, in the unit a person would say it in. */
export function ago(iso: string): string {
  const mins = Math.max(0, (Date.now() - new Date(iso).getTime()) / 60000)
  if (mins < 1) return 'Just now'
  if (mins < 60) return `${Math.floor(mins)} min ago`
  const hours = mins / 60
  if (hours < 24) return `${Math.floor(hours)} hr ago`
  const days = Math.floor(hours / 24)
  if (days === 1) return 'Yesterday'
  if (days < 7) return `${days} days ago`
  if (days < 30) return `${Math.floor(days / 7)} wk ago`
  return new Date(iso).toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
  })
}
