/**
 * The things the Studio makes, as Home lists them. The ids are the server's lane ids, except
 * `explainer` and `series` (made by Series' pipeline) and `voice` (a place, not a video).
 */
import type { ReactNode } from 'react'

import { RECIPES } from '../../app/data'
import type { Seed, Studio } from '../../app/live'
import {
  IconClip,
  IconCombine,
  IconDub,
  IconExplainer,
  IconNarrate,
  IconRecap,
  IconScissors,
  IconCreate,
  IconSeries,
  IconSubtitle,
  IconVoice,
} from '../../ui/icons'

export type Task = { id: string; name: string; line: string; icon: () => ReactNode; soon?: boolean }

const ALL: Task[] = [
  //: The Create tab: what kind of video (Story, Explainer, Ads, …), one press.
  { id: 'create', name: 'Create', line: 'Idea to video', icon: IconCreate },
  { id: 'subtitle_only', name: 'Subtitle', line: 'Captions, any language', icon: IconSubtitle },
  { id: 'dub', name: 'Dub', line: 'New voice and language', icon: IconDub },
  { id: 'recap', name: 'Recap', line: 'Commentary over a film', icon: IconRecap },
  { id: 'clip_long_video', name: 'Clip', line: 'Long video to shorts', icon: IconClip },
  { id: 'narrate', name: 'Narrate', line: 'Your script, read aloud', icon: IconNarrate },
  { id: 'voice', name: 'Voice', line: 'Record once', icon: IconVoice },
  //: Offered for a typed topic: one Explain video from it (an episode of no show).
  { id: 'explainer', name: 'Explainer', line: 'Topic in, one video out', icon: IconExplainer },
  //: Offered for a dropped video, never as a task of its own: its recipe, the creator's topic.
  { id: 'series_like', name: 'A series like it', line: 'Its recipe, your topic', icon: IconSeries },
  //: It makes the videos the tasks start from: a tile of its own, and offered for a dropped
  //: video too — first when it is long (`start.offersFor`).
  { id: 'split', name: 'Split into episodes', line: 'A long video, in parts', icon: IconScissors },
  //: Split's mirror: episodes, uploads and clips joined into one video for a task to start
  //: from (`features/combine`). Not offered for a dropped file: one file is one video.
  { id: 'combine', name: 'Combine videos', line: 'Several videos, as one', icon: IconCombine },
]

/** Only the lanes this server runs; Create, Voice, Split and Combine always show. Neither a
 *  split nor a combine is a lane, but a long drama is cut into episodes before any of them is
 *  subtitled, and several are joined before a recap tells them as one story. */
export const TASKS = ALL.filter(
  //: Explain is offered for a typed topic and lives in Create, not on Home's tiles.
  (t) =>
    t.id === 'create' ||
    t.id === 'voice' ||
    t.id === 'split' ||
    t.id === 'combine' ||
    (t.id !== 'explainer' && RECIPES.some((r) => r.id === t.id)),
)

/** What a dropped file can be offered as: every task but Combine, and the series made like it. */
export const OFFERS = ALL.filter(
  (t) =>
    (TASKS.includes(t) && t.id !== 'combine') ||
    ['explainer', 'series_like', 'split'].includes(t.id),
)

export const taskName = (id: string) => ALL.find((t) => t.id === id)?.name ?? id

export const SERIES_SOON =
  'Series is being built: a topic in, a whole episode out, with the same cast every week. For now, Narrate turns a script you write into a video.'

/** Open a task's form as a new video, starting from what was given. */
export function startTask(s: Studio, id: string, given?: Seed) {
  if (id === 'split') {
    //: The Split screen uploads the file and measures it (`features/split`).
    s.setSeed(given?.file ? { file: given.file, text: given.text } : null)
    s.go('split')
    return
  }
  if (id === 'combine') {
    //: The Combine screen opens at its picker; the videos are chosen there (`features/combine`).
    s.setSeed(null)
    s.go('combine')
    try {
      window.history.replaceState(window.history.state, '', '#/combine')
    } catch {
      //: A sandboxed frame can refuse; the screen opens at its picker either way.
    }
    return
  }
  if (id === 'voice') {
    s.go('voice')
    return
  }
  if (id === 'series_like') {
    //: Series reads the file as a sample (`features/series/Like`).
    s.setSeed({ file: given?.file ?? null, text: '' })
    s.go('series')
    return
  }
  if (id === 'explainer') {
    //: Series' page for one video on its own, the topic typed on Home filled in.
    s.setSeed(given?.text.trim() ? { file: null, text: given.text.trim() } : null)
    s.go('series')
    try {
      window.history.replaceState(window.history.state, '', '#/create?new=own')
    } catch {
      //: A sandboxed frame can refuse: Series opens at its shelf instead.
    }
    return
  }
  if (id === 'create') {
    s.setSeed(null)
    s.go('series')
    try {
      window.history.replaceState(window.history.state, '', '#/create')
    } catch {
      //: A sandboxed frame can refuse; Create opens at its cards either way.
    }
    return
  }
  if (id === 'series') {
    //: A topic typed on Home: straight to a new episode with it. Nothing typed: the same page
    //: as the Series tab, the creator's shows, not the newest show's topic page.
    s.setSeed(given?.text.trim() ? { file: null, text: given.text.trim() } : null)
    s.go('series')
    return
  }
  s.setSeed(given ?? null)
  s.setProjectId(null)
  s.setRecipe(id)
  s.go('recipe')
}
