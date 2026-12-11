/**
 * Captions on one row: which piece of a line is on screen at a moment.
 *
 * The server splits each line (`captions.one_row`) and sends the pieces with the layout
 * (`CaptionLineOut.pieces`) — the same pieces the caption stage burns in and the subtitle file
 * carries — so the preview only has to pick the one being said, and light its units on the
 * piece's own clock rather than the line's.
 */
import type { CaptionLineOut } from '@lumina/client'

/** What the preview draws of a line: its units, when each starts, where it breaks. */
export type Shown = Pick<CaptionLineOut, 'units' | 'at' | 'breaks' | 'spaces' | 'also'>

/**
 * The part of `line` to draw at `share` of its time, and how far through that part it is.
 * A line with no pieces (two rows) is drawn whole. Past the last piece's end — a rounding
 * step at the very end of the line — the last piece stays up rather than nothing.
 */
export function shownAt(
  line: CaptionLineOut | undefined,
  share: number,
): { line: Shown | undefined; share: number } {
  const pieces = line?.pieces ?? []
  if (!line || pieces.length === 0) return { line, share }
  const piece = pieces.find((p) => share < p.end) ?? pieces[pieces.length - 1]!
  const span = Math.max(1e-9, piece.end - piece.start)
  return {
    line: { units: piece.units, at: piece.at, breaks: {}, spaces: piece.spaces, also: piece.also },
    share: Math.min(1, Math.max(0, (share - piece.start) / span)),
  }
}
