/**
 * Exporting in this browser, from the page's side: wait for the server to describe the export
 * (its captions drawn, its sound mixed), fetch where each file lives, and hand the rest to the
 * worker (`./worker.ts`), which makes the video.
 */
import { rendersFinishRender, rendersGetRender, rendersGetRenderPlan, type RenderOut } from '@lumina/client'

import '../api/client'
import { mediaLink } from '../api/media'
import { as } from '../api/queries/_shared'
import { cannotMakeHere, framePictures, type Plan } from './plan'
import type { FromWorker, Links, ToWorker } from './worker'

/** The export is one only the server can make yet; `message` says why, to the creator. */
export class NeedsServer extends Error {}

/** The creator stopped it. */
export class Cancelled extends Error {}

/** Chrome's and Edge's save dialog: not in TypeScript's own DOM types yet. */
type SavePicker = (options: {
  suggestedName: string
  types: { description: string; accept: Record<string, string[]> }[]
}) => Promise<FileSystemFileHandle>

/**
 * Where to save it, asked before anything is made — so the video can be written there as it
 * is made, and never sits whole in this tab's memory. Must be called straight from the click
 * that asked for it: the dialog needs the gesture. Null where the browser has no such dialog
 * (the video is then built in memory and downloaded); throws `Cancelled` when the creator
 * closes it without choosing.
 */
export async function chooseFile(name: string): Promise<FileSystemFileHandle | null> {
  const picker = (window as unknown as { showSaveFilePicker?: SavePicker }).showSaveFilePicker
  if (!picker) return null
  try {
    return await picker({ suggestedName: name, types: [{ description: 'MP4 video', accept: { 'video/mp4': ['.mp4'] } }] })
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw new Cancelled('Not saved.')
    throw err
  }
}

/** Tell the server how it ended, so its record does not stay "described". Best effort: the
 *  video is already saved or already lost, and a lost answer must not turn either into an
 *  error on the creator's screen. */
async function finished(renderId: string, saved: boolean, error?: string): Promise<void> {
  await rendersFinishRender({ path: { render_id: renderId }, body: { saved, error: error ?? null } }).catch(
    () => undefined,
  )
}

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
 *  mark, the side panels' and the background's pictures, and the sound. */
async function linksFor(plan: Plan): Promise<Links> {
  const ids = [
    ...new Set([
      ...plan.pieces.map((p) => p.asset_id),
      ...plan.captions.map((c) => c.asset_id),
      ...(plan.layers ?? []).map((c) => c.asset_id),
      ...(plan.stickers ?? []).map((s) => s.asset_id),
      ...(plan.mark ? [plan.mark.asset_id] : []),
      ...framePictures(plan),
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

/**
 * Make the export `renderId` here, telling `onState` how far it has got, and the server how
 * it ended. Into `file` when there is one — null comes back, the video is already there — or
 * in memory, handed back to be downloaded. Throws `NeedsServer` for one only the server can
 * make yet, `Cancelled` when `signal` stops it.
 */
export async function makeHere(
  renderId: string,
  onState: (s: Making) => void,
  { file, signal }: { file?: FileSystemFileHandle | null; signal?: AbortSignal } = {},
): Promise<Blob | null> {
  try {
    const video = await make(renderId, onState, file ?? undefined, signal)
    await finished(renderId, true)
    return video
  } catch (err) {
    //: Stopped or failed — before the worker began as much as part way through — the chosen
    //: file holds nothing worth keeping: removed rather than left as an empty video in the
    //: creator's folder.
    if (file) await removeWhenFree(file)
    const message = err instanceof Error ? err.message : 'Making the video did not work.'
    await finished(renderId, false, err instanceof Cancelled ? 'Stopped before it was done.' : message)
    throw err
  }
}

async function make(
  renderId: string,
  onState: (s: Making) => void,
  file: FileSystemFileHandle | undefined,
  signal: AbortSignal | undefined,
): Promise<Blob | null> {
  onState({ stage: 'preparing', done: 0 })
  const plan = await described(renderId)
  const why = cannotMakeHere(plan)
  if (why) throw new NeedsServer(why)
  const links = await linksFor(plan)
  if (signal?.aborted) throw new Cancelled('Stopped.')
  onState({ stage: 'making', done: 0 })
  const worker = new Worker(new URL('./worker.ts', import.meta.url), { type: 'module' })
  try {
    return await new Promise<Blob | null>((resolve, reject) => {
      signal?.addEventListener('abort', () => reject(new Cancelled('Stopped.')), { once: true })
      worker.onmessage = (e: MessageEvent<FromWorker>) => {
        const m = e.data
        if (m.kind === 'progress') onState({ stage: 'making', done: m.done })
        else if (m.kind === 'done') resolve(m.video ? new Blob([m.video], { type: 'video/mp4' }) : null)
        else reject(new Error(m.message))
      }
      worker.onerror = (e) => reject(new Error(e.message || 'Making the video stopped.'))
      worker.postMessage({ plan, links, file } satisfies ToWorker)
    })
  } finally {
    //: Before the file is removed (`makeHere`): the worker holds it open while it runs.
    worker.terminate()
  }
}

/** How long to keep asking to remove a file the browser still holds open, after its writer
 *  was stopped. */
const REMOVE_TRIES = 20

/** Remove a chosen file, where the browser can (Chrome 110 on), asking again for a moment
 *  while it lets go of a writer that was just stopped. */
async function removeWhenFree(file: FileSystemFileHandle): Promise<void> {
  const remove = (file as unknown as { remove?: () => Promise<void> }).remove
  if (!remove) return
  for (let i = 0; i < REMOVE_TRIES; i++) {
    try {
      await remove.call(file)
      return
    } catch {
      await wait(100)
    }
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
