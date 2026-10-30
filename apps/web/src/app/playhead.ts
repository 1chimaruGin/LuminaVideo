/**
 * Where the editor's playhead is, kept outside React state.
 *
 * Playing a video moves it every frame. Held as state at the top of the editor, that re-rendered
 * the whole editor sixty times a second — every subtitle row, every block on the timeline, the
 * key handlers re-attached each time — for a number that only the playhead line, the timecodes
 * and the caption on the picture actually show.
 *
 * So the time lives here. What draws it subscribes to every move (`usePlayhead`), what only
 * cares which line or layer is current subscribes to that (`usePlayheadKey`, which re-renders
 * only when its answer changes), and handlers read it when they run (`get`).
 */

import { useSyncExternalStore } from 'react'

export type Playhead = {
  /** Milliseconds into the finished video. */
  get: () => number
  set: (ms: number) => void
  subscribe: (listener: () => void) => () => void
}

export function playhead(): Playhead {
  let ms = 0
  const listeners = new Set<() => void>()
  return {
    get: () => ms,
    set: (next) => {
      if (next === ms) return
      ms = next
      for (const listener of listeners) listener()
    },
    subscribe: (listener) => {
      listeners.add(listener)
      return () => {
        listeners.delete(listener)
      }
    },
  }
}

/** The time itself, for what draws it: re-renders on every move. */
export function usePlayhead(clock: Playhead): number {
  return useSyncExternalStore(clock.subscribe, clock.get)
}

/**
 * Something that follows from the time — the line on screen, the layers showing — re-rendered
 * only when it changes. `key` must return a primitive, so an unchanged answer is recognised.
 */
export function usePlayheadKey<T extends string | number | boolean | null>(
  clock: Playhead,
  key: (ms: number) => T,
): T {
  return useSyncExternalStore(clock.subscribe, () => key(clock.get()))
}
