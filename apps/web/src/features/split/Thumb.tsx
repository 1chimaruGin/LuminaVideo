/**
 * A video's picture at a moment, for the Split screen and Home's week.
 */
import { useEffect, useState, type CSSProperties } from 'react'

import { assetUrl } from '../../api/client'
import { STRIP_FRAMES, frameAt } from './view'
import './thumb.css'

/**
 * The picture at a moment of a video, from its filmstrip (`GET /assets/{id}/strip`) — one
 * small image per video, already made for the editor's timeline — in a 16:9 box whatever the
 * video's shape: the picture whole in the middle, and the same picture, blurred, filling
 * behind it, so a vertical video sits in its box instead of stretching the row.
 */
export function Thumb({
  assetId,
  ms,
  durationMs,
}: {
  assetId: string
  ms: number
  durationMs: number
}) {
  const url = `${assetUrl(assetId)}/strip?frames=${STRIP_FRAMES}`
  const aspect = useStripAspect(url)
  const k = frameAt(ms, durationMs)
  if (aspect === null) return <span className="sx-thumb" data-loading />
  const tall = aspect < 16 / 9
  const sprite: CSSProperties = {
    aspectRatio: String(aspect),
    backgroundImage: `url(${url})`,
    backgroundSize: `${STRIP_FRAMES * 100}% 100%`,
    backgroundPosition: `${(k / (STRIP_FRAMES - 1)) * 100}% 0`,
  }
  return (
    <span className="sx-thumb" data-tall={tall || undefined}>
      {Math.abs(aspect - 16 / 9) > 0.05 ? (
        <span className="sx-thumb-fill" style={sprite} aria-hidden="true" />
      ) : null}
      <span className="sx-thumb-fit" style={sprite} />
    </span>
  )
}

const ASPECTS = new Map<string, Promise<number>>()

/** The shape of one frame of a filmstrip (`GET /assets/{id}/strip`), once it has loaded — what
 *  Combine's lane tiles its frames by too. */
export function useStripAspect(url: string): number | null {
  const [aspect, setAspect] = useState<number | null>(null)
  useEffect(() => {
    let live = true
    let job = ASPECTS.get(url)
    if (!job) {
      job = new Promise<number>((done, fail) => {
        const img = new Image()
        img.onload = () => done(img.naturalWidth / STRIP_FRAMES / Math.max(1, img.naturalHeight))
        img.onerror = fail
        img.src = url
      })
      ASPECTS.set(url, job)
      job.catch(() => ASPECTS.delete(url))
    }
    job.then((a) => live && setAspect(a)).catch(() => live && setAspect(16 / 9))
    return () => {
      live = false
    }
  }, [url])
  return aspect
}
