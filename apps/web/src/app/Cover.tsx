/**
 * A video's own picture, for a card that has to be told apart from the ones beside it.
 *
 * In order of how much it looks like the finished video:
 *
 * 1. The poster — the opening scene of the current plan, final if upgraded, else its preview
 *    (`GET /projects` joins it in).
 * 2. The uploaded source, for the lanes that start from footage or a picture: a subtitle or
 *    dub job has no scene previews to take a poster from, but it has the file itself.
 * 3. The lane's own diagram, when nothing has been drawn or uploaded yet — not a picture of
 *    the video, so it does not pretend to be one.
 *
 * Neither asset says what kind of file it is. A scene preview is a still from one provider and
 * a clip from another, and a source is footage for Subtitle and a photo for Narrate, so each
 * is tried as an image first and as a video if that fails. Treating every poster as an image
 * left every card whose opening scene was a clip blank. A video asked only for metadata draws
 * its first frame without downloading the file, and the asset route answers range requests,
 * so the browser takes only what it needs.
 *
 * It fills its parent, which must be positioned, and takes no clicks: the card's own button is
 * what opens the video.
 */
import { useState } from 'react'

import type { ProjectOut } from '@lumina/client'

import { assetUrl } from '../api/client'
import { RECIPE_ART } from './RecipeArt'

export function Cover({ project: p }: { project: ProjectOut }) {
  // Keyed on the files, so a poster arriving after a draft starts the attempts again.
  const files = [p.poster_asset_id, p.source_asset_id].filter((id): id is string => Boolean(id))
  return <Attempts key={files.join()} files={files} recipe={p.recipe} />
}

function Attempts({ files, recipe }: { files: string[]; recipe: string }) {
  // Two attempts per file — as an image, then as a video — moved on by each one's error.
  const [attempt, setAttempt] = useState(0)
  const failed = () => setAttempt((n) => n + 1)
  const file = files[Math.floor(attempt / 2)]

  if (file && attempt % 2 === 0) {
    return <img className="cover" src={assetUrl(file)} alt="" loading="lazy" onError={failed} />
  }
  if (file) {
    return (
      <video
        className="cover"
        // Half a second in: frame zero of real footage is often black, or a fade from it.
        src={`${assetUrl(file)}#t=0.5`}
        muted
        playsInline
        preload="metadata"
        aria-hidden="true"
        onError={failed}
      />
    )
  }
  const Art = RECIPE_ART[recipe] ?? RECIPE_ART.explainer!
  return (
    <span className="cover cover-art" aria-hidden="true">
      <Art />
    </span>
  )
}
