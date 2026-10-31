/**
 * A line at the bottom of the screen when something did not work and nothing else says so.
 *
 * Most edits save themselves — a caption dragged, a name typed, a setting switched — and when
 * one of those saves failed nothing told the creator: the change quietly fell back, or stayed
 * on screen unsaved, and they found out at export. A toast is the smallest honest answer for a
 * failure that has no place of its own on the screen. Failures that do have one (the brief's
 * button, the export, the voice bar) are shown there instead — see `meta.inline` in
 * `api/queries/_shared.ts`.
 *
 * A module-level store, so anything can raise one — the query cache in `main.tsx` runs
 * outside React — and one `<Toasts />` in the shell shows them.
 */
import { useSyncExternalStore } from 'react'

import { messageOf, shortfallOf, shortfallSentence } from '../api/errors'
import { IconClose } from './icons'

export type Toast = {
  id: number
  message: string
  /** Offer the way to the credits screen: the failure was a price not met. */
  credits?: boolean
}

/** How long one stays. Long enough to read a sentence twice. */
const SHOWN_MS = 6000
/** Past three, the oldest goes: a stack of failures reads as noise, not as information. */
const MOST = 3

let toasts: Toast[] = []
let nextId = 1
const timers = new Map<number, number>()
const listeners = new Set<() => void>()

function emit() {
  for (const l of listeners) l()
}

export function dismiss(id: number) {
  window.clearTimeout(timers.get(id))
  timers.delete(id)
  const was = toasts.length
  toasts = toasts.filter((t) => t.id !== id)
  if (toasts.length !== was) emit()
}

/**
 * Say something went wrong.
 *
 * The same sentence twice is one toast whose time starts again: six edits failing while the
 * connection is down are one fact, not six.
 */
export function toast(message: string, options: { credits?: boolean } = {}) {
  const same = toasts.find((t) => t.message === message)
  if (same) dismiss(same.id)
  const t: Toast = { id: nextId++, message, credits: options.credits }
  toasts = [...toasts, t]
  while (toasts.length > MOST) dismiss(toasts[0]!.id)
  timers.set(
    t.id,
    window.setTimeout(() => dismiss(t.id), SHOWN_MS),
  )
  emit()
}

/**
 * Say why a request failed, in the server's words where it has any.
 *
 * A 402 is not a fault: it is said as how far short the balance is, with the way to the
 * credits screen beside it.
 */
export function toastError(error: unknown, fallback: string) {
  const short = shortfallOf(error)
  if (short) toast(shortfallSentence(short), { credits: true })
  else toast(messageOf(error, fallback) ?? fallback)
}

const subscribe = (l: () => void) => {
  listeners.add(l)
  return () => {
    listeners.delete(l)
  }
}
const read = () => toasts

/**
 * The stack, bottom-centre, above the action bar.
 *
 * `aria-live="polite"` so a screen reader hears each one after whatever it was saying, rather
 * than being cut off by it. Not on Escape: that already closes whichever sheet is open, and
 * one key doing two things at once is how a creator loses the menu they were reading.
 */
export function Toasts({ onCredits }: { onCredits?: () => void }) {
  const shown = useSyncExternalStore(subscribe, read)
  return (
    <div className="toasts" aria-live="polite" aria-relevant="additions">
      {shown.map((t) => (
        <div key={t.id} className="toast" role="status">
          <span className="toast-text">{t.message}</span>
          {t.credits && onCredits ? (
            <button
              type="button"
              className="toast-act"
              onClick={() => {
                dismiss(t.id)
                onCredits()
              }}
            >
              Get credits
            </button>
          ) : null}
          <button
            type="button"
            className="toast-close"
            aria-label="Dismiss"
            onClick={() => dismiss(t.id)}
          >
            <IconClose size={15} />
          </button>
        </div>
      ))}
    </div>
  )
}
