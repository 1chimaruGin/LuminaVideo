/**
 * A project's video, still uploading after the project started from its sound.
 *
 * A Subtitle or a Dub is made from the video's sound alone (`RecipeSpec.hears_ahead`), so the
 * Studio sends the sound, starts the project, and keeps uploading the video beside it — then
 * attaches it (`PUT /projects/{id}/source`). The upload belongs to the tab, not to the page
 * that started it: the creator can move to another screen and it carries on, and the
 * project's page reads its progress from here. Closing the tab ends it, so the tab asks
 * first; the project's page then asks for the file again.
 *
 * Plain module state read through `useSyncExternalStore` — progress of one upload in this
 * tab, not server state, and not worth another state library.
 */
import { useSyncExternalStore } from 'react'

import type { QueryClient } from '@tanstack/react-query'
import { projectsAttachSource } from '@lumina/client'

import { messageOf } from '../api/errors'
import { keys } from '../api/queries/_shared'
import { uploadFile } from '../api/upload'

export type Arriving = {
  sent: number
  total: number
  /** Why it stopped, in the creator's words; null while it goes. */
  failed: string | null
}

const uploads = new Map<string, Arriving>()
const watchers = new Set<() => void>()

function set(projectId: string, next: Arriving | null) {
  if (next) uploads.set(projectId, next)
  else uploads.delete(projectId)
  guard()
  for (const w of watchers) w()
}

/** While a video is going up, leaving the page asks first: the upload dies with the tab. */
function stay(e: BeforeUnloadEvent) {
  e.preventDefault()
}
function guard() {
  const busy = [...uploads.values()].some((u) => !u.failed)
  window.removeEventListener('beforeunload', stay)
  if (busy) window.addEventListener('beforeunload', stay)
}

/**
 * Upload `video` and attach it to the project that started from its sound. Answers once it
 * is attached, or has failed — the failure kept for the project's page to show, with the way
 * to choose the file again.
 */
export async function sendVideo(projectId: string, video: File, qc: QueryClient): Promise<void> {
  set(projectId, { sent: 0, total: video.size, failed: null })
  try {
    const up = await uploadFile(video, (sent, total) =>
      set(projectId, { sent, total, failed: null }),
    )
    await projectsAttachSource({
      path: { project_id: projectId },
      body: { asset_id: up.asset_id },
      throwOnError: true,
    })
    set(projectId, null)
    await Promise.all([
      qc.invalidateQueries({ queryKey: keys.project(projectId) }),
      qc.invalidateQueries({ queryKey: keys.projects }),
      qc.invalidateQueries({ queryKey: ['plan'] }),
    ])
  } catch (err) {
    set(projectId, {
      sent: 0,
      total: video.size,
      failed: messageOf(err, 'The video did not finish uploading.'),
    })
  }
}

function watch(onChange: () => void) {
  watchers.add(onChange)
  return () => {
    watchers.delete(onChange)
  }
}

/** This tab's upload of the project's video, if one is going or has failed; else null. */
export function useArriving(projectId: string | null): Arriving | null {
  return useSyncExternalStore(watch, () => (projectId ? (uploads.get(projectId) ?? null) : null))
}
