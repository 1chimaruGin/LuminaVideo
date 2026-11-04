/**
 * A video's own picture, on the project's plate.
 *
 * The opening scene if one has been drawn, else the uploaded file — each tried as a picture
 * first and as a video's first frame if that fails, since neither says which it is. While it
 * loads, and when there is nothing to show, the plate shows: a colour of the video's own,
 * stable across visits, so a list can be scanned before a single picture has arrived.
 *
 * On a light connection a source that turns out to be footage is not opened for a frame; the
 * plate stays. A frame of video costs far more than a picture.
 */
import { useState } from 'react'

import type { ProjectOut } from '@lumina/client'

import { assetUrl } from '../../api/client'
import { plate } from '../../app/steps'
import { useLight } from '../../ui/connection'
import { Img } from '../../ui/Img'

export function Poster({
  project: p,
  className,
  eager,
}: {
  project: ProjectOut
  className?: string
  eager?: boolean
}) {
  const files = [p.poster_asset_id, p.source_asset_id].filter((id): id is string => Boolean(id))
  return (
    <Attempts
      key={files.join()}
      files={files}
      tint={plate(p.id)}
      className={className}
      eager={eager}
    />
  )
}

function Attempts({
  files,
  tint,
  className,
  eager,
}: {
  files: string[]
  tint: string
  className?: string
  eager?: boolean
}) {
  const light = useLight()
  //: Two tries per file — as a picture, then as a video — each moved on by the one before
  //: failing. One try, as a picture, on a light connection.
  const [attempt, setAttempt] = useState(0)
  const tries = light ? 1 : 2
  const file = files[Math.floor(attempt / tries)]
  const asVideo = tries === 2 && attempt % 2 === 1
  const next = () => setAttempt((n) => n + 1)

  if (file && asVideo) {
    return (
      <span className={`ui-img${className ? ` ${className}` : ''}`} style={{ background: tint }}>
        <video
          // Half a second in: frame zero of real footage is often black, or a fade from it.
          src={`${assetUrl(file)}#t=0.5`}
          muted
          playsInline
          preload="metadata"
          aria-hidden="true"
          onError={next}
        />
      </span>
    )
  }
  return (
    <Img
      src={file ? assetUrl(file) : null}
      tint={tint}
      className={className}
      eager={eager}
      onFail={next}
    />
  )
}
