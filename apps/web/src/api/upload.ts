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
import { UNREACHABLE } from './errors'

/** Below this, one request is quicker than starting a session. */
const IN_ONE_GO = 8 * 1024 * 1024
/** Tries for a small file sent whole, before the upload gives up and says so. */
const WHOLE_TRIES = 3
/**
 * How long one request may take before it is called off and tried again.
 *
 * A 16 MB piece at a phone's worst usable speed, with room to spare. Without a limit a
 * connection that silently stopped moving — a train into a tunnel — hung the upload for ever:
 * `ontimeout` only fires when `timeout` is set.
 */
const PIECE_TIMEOUT_MS = 120_000
/** Pieces in flight at once. Over a long route each connection is held back by round trips,
 * so six move several times what one does — measured, not guessed. */
const PARALLEL = 6
/** Tries per piece before the upload gives up and says so. */
const TRIES = 5

export type Progress = (sentBytes: number, totalBytes: number) => void

export class UploadError extends Error {}

/**
 * A refusal that will be refused again: the server read the request and said no.
 *
 * Its own class so the retry loops can tell it from a blip. 408 and 429 are not refusals —
 * "too slow" and "too many" both mean "again, shortly" — and neither is anything 5xx.
 */
class Refused extends UploadError {}

const refusal = (status: number) =>
  status >= 400 && status < 500 && status !== 408 && status !== 429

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
  signal?: AbortSignal,
): Promise<{ status: number; text: string; etag: string | null }> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(new UploadError('The upload was stopped.'))
    const xhr = new XMLHttpRequest()
    xhr.open(method, url)
    xhr.timeout = PIECE_TIMEOUT_MS
    xhr.withCredentials = !signed
    if (!signed) for (const [k, v] of Object.entries(headers())) xhr.setRequestHeader(k, v)
    const stop = () => xhr.abort()
    signal?.addEventListener('abort', stop, { once: true })
    const done = () => signal?.removeEventListener('abort', stop)
    xhr.upload.onprogress = (e) => onSent(e.loaded)
    xhr.onload = () => {
      done()
      //: Only storage's receipt is read: the API does not expose ETag, and asking for it
      //: anyway logs "Refused to get unsafe header" on every piece.
      const etag = signed ? xhr.getResponseHeader('ETag') : null
      resolve({ status: xhr.status, text: xhr.responseText, etag })
    }
    xhr.onerror = () => {
      done()
      reject(new UploadError('The connection dropped.'))
    }
    xhr.ontimeout = () => {
      done()
      reject(new UploadError('The connection timed out.'))
    }
    xhr.onabort = () => {
      done()
      reject(new UploadError('The upload was stopped.'))
    }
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

/** The answer as JSON, or a sentence saying it was not one. */
function parsed<T>(text: string): T {
  try {
    return JSON.parse(text) as T
  } catch {
    //: Not retried: the request arrived and was answered, so sending it again could upload
    //: the same file twice.
    throw new Refused('Lumina answered the upload with something it could not read. Try again.')
  }
}

async function json<T>(method: string, path: string, body?: unknown): Promise<T> {
  let r: Response
  let text: string
  try {
    r = await fetch(`${API_BASE}${path}`, {
      method,
      credentials: 'include',
      headers: { ...headers(), ...(body ? { 'Content-Type': 'application/json' } : {}) },
      body: body ? JSON.stringify(body) : undefined,
    })
    text = await r.text()
  } catch {
    //: `fetch` rejects only when no answer came at all — offline, refused, cut off.
    throw new UploadError(UNREACHABLE)
  }
  if (!r.ok) {
    const said = detailOf(text, `The upload was refused (${r.status}).`)
    throw refusal(r.status) ? new Refused(said) : new UploadError(said)
  }
  return parsed<T>(text)
}

const pause = (ms: number) => new Promise((r) => setTimeout(r, ms))

export async function uploadFile(file: File, onProgress?: Progress): Promise<UploadOut> {
  const total = file.size
  onProgress?.(0, total)

  if (total <= IN_ONE_GO) {
    //: Small files went once and failed whole on any blip; they get the pieces' patience now.
    for (let attempt = 1; ; attempt++) {
      try {
        const form = new FormData()
        form.append('file', file)
        const r = await send('POST', `${API_BASE}/uploads`, form, (b) =>
          onProgress?.(Math.min(b, total), total),
        )
        if (r.status >= 300) {
          const said = detailOf(r.text, `The upload was refused (${r.status}).`)
          throw refusal(r.status) ? new Refused(said) : new UploadError(said)
        }
        onProgress?.(total, total)
        return parsed<UploadOut>(r.text)
      } catch (e) {
        if (e instanceof Refused || !(e instanceof UploadError)) throw e
        if (attempt >= WHOLE_TRIES)
          throw new UploadError('The upload kept failing. Check your connection and try again.')
      }
      onProgress?.(0, total)
      await pause(1000 * 2 ** (attempt - 1))
    }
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

  /*
   * One piece failing for good stops the rest.
   *
   * Without this the other five pieces went on sending — and the workers went on starting new
   * ones — for an upload that had already failed, holding the connection for minutes after the
   * screen said it had stopped.
   */
  const stop = new AbortController()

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
          stop.signal,
        )
        if (direct[i] && r.status === 200 && r.etag) etags[i] = r.etag
        if (r.status === 204 || (direct[i] && r.status === 200 && r.etag)) {
          sent[i] = blob.size
          report()
          return
        }
        //: A refusal is not a blip: the same piece will be refused again, so it fails now,
        //: in the server's words, rather than four more times first.
        if (refusal(r.status))
          throw new Refused(detailOf(r.text, `A piece was refused (${r.status}).`))
      } catch (e) {
        if (e instanceof Refused || !(e instanceof UploadError) || stop.signal.aborted) throw e
      }
      if (attempt >= TRIES)
        throw new UploadError('The upload kept failing. Check your connection and try again.')
      sent[i] = 0
      report()
      await pause(1000 * 2 ** (attempt - 1))
    }
  }

  let next = 0
  let failure: unknown = null
  const worker = async () => {
    while (next < chunks && !stop.signal.aborted) {
      try {
        await one(next++)
      } catch (e) {
        //: The first failure is the one to report; the rest are only its consequences.
        if (!stop.signal.aborted) {
          failure = e
          stop.abort()
        }
        return
      }
    }
  }
  await Promise.all(Array.from({ length: Math.min(PARALLEL, chunks) }, worker))
  if (failure) throw failure
  onProgress?.(total, total)
  return json<UploadOut>(
    'POST',
    `/uploads/sessions/${id}/complete`,
    direct.length ? { etags } : undefined,
  )
}
