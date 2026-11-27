/**
 * A video's steps, and the ways into one.
 *
 * Kept apart from the screens so the home, the project list and the old shell can all say the
 * same thing about a video without importing each other — or each other's stylesheets.
 */
import { homeFor, type Screen } from './data'
import type { Studio } from './live'
import { isLane } from '../features/make/lanes'

/**
 * Each task's steps, as the creator thinks of them — not the server's stages, which are the
 * processing screen's business. Two steps can share a screen: Dub's voice and its edit are both
 * the editor, opened on a different tab.
 */
export const LANE_STEPS: Record<string, readonly (readonly [string, Screen])[]> = {
  subtitle_only: [
    ['Words', 'recipe'],
    ['Edit', 'captions'],
    ['Export', 'deliver'],
  ],
  dub: [
    ['Words', 'recipe'],
    ['Voice', 'captions'],
    ['Edit', 'captions'],
    ['Export', 'deliver'],
  ],
  clip_long_video: [
    ['Moments', 'clips'],
    ['Edit', 'captions'],
    ['Export', 'deliver'],
  ],
  narrate: [
    ['Script', 'recipe'],
    ['Pictures & voice', 'captions'],
    ['Export', 'deliver'],
  ],
  //: As a dub's, with the recap where the words were: it is the dub's words, written.
  recap: [
    ['Recap', 'recipe'],
    ['Voice', 'captions'],
    ['Edit', 'captions'],
    ['Export', 'deliver'],
  ],
}
export const GENERATE_STEPS = [
  ['Story', 'script'],
  ['Edit', 'board'],
  ['Post', 'deliver'],
] as const
export const LANE_NAMES: Record<string, string> = {
  subtitle_only: 'Subtitle',
  dub: 'Dub',
  clip_long_video: 'Clip',
  narrate: 'Narrate',
  recap: 'Recap',
}

/** The kinds of video that are one clip, and nothing to edit — see `laneOfProject`. */
const ONE_CLIP = new Set(['avatar'])

/**
 * The lane a project is listed and opened under: a one-clip video's own ("avatar"),
 * though it was made on the explainer's plan, else its recipe.
 */
export function laneOfProject(p: { recipe: string; clip?: string | null }): string {
  return p.clip ?? p.recipe
}

/** How far each project has got through its steps, kept in this browser. */
const REACHED_KEY = 'lumina.reached'

export function reachedOf(project: string | null): number {
  if (!project) return -1
  try {
    const all = JSON.parse(localStorage.getItem(REACHED_KEY) ?? '{}') as Record<string, number>
    return typeof all[project] === 'number' ? all[project]! : -1
  } catch {
    return -1
  }
}

export function rememberReached(project: string, step: number) {
  try {
    const all = JSON.parse(localStorage.getItem(REACHED_KEY) ?? '{}') as Record<string, number>
    localStorage.setItem(REACHED_KEY, JSON.stringify({ ...all, [project]: step }))
  } catch {
    // Not remembered: the steps fall back to only those up to this one.
  }
}

/**
 * Open a project from a list of them.
 *
 * An exported video opens on its files; one in progress on its own lane's working screen, not
 * the storyboard — see `homeFor`. Shared by the Studio home and Your videos so the two lists
 * cannot disagree about where the same card leads.
 */
export function openProject(s: Studio, id: string, recipe: string, exported: boolean) {
  //: A one-clip video (a talking avatar) is only its clip: it opens where it is watched.
  if (ONE_CLIP.has(recipe)) {
    window.location.hash = `#/create?clip=${id}`
    return
  }
  s.setProjectId(id)
  //: An old explainer has no editor any more: it opens where it can be watched and downloaded.
  s.go(exported || !isLane(recipe) ? 'deliver' : homeFor(recipe))
}

/** Open a screen at an address of its own: the screen reads the address when it opens. */
export function openAt(s: Studio, screen: 'series' | 'split', hash: string) {
  s.go(screen)
  try {
    window.history.replaceState(window.history.state, '', hash)
  } catch {
    //: A sandboxed frame can refuse: the screen opens at its start instead.
  }
}

/**
 * A plate per project.
 *
 * Derived from the id rather than stored: it has to be stable across reloads, and a random
 * colour that changes every render makes the gallery impossible to scan. It sits behind the
 * card's picture and shows only while that loads, or when there is no picture yet — and none
 * is invented, which would be a lie about what is finished.
 */
export function plate(id: string): string {
  const hue = [...id].reduce((n, ch) => (n * 31 + ch.charCodeAt(0)) % 360, 7)
  return `linear-gradient(150deg, hsl(${hue} 42% 26%), hsl(${(hue + 40) % 360} 38% 9%) 72%)`
}
