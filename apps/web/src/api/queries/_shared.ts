/**
 * What every part of the server state shares: the cache keys, how often to poll, and the few
 * helpers each module's hooks use. Only `keys` and `VideoQuality` are public (`index.ts`).
 */

/*
 * What a mutation can say about itself to the cache's error handler in `main.tsx`.
 *
 * `inline`: the screen that fired it shows its failure itself, next to the thing that was
 * pressed — so the cache must not also raise a toast saying the same thing somewhere else.
 * Every other mutation that fails says so in a toast; before, most of them failed silently
 * and the edit simply did not stick.
 */
declare module '@tanstack/react-query' {
  interface Register {
    mutationMeta: { inline?: boolean }
  }
}

export const INLINE = { inline: true } as const

/**
 * The generated SDK's response generic widens `.data` to a union of the payload's field
 * types — the installed `@hey-api/client-fetch` and the generator disagree on that generic.
 * The schema types themselves are correct, so each call is pinned to the one it returns.
 * This is the only place that knowledge lives; if the versions align later, these go away.
 */
export const as = <T>(value: unknown): T => value as T

/** How real moving footage is made: Standard is MiniMax H3, Premium is Wan 3.0. */
export type VideoQuality = 'standard' | 'premium'

export const keys = {
  session: ['session'] as const,
  channel: ['channel'] as const,
  recipes: ['recipes'] as const,
  languages: ['languages'] as const,
  voices: (language: string) => ['voices', language] as const,
  projects: ['projects'] as const,
  project: (id: string) => ['project', id] as const,
  plan: (id: string) => ['plan', id] as const,
  credits: ['credits'] as const,
  history: ['credits', 'history'] as const,
  quote: (id: string) => ['quote', id] as const,
  renders: (id: string) => ['renders', id] as const,
  jobs: (id: string | null) => ['jobs', id ?? 'all'] as const,
  myVoice: ['channel', 'voice'] as const,
}

/**
 * How often to re-read while work is in flight.
 *
 * `design-brief.md` asks for per-scene progress and never one global spinner, so the
 * storyboard polls itself rather than blocking on a single request. Two seconds is slow
 * enough not to hammer the API and fast enough that a scene landing feels immediate.
 */
export const WHILE_WORKING = 2000

/**
 * Scene states that mean "something is still coming".
 *
 * `failed` is settled: it will not change without the user retrying, so polling it forever
 * is a request every two seconds for a scene that is never going to move on its own.
 */
export const UNSETTLED = new Set(['draft', 'previewing', 'upgrading'])
