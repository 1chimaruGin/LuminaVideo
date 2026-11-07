/**
 * The things the Studio makes, as Home lists them. The ids are the server's lane ids, except
 * `series` (still being built) and `voice` (a place, not a video).
 */
import type { ReactNode } from 'react'

import { RECIPES } from '../../app/data'
import type { Seed, Studio } from '../../app/live'
import {
  IconClip,
  IconDub,
  IconNarrate,
  IconRecap,
  IconScissors,
  IconSeries,
  IconSubtitle,
  IconVoice,
} from '../../ui/icons'

export type Task = { id: string; name: string; line: string; icon: () => ReactNode; soon?: boolean }

const ALL: Task[] = [
  { id: 'series', name: 'Series', line: 'Topic in, episode out', icon: IconSeries },
  { id: 'subtitle_only', name: 'Subtitle', line: 'Captions, any language', icon: IconSubtitle },
  { id: 'dub', name: 'Dub', line: 'New voice and language', icon: IconDub },
  { id: 'recap', name: 'Recap', line: 'Commentary over a film', icon: IconRecap },
  { id: 'clip_long_video', name: 'Clip', line: 'Long video to shorts', icon: IconClip },
  { id: 'narrate', name: 'Narrate', line: 'Your script, read aloud', icon: IconNarrate },
  { id: 'voice', name: 'Voice', line: 'Record once', icon: IconVoice },
  //: Offered for a dropped video, never as a task of its own: its recipe, the creator's topic.
  { id: 'series_like', name: 'A series like it', line: 'Its recipe, your topic', icon: IconSeries },
  //: Offered for a dropped video too: it makes the videos the tasks start from.
  { id: 'split', name: 'Split into episodes', line: 'A long video, in parts', icon: IconScissors },
]

/** Only the lanes this server runs; Series and Voice always show. */
export const TASKS = ALL.filter(
  (t) => t.id === 'series' || t.id === 'voice' || RECIPES.some((r) => r.id === t.id),
)

/** What a dropped file can be offered as: every task, and the series made like it. */
export const OFFERS = ALL.filter(
  (t) => TASKS.includes(t) || t.id === 'series_like' || t.id === 'split',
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
