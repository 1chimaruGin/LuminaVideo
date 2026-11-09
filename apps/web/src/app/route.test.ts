/**
 * Every screen has an address. A project's screens carry the project in it, so a reload or a
 * link lands on the same video; anything that is not a screen, or a project's screen with no
 * project, is no address at all — the app then opens where it remembers.
 */
import { describe, expect, it } from 'vitest'

import { parseRoute, routeFor } from './route'

const ID = '4df2d327-324f-4075-8c4c-e05e559346ad'

describe('an address', () => {
  it('names the project on the screens that need one', () => {
    expect(routeFor('captions', ID)).toBe(`#/p/${ID}/captions`)
    expect(routeFor('projects', ID)).toBe('#/projects')
  })

  it('is Create for the tab that was Series, and old Series links still open it', () => {
    expect(routeFor('series', null)).toBe('#/create')
    expect(parseRoute('#/create?explain=1')).toEqual({ screen: 'series', projectId: null })
    expect(parseRoute('#/series?e=x')).toEqual({ screen: 'series', projectId: null })
  })

  it('has no project in it when there is none', () => {
    expect(routeFor('captions', null)).toBe('#/captions')
  })
})

describe('reading one', () => {
  it('finds the screen and the project', () => {
    expect(parseRoute(`#/p/${ID}/deliver`)).toEqual({ screen: 'deliver', projectId: ID })
    expect(parseRoute('#/credits')).toEqual({ screen: 'credits', projectId: null })
  })

  it("leaves the screen's own query to the screen", () => {
    expect(parseRoute('#/profile?linked=github')).toEqual({ screen: 'profile', projectId: null })
  })

  it('refuses what is not a screen, signing in, and a project screen with no project', () => {
    expect(parseRoute('#/nowhere')).toBeNull()
    expect(parseRoute('#/auth')).toBeNull()
    expect(parseRoute('#/captions')).toBeNull()
    expect(parseRoute('')).toBeNull()
  })

  it('reads back every address it writes', () => {
    for (const screen of ['captions', 'board', 'home', 'identity'] as const) {
      expect(parseRoute(routeFor(screen, ID))?.screen).toBe(screen)
    }
  })
})
