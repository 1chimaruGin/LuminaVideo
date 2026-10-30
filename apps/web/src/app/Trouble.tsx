/**
 * What the Studio shows when something did not work.
 *
 * Three cases, one file, because they are one question — "is this broken, or just empty?" —
 * and the answer has to look the same wherever it is asked:
 *
 *   - `ErrorBoundary`: a screen threw while drawing. Without one, React unmounts the whole
 *     tree and the creator is left looking at a black page with no way back but the address
 *     bar. With it, the header survives and the screen offers to try again.
 *   - `LoadError`: a list or a page could not be fetched. It used to fall through to the
 *     empty state — "Nothing here yet", a balance of 0 — which is a confident statement that
 *     is false, and the most alarming thing a creator with forty videos can be shown.
 *   - `ConnectionBanner`: the browser is offline, or Lumina cannot be reached. Said once at
 *     the top rather than as a failure from whichever button is pressed next.
 */
import { Component, useEffect, useState, type ErrorInfo, type ReactNode } from 'react'

import { useQueryClient } from '@tanstack/react-query'

import { messageOf } from '../api/errors'
import { useUnreachable } from '../api/signals'
import markUrl from '../assets/lumina-disc-320.webp'
import { IconRefresh } from './icons'

/**
 * Catch a screen that threw, and offer a way out.
 *
 * `resetKey`: when it changes the boundary clears itself — so moving to another screen from
 * the header leaves the broken one behind instead of showing the same recovery card there.
 * `whole`: this is the outermost boundary, around everything; there is no shell around it to
 * sit in, so it draws its own page.
 */
export class ErrorBoundary extends Component<
  { children: ReactNode; resetKey?: string; whole?: boolean },
  { error: Error | null; key: string | undefined }
> {
  state = { error: null as Error | null, key: this.props.resetKey }

  static getDerivedStateFromError(error: unknown) {
    return { error: error instanceof Error ? error : new Error(String(error)) }
  }

  static getDerivedStateFromProps(
    props: { resetKey?: string },
    state: { error: Error | null; key: string | undefined },
  ) {
    //: A new screen is a fresh start: forget what broke the last one.
    if (props.resetKey !== state.key) return { error: null, key: props.resetKey }
    return null
  }

  componentDidCatch(error: unknown, info: ErrorInfo) {
    //: Kept for whoever opens the console to report it; the creator sees a sentence.
    console.error('[Lumina] a screen failed to draw', error, info.componentStack)
  }

  render() {
    if (!this.state.error) return this.props.children
    const card = <Broken onRetry={() => this.setState({ error: null })} />
    //: The outermost one has no shell around it, so it brings the page's own frame.
    return this.props.whole ? <div className="shell">{card}</div> : card
  }
}

function Broken({ onRetry }: { onRetry: () => void }) {
  return (
    <div className="view center">
      <div className="view-inner mid">
        <div className="broken" role="alert">
          <img src={markUrl} alt="" />
          <p className="kicker">Lumina Creator Studio</p>
          <h1>Something broke on this screen</h1>
          {/* Every edit saves as it is made, so this is true of everything but a half-typed
              field — and saying so is what stops a creator reloading in a panic. */}
          <p className="lede">
            What you had already saved is safe. Try again, or reload the page if it keeps happening.
          </p>
          <div className="broken-actions">
            <button type="button" className="btn primary" onClick={onRetry}>
              Try again
            </button>
            <button type="button" className="btn" onClick={() => window.location.reload()}>
              <IconRefresh size={17} />
              Reload
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}

/**
 * A load that failed, said as one: why, and a way to ask again.
 *
 * Small and inline, in the place the list or the number would have been — not a page of its
 * own, because the rest of the screen usually still works and is still worth using.
 */
export function LoadError({
  error,
  onRetry,
  what = 'This could not be loaded.',
  compact = false,
}: {
  error: unknown
  onRetry: () => unknown
  /** The fallback sentence, for an error that does not carry one of its own. */
  what?: string
  /** On one line, for a row inside a card rather than a card of its own. */
  compact?: boolean
}) {
  const [asking, setAsking] = useState(false)
  return (
    <div className={`load-error${compact ? ' compact' : ''}`} role="alert">
      <span>{messageOf(error, what) ?? what}</span>
      <button
        type="button"
        className="btn sm"
        disabled={asking}
        onClick={() => {
          setAsking(true)
          //: A retry that fails again is shown by this same card, from the query's own error;
          //: the rejection itself has nothing more to say.
          void Promise.resolve()
            .then(onRetry)
            .catch(() => {})
            .finally(() => setAsking(false))
        }}
      >
        <IconRefresh size={15} />
        {asking ? 'Trying…' : 'Try again'}
      </button>
    </div>
  )
}

/** Whether the browser says it is online, kept current. */
function useOnline(): boolean {
  const [online, setOnline] = useState(() => navigator.onLine !== false)
  useEffect(() => {
    const on = () => setOnline(true)
    const off = () => setOnline(false)
    window.addEventListener('online', on)
    window.addEventListener('offline', off)
    return () => {
      window.removeEventListener('online', on)
      window.removeEventListener('offline', off)
    }
  }, [])
  return online
}

/** How often to look again while Lumina cannot be reached. */
const RETRY_MS = 8000

/**
 * One line at the top while the connection is the problem.
 *
 * Offline is the browser's word; "can't reach Lumina" is ours, from requests that failed
 * without an answer (see `noteUnreachable` in `main.tsx`). The second asks again by itself
 * — the session check, the cheapest request there is — so the banner goes away on its own
 * once the way is open, rather than waiting for the creator to press something.
 */
export function ConnectionBanner() {
  const online = useOnline()
  const unreachable = useUnreachable()
  const qc = useQueryClient()

  useEffect(() => {
    if (!online || !unreachable) return
    const t = window.setInterval(() => void qc.refetchQueries({ queryKey: ['session'] }), RETRY_MS)
    return () => window.clearInterval(t)
  }, [online, unreachable, qc])

  if (online && !unreachable) return null
  return (
    <p className="conn-note" role="status">
      {online ? (
        <>
          <span className="spinner" aria-hidden="true" />
          Can&rsquo;t reach Lumina — retrying…
        </>
      ) : (
        <>You&rsquo;re offline — changes will be saved when you&rsquo;re back.</>
      )}
    </p>
  )
}
