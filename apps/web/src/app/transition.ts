/**
 * Screen changes, animated by the browser.
 *
 * Switching screens used to swap one tree for another in a single frame: the header's
 * pipeline jumped, the action bar blinked out and back with different words, and whatever
 * the new screen fetched popped in a moment later. Each piece was correct and together they
 * read as a glitch. A view transition snapshots the old screen, renders the new one, and
 * cross-fades between them, so the whole change is one movement.
 *
 * Where the browser has no view transitions (Firefox, older Safari) the change is immediate
 * and the CSS fallback in `app.css` fades the new screen in. With reduced motion, neither.
 */
import { flushSync } from 'react-dom'

type Started = { ready?: Promise<unknown>; finished?: Promise<unknown> }
type WithTransitions = Document & { startViewTransition?: (update: () => void) => Started }

export function transition(change: () => void): void {
  const doc = document as WithTransitions
  const still = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  if (!doc.startViewTransition || still) {
    change()
    return
  }
  //: Synchronously inside the callback: the browser takes the "after" snapshot as soon as it
  //: returns, and a state update React had merely scheduled would not be on screen yet.
  const started = doc.startViewTransition(() => flushSync(change))
  //: A second change before the first has finished skips the first, and the browser rejects
  //: its promises with "Transition was skipped" — expected, so not an uncaught error.
  started?.ready?.catch(() => {})
  started?.finished?.catch(() => {})
}
