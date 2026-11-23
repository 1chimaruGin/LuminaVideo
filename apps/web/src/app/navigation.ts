/**
 * Where the Studio is: the screen, the open project, and the way between screens — one
 * history, the browser's, with an address on every entry, kept across reloads.
 *
 * Runs before the project is loaded, since it is what says which project to load; so the lane,
 * which only the loaded project can answer, reaches `back` through `recipeRef`.
 */
import { useCallback, useEffect, useRef, useState } from 'react'

import { stepsFor } from './data'
import { freshOnNavigate } from './fresh'
import {
  NEEDS_PROJECT,
  opening,
  parseRoute,
  PROJECT_KEY,
  remembered,
  routeFor,
  SCREEN_KEY,
} from './route'
import { transition } from './transition'
import type { Screen } from './data'

export function useNavigation() {
  const [screen, setScreen] = useState<Screen>(opening)
  //: How many history entries this session pushed. Zero means the browser has nothing of ours
  //: to go back to — a reload straight onto a deep screen — and `back` must not call
  //: `history.back()`, which would leave the site.
  const pushes = useRef(0)
  const [projectId, setProjectIdRaw] = useState<string | null>(() => remembered(PROJECT_KEY))
  //: Read by `go`, which is stable across renders and would otherwise see the id it closed over.
  const projectRef = useRef<string | null>(projectId)
  projectRef.current = projectId
  //: The lane, for `back`'s "up" — set by the Studio once the project says which it is.
  const recipeRef = useRef('explainer')

  /**
   * Remember which project is open, across reloads.
   *
   * "The app must survive a closed tab" is a hard requirement in `design-brief.md`, and jobs
   * run for minutes — so closing the tab while a draft renders is the *expected* behaviour,
   * not an edge case. The id is kept so the storyboard, the editor and Deliver all resolve to
   * the right project when they are opened; the app no longer navigates into it by itself.
   */
  const setProjectId = useCallback((id: string | null) => {
    setProjectIdRaw(id)
    projectRef.current = id
    try {
      if (id) localStorage.setItem(PROJECT_KEY, id)
      else localStorage.removeItem(PROJECT_KEY)
    } catch {
      /* private windows and blocked site data both throw; the project is simply not kept */
    }
    //: A project made on the screen it was asked for from — a dub's words, read on the form
    //: that took the video — gets its address there and then, not at the next step: `#/recipe`
    //: alone names no project, and a reload or a shared link from it lost the video.
    try {
      const at = /^#\/(?:p\/[0-9a-f-]{36}\/)?([a-z]+)/.exec(window.location.hash)?.[1] as
        Screen | undefined
      if (id && at && NEEDS_PROJECT.has(at) && !window.location.hash.includes(id)) {
        window.history.replaceState(
          { ...(window.history.state ?? {}), screen: at, projectId: id },
          '',
          routeFor(at, id),
        )
      }
    } catch {
      /* a sandboxed frame can refuse; the address simply stays as it was */
    }
  }, [])

  const go = useCallback((next: Screen) => {
    try {
      localStorage.setItem(SCREEN_KEY, next)
    } catch {
      /* nothing is kept; the app still works, it just reopens on Start */
    }
    transition(() => setScreen(next))
    /*
     * One history, the browser's, with an address on every entry.
     *
     * The app used to keep a stack of its own beside the browser's and pop only one of them
     * on the way back, so once the browser's entries ran out the arrow fell through to stale
     * entries and bounced between two screens forever. The browser's stack is the stack; the
     * entry carries the screen and the project so `popstate` can restore both.
     */
    try {
      window.history.pushState(
        { screen: next, projectId: projectRef.current },
        '',
        routeFor(next, projectRef.current),
      )
      pushes.current += 1
    } catch {
      /* a sandboxed frame can refuse; in-app navigation still works */
    }
    //: The address now names the new screen, so a new version, if one is waiting, opens there.
    freshOnNavigate()
  }, [])

  const back = useCallback(() => {
    /*
     * Through the browser when this session put something there, so its back button and the
     * app's are one action rather than two stacks that drift apart.
     *
     * Not when it did not: a reload lands straight on a remembered screen with no entries of
     * ours behind it, and `history.back()` would then take the creator off the site. Then the
     * arrow means "up": the previous step of the funnel, or home.
     */
    if (pushes.current > 0) {
      //: Not decremented here — `popstate` does it, and that fires for the browser's own back
      //: button too. Counting in both places would drift the moment a creator used either.
      window.history.back()
      return
    }
    const steps = stepsFor(recipeRef.current)
    const at = steps.indexOf(screen)
    const up = at > 0 ? steps[at - 1] : undefined
    go(up ?? 'home')
  }, [screen, go])

  /*
   * The browser's back and forward, driving the same screen state.
   *
   * The entry pushed by `go` carries the screen it moved to; an entry from before the app
   * loaded carries nothing, and the app's own stack answers instead.
   */
  useEffect(() => {
    const onPop = (e: PopStateEvent) => {
      pushes.current = Math.max(0, pushes.current - 1)
      const state = e.state as { screen?: Screen; projectId?: string | null } | null
      const to = state?.screen
        ? { screen: state.screen, projectId: state.projectId ?? null }
        : parseRoute(window.location.hash)
      const next = to ?? { screen: 'home' as Screen, projectId: null }
      transition(() => {
        if (next.projectId) setProjectId(next.projectId)
        setScreen(next.screen)
      })
      try {
        localStorage.setItem(SCREEN_KEY, next.screen)
      } catch {
        /* nothing is kept */
      }
      freshOnNavigate()
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [setProjectId])

  //: Label the entry the app opened on, so going forward back into it restores the screen
  //: rather than falling through to the app's own stack.
  useEffect(() => {
    try {
      const first = opening()
      //: An address already naming this screen is kept whole: its query is the screen's
      //: (`#/generate?tool=script`) and the screen reads it after sign-in, not before.
      const kept = parseRoute(window.location.hash)?.screen === first
      window.history.replaceState(
        { screen: first, projectId: remembered(PROJECT_KEY) },
        '',
        kept ? window.location.hash : routeFor(first, remembered(PROJECT_KEY)),
      )
    } catch {
      /* a sandboxed frame can refuse */
    }
  }, [])

  return { screen, setScreen, projectId, setProjectId, go, back, recipeRef }
}
