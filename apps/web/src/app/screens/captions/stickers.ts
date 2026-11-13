/**
 * Stickers on the picture — like, subscribe, the bell — from the built-in catalogue.
 *
 * A list edited in place and written whole once the editing pauses, as text layers are
 * (`useHeldList`). What moment of its file a sticker shows, how big it is drawn and where a new
 * one goes are pure functions mirroring `compose.stickers`, tested without a browser: the
 * preview plays the same file the export burns in, so the two must agree on the arithmetic.
 */
import { useMemo, useState } from 'react'

import type { StickerLayerIn, StickerOut } from '@lumina/client'

import type { Playhead } from '../../playhead'
import { usePlayheadKey } from '../../playhead'
import { useHeldList, within } from './layers'
import { clamp, inside } from './model'

//: `compose.stickers.MAX_PER_PROJECT`: each sticker is its own overlay on every frame.
export const MAX_STICKERS = 10
//: `compose.stickers.STICKER_SIZE`: the longer visible side, as a share of the short edge.
export const STICKER_SIZE = 0.4
//: The size multiplier's range — `StickerLayerIn.size`.
export const STICKER_SIZE_MIN = 0.25
export const STICKER_SIZE_MAX = 2.5
//: How long a new sticker shows when its file is shorter: long enough to be read.
const NEW_FOR_MS = 4000
//: Where a sticker with no spot in any shape sits — `compose._stickers`'s fallback.
const DEFAULT_SPOT = { x: 0.5, y: 0.8 }

const newId = () => Math.random().toString(36).slice(2, 10)

/** The stickers on screen at `at`, by id, space-separated. */
export const stickersShowingAt = (layers: readonly StickerLayerIn[], at: number) =>
  layers
    .filter((l) => within(at, l.start_ms, l.end_ms))
    .map((l) => l.id)
    .join(' ')

/**
 * The moment of its file a sticker shows at `at` on the video, in ms — as the renderer plays
 * it: from its file's start when its window opens, over again when it runs out if it loops,
 * and held on its last frame if it does not. A still is always at 0.
 */
export function stickerClock(layer: StickerLayerIn, sticker: StickerOut, at: number): number {
  if (!sticker.animated || sticker.duration_ms <= 0) return 0
  const elapsed = Math.max(0, at - (layer.start_ms ?? 0))
  if (layer.loop ?? true) return elapsed % sticker.duration_ms
  //: A hair before the end: a `<video>` sought to its very end can show nothing.
  return Math.min(elapsed, sticker.duration_ms - 1)
}

/**
 * Its visible part's size on a frame whose short edge is `short`, in even pixels — exactly
 * `Placed.drawn`, so the preview is the export at any size.
 */
export function stickerDrawn(sticker: StickerOut, size: number, short: number): [number, number] {
  const [, , bw, bh] = sticker.box
  const scale = (STICKER_SIZE * short * size) / Math.max(bw, bh)
  const even = (v: number) => Math.max(2, Math.round(v / 2) * 2)
  return [even(bw * scale), even(bh * scale)]
}

/** Where a sticker sits in `shape`, borrowing another shape's spot — the renderer's fallback. */
export const stickerSpot = (l: StickerLayerIn, shape: string) =>
  l.at?.[shape] ?? Object.values(l.at ?? {})[0] ?? DEFAULT_SPOT

/**
 * A new sticker, the `count`th: in the lower part of the frame, where like-and-subscribe is
 * put, stepped so new ones do not stack exactly. From the playhead for its file's length — at
 * least `NEW_FOR_MS` — moved earlier if that would run past the end of the video.
 */
export function newSticker(
  sticker: StickerOut,
  count: number,
  shape: string,
  at: number,
  duration: number,
): StickerLayerIn {
  const length = Math.max(NEW_FOR_MS, sticker.duration_ms)
  const end = duration > 0 ? Math.min(duration, Math.round(at) + length) : Math.round(at) + length
  const start = Math.max(0, Math.min(Math.round(at), end - length))
  return {
    id: newId(),
    sticker: sticker.key,
    size: 1,
    loop: true,
    start_ms: start,
    end_ms: end,
    //: A step about a sticker's own height on a wide frame: 0.08 left two of them overlapping.
    at: { [shape]: { x: DEFAULT_SPOT.x, y: clamp(DEFAULT_SPOT.y - 0.15 * (count % 4), 0.1, 0.9) } },
  }
}

/**
 * Which row of their lane each sticker's bar goes on: the first whose last bar has ended by the
 * time this one starts. Bars that overlap in time are stacked rather than drawn over each
 * other, and the lane is split into as many rows as that takes.
 */
export function laneRows(layers: readonly StickerLayerIn[], total: number): { row: Map<string, number>; rows: number } {
  const ends: number[] = []
  const row = new Map<string, number>()
  const ordered = [...layers].sort((a, b) => (a.start_ms ?? 0) - (b.start_ms ?? 0))
  for (const l of ordered) {
    const start = l.start_ms ?? 0
    let r = ends.findIndex((end) => end <= start)
    if (r < 0) r = ends.push(0) - 1
    ends[r] = l.end_ms ?? total
    row.set(l.id, r)
  }
  return { row, rows: Math.max(1, ends.length) }
}

/** A size inside the range the server accepts, in the 0.05 steps a corner moves it by. */
export const clampStickerSize = (size: number) =>
  clamp(Math.round(size * 20) / 20, STICKER_SIZE_MIN, STICKER_SIZE_MAX)

/**
 * Stickers on the video: chosen from the catalogue, dragged to where they sit in the shape
 * being previewed, sized by a corner, and timed in the panel or on their timeline lane.
 */
export function useStickers({
  saved,
  save,
  shape,
  head,
  duration,
  seek,
}: {
  saved: StickerLayerIn[]
  save: (next: StickerLayerIn[]) => void
  shape: string
  head: Playhead
  duration: number
  seek: (ms: number) => void
}) {
  const [stickers, editStickers] = useHeldList(saved, save)
  const [chosenSticker, setChosenSticker] = useState<string | null>(null)

  const addSticker = (s: StickerOut) => {
    if (stickers.length >= MAX_STICKERS) return
    const l = newSticker(s, stickers.length, shape, head.get(), duration)
    editStickers([...stickers, l])
    setChosenSticker(l.id)
    //: Into its window, so it shows the moment it is added — a play-head at the very end
    //: moved the window earlier than the playhead.
    if (!within(head.get(), l.start_ms, l.end_ms)) seek(inside(l.start_ms ?? 0, l.end_ms))
  }
  //: `jump` as a text layer's: not from the timing row, whose buttons read the playhead.
  const chooseSticker = (id: string, jump = true) => {
    setChosenSticker(id)
    const l = stickers.find((x) => x.id === id)
    if (!l || !jump) return
    if (!within(head.get(), l.start_ms, l.end_ms)) seek(inside(l.start_ms ?? 0, l.end_ms))
  }
  const patchSticker = (id: string, patch: Partial<StickerLayerIn>) =>
    editStickers(stickers.map((l) => (l.id === id ? { ...l, ...patch } : l)))
  const moveSticker = (id: string, spot: { x: number; y: number }) =>
    editStickers(stickers.map((l) => (l.id === id ? { ...l, at: { ...l.at, [shape]: spot } } : l)))
  const removeSticker = (id: string) => {
    editStickers(stickers.filter((l) => l.id !== id))
    if (chosenSticker === id) setChosenSticker(null)
  }
  //: On screen now, by id — re-rendered when one comes or goes, not each frame.
  const showingIds = usePlayheadKey(head, (at) => stickersShowingAt(stickers, at))
  const showingStickers = useMemo(() => {
    const on = new Set(showingIds.split(' '))
    return stickers.filter((l) => on.has(l.id))
  }, [stickers, showingIds])

  return {
    stickers,
    chosenSticker,
    setChosenSticker,
    addSticker,
    chooseSticker,
    patchSticker,
    moveSticker,
    removeSticker,
    showingStickers,
    stickerSpotOf: (l: StickerLayerIn) => stickerSpot(l, shape),
  }
}
