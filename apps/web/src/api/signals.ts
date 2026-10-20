/**
 * Two small facts about the connection that more than one part of the app needs to know.
 *
 * Module-level stores rather than React state, because the things that learn them — the query
 * cache's error handlers in `main.tsx`, the session check — run outside any component, and the
 * things that show them — the sign-in screen, the banner in the shell — are far from there.
 * Read in components through `useSyncExternalStore`.
 */
import { useSyncExternalStore } from 'react'

type Listener = () => void

function store<T>(initial: T) {
  let value = initial
  const listeners = new Set<Listener>()
  return {
    get: () => value,
    set: (next: T) => {
      if (Object.is(next, value)) return
      value = next
      for (const l of listeners) l()
    },
    subscribe: (l: Listener) => {
      listeners.add(l)
      return () => {
        listeners.delete(l)
      }
    },
  }
}

/*
 * The session ended on the server's say-so — expired or revoked — rather than by the creator
 * pressing Sign out. The sign-in screen says so in one line, because being dropped there with
 * no reason looks like the app forgot who you were. Cleared once a new session is stored.
 */
const ended = store(false)

export const markSessionEnded = () => ended.set(true)
export const clearSessionEnded = () => ended.set(false)
export const useSessionEnded = () => useSyncExternalStore(ended.subscribe, ended.get)

/*
 * Requests failing because Lumina cannot be reached, counted since the last one that worked.
 *
 * A count rather than a flag so one success — any query at all — says the way is open again.
 * The banner shows while it is above zero.
 */
const unreachable = store(0)

export const noteUnreachable = () => unreachable.set(unreachable.get() + 1)
/** True when this success ended a run of failures. */
export const noteReached = (): boolean => {
  const was = unreachable.get()
  unreachable.set(0)
  return was > 0
}
export const useUnreachable = () =>
  useSyncExternalStore(unreachable.subscribe, () => unreachable.get() > 0)
