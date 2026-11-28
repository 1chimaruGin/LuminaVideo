/**
 * The images a creator has put in their videos — backgrounds and side panels — gathered from
 * their projects' framing, so one uploaded for Episode 7 can be used again on Episode 8
 * without finding the file and uploading it again.
 *
 * Read from the projects rather than asked of the server: the framing already names every
 * image in use, in every shape. An image taken off every project is not here — nothing names
 * it any more.
 */
import type { ProjectOut } from '@lumina/client'

export type UsedImage = {
  /** The upload's asset id. */
  asset: string
  /** The projects it is in, the most recent first. */
  projects: { id: string; title: string }[]
  /** When the most recent of them was made. */
  at: string
}

//: Where an image sits in a shape's framing: behind the video, or in a side panel.
const SLOTS = ['background_image', 'top_image', 'bottom_image'] as const

/** Every image the projects use, each once, the most recently used first. */
export function usedImages(projects: readonly ProjectOut[]): UsedImage[] {
  const found = new Map<string, UsedImage>()
  for (const p of [...projects].sort((a, b) => b.created_at.localeCompare(a.created_at))) {
    for (const f of Object.values(p.framing ?? {})) {
      for (const slot of SLOTS) {
        const asset = f?.[slot]
        if (!asset) continue
        const seen = found.get(asset)
        if (!seen) found.set(asset, { asset, projects: [{ id: p.id, title: p.title || 'Untitled' }], at: p.created_at })
        else if (!seen.projects.some((x) => x.id === p.id)) seen.projects.push({ id: p.id, title: p.title || 'Untitled' })
      }
    }
  }
  return [...found.values()]
}
