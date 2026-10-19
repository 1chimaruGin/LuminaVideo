/**
 * Saving a finished video, in parallel parts.
 *
 * The server is far from most creators, and over a long route one connection spends most of
 * its time waiting on round trips rather than moving bytes: measured from Asia to the server,
 * one stream ran at 2 MB/s and four at once at over 6. So the file is asked for as several
 * byte ranges together, put back in order, and saved under the name the server would give it.
 *
 * Only an improvement, never a requirement: anything unexpected — no range support, no size,
 * a file too large to hold in memory — falls back to the plain link, which always works.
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
function asking(link: MediaLink, range: string): RequestInit {
  return link.direct
    ? { credentials: 'omit', headers: { Range: range } }
    : { credentials: 'include', headers: { ...auth(), Range: range } }
}

async function range(link: MediaLink, from: number, to: number, onBytes: (n: number) => void) {
  const r = await fetch(link.url, asking(link, `bytes=${from}-${to}`))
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

  const parts = await Promise.all(
    spans.map(([a, b]) =>
      range(link, a, b, (n) => {
        received += n
        onProgress?.(received, total)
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
