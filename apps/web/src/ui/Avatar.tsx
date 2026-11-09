import { useState } from 'react'

import { assetUrl } from '../api/client'

/**
 * The account's picture, or its initials when there is none — or when the picture cannot be
 * loaded, so a broken image never sits where a face should be.
 */
export function AvatarFace({ picture, initials }: { picture?: string | null; initials: string }) {
  const [broken, setBroken] = useState<string | null>(null)
  if (picture && broken !== picture) {
    return (
      <img src={assetUrl(picture)} alt="" draggable={false} onError={() => setBroken(picture)} />
    )
  }
  return <>{initials}</>
}
