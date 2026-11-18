import { join } from 'node:path'
import { Catalogue } from '../src/catalogue'
import { loadCatalogueFiles, loadShot, PACKAGE_DIR } from '../src/node/load'
import { resolveShot } from '../src/resolve'
import { makePlan } from '../src/timeline'
import type { AssetEntry, ShotFile } from '../src/types'

export const catFiles = loadCatalogueFiles()
export const entries: AssetEntry[] = catFiles.map((c) => c.entry)
export const cat = (opts = {}) => new Catalogue(entries, opts)
export const example = (name: string) => loadShot(join(PACKAGE_DIR, 'examples', name))

export function planOf(name: string) {
  const l = example(name)
  const doc = resolveShot(l.shot, l.scene)
  return { doc, plan: makePlan(doc, cat()), loaded: l }
}

/** A small valid shot to break in negative tests. */
export function baseShot(): ShotFile {
  return {
    version: 'previs/1',
    id: 'neg',
    duration: 1,
    fps: 24,
    cast: { hero: 'person/standin' },
    actors: [{ id: 'a', role: 'hero', at: [0, 0, 0] }],
    camera: { lens: 35, move: { type: 'static', pos: [0, 1.6, 6], look: [0, 1, 0] } },
  }
}

export function clone<T>(x: T): T {
  return JSON.parse(JSON.stringify(x)) as T
}
