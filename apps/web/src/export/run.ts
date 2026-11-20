/**
 * Exporting in this browser, from the page's side: wait for the server to describe the export
 * (its captions drawn, its sound mixed), fetch where each file lives, and hand the rest to the
 * worker (`./worker.ts`), which makes the video.
 */
import { rendersGetRender, rendersGetRenderPlan, type RenderOut } from '@lumina/client'

import '../api/client'
import { mediaLink } from '../api/media'
import { as } from '../api/queries/_shared'
import { cannotMakeHere, type Plan } from './plan'
import type { FromWorker, Links, ToWorker } from './worker'

/** The export is one only the server can make yet; `message` says why, to the creator. */
export class NeedsServer extends Error {}

/** Whether this browser has what making a video takes: WebCodecs, workers and an offscreen
 *  canvas, on a secure page — Chrome and Edge. Whether it can encode this size is asked when
 *  the worker starts, of the encoder itself. */
export function canMakeHere(): boolean {
  return (
    typeof window !== 'undefined' &&
    window.isSecureContext &&
    'VideoEncoder' in window &&
    typeof Worker !== 'undefined' &&
    typeof OffscreenCanvas !== 'undefined'
  )
}

/** How long to wait between asks while the server describes it. */
const POLL_MS = 1000
/** Links asked for at once: the browser's six connections to one server. */
const LINKS_AT_ONCE = 6

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms))

/** The description, once the server has written it. */
async function described(renderId: string): Promise<Plan> {
  for (;;) {
    const r = as<RenderOut>(
      (await rendersGetRender({ path: { render_id: renderId }, throwOnError: true })).data,
    )
    if (r.status === 'failed') throw new Error(r.error ?? 'Preparing the export did not work.')
    if (r.status === 'described') break
    await wait(POLL_MS)
  }
  return as<Plan>(
    (await rendersGetRenderPlan({ path: { render_id: renderId }, throwOnError: true })).data,
  )
}

/** Where every file the description names is fetched from: the uploads, the captions, the
 *  mark and the sound. */
async function linksFor(plan: Plan): Promise<Links> {
  const ids = [
    ...new Set([
      ...plan.pieces.map((p) => p.asset_id),
      ...plan.captions.map((c) => c.asset_id),
      ...(plan.layers ?? []).map((c) => c.asset_id),
      ...(plan.stickers ?? []).map((s) => s.asset_id),
      ...(plan.mark ? [plan.mark.asset_id] : []),
      ...(plan.sound_asset_id ? [plan.sound_asset_id] : []),
    ]),
  ]
  const links: Links = {}
  let next = 0
  await Promise.all(
    Array.from({ length: Math.min(LINKS_AT_ONCE, ids.length) }, async () => {
      while (next < ids.length) {
        const id = ids[next++]!
        const link = await mediaLink(id)
        links[id] = { url: link.url, credentials: !link.direct }
      }
    }),
  )
  return links
}

export type Making = { stage: 'preparing' | 'making'; done: number }

/** Make the export `renderId` here, telling `onState` how far it has got. Throws
 *  `NeedsServer` for one only the server can make yet. */
export async function makeHere(renderId: string, onState: (s: Making) => void): Promise<Blob> {
  onState({ stage: 'preparing', done: 0 })
  const plan = await described(renderId)
  const why = cannotMakeHere(plan)
  if (why) throw new NeedsServer(why)
  const links = await linksFor(plan)
  onState({ stage: 'making', done: 0 })
  const worker = new Worker(new URL('./worker.ts', import.meta.url), { type: 'module' })
  try {
    return await new Promise<Blob>((resolve, reject) => {
      worker.onmessage = (e: MessageEvent<FromWorker>) => {
        const m = e.data
        if (m.kind === 'progress') onState({ stage: 'making', done: m.done })
        else if (m.kind === 'done') resolve(new Blob([m.video], { type: 'video/mp4' }))
        else reject(new Error(m.message))
      }
      worker.onerror = (e) => reject(new Error(e.message || 'Making the video stopped.'))
      worker.postMessage({ plan, links } satisfies ToWorker)
    })
  } finally {
    worker.terminate()
  }
}

/** Hand the finished file to the browser to save, as a download. */
export function save(video: Blob, name: string): void {
  const url = URL.createObjectURL(video)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  //: After the click has been handled: revoked at once, the download can find nothing.
  setTimeout(() => URL.revokeObjectURL(url), 60_000)
}
