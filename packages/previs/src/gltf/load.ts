/**
 * Getting model bytes. The engine never fetches a URL itself: it asks a resolver for a file by its
 * catalogue path and sha256. Today the Node CLI resolves from the local cache (packages/previs/
 * assets/, see assets.manifest.json) and hands the bytes to the browser; later an R2 resolver can
 * fetch by sha256. Every resolver's bytes are checked against the catalogue's sha256 here.
 */
import type { Catalogue } from '../catalogue'
import type { ShotFile, SceneFile, Hold } from '../types'
import { GltfAsset, Sha256Error } from './asset'

export type AssetResolver = (file: string, sha256?: string) => Promise<ArrayBuffer>

export async function sha256Hex(bytes: ArrayBuffer): Promise<string> {
  // WebCrypto exists in Node and in secure pages; a page opened from about:blank has none
  const subtle = globalThis.crypto?.subtle
  const d = subtle ? new Uint8Array(await subtle.digest('SHA-256', bytes)) : sha256(new Uint8Array(bytes))
  return [...d].map((b) => b.toString(16).padStart(2, '0')).join('')
}

const K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
  0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
  0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
  0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
])

/** Plain SHA-256 (FIPS 180-4), for pages without WebCrypto. */
export function sha256(msg: Uint8Array): Uint8Array {
  const H = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19])
  const len = msg.length
  const total = Math.ceil((len + 9) / 64) * 64
  const buf = new Uint8Array(total)
  buf.set(msg)
  buf[len] = 0x80
  const dv = new DataView(buf.buffer)
  dv.setUint32(total - 8, Math.floor((len * 8) / 0x100000000))
  dv.setUint32(total - 4, (len * 8) >>> 0)
  const W = new Uint32Array(64)
  const r = (x: number, n: number) => (x >>> n) | (x << (32 - n))
  for (let o = 0; o < total; o += 64) {
    for (let i = 0; i < 16; i++) W[i] = dv.getUint32(o + i * 4)
    for (let i = 16; i < 64; i++) {
      const a = W[i - 15]!
      const b = W[i - 2]!
      W[i] = (W[i - 16]! + (r(a, 7) ^ r(a, 18) ^ (a >>> 3)) + W[i - 7]! + (r(b, 17) ^ r(b, 19) ^ (b >>> 10))) >>> 0
    }
    let [a, b, c, d, e, f, g, h] = H
    for (let i = 0; i < 64; i++) {
      const t1 = (h! + (r(e!, 6) ^ r(e!, 11) ^ r(e!, 25)) + ((e! & f!) ^ (~e! & g!)) + K[i]! + W[i]!) >>> 0
      const t2 = ((r(a!, 2) ^ r(a!, 13) ^ r(a!, 22)) + ((a! & b!) ^ (a! & c!) ^ (b! & c!))) >>> 0
      h = g
      g = f
      f = e
      e = (d! + t1) >>> 0
      d = c
      c = b
      b = a
      a = (t1 + t2) >>> 0
    }
    H[0] = (H[0]! + a!) >>> 0
    H[1] = (H[1]! + b!) >>> 0
    H[2] = (H[2]! + c!) >>> 0
    H[3] = (H[3]! + d!) >>> 0
    H[4] = (H[4]! + e!) >>> 0
    H[5] = (H[5]! + f!) >>> 0
    H[6] = (H[6]! + g!) >>> 0
    H[7] = (H[7]! + h!) >>> 0
  }
  const out = new Uint8Array(32)
  const odv = new DataView(out.buffer)
  H.forEach((v, i) => odv.setUint32(i * 4, v))
  return out
}

/** Wrap a resolver so every file is checked against its expected sha256. */
export function verified(resolve: AssetResolver): AssetResolver {
  return async (file, sha256) => {
    const bytes = await resolve(file, sha256)
    if (sha256) {
      const got = await sha256Hex(bytes)
      if (got !== sha256) throw new Sha256Error(`${file}: sha256 is ${got}, the catalogue expects ${sha256}; refusing the file`)
    }
    return bytes
  }
}

/** A resolver over bytes already in memory (the browser side of the CLI, tests). */
export function memoryResolver(files: Record<string, ArrayBuffer>): AssetResolver {
  return async (file) => {
    const b = files[file]
    if (!b) throw new Error(`${file}: not provided to the renderer`)
    return b
  }
}

/** Load these glTF assets (licence first, then bytes, then parse) into the catalogue. */
export async function loadGltfAssets(cat: Catalogue, ids: string[], resolve: AssetResolver, opts: { textures?: boolean } = {}): Promise<void> {
  const r = verified(resolve)
  for (const id of ids) {
    const e = cat.get(id)
    if (!e || e.source.kind !== 'gltf' || cat.gltf.has(id)) continue
    cat.checkLicense(id)
    const main = await r(e.source.file, e.source.sha256)
    const extra = await Promise.all((e.source.animations ?? []).map((a) => r(a.file, a.sha256)))
    cat.setGltf(id, await GltfAsset.load(e, main, extra, opts))
  }
}

/** Every asset id a shot (and its scene) can use: cast, actors, kit parts, holds, crowds, set. */
export function referencedAssets(cat: Catalogue, shot: ShotFile, scene?: SceneFile): string[] {
  const out = new Set<string>()
  const add = (id: string | undefined) => {
    if (!id || !cat.has(id) || out.has(id)) return
    out.add(id)
    const s = cat.get(id)!.source
    if (s.kind === 'composite') {
      add(s.base)
      for (const p of Object.values(s.parts)) {
        add(p.asset)
        holds(p.hold)
      }
    }
  }
  const holds = (h?: Hold) => {
    for (const it of Object.values(h ?? {})) {
      const item = typeof it === 'string' ? it : it.item
      if (item.includes('/')) add(item)
    }
  }
  for (const c of [scene, shot]) {
    if (!c) continue
    for (const e of Object.values(c.cast ?? {})) add(typeof e === 'string' ? e : e.asset)
    add(c.world?.set?.asset)
    for (const a of c.actors ?? []) {
      add(a.asset)
      holds(a.hold)
      for (const p of Object.values(a.parts ?? {})) {
        add(p.asset)
        holds(p.hold)
      }
    }
    for (const s of c.scenery ?? []) add(s.asset)
    for (const cr of c.crowds ?? []) {
      add(cr.asset)
      holds(cr.hold)
      for (const m of cr.mix ?? []) holds(m.hold)
    }
  }
  return [...out]
}

/** The glTF files (model + extra animation files) behind these assets. */
export function gltfFiles(cat: Catalogue, ids: string[]): { file: string; sha256?: string }[] {
  const out = new Map<string, string | undefined>()
  for (const id of ids) {
    const s = cat.get(id)?.source
    if (s?.kind !== 'gltf') continue
    out.set(s.file, s.sha256)
    for (const a of s.animations ?? []) out.set(a.file, a.sha256)
  }
  return [...out].map(([file, sha256]) => ({ file, sha256 }))
}
