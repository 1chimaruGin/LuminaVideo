/**
 * The catalogue: asset entries by id, their sockets, licences and models. Pure: the Node CLI reads
 * catalogue/**.json from disk, the preview page bundles them; both hand the entries here.
 */
import Ajv2020 from 'ajv/dist/2020'
import { BUILDERS, applyTint } from './builders/index'
import type { GltfAsset } from './gltf/asset'
import { PALETTE, Parts, partBounds, type Model } from './model'
import type { AssetEntry, KitPart, Look } from './types'

/** Licences v1 accepts. CC-BY and the rest wait for credits support. */
export const ALLOWED_LICENSES = new Set(['CC0-1.0', 'own', 'user'])

export interface CatalogueOptions {
  /** Dev only: let assets whose licence is still `pending` render. Never set for users. */
  allowPending?: boolean
}

export class LicenseError extends Error {}

export class Catalogue {
  readonly entries = new Map<string, AssetEntry>()
  private models = new Map<string, Model>()
  private paramCheckers = new Map<string, (p: unknown) => string | null>()
  private ajv = new Ajv2020({ allErrors: true, strict: false })
  /** loaded glTF assets by asset id (the browser loads them before planning) */
  readonly gltf = new Map<string, GltfAsset>()

  constructor(
    entries: AssetEntry[],
    readonly options: CatalogueOptions = {},
  ) {
    for (const e of entries) this.entries.set(e.id, e)
  }

  /** Register a loaded glTF; models made after this use it instead of the placeholder box. */
  setGltf(id: string, asset: GltfAsset): void {
    this.gltf.set(id, asset)
    for (const k of [...this.models.keys()]) if (k.startsWith(`${id}|`)) this.models.delete(k)
  }

  get(id: string): AssetEntry | undefined {
    return this.entries.get(id)
  }

  has(id: string): boolean {
    return this.entries.has(id)
  }

  isKit(id: string): boolean {
    return this.get(id)?.source.kind === 'composite'
  }

  kitParts(id: string): Record<string, KitPart> {
    const s = this.get(id)?.source
    return s?.kind === 'composite' ? s.parts : {}
  }

  /** The asset a kit is built on, or the asset itself. */
  baseOf(id: string): string {
    const s = this.get(id)?.source
    return s?.kind === 'composite' ? s.base : id
  }

  /** Socket names an actor of this asset offers (a kit offers its base's). */
  socketsOf(id: string): Record<string, NonNullable<AssetEntry['sockets']>[string]> {
    const e = this.get(id)
    if (!e) return {}
    if (e.source.kind === 'composite') return { ...this.socketsOf(e.source.base), ...(e.sockets ?? {}) }
    return { ...(e.sockets ?? {}) }
  }

  /** Throws unless the asset may be used: licence verified and of a kind v1 accepts. */
  checkLicense(id: string): void {
    const e = this.get(id)
    if (!e) throw new Error(`unknown asset ${id}`)
    if (e.license.status === 'pending' && !this.options.allowPending)
      throw new LicenseError(`asset ${id}: licence "${e.license.name}" is pending review; refusing it (dev flag allowPending to override)`)
    if (!ALLOWED_LICENSES.has(e.license.name))
      throw new LicenseError(`asset ${id}: licence "${e.license.name}" is not allowed in v1 (CC0 only, plus our own and the user's uploads)`)
    if (e.source.kind === 'composite') {
      this.checkLicense(e.source.base)
      for (const p of Object.values(e.source.parts)) if (p.asset) this.checkLicense(p.asset)
    }
  }

  /** null if the params pass the asset's params schema, else the reason. */
  checkParams(id: string, params: unknown): string | null {
    const e = this.get(id)
    if (!e || !e.params || params === undefined) return null
    let check = this.paramCheckers.get(id)
    if (!check) {
      const fn = this.ajv.compile(e.params)
      check = (p) => (fn(p) ? null : (fn.errors ?? []).map((x) => `${x.instancePath || '(params)'} ${x.message}`).join('; '))
      this.paramCheckers.set(id, check)
    }
    return check(params)
  }

  /** The model for an asset with these params and look. Shared: same inputs, same object. */
  model(id: string, params: Record<string, unknown> = {}, look?: Look, seed?: number): Model {
    const key = `${id}|${stable(params)}|${stable(look ?? {})}|${seed ?? ''}`
    const hit = this.models.get(key)
    if (hit) return hit
    const e = this.get(id)
    if (!e) throw new Error(`unknown asset ${id}`)
    this.checkLicense(id)
    let m: Model
    if (e.source.kind === 'builder') {
      const b = BUILDERS[e.source.builder]
      if (!b) throw new Error(`asset ${id}: no builder named ${e.source.builder}`)
      m = b({ entry: e, params: { ...(e.source.params ?? {}), ...params }, look, seed })
    } else if (e.source.kind === 'gltf') {
      const g = this.gltf.get(id)
      m = g ? { ...gltfModel(e, g), tint: look?.tint } : gltfPlaceholder(e)
    } else {
      // a kit's own model is its base; parts are expanded by the planner
      m = this.model(e.source.base, params, look, seed)
      m = { ...m, assetId: id }
    }
    applyTint(m, look)
    m.key = key
    this.models.set(key, m)
    return m
  }
}

/** A loaded glTF as a model: no primitive parts (the renderer draws its meshes), real bounds. */
export function gltfModel(e: AssetEntry, g: GltfAsset): Model {
  return {
    key: '',
    assetId: e.id,
    family: e.family,
    rig: 'gltf',
    parts: [],
    sockets: { ...(e.sockets ?? {}) },
    clips: e.clips ?? {},
    poses: e.poses ?? [],
    holdStyle: 'carry',
    info: { gltf: 1 },
    bounds: { min: g.bounds.min.toArray() as [number, number, number], max: g.bounds.max.toArray() as [number, number, number] },
    gltf: g,
  }
}

/** Until the glTF is loaded (in the browser, through a resolver), a box of the asset's size
 *  stands in for it, so plans, footprints and validation work everywhere. */
export function gltfPlaceholder(e: AssetEntry): Model {
  const h = e.size.height ?? 1
  const l = e.size.length ?? h
  const w = e.size.width ?? Math.min(l, h)
  const P = new Parts()
  P.box('placeholder', PALETTE.grey, [0, h / 2, 0], [w, h, l])
  return {
    key: '',
    assetId: e.id,
    family: e.family,
    rig: 'none',
    parts: P.list,
    sockets: { ...(e.sockets ?? {}) },
    clips: e.clips ?? {},
    poses: e.poses ?? [],
    holdStyle: 'carry',
    info: { gltf: 1 },
    bounds: partBounds(P.list),
  }
}

/** JSON with sorted keys, for cache keys. */
export function stable(v: unknown): string {
  if (v === null || typeof v !== 'object') return JSON.stringify(v)
  if (Array.isArray(v)) return `[${v.map(stable).join(',')}]`
  const o = v as Record<string, unknown>
  return `{${Object.keys(o)
    .sort()
    .map((k) => `${JSON.stringify(k)}:${stable(o[k])}`)
    .join(',')}}`
}
