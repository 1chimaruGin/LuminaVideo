/**
 * Reading what the API said when it refused.
 *
 * One place, because the shape is not obvious and every screen that guessed it got it wrong.
 * `@hey-api/client-fetch` with `throwOnError` throws the **parsed response body itself** —
 * so a 401 arrives as `{detail: "..."}`, not wrapped in an `error` field. Three screens
 * assumed the wrapper and silently fell through to "check your connection", which turned
 * every deliberate, useful refusal into a network error.
 *
 * And it is not always a body. A request that never reached the server throws the browser's
 * own `TypeError: Failed to fetch`; a proxy in front of the API answers with an HTML page,
 * which arrives as a plain string; and the app's own helpers (uploads, links, downloads)
 * throw ordinary `Error`s carrying a sentence. All of them land here.
 */

/** What to say when the request never reached Lumina at all. */
export const UNREACHABLE = 'Could not reach Lumina. Check your connection and try again.'

/** FastAPI's `detail`, whatever shape this particular error used. */
function detailOf(error: unknown): unknown {
  if (!error || typeof error !== 'object') return undefined
  const body = error as Record<string, unknown>
  // The thrown value is the body. `body.error` is checked too so a change in the client's
  // contract degrades to the old behaviour rather than to silence.
  const inner = body.error as Record<string, unknown> | undefined
  return body.detail ?? inner?.detail
}

/**
 * Whether the request failed before any server answered it.
 *
 * `fetch` rejects with a `TypeError` for every one of those — offline, DNS, a refused
 * connection, CORS — and only the wording differs by browser: Chrome's "Failed to fetch",
 * Firefox's "NetworkError when attempting to fetch resource", Safari's "Load failed".
 */
export function isNetworkError(error: unknown): boolean {
  return error instanceof TypeError && /fetch|network|load failed/i.test(error.message)
}

/**
 * Whether the API said the session is over — expired, revoked, or never there.
 *
 * Read from the sentence, because the generated client attaches no status. The server words
 * its 401s exactly so: "session expired; sign in again" and "not signed in".
 */
export function isSignedOut(error: unknown): boolean {
  const detail = detailOf(error)
  return typeof detail === 'string' && /session expired|not signed in/i.test(detail)
}

/** Whether a body that came back as text is a proxy's error page rather than a sentence. */
function isPage(text: string): boolean {
  const t = text.trim()
  return !t || /^<|<html|<body|<!doctype/i.test(t) || /^internal server error$/i.test(t)
}

/** "This needs 14 credits and you have 2 — 12 more to go." */
export function shortfallSentence(s: Shortfall): string {
  const credits = (n: number) => `${n} credit${n === 1 ? '' : 's'}`
  return `This needs ${credits(s.needed)} and you have ${s.available} — ${s.short_by} more to go.`
}

/**
 * A sentence to show the person, or null if the error is not one they can act on.
 *
 * The server's own wording is used verbatim where it has any: "There is already an account
 * with that email" is exactly right, and replacing it with something generic would throw away
 * the only part of the response that helps.
 */
export function messageOf(
  error: unknown,
  fallback = 'Something went wrong. Try again.',
): string | null {
  if (!error) return null
  if (isNetworkError(error)) return UNREACHABLE

  //: A proxy's page, or plain text from something that is not the API: a short sentence is
  //: worth showing, markup and "Internal Server Error" are not.
  if (typeof error === 'string') {
    const text = error.trim()
    return isPage(text) || text.length >= 200 ? fallback : text
  }

  //: The app's own failures — an upload refused, a link that could not be fetched — already
  //: carry a sentence written for the person reading it. A bug's own words ("Cannot read
  //: properties of undefined") and an abort's are not for the creator, so those fall back.
  if (error instanceof Error) {
    const internal =
      error instanceof TypeError ||
      error instanceof RangeError ||
      error instanceof ReferenceError ||
      error instanceof SyntaxError ||
      error.name === 'AbortError'
    return internal ? fallback : error.message.trim() || fallback
  }

  //: A 402 is three numbers rather than a sentence, so the interface words it.
  const short = shortfallOf(error)
  if (short) return shortfallSentence(short)

  const detail = detailOf(error)

  if (typeof detail === 'string') return detail

  if (Array.isArray(detail)) {
    // FastAPI's validation shape: a list of {msg, loc}. The first is the actionable one, and
    // its "Value error, " prefix is a pydantic implementation detail, not a message.
    const first = detail[0] as { msg?: string } | undefined
    if (first?.msg) return first.msg.replace(/^Value error, /, '')
  }

  if (detail && typeof detail === 'object' && 'message' in detail) {
    return String((detail as Record<string, unknown>).message)
  }

  return fallback
}

/** How far short of affording something the user is. */
export type Shortfall = { needed: number; available: number; short_by: number }

/**
 * Read a 402 into numbers a screen can place next to the button that was pressed.
 *
 * The server answers with the three figures rather than a sentence precisely so the interface
 * can word it — and so it can be worded in the creator's language rather than in English.
 * Anything that is not a shortfall returns null and is handled as an ordinary error.
 */
export function shortfallOf(error: unknown): Shortfall | null {
  const detail = detailOf(error)
  if (detail && typeof detail === 'object' && 'short_by' in detail) {
    const d = detail as Record<string, number>
    return {
      needed: Number(d.needed ?? 0),
      available: Number(d.available ?? 0),
      short_by: Number(d.short_by ?? 0),
    }
  }
  return null
}
