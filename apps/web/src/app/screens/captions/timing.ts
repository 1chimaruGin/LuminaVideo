/**
 * A line's timing in the subtitle editor: retiming one so Undo can put it back, and which line
 * the inspector is about while its In and Out are stepped.
 *
 * The rules are pure functions — which line is the inspector's, whether a step has landed — so
 * they are tested without a browser; the hooks only hold state around them.
 */
import { useEffect, useState } from 'react'

import type { Playhead } from '../../playhead'
import { usePlayheadKey } from '../../playhead'
import type { HistoryOf } from './history'
import { type Cue, toSource } from './model'
import type { Step } from './Timeline'

/** A line's times as the inspector last asked for them, ahead of the save. */
export type Held = { readonly id: string; readonly startMs: number; readonly endMs: number }

//: How long a step is held when its save lands somewhere else than asked — a line in an
//: edited video can come back a millisecond off — so the inspector does not stay on it.
export const HOLD_MS = 4000

/** The line that last started at `at`: the one on screen, or in a gap the one just before it. */
export function lastStarted(cues: readonly Cue[], at: number): string | null {
  for (let i = cues.length - 1; i >= 0; i--) if (cues[i]!.startMs <= at) return cues[i]!.id
  return null
}

/** Whether a held step is over: its line came back at the times asked for, or has gone. */
export const landed = (held: Held | null, cues: readonly Cue[]): boolean => {
  if (!held) return false
  const cue = cues.find((c) => c.id === held.id)
  return !cue || (cue.startMs === held.startMs && cue.endMs === held.endMs)
}

/**
 * Retime lines in finished-video times, and remember each retime so Undo can put it back.
 *
 * `placeCue` saves without remembering — it is what Undo itself calls. `retimeCue` remembers,
 * and takes the step back out if the save is refused: nothing changed, so there is nothing to
 * undo.
 */
export function useRetime(
  cues: readonly Cue[],
  setCueTime: (sceneId: string, startMs: number, durationMs: number, onFail?: () => void) => void,
  history: HistoryOf<Step>,
) {
  /** Retime a line given finished-video times — stored in the time it was said. */
  const placeCue = (id: string, startMs: number, durationMs: number, onFail?: () => void) => {
    const cue = cues.find((c) => c.id === id)
    if (!cue) return
    const a = toSource(cue, startMs)
    const b = toSource(cue, startMs + durationMs)
    setCueTime(cue.sceneId, a, Math.max(200, b - a), onFail)
  }
  /** Retime a line — dragged, typed, or set to the playhead — so Undo can put it back. */
  const retimeCue = (id: string, startMs: number, durationMs: number, onFail?: () => void) => {
    const cue = cues.find((c) => c.id === id)
    if (!cue) return
    if (Math.round(startMs) === cue.startMs && Math.round(startMs + durationMs) === cue.endMs) return
    const step: Step = { kind: 'time', id, startMs: cue.startMs, endMs: cue.endMs }
    history.record(step)
    placeCue(id, startMs, durationMs, () => {
      history.forget(step)
      onFail?.()
    })
  }
  return { placeCue, retimeCue }
}

/**
 * The line the inspector is about, and its In and Out as last set there.
 *
 * The line on screen by default, or in a gap the one just before it — by id, so this changes
 * when the playhead crosses a line, not each frame.
 *
 * A step on In or Out is held until its save lands. Retiming waits on the plan refetch, so
 * without the hold each quick press stepped from the saved time, and a step on one edge sent
 * the other as last saved — undoing a step on it still in flight. The hold also keeps the
 * inspector on the line: a step earlier moves the preview to a moment the saved line does not
 * cover yet, so the inspector went to the line before, and the next press retimed that one.
 * Let go when the saved times arrive, when the save is refused, or after `HOLD_MS`.
 */
export function useLineFocus(
  cues: readonly Cue[],
  live: Cue | null,
  head: Playhead,
  retimeCue: (id: string, startMs: number, durationMs: number, onFail?: () => void) => void,
) {
  const lastStartedId = usePlayheadKey(head, (at) => lastStarted(cues, at))
  const [held, setHeld] = useState<Held | null>(null)
  const done = landed(held, cues)
  useEffect(() => {
    if (done) setHeld(null)
  }, [done])
  useEffect(() => {
    if (!held) return
    const t = window.setTimeout(() => setHeld(null), HOLD_MS)
    return () => window.clearTimeout(t)
  }, [held])

  const heldCue = held ? cues.find((c) => c.id === held.id) : undefined
  const focus = heldCue ?? live ?? cues.find((c) => c.id === lastStartedId) ?? cues[0] ?? null
  const mine = held && focus?.id === held.id ? held : null
  const focusIn = mine ? mine.startMs : (focus?.startMs ?? 0)
  const focusOut = mine ? mine.endMs : (focus?.endMs ?? 0)
  /** Set the focused line's In and Out, holding them on screen until the save lands. */
  const stepFocus = (startMs: number, endMs: number) => {
    if (!focus) return
    const asked: Held = { id: focus.id, startMs, endMs }
    setHeld(asked)
    retimeCue(focus.id, startMs, endMs - startMs, () => setHeld((now) => (now === asked ? null : now)))
  }
  return { focus, focusAt: focus ? cues.indexOf(focus) : -1, focusIn, focusOut, stepFocus }
}
