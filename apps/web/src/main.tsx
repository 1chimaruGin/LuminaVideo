/**
 * App entry.
 *
 * The app talks to the real API. There is no mock path any more: fake rows in the real app
 * are how you ship a demo that does not work, and the design export still lives at
 * /mock.html for anyone reviewing the visual design rather than the product.
 */
import React from 'react'
import ReactDOM from 'react-dom/client'

import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from '@tanstack/react-query'

import { currentToken } from './api/client'
import { isNetworkError, isSignedOut } from './api/errors'
import { noteReached, noteUnreachable } from './api/signals'
import { App } from './app/App'
import { watchForNewVersion } from './app/fresh'
import { toastError } from './app/toasts'
import { ErrorBoundary } from './app/Trouble'

/**
 * In development, evict any service worker that is still installed.
 *
 * The PWA plugin precaches the built app, and a worker registered from an earlier production
 * build keeps serving that build to this origin — the dev server's changes never arrive. It
 * is a trap that closes behind you: `/sw.js` on the dev server falls through to index.html,
 * so the browser cannot fetch a valid replacement script and the stale worker stays installed
 * indefinitely. The symptom is an app that never updates however many times you reload, and
 * looks like the build is broken.
 *
 * Unregistering from the page rather than fixing the worker, because the page always runs:
 * the worker cannot fix itself once its own script no longer parses.
 *
 * Production is untouched — see the `workbox` options in `vite.config.ts`, which make the
 * shipped worker replace itself rather than needing this.
 */
if (import.meta.env.DEV && 'serviceWorker' in navigator) {
  void (async () => {
    const workers = await navigator.serviceWorker.getRegistrations()
    if (!workers.length) return
    await Promise.all(workers.map((w) => w.unregister()))
    if ('caches' in window) {
      const names = await caches.keys()
      await Promise.all(names.map((n) => caches.delete(n)))
    }
    // The page currently on screen was served by the worker that just went away, so it is
    // still the stale one. One reload, and only when something was actually removed, so this
    // cannot loop.
    location.reload()
  })()
}

/**
 * What every failed request means beyond the screen that made it.
 *
 * Two things, whichever request it was:
 *
 *   - A 401 that says the session is over sends the session check again, with the token as
 *     it is now. That check is the one that signs the creator out (see `useSession`) — not
 *     this, because this cannot tell a refusal of the current token from the late answer to a
 *     request sent with the one before it.
 *   - A request that never reached Lumina counts towards the banner in the shell; any answer
 *     at all resets it, and asks again for whatever failed while the way was closed.
 */
function failed(error: unknown, key?: readonly unknown[]) {
  if (isNetworkError(error)) noteUnreachable()
  if (isSignedOut(error) && currentToken() && key?.[0] !== 'session') {
    void qc.invalidateQueries({ queryKey: ['session'] })
  }
}

function answered() {
  if (noteReached()) {
    void qc.refetchQueries({ type: 'active', predicate: (q) => q.state.status === 'error' })
  }
}

/**
 * Retry is off.
 *
 * Most failures here are a 401 before sign-in or a 409 the user needs to see — retrying
 * either just delays an answer the screen already knows how to show. The long-running work
 * is polled explicitly by the queries that care, not retried blindly by all of them.
 *
 * Nothing refetches just because the tab came back, and an answer is fresh for 30 seconds.
 * Coming back to the editor used to refetch about nine queries at once — the plan, the edit,
 * the server-side caption layout among them — and re-render the whole editor for answers that
 * had not changed. What does change on its own is already polled while it runs (a phase, a
 * render), and what the creator changes is invalidated by the mutation that changed it.
 */
const qc: QueryClient = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false, staleTime: 30_000 } },
  queryCache: new QueryCache({
    onError: (error, query) => failed(error, query.queryKey),
    onSuccess: answered,
  }),
  /*
   * The balance after every action that succeeds.
   *
   * Credits move on actions all over the Studio — a draft, a voice, an export — and the pill
   * refreshed only after the few that remembered to ask, so an export took its 2 credits on
   * the server while the header went on saying 500. Asking after every success costs one
   * small request and cannot be forgotten by the next feature that charges.
   */
  //: After the mutation's own handlers, not before: the cache's run first, and on sign-up that
  //: asked for the balance before the new token was stored — a 401, and a pill saying 0.
  mutationCache: new MutationCache({
    onSuccess: () => {
      answered()
      setTimeout(() => void qc.invalidateQueries({ queryKey: ['credits'] }), 0)
    },
    /*
     * A save that failed says so.
     *
     * Most of the Studio's edits save themselves as they are made, and most of those had no
     * error handling at all: the change fell back, or stayed on screen unsaved, and nothing
     * said either. Now every one that fails raises a toast — unless the screen shows that
     * failure itself (`meta.inline`), or it is the session ending, which the sign-in screen
     * says instead.
     */
    onError: (error, _variables, _context, mutation) => {
      failed(error)
      if (mutation.meta?.inline === true || isSignedOut(error)) return
      toastError(error, 'That change was not saved. Try again.')
    },
  }),
})

//: A deploy reaches an open tab at its next change of screen, not whenever it is next reloaded.
if (import.meta.env.PROD) watchForNewVersion(() => qc.isMutating() > 0)

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    {/* Outermost, so even a failure in the shell itself ends on a way back, not a black page. */}
    <ErrorBoundary whole>
      <QueryClientProvider client={qc}>
        <App />
      </QueryClientProvider>
    </ErrorBoundary>
  </React.StrictMode>,
)
