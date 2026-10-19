/**
 * Uploading a file, in pieces when it is large.
 *
 * A phone video is often gigabytes, and one request carrying all of it fails whole on a single
 * dropped connection — the creator watches 80% go by and starts again. So anything past a few
 * megabytes is sent as 16 MB pieces, six at a time, each retried on its own with a growing
 * pause; the file is joined on the server once every piece is there. Progress is counted in
 * bytes actually sent, piece by piece, so the bar moves smoothly rather than in 16 MB steps.
 */
import type { UploadOut } from '@lumina/client'

import { API_BASE, currentToken } from './client'

/** Below this, one request is quicker than starting a session. */
const IN_ONE_GO = 8 * 1024 * 1024
/** Pieces in flight at once. Over a long route each connection is held back by round trips,
 * so six move several times what one does — measured, not guessed. */
const PARALLEL = 6
/** Tries per piece before the upload gives up and says so. */
const TRIES = 5

export type Progress = (sentBytes: number, totalBytes: number) => void

export class UploadError extends Error {}

function headers(): Record<string, string> {
  const token = currentToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

/**
 * One request with upload progress — `fetch` cannot report it, `XMLHttpRequest` can.
 *
 * `signed` is a piece going straight to object storage: the URL carries its own signature,
 * so it is sent with no session and no Authorization header — a second credential on a signed
 * URL is refused as two ways of signing one request.
 */
function send(
  method: string,
  url: string,
  body: Blob | FormData,
  onSent: (bytes: number) => void,
  signed = false,
): Promise<{ status: number; text: string; etag: string | null }> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open(method, url)
    xhr.withCredentials = !signed
    if (!signed) for (const [k, v] of Object.entries(headers())) xhr.setRequestHeader(k, v)
    xhr.upload.onprogress = (e) => onSent(e.loaded)
    xhr.onload = () =>
      resolve({ status: xhr.status, text: xhr.responseText, etag: xhr.getResponseHeader('ETag') })
    xhr.onerror = () => reject(new UploadError('The connection dropped.'))
    xhr.ontimeout = () => reject(new UploadError('The connection timed out.'))
    xhr.send(body)
  })
}

function detailOf(text: string, fallback: string): string {
  try {
    const d = (JSON.parse(text) as { detail?: unknown }).detail
    return typeof d === 'string' ? d : fallback
  } catch {
    return fallback
  }
}

async function json<T>(method: string, path: string, body?: unknown): Promise<T> {
  const r = await fetch(`${API_BASE}${path}`, {
    method,
    credentials: 'include',
    headers: { ...headers(), ...(body ? { 'Content-Type': 'application/json' } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  })
  const text = await r.text()
  if (!r.ok) throw new UploadError(detailOf(text, `The upload was refused (${r.status}).`))
  return JSON.parse(text) as T
}

const pause = (ms: number) => new Promise((r) => setTimeout(r, ms))

export async function uploadFile(file: File, onProgress?: Progress): Promise<UploadOut> {
  const total = file.size
  onProgress?.(0, total)

  if (total <= IN_ONE_GO) {
    const form = new FormData()
    form.append('file', file)
    const r = await send('POST', `${API_BASE}/uploads`, form, (b) =>
      onProgress?.(Math.min(b, total), total),
    )
    if (r.status >= 300)
      throw new UploadError(detailOf(r.text, `The upload was refused (${r.status}).`))
    onProgress?.(total, total)
    return JSON.parse(r.text) as UploadOut
  }

  const begun = await json<{
    upload_id: string
    chunk_bytes: number
    chunks: number
    part_urls?: string[]
  }>('POST', '/uploads/sessions', { filename: file.name, size: total, mime: file.type })
  const { upload_id: id, chunk_bytes: step, chunks } = begun
  //: Straight to object storage, when the server says so: each piece to its own signed URL,
  //: and its receipt (ETag) kept, because the storage joins the pieces by those receipts.
  const direct = begun.part_urls ?? []
  const etags = new Array<string>(chunks).fill('')

  //: Bytes sent so far by each piece — a piece's share goes back to zero when it is retried.
  const sent = new Array<number>(chunks).fill(0)
  const report = () =>
    onProgress?.(
      Math.min(
        total,
        sent.reduce((a, b) => a + b, 0),
      ),
      total,
    )

  const one = async (i: number) => {
    const blob = file.slice(i * step, Math.min(total, (i + 1) * step))
    for (let attempt = 1; ; attempt++) {
      try {
        const url = direct[i] ?? `${API_BASE}/uploads/sessions/${id}/chunks/${i}`
        const r = await send(
          'PUT',
          url,
          blob,
          (b) => {
            sent[i] = b
            report()
          },
          Boolean(direct[i]),
        )
        if (direct[i] && r.status === 200 && r.etag) etags[i] = r.etag
        if (r.status === 204 || (direct[i] && r.status === 200 && r.etag)) {
          sent[i] = blob.size
          report()
          return
        }
        //: A refusal is not a blip: the same piece will be refused again.
        if (r.status >= 400 && r.status < 500 && r.status !== 408 && r.status !== 429)
          throw new UploadError(detailOf(r.text, `A piece was refused (${r.status}).`))
      } catch (e) {
        if (!(e instanceof UploadError) || attempt >= TRIES) throw e
      }
      if (attempt >= TRIES)
        throw new UploadError('The upload kept failing. Check your connection and try again.')
      sent[i] = 0
      report()
      await pause(1000 * 2 ** (attempt - 1))
    }
  }

  let next = 0
  const worker = async () => {
    while (next < chunks) await one(next++)
  }
  await Promise.all(Array.from({ length: Math.min(PARALLEL, chunks) }, worker))
  onProgress?.(total, total)
  return json<UploadOut>(
    'POST',
    `/uploads/sessions/${id}/complete`,
    direct.length ? { etags } : undefined,
  )
}
