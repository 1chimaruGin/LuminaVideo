/**
 * What sits on the picture besides the captions: text layers and blurs.
 *
 * Both are lists edited in place — a keystroke or a drag shows at once — and written whole
 * once the editing pauses (`useHeldList`). Which of them are on screen at a moment, and what
 * a new one looks like, are pure functions, tested without a browser.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import type { BlurIn, TextLayerIn } from '@lumina/client'

import type { Playhead } from '../../playhead'
import { usePlayheadKey } from '../../playhead'
import type { SavedTitle } from '../../titles'
import { type Placed, clamp, inside, placeIn } from './model'

//: How long the hand must rest before a list being edited is saved.
const SAVE_AFTER_MS = 400

/**
 * A list held here while it is being edited, and written as one list when the editing pauses.
 * The server's copy wins again once nothing is mid-edit.
 */
export function useHeldList<T>(saved: T[], save: (next: T[]) => void) {
  const [list, setList] = useState<T[]>(saved)
  const savedKey = JSON.stringify(saved)
  const editing = useRef(false)
  useEffect(() => {
    if (!editing.current) setList(saved)
    // Keyed on the saved list's contents, not its identity: each refetch is a new array.
  }, [savedKey])
  const saveNow = useRef(save)
  saveNow.current = save
  const timer = useRef<number | undefined>(undefined)
  const edit = useCallback((next: T[]) => {
    setList(next)
    editing.current = true
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => {
      editing.current = false
      saveNow.current(next)
    }, SAVE_AFTER_MS)
  }, [])
  useEffect(() => () => window.clearTimeout(timer.current), [])
  return [list, edit] as const
}

const newId = () => Math.random().toString(36).slice(2, 10)

/** Whether a window `[start, end)` — an open end runs to the end — holds `at`. */
export const within = (at: number, start: number | null | undefined, end: number | null | undefined) =>
  at >= (start ?? 0) && (end == null || at < end)

/** The text layers with words on screen at `at`, by id, space-separated. */
export const textShowingAt = (layers: readonly TextLayerIn[], at: number) =>
  layers
    .filter((l) => (l.text ?? '').trim() && within(at, l.start_ms, l.end_ms))
    .map((l) => l.id)
    .join(' ')

/**
 * The blurs on screen at `at` of the upload playing (`asset`), by id, space-separated. A blur
 * is on an upload and timed in its clock, so `at` is that upload's time; a blur with no upload
 * is on the project's own (`own`).
 */
export const blursShowingAt = (blurs: readonly BlurIn[], at: number, asset: string | null, own: string | null) =>
  blurs
    .filter((b) => (b.asset_id ?? own) === asset && within(at, b.start_ms, b.end_ms))
    .map((b) => b.id)
    .join(' ')

/**
 * Where a layer sits in `shape`, borrowing another shape's spot if it has none there — the
 * same fallback the renderer uses.
 */
export const spotIn = (l: TextLayerIn, shape: string) =>
  l.at?.[shape] ?? Object.values(l.at ?? {})[0] ?? { x: 0.5, y: 0.15 }

/**
 * A new text layer, the `count`th: into the band above a fitted picture (whose top is `top`,
 * or none), stepping down so new layers do not stack exactly.
 */
export function newLayer(count: number, shape: string, top: number | null): TextLayerIn {
  const start = top !== null ? Math.max(0.08, top / 2) : 0.15
  const y = clamp(start + 0.07 * (count % 6), 0.05, 0.95)
  return {
    id: newId(),
    text: 'Your text',
    style: 'title',
    size: 1,
    color: null,
    bold: false,
    typeface: 'sans',
    start_ms: 0,
    end_ms: null,
    at: { [shape]: { x: 0.5, y } },
  }
}

/**
 * A new blur: across the bottom of the picture, where a burnt-in subtitle nearly always is. On
 * `asset` — the upload playing — once the video has been edited, and on the project's own
 * before.
 */
export const newBlur = (asset: string | null): BlurIn => ({
  id: newId(),
  shape: 'rounded',
  x: 0.1,
  y: 0.78,
  w: 0.8,
  h: 0.14,
  strength: 40,
  start_ms: 0,
  end_ms: null,
  asset_id: asset,
})

/**
 * Text layers — as many as the creator wants, like subtitles: each its own words, look, size,
 * colour and time on screen, dragged to where it sits in the shape being previewed.
 *
 * `top` is where a fitted picture's top edge is, for placing a new layer above it; `seek` puts
 * the preview at a moment.
 */
export function useTextLayers({
  saved,
  save,
  shape,
  top,
  head,
  seek,
}: {
  saved: TextLayerIn[]
  save: (next: TextLayerIn[]) => void
  shape: string
  top: number | null
  head: Playhead
  seek: (ms: number) => void
}) {
  const [layers, editLayers] = useHeldList(saved, save)
  const [chosenLayer, setChosenLayer] = useState<string | null>(null)

  const addLayer = () => {
    const l = newLayer(layers.length, shape, top)
    editLayers([...layers, l])
    setChosenLayer(l.id)
  }
  /** A saved title put on this video as it was saved — its words, look and place — with an id
   *  of its own (`app/titles`). Placed where a new layer would go in a shape it was not saved
   *  in. */
  const placeTitle = (t: SavedTitle) => {
    const fresh = newLayer(layers.length, shape, top)
    const l: TextLayerIn = {
      ...fresh,
      ...t.layer,
      id: fresh.id,
      at: { ...fresh.at, ...(t.layer.at ?? {}) },
    }
    editLayers([...layers, l])
    setChosenLayer(l.id)
  }
  /** Pick a layer — and, if it is not on screen at the playhead, go to where it is. */
  //: `jump`: put the preview inside the text's window, so choosing it shows it. Not for a press
  //: on its timing row — "End here" read the playhead after the jump, so an edge could only
  //: ever move inward.
  const chooseLayer = (id: string, jump = true) => {
    setChosenLayer(id)
    const l = layers.find((x) => x.id === id)
    if (!l || !jump) return
    if (!within(head.get(), l.start_ms, l.end_ms)) seek(inside(l.start_ms ?? 0, l.end_ms))
  }
  const patchLayer = (id: string, patch: Partial<TextLayerIn>) =>
    editLayers(layers.map((l) => (l.id === id ? { ...l, ...patch } : l)))
  const moveLayer = (id: string, spot: { x: number; y: number }) =>
    editLayers(layers.map((l) => (l.id === id ? { ...l, at: { ...l.at, [shape]: spot } } : l)))
  //: The text layers on screen now, by id — re-rendered when one comes or goes, not each frame.
  const showingIds = usePlayheadKey(head, (at) => textShowingAt(layers, at))
  const showing = useMemo(() => {
    const on = new Set(showingIds.split(' '))
    return layers.filter((l) => on.has(l.id))
  }, [layers, showingIds])

  return {
    layers,
    editLayers,
    chosenLayer,
    setChosenLayer,
    addLayer,
    placeTitle,
    chooseLayer,
    patchLayer,
    moveLayer,
    showing,
    spotOf: (l: TextLayerIn) => spotIn(l, shape),
  }
}

/**
 * Blur regions: parts of the footage to hide — an old subtitle, a logo, a username. Placed on
 * the picture rather than the frame (the renderer blurs the source before framing it), so a
 * region drawn on the TikTok preview covers the same thing in the YouTube export.
 *
 * A blur is on an upload, timed in that upload's clock — so it is matched against the clip
 * playing now (`clipNow`), and its times are read and set in that clip's own time. `placed` is
 * the edit, once the video has one.
 */
export function useBlurs({
  saved,
  save,
  clipNow,
  placed,
  own,
  head,
  seek,
}: {
  saved: BlurIn[]
  save: (next: BlurIn[]) => void
  clipNow: Placed | null
  placed: Placed[] | null
  own: string | null
  head: Playhead
  seek: (ms: number) => void
}) {
  const [blurs, editBlurs] = useHeldList(saved, save)
  const [chosenBlur, setChosenBlur] = useState<string | null>(null)
  const blurAsset = clipNow?.asset_id ?? own
  const blurTime = useCallback(
    (at: number) => (clipNow ? clipNow.in_ms + Math.max(0, at - clipNow.at) : at),
    [clipNow],
  )
  const addBlur = () => {
    const b = newBlur(placed ? blurAsset : null)
    editBlurs([...blurs, b])
    setChosenBlur(b.id)
  }
  const patchBlur = (id: string, patch: Partial<BlurIn>) =>
    editBlurs(blurs.map((b) => (b.id === id ? { ...b, ...patch } : b)))
  //: `jump` as a text layer's: not from the timing row, whose buttons read the playhead.
  const chooseBlur = (id: string, jump = true) => {
    setChosenBlur(id)
    const b = blurs.find((x) => x.id === id)
    if (!b || !jump) return
    const start = b.start_ms ?? 0
    const upload = b.asset_id ?? own
    if (upload === blurAsset && within(blurTime(head.get()), start, b.end_ms)) return
    if (!placed) {
      seek(inside(start, b.end_ms))
      return
    }
    //: Where its window lands in the edit, if anywhere is still in it.
    const hit = upload ? placeIn(placed, upload, start, b.end_ms ?? Number.MAX_SAFE_INTEGER)[0] : null
    if (hit) seek(inside(hit.span[0], hit.span[1]))
  }
  //: The regions on screen now, by id, as the text layers.
  const visibleBlurIds = usePlayheadKey(head, (at) => blursShowingAt(blurs, blurTime(at), blurAsset, own))
  const visibleBlurs = useMemo(() => {
    const on = new Set(visibleBlurIds.split(' '))
    return blurs.filter((b) => on.has(b.id))
  }, [blurs, visibleBlurIds])

  return {
    blurs,
    editBlurs,
    chosenBlur,
    setChosenBlur,
    blurTime,
    addBlur,
    patchBlur,
    chooseBlur,
    visibleBlurs,
  }
}
