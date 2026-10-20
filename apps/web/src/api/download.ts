/**
 * Saving a finished video, in parallel parts.
 *
 * The server is far from most creators, and over a long route one connection spends most of
 * its time waiting on round trips rather than moving bytes: measured from Asia to the server,
 * one stream ran at 2 MB/s and four at once at over 6. So the file is asked for as several
 * byte ranges together, put back in order, and saved under the name the server would give it.
 *
 * Only an improvement, never a requirement: anything unexpected — no range support, no size,
 * a file too large to hold in memory — makes it throw, and the caller falls back to the
 * browser's own download of a fresh link (see `SaveButton` in Deliver).
 */
import { currentToken } from './client'
import type { MediaLink } from './media'

/** Parts in flight at once. Past about six the gain flattens and the server does the work. */
const PARTS = 6
/** Above this the file is not assembled in memory; the browser's own download takes it. */
const LARGEST = 1024 * 1024 * 1024

export class NotFaster extends Error {}

function auth(): Record<string, string> {
  const token = currentToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

/** How to ask: a signed link carries its own permission, and must not carry the session too. */
function asking(link: MediaLink, range: string, signal?: AbortSignal): RequestInit {
  return link.direct
    ? { credentials: 'omit', headers: { Range: range }, signal }
    : { credentials: 'include', headers: { ...auth(), Range: range }, signal }
}

/** Tries per part before the fast path gives up and hands over. */
const TRIES = 3

const pause = (ms: number) => new Promise((r) => setTimeout(r, ms))

async function range(
  link: MediaLink,
  from: number,
  to: number,
  onBytes: (n: number) => void,
  signal: AbortSignal,
) {
  const r = await fetch(link.url, asking(link, `bytes=${from}-${to}`, signal))
  //: A busy or briefly failing server is worth asking again; anything else is an answer.
  if (r.status >= 500 || r.status === 408 || r.status === 429)
    throw new Error(`range answered ${r.status}`)
  if (r.status !== 206 || !r.body) throw new NotFaster(`range answered ${r.status}`)
  const reader = r.body.getReader()
  const chunks: BlobPart[] = []
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    chunks.push(value as Uint8Array<ArrayBuffer>)
    onBytes(value.byteLength)
  }
  return new Blob(chunks)
}

/**
 * One part, asked for again when the connection drops part way.
 *
 * Over a long route one of six parts failing is ordinary, and without this a single dropped
 * part threw away the other five and started the whole file again through the plain link.
 * The bytes a failed try had counted are taken back off the bar, so it never runs past 100%.
 */
async function rangeAgain(
  link: MediaLink,
  from: number,
  to: number,
  onBytes: (n: number) => void,
  signal: AbortSignal,
): Promise<Blob> {
  for (let attempt = 1; ; attempt++) {
    let got = 0
    try {
      return await range(
        link,
        from,
        to,
        (n) => {
          got += n
          onBytes(n)
        },
        signal,
      )
    } catch (e) {
      onBytes(-got)
      //: A refusal — an expired link, no range support — is not a blip; asking again cannot
      //: help. Nor once another part has failed for good and this one was called off.
      if (e instanceof NotFaster || signal.aborted || attempt >= TRIES) throw e
      await pause(500 * 2 ** (attempt - 1))
    }
  }
}

export async function fastDownload(
  link: MediaLink,
  filename: string,
  onProgress?: (received: number, total: number) => void,
): Promise<void> {
  //: The first megabyte, which also says how big the whole file is.
  const head = await fetch(link.url, asking(link, 'bytes=0-1048575'))
  const total = Number(/\/(\d+)$/.exec(head.headers.get('Content-Range') ?? '')?.[1] ?? NaN)
  if (head.status !== 206 || !Number.isFinite(total) || total > LARGEST)
    throw new NotFaster('no usable range answer')
  const first = await head.blob()
  let received = first.size
  onProgress?.(received, total)

  const rest = total - first.size
  const step = Math.max(1024 * 1024, Math.ceil(rest / PARTS))
  const spans: [number, number][] = []
  for (let at = first.size; at < total; at += step) spans.push([at, Math.min(total, at + step) - 1])

  //: One part failing for good calls the others off, rather than leaving five downloads
  //: running for a file that is about to be fetched again another way.
  const stop = new AbortController()
  const parts = await Promise.all(
    spans.map(([a, b]) =>
      rangeAgain(
        link,
        a,
        b,
        (n) => {
          received += n
          onProgress?.(received, total)
        },
        stop.signal,
      ).catch((e: unknown) => {
        stop.abort()
        throw e
      }),
    ),
  )
  const blob = new Blob([first, ...parts], { type: 'video/mp4' })
  if (blob.size !== total) throw new NotFaster('parts did not add up')

  const anchor = document.createElement('a')
  anchor.href = URL.createObjectURL(blob)
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => URL.revokeObjectURL(anchor.href), 60_000)
}
