/**
 * Where the browser fetches a video or a sound from.
 *
 * With object storage, a file is served from near the viewer through a short-lived signed
 * link, fetched anonymously. Without it, it is this API's `/assets`, fetched with the session
 * cookie. The players that read their frames — the editor's video, whose sound and blur go
 * through the page — must say which, in `crossOrigin`, or the browser refuses the frames: so
 * each link comes with the mode to fetch it in.
 *
 * Asked for rather than built, because only the server can sign a link. Cached for most of
 * its life so a player is not reloaded while it is being watched.
 */
import { useCallback } from 'react'

import { useQuery } from '@tanstack/react-query'

import { API_BASE, currentToken } from './client'
import { messageOf } from './errors'

export type MediaLink = { url: string; cors: 'anonymous' | 'use-credentials'; direct: boolean }

export async function mediaLink(assetId: string, download?: string): Promise<MediaLink> {
  const token = currentToken()
  const query = download ? `?download=${encodeURIComponent(download)}` : ''
  const r = await fetch(`${API_BASE}/assets/${assetId}/link${query}`, {
    credentials: 'include',
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!r.ok) {
    //: The server's sentence where it gave one — "session expired" is worth passing on — and
    //: otherwise one a person can read, not "no link for 5baa… (404)".
    const body: unknown = await r.json().catch(() => null)
    const fallback = 'That file could not be found.'
    throw Object.assign(new Error(messageOf(body, fallback) ?? fallback), {
      detail: (body as { detail?: unknown } | null)?.detail,
      status: r.status,
    })
  }
  const body = (await r.json().catch(() => null)) as { url?: string; direct?: boolean } | null
  if (!body?.url) throw new Error('Lumina answered, but not with a link to the file.')
  //: The API answers with a path for its own files: joined here to the address this app uses,
  //: which is the host the session cookie was set on.
  const url = body.url.startsWith('/') ? `${API_BASE}${body.url}` : body.url
  const direct = Boolean(body.direct)
  return { url, direct, cors: direct ? 'anonymous' : 'use-credentials' }
}

/**
 * A link for a player, and whether asking for it failed.
 *
 * `retry` asks the server again rather than handing back the cached answer: a signed link
 * that stopped working has usually expired, and reloading the same address only fails the
 * same way. Asked twice more on its own before it gives up, with a growing pause, because
 * the commonest failure is a moment's blip on a phone connection.
 */
export function useMediaLinkState(assetId: string | null | undefined): {
  link: MediaLink | null
  /** Why there is no link, once asking has failed for good; null while there is hope. */
  error: string | null
  retry: () => void
} {
  const q = useQuery({
    queryKey: ['media-link', assetId ?? ''],
    enabled: Boolean(assetId),
    queryFn: () => mediaLink(assetId!),
    //: Links last four hours; asked again after three and a half, never while still good.
    staleTime: 3.5 * 3600 * 1000,
    gcTime: 4 * 3600 * 1000,
    refetchOnWindowFocus: false,
    //: Not a missing file or a refused session: those will say the same thing again.
    retry: (n, e) => n < 2 && ![401, 403, 404].includes((e as { status?: number }).status ?? 0),
    retryDelay: (n) => 800 * 2 ** n,
  })
  const { refetch } = q
  const retry = useCallback(() => void refetch(), [refetch])
  return {
    link: q.data ?? null,
    error: q.isError && !q.isFetching ? messageOf(q.error, 'The file could not be loaded.') : null,
    retry,
  }
}

/** A link for a player. Null until it arrives, and while there is no asset. */
export function useMediaLink(assetId: string | null | undefined): MediaLink | null {
  return useMediaLinkState(assetId).link
}
