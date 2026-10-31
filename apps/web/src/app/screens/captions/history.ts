/**
 * The editor's Undo and Redo: how things were before each edit, and the edits undone.
 *
 * The stack is plain data with the moves as pure functions, so the rules — fifty steps, a new
 * edit ends the run Redo could walk back through, a refused save takes its step back out — are
 * tested without a browser. Putting a step back is the screen's (`restore`), because only it
 * knows the clips, the lines and the music; it answers with how things are now, which becomes
 * the step the other of Undo and Redo restores.
 */
import { useState } from 'react'

export type History<T> = {
  /** How things were before each edit, newest last. */
  readonly undos: readonly T[]
  /** The edits undone, newest last. */
  readonly redos: readonly T[]
}

//: As many steps back as Undo keeps. Enough for a session's worth of nudges.
export const HISTORY_LIMIT = 50

export const emptyHistory = <T>(): History<T> => ({ undos: [], redos: [] })

/** A new edit: remembered for Undo, and the end of whatever Redo could have put back. */
export const recorded = <T>(h: History<T>, step: T): History<T> => ({
  undos: [...h.undos.slice(-(HISTORY_LIMIT - 1)), step],
  redos: [],
})

/** An edit whose save was refused: nothing changed, so there is nothing to take back. */
export const forgotten = <T>(h: History<T>, step: T): History<T> => ({
  ...h,
  undos: h.undos.filter((x) => x !== step),
})

/** The last edit undone; `now` — how things were before Undo — is what Redo puts back. */
export const undone = <T>(h: History<T>, now: T | null): History<T> => ({
  undos: h.undos.slice(0, -1),
  redos: now ? [...h.redos, now] : h.redos,
})

/** The last undo redone; `now` is what Undo will put back. */
export const redone = <T>(h: History<T>, now: T | null): History<T> => ({
  undos: now ? [...h.undos, now] : h.undos,
  redos: h.redos.slice(0, -1),
})

/**
 * The history as state, with `restore` passed to each Undo and Redo rather than to the hook:
 * it closes over most of the screen, which is not all there yet where the hook is called.
 *
 * `restore` runs once, outside the state update, because it saves: an updater runs twice
 * under StrictMode and would send every Undo twice.
 */
export type HistoryOf<T> = ReturnType<typeof useHistory<T>>

export function useHistory<T>() {
  const [h, setH] = useState<History<T>>(emptyHistory)
  return {
    undos: h.undos,
    redos: h.redos,
    record: (step: T) => setH((x) => recorded(x, step)),
    forget: (step: T) => setH((x) => forgotten(x, step)),
    undo: (restore: (step: T) => T | null) => {
      const last = h.undos.at(-1)
      if (last === undefined) return false
      const now = restore(last)
      setH((x) => undone(x, now))
      return true
    },
    redo: (restore: (step: T) => T | null) => {
      const next = h.redos.at(-1)
      if (next === undefined) return false
      const now = restore(next)
      setH((x) => redone(x, now))
      return true
    },
  }
}
