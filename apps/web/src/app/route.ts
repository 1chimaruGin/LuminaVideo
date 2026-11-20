/**
 * Where the app is: each screen's address, and the project and screen kept across a reload.
 *
 * No React here — the Studio (`live.ts`) reads and writes these, and the tests beside this
 * file pin them.
 */
import type { Screen } from './data'

/** Which project was open, and which screen. Both survive a reload. */
export const PROJECT_KEY = 'lumina.project'
export const SCREEN_KEY = 'lumina.screen'

export function remembered(key: string): string | null {
  try {
    return localStorage.getItem(key)
  } catch {
    // Private windows and blocked site data both throw. Nothing is kept; nothing breaks.
    return null
  }
}

/**
 * Screens that mean nothing without a project.
 *
 * Restoring one of these with no project open would show an editor with no video in it, so
 * they fall back to Start. Everything else — the project list, the identity kit, credits —
 * stands on its own and can be returned to directly.
 */
export const NEEDS_PROJECT = new Set<Screen>([
  'recipe',
  'script',
  'board',
  'scene',
  'preview',
  'clips',
  'captions',
  'deliver',
])

/**
 * Where to open.
 *
 * The screen you were on, if there is one to go back to. A reload in the middle of a
 * forty-cue subtitle pass should not cost you your place — jobs run for minutes and
 * `design-brief.md` makes surviving a closed tab a hard requirement, which is worth very
 * little if reopening dumps you somewhere else.
 *
 * A first visit, or a remembered screen whose project is gone, opens on the Studio home. That
 * screen hands a creator with no videos yet straight to Start, so the first impression is
 * still Start.
 */
export function opening(): Screen {
  //: The address wins over memory: a link someone was sent, or a reload, names the screen.
  const linked = parseRoute(window.location.hash)
  if (linked) {
    if (linked.projectId) {
      try {
        localStorage.setItem(PROJECT_KEY, linked.projectId)
      } catch {
        /* not kept */
      }
    }
    return linked.screen
  }
  const screen = remembered(SCREEN_KEY) as Screen | null
  if (!screen || screen === 'auth') return 'home'
  if (NEEDS_PROJECT.has(screen) && !remembered(PROJECT_KEY)) return 'home'
  return screen
}

/*
 * Every screen has an address.
 *
 * The app had none: every screen was `/`, so a reload, a bookmark or a link sent to a friend
 * landed wherever local storage pointed, and the browser's own back button worked only as far
 * as this tab's pushes went. A hash rather than a path so a static host serves one file and
 * nothing has to rewrite URLs: `#/home`, `#/projects`, `#/p/<id>/captions`.
 */
const SCREENS = new Set<Screen>([
  'home',
  'preview',
  'profile',
  'script',
  'scene',
  'clips',
  'captions',
  'start',
  'recipe',
  'board',
  'deliver',
  'projects',
  'identity',
  'credits',
  'voice',
  'voices',
  'library',
  'series',
  'generate',
  'split',
  'combine',
])

/**
 * Screens whose address is another word: the Series tab became Create (7 Nov 2026), and its
 * address followed; `#/series` links people kept still open it.
 */
const ADDRESS: Partial<Record<Screen, string>> = { series: 'create' }
const SCREEN_OF: Record<string, Screen> = { create: 'series' }

export function routeFor(screen: Screen, projectId: string | null): string {
  if (NEEDS_PROJECT.has(screen) && projectId) return `#/p/${projectId}/${screen}`
  return `#/${ADDRESS[screen] ?? screen}`
}

export function parseRoute(hash: string): { screen: Screen; projectId: string | null } | null {
  //: A query after the screen is the screen's own business (`#/profile?linked=github`, where
  //: joining a provider comes back to); the route is read without it.
  const m = /^#\/(?:p\/([0-9a-f-]{36})\/)?([a-z]+)(?:\?[^#]*)?$/.exec(hash)
  if (!m) return null
  const screen = (SCREEN_OF[m[2]!] ?? m[2]) as Screen
  if (!SCREENS.has(screen) || screen === 'auth') return null
  if (NEEDS_PROJECT.has(screen) && !m[1]) return null
  return { screen, projectId: m[1] ?? null }
}
