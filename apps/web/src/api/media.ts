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
import { useQuery } from '@tanstack/react-query'

import { API_BASE, currentToken } from './client'

export type MediaLink = { url: string; cors: 'anonymous' | 'use-credentials'; direct: boolean }

export async function mediaLink(assetId: string, download?: string): Promise<MediaLink> {
  const token = currentToken()
  const query = download ? `?download=${encodeURIComponent(download)}` : ''
  const r = await fetch(`${API_BASE}/assets/${assetId}/link${query}`, {
    credentials: 'include',
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!r.ok) throw new Error(`no link for ${assetId} (${r.status})`)
  const body = (await r.json()) as { url: string; direct: boolean }
  //: The API answers with a path for its own files: joined here to the address this app uses,
  //: which is the host the session cookie was set on.
  const url = body.url.startsWith('/') ? `${API_BASE}${body.url}` : body.url
  return { url, direct: body.direct, cors: body.direct ? 'anonymous' : 'use-credentials' }
}

/** A link for a player. Null until it arrives, and while there is no asset. */
export function useMediaLink(assetId: string | null | undefined): MediaLink | null {
  const q = useQuery({
    queryKey: ['media-link', assetId ?? ''],
    enabled: Boolean(assetId),
    queryFn: () => mediaLink(assetId!),
    //: Links last four hours; asked again after three and a half, never while still good.
    staleTime: 3.5 * 3600 * 1000,
    gcTime: 4 * 3600 * 1000,
    refetchOnWindowFocus: false,
  })
  return q.data ?? null
}
