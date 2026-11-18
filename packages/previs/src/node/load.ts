/** Node-only file loading: the catalogue folder, shot files and the scenes they point at. */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { isScenePath } from '../resolve'
import type { AssetEntry, SceneFile, ShotFile } from '../types'

export const PACKAGE_DIR = resolve(dirname(fileURLToPath(import.meta.url)), '../..')
export const CATALOGUE_DIR = join(PACKAGE_DIR, 'catalogue')

function walk(dir: string): string[] {
  return readdirSync(dir).flatMap((n) => {
    const p = join(dir, n)
    return statSync(p).isDirectory() ? walk(p) : p.endsWith('.json') ? [p] : []
  })
}

export function readJson<T>(path: string): T {
  try {
    return JSON.parse(readFileSync(path, 'utf8')) as T
  } catch (e) {
    throw new Error(`${path}: ${(e as Error).message}`)
  }
}

/** Every catalogue entry, with its path relative to the package (for messages). */
export function loadCatalogueFiles(dir = CATALOGUE_DIR): { file: string; entry: AssetEntry }[] {
  return walk(dir)
    .sort()
    .map((p) => ({ file: relative(PACKAGE_DIR, p), entry: readJson<AssetEntry>(p) }))
}

/** The scene a shot points at: a path relative to the shot, or an id found next to it
 *  (<id>.scene.json, <id>.json, or any scene file in that folder with that id). */
export function findScene(ref: string, shotPath: string): { path: string; scene: SceneFile } | null {
  const dir = dirname(shotPath)
  if (isScenePath(ref)) {
    const p = resolve(dir, ref)
    try {
      return { path: p, scene: readJson<SceneFile>(p) }
    } catch {
      return null
    }
  }
  for (const name of [`${ref}.scene.json`, `${ref}.json`]) {
    try {
      const p = join(dir, name)
      const s = readJson<SceneFile>(p)
      if (s.version === 'previs-scene/1' && s.id === ref) return { path: p, scene: s }
    } catch {
      // keep looking
    }
  }
  for (const p of walk(dir)) {
    try {
      const s = readJson<SceneFile>(p)
      if (s.version === 'previs-scene/1' && s.id === ref) return { path: p, scene: s }
    } catch {
      // not JSON we can read: skip
    }
  }
  return null
}

export interface LoadedShot {
  path: string
  shot: ShotFile
  scene?: SceneFile
  scenePath?: string
}

export function loadShot(path: string): LoadedShot {
  const shot = readJson<ShotFile>(path)
  if (!shot.scene) return { path, shot }
  const found = findScene(shot.scene, path)
  return found ? { path, shot, scene: found.scene, scenePath: found.path } : { path, shot }
}
