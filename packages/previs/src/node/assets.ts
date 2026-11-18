/** Node resolver: model files from packages/previs/assets/ (committed in the repo for now; R2 by sha256 later). */
import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import type { AssetResolver } from '../gltf/load'
import { PACKAGE_DIR } from './load'

export function cacheResolver(root = PACKAGE_DIR): AssetResolver {
  return async (file) => {
    const p = join(root, file)
    if (!existsSync(p))
      throw new Error(`${file} is not in the local model cache; fetch it from the source in assets.manifest.json (see the README, "Adding a model")`)
    const b = readFileSync(p)
    return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength) as ArrayBuffer
  }
}
