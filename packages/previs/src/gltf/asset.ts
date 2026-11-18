/**
 * glTF / GLB models. An asset is loaded once (bytes from a resolver, checked by sha256 before they
 * get here), normalised to our conventions — fix (yaw / scale / offset), fitted to the catalogue
 * size, origin at the feet / base centre, facing +Z — and then posed through `GltfPoser`s.
 *
 * Posing is deterministic: a poser resets the skeleton to its bind pose, samples a clip at an exact
 * time (no clock, no blending state carried between frames) and applies procedural overrides. CPU
 * skinning (`bake`) turns a pose into plain positions and normals, so the renderer can draw every
 * crowd member that shares a pose as one instanced mesh.
 */
import {
  AnimationClip,
  AnimationMixer,
  Box3,
  BufferAttribute,
  BufferGeometry,
  Color,
  Group,
  Matrix4,
  Mesh,
  Object3D,
  PropertyBinding,
  Quaternion,
  SkinnedMesh,
  Vector3,
  type Material,
  type Texture,
} from 'three'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { clone as cloneSkinned } from 'three/examples/jsm/utils/SkeletonUtils.js'
import type { AssetEntry } from '../types'

export interface GltfMeshInfo {
  index: number
  name: string
  /** node this mesh hangs from (static meshes move with it, e.g. a wheel) */
  node: string
  skinned: boolean
  geometry: BufferGeometry
  color: string
  map?: Texture
  /** glTF material name: the slot a look.tint recolours */
  slot: string
  alpha: number
}

export class Sha256Error extends Error {}

/** Parse GLB bytes. `textures: false` drops images first (Node has no image decoder; shape, rig
 *  and clips are all a tool or test needs). */
export async function parseGlb(bytes: ArrayBuffer, textures = true): Promise<{ scene: Group; animations: AnimationClip[] }> {
  const g = await new GLTFLoader().parseAsync(textures ? bytes : stripTextures(bytes), '')
  return { scene: g.scene, animations: g.animations }
}

/** A copy of a GLB with every image, texture and texture reference removed. */
export function stripTextures(bytes: ArrayBuffer): ArrayBuffer {
  const dv = new DataView(bytes)
  if (dv.getUint32(0, true) !== 0x46546c67) return bytes
  const jsonLen = dv.getUint32(12, true)
  const json = JSON.parse(new TextDecoder().decode(new Uint8Array(bytes, 20, jsonLen))) as Record<string, unknown> & {
    materials?: Record<string, unknown>[]
  }
  if (!json.images && !json.textures) return bytes
  delete json.images
  delete json.textures
  delete json.samplers
  for (const m of json.materials ?? []) {
    for (const k of ['normalTexture', 'occlusionTexture', 'emissiveTexture']) delete m[k]
    const pbr = m.pbrMetallicRoughness as Record<string, unknown> | undefined
    if (pbr) {
      delete pbr.baseColorTexture
      delete pbr.metallicRoughnessTexture
    }
  }
  let js = new TextEncoder().encode(JSON.stringify(json))
  const pad = (4 - (js.length % 4)) % 4
  if (pad) js = new Uint8Array([...js, ...new Array(pad).fill(0x20)])
  const rest = new Uint8Array(bytes, 20 + jsonLen)
  const out = new Uint8Array(20 + js.length + rest.length)
  const o = new DataView(out.buffer)
  o.setUint32(0, 0x46546c67, true)
  o.setUint32(4, 2, true)
  o.setUint32(8, out.length, true)
  o.setUint32(12, js.length, true)
  o.setUint32(16, 0x4e4f534a, true)
  out.set(js, 20)
  out.set(rest, 20 + js.length)
  return out.buffer
}

export class GltfAsset {
  /** normalised template: wrapper (identity) → norm (fix + fit) → the file's scene */
  readonly template: Group
  readonly clips = new Map<string, AnimationClip>()
  readonly meshes: GltfMeshInfo[] = []
  /** bone / node rest frames in model space (bind pose) */
  readonly rest = new Map<string, Matrix4>()
  scale = 1
  bounds = new Box3()

  private constructor(
    readonly entry: AssetEntry,
    scene: Group,
    clips: AnimationClip[],
  ) {
    const src = entry.source
    if (src.kind !== 'gltf') throw new Error(`${entry.id} is not a glTF asset`)
    for (const c of clips) if (!this.clips.has(c.name)) this.clips.set(c.name, c)
    const norm = new Group()
    norm.name = '__norm'
    norm.add(scene)
    this.template = new Group()
    this.template.add(norm)
    const fix = src.fix ?? {}
    norm.rotation.y = ((fix.yaw ?? 0) * Math.PI) / 180
    norm.scale.setScalar(fix.scale ?? 1)
    this.resetPose(this.template)
    this.template.updateMatrixWorld(true)
    // fit to the catalogue size, then put the origin at the feet / base centre
    const box = new Box3().setFromObject(this.template, true)
    const size = box.getSize(new Vector3())
    const fit = entry.size.fit ?? 'height'
    let k = 1
    if (fit === 'height' && entry.size.height) k = entry.size.height / size.y
    else if (fit === 'length' && entry.size.length) k = entry.size.length / size.z
    if (fit === 'box') {
      norm.scale.multiply(
        new Vector3(entry.size.width ? entry.size.width / size.x : 1, entry.size.height ? entry.size.height / size.y : 1, entry.size.length ? entry.size.length / size.z : 1),
      )
      k = entry.size.length ? entry.size.length / size.z : 1
    } else norm.scale.multiplyScalar(k)
    this.scale = (fix.scale ?? 1) * k
    this.template.updateMatrixWorld(true)
    box.setFromObject(this.template, true)
    const c = box.getCenter(new Vector3())
    norm.position.set(-c.x, -box.min.y, -c.z)
    if (fix.offset) norm.position.add(new Vector3(...fix.offset))
    this.template.updateMatrixWorld(true)
    this.bounds.setFromObject(this.template, true)
    // meshes and rest frames
    let i = 0
    this.template.traverse((o) => {
      if (!this.rest.has(o.name) || (o as { isBone?: boolean }).isBone) this.rest.set(o.name, o.matrixWorld.clone())
      const m = o as Mesh
      if (!m.isMesh) return
      const mat = (Array.isArray(m.material) ? m.material[0] : m.material) as Material & {
        color?: Color
        map?: Texture | null
        opacity?: number
        transparent?: boolean
      }
      this.meshes.push({
        index: i++,
        name: m.name,
        node: m.name,
        skinned: (m as SkinnedMesh).isSkinnedMesh === true,
        geometry: m.geometry,
        color: mat.color ? `#${mat.color.getHexString()}` : '#cccccc',
        map: mat.map ?? undefined,
        slot: mat.name || 'default',
        alpha: mat.transparent ? (mat.opacity ?? 1) : 1,
      })
    })
  }

  /** Load from GLB bytes plus any extra animation files on the same skeleton. */
  static async load(entry: AssetEntry, bytes: ArrayBuffer, extra: ArrayBuffer[] = [], opts: { textures?: boolean } = {}): Promise<GltfAsset> {
    const main = await parseGlb(bytes, opts.textures !== false)
    const clips = [...main.animations]
    for (const b of extra) clips.push(...(await parseGlb(b, false)).animations)
    return new GltfAsset(entry, main.scene, clips)
  }

  /** Bind pose for every skeleton under `root`. */
  resetPose(root: Object3D): void {
    root.traverse((o) => {
      const s = o as SkinnedMesh
      if (s.isSkinnedMesh) s.skeleton.pose()
    })
  }

  clip(name: string): AnimationClip | undefined {
    return this.clips.get(name)
  }

  poser(): GltfPoser {
    return new GltfPoser(this)
  }
}

/** One posable copy of an asset: its own skeleton, mixer and bake buffers. */
export class GltfPoser {
  readonly root: Object3D
  readonly mixer: AnimationMixer
  readonly nodes = new Map<string, Object3D>()
  readonly skinned: (SkinnedMesh | null)[] = []
  readonly meshObjects: Mesh[] = []
  private restLocal = new Map<string, { p: Vector3; q: Quaternion; s: Vector3 }>()

  constructor(readonly asset: GltfAsset) {
    this.root = cloneSkinned(asset.template)
    this.mixer = new AnimationMixer(this.root)
    this.root.traverse((o) => {
      // bones win over same-named plain nodes (exporters often leave helper nodes with bone names)
      if (!this.nodes.has(o.name) || (o as { isBone?: boolean }).isBone) this.nodes.set(o.name, o)
      this.restLocal.set(o.uuid, { p: o.position.clone(), q: o.quaternion.clone(), s: o.scale.clone() })
      const m = o as Mesh
      if (m.isMesh) {
        this.meshObjects.push(m)
        this.skinned.push((m as SkinnedMesh).isSkinnedMesh ? (m as SkinnedMesh) : null)
      }
    })
  }

  /** Back to the bind pose: every node's rest transform. */
  reset(): void {
    this.root.traverse((o) => {
      const r = this.restLocal.get(o.uuid)
      if (r) {
        o.position.copy(r.p)
        o.quaternion.copy(r.q)
        o.scale.copy(r.s)
      }
    })
  }

  /** Reset, then sample `clip` at exactly `time` seconds (looped clips wrap). */
  sample(clip: string | undefined, time: number, loop = true): void {
    this.reset()
    const c = clip ? this.asset.clip(clip) : undefined
    if (c) {
      this.mixer.stopAllAction()
      const a = this.mixer.clipAction(c)
      a.reset()
      a.play()
      const d = c.duration || 1
      a.time = loop ? ((time % d) + d) % d : Math.min(time, d)
      this.mixer.update(0)
    }
    this.update()
  }

  update(): void {
    this.root.updateMatrixWorld(true)
  }

  node(name: string): Object3D | undefined {
    return this.nodes.get(name) ?? this.nodes.get(PropertyBinding.sanitizeNodeName(name))
  }

  /** World (= model space: the root stays at identity) position of a node. */
  pos(name: string): Vector3 {
    const n = this.node(name)
    return n ? new Vector3().setFromMatrixPosition(n.matrixWorld) : new Vector3()
  }

  /** A socket that follows a node: its model-space frame now, given its rest position `at`. */
  socketOnNode(name: string, at: [number, number, number]): Matrix4 {
    const n = this.node(name)
    const rest = n ? this.asset.rest.get(n.name) : undefined
    const local = new Matrix4().makeTranslation(at[0], at[1], at[2])
    if (!n || !rest) return local
    return n.matrixWorld.clone().multiply(rest.clone().invert()).multiply(local)
  }

  /** Turn `bone` (model space) so its child points along `dir`. */
  aim(bone: string, child: string, dir: Vector3): void {
    const b = this.node(bone)
    const c = this.node(child)
    if (!b || !c) return
    const from = this.pos(child).sub(this.pos(bone)).normalize()
    const want = dir.clone().normalize()
    if (from.lengthSq() < 1e-12) return
    const qWorld = new Quaternion().setFromUnitVectors(from, want)
    const parentQ = new Quaternion()
    if (b.parent) b.parent.matrixWorld.decompose(new Vector3(), parentQ, new Vector3())
    // local' = parent⁻¹ · q · parent · local
    const delta = parentQ.clone().invert().multiply(qWorld).multiply(parentQ)
    b.quaternion.premultiply(delta)
    b.updateMatrixWorld(true)
  }

  /** Move `bone` so that its model-space position becomes `to`. */
  moveTo(bone: string, to: Vector3): void {
    const b = this.node(bone)
    if (!b || !b.parent) return
    const inv = b.parent.matrixWorld.clone().invert()
    b.position.copy(to.clone().applyMatrix4(inv))
    b.updateMatrixWorld(true)
  }

  /** CPU skinning of mesh `i` into model-space positions and normals. Static meshes: their node's
   *  transform is applied by the caller instead (returns false). */
  bake(i: number, pos: Float32Array, nrm: Float32Array): boolean {
    const sm = this.skinned[i]
    if (!sm) return false
    const geo = sm.geometry
    const P = geo.attributes.position as BufferAttribute
    const N = geo.attributes.normal as BufferAttribute | undefined
    const SI = geo.attributes.skinIndex as BufferAttribute
    const SW = geo.attributes.skinWeight as BufferAttribute
    const sk = sm.skeleton
    sk.update()
    // per bone: meshWorld · bindMatrixInverse · boneMatrix · bindMatrix
    const pre = sm.matrixWorld.clone().multiply(sm.bindMatrixInverse)
    const nb = sk.bones.length
    const M = new Float32Array(nb * 16)
    const tmp = new Matrix4()
    for (let b = 0; b < nb; b++) {
      tmp.fromArray(sk.boneMatrices!, b * 16)
      tmp.premultiply(pre).multiply(sm.bindMatrix)
      M.set(tmp.elements, b * 16)
    }
    const n = P.count
    for (let v = 0; v < n; v++) {
      const x = P.getX(v)
      const y = P.getY(v)
      const z = P.getZ(v)
      const nx = N ? N.getX(v) : 0
      const ny = N ? N.getY(v) : 1
      const nz = N ? N.getZ(v) : 0
      let ox = 0
      let oy = 0
      let oz = 0
      let mx = 0
      let my = 0
      let mz = 0
      for (let k = 0; k < 4; k++) {
        const w = SW.getComponent(v, k)
        if (w === 0) continue
        const e = SI.getComponent(v, k) * 16
        ox += w * (M[e]! * x + M[e + 4]! * y + M[e + 8]! * z + M[e + 12]!)
        oy += w * (M[e + 1]! * x + M[e + 5]! * y + M[e + 9]! * z + M[e + 13]!)
        oz += w * (M[e + 2]! * x + M[e + 6]! * y + M[e + 10]! * z + M[e + 14]!)
        mx += w * (M[e]! * nx + M[e + 4]! * ny + M[e + 8]! * nz)
        my += w * (M[e + 1]! * nx + M[e + 5]! * ny + M[e + 9]! * nz)
        mz += w * (M[e + 2]! * nx + M[e + 6]! * ny + M[e + 10]! * nz)
      }
      const l = Math.hypot(mx, my, mz) || 1
      pos[v * 3] = ox
      pos[v * 3 + 1] = oy
      pos[v * 3 + 2] = oz
      nrm[v * 3] = mx / l
      nrm[v * 3 + 1] = my / l
      nrm[v * 3 + 2] = mz / l
    }
    return true
  }

  /** Model-space matrix of a static mesh (follows its node, e.g. a spinning wheel). */
  meshMatrix(i: number): Matrix4 {
    return this.meshObjects[i]!.matrixWorld.clone()
  }
}

/** Natural speed of a looping locomotion clip: how fast the planted foot slides backward when the
 *  clip plays in place. stride = speed × duration; play the clip at phase = distance / stride and
 *  the planted foot stays put. */
export function measureClip(asset: GltfAsset, clip: string, feet: string[]): { speed: number; stride: number; duration: number } {
  const c = asset.clip(clip)
  if (!c) throw new Error(`${asset.entry.id}: no clip ${clip}`)
  const p = asset.poser()
  const n = 240
  const samples: { y: number; z: number }[][] = feet.map(() => [])
  for (let i = 0; i <= n; i++) {
    p.sample(clip, (i / n) * c.duration)
    feet.forEach((f, k) => {
      const v = p.pos(f)
      samples[k]!.push({ y: v.y, z: v.z })
    })
  }
  const speeds: number[] = []
  const dt = c.duration / n
  for (const s of samples) {
    const minY = Math.min(...s.map((x) => x.y))
    for (let i = 1; i < s.length; i++) {
      // planted: within 2 cm of the lowest point, and moving backward
      if (s[i]!.y < minY + 0.02 && s[i - 1]!.y < minY + 0.02) {
        const v = -(s[i]!.z - s[i - 1]!.z) / dt
        if (v > 0) speeds.push(v)
      }
    }
  }
  speeds.sort((a, b) => a - b)
  const speed = speeds.length ? speeds[Math.floor(speeds.length / 2)]! : 0
  return { speed, stride: speed * c.duration, duration: c.duration }
}

/** Level of detail for crowds: vertex clustering on the bind pose. Vertices are snapped to a grid
 *  of `cell` metres; each cell keeps one original vertex and triangles whose corners collapse are
 *  dropped. Only the index changes, so the kept vertices skin exactly as before. */
export function clusterIndex(info: GltfMeshInfo, rest: Float32Array, cell: number): Uint32Array | null {
  const geo = info.geometry
  const n = geo.attributes.position!.count
  const idx = geo.index ? (geo.index.array as ArrayLike<number>) : Array.from({ length: n }, (_, i) => i)
  const rep = new Int32Array(n)
  const cells = new Map<string, number>()
  for (let v = 0; v < n; v++) {
    const key = `${Math.floor(rest[v * 3]! / cell)},${Math.floor(rest[v * 3 + 1]! / cell)},${Math.floor(rest[v * 3 + 2]! / cell)}`
    let r = cells.get(key)
    if (r === undefined) {
      r = v
      cells.set(key, v)
    }
    rep[v] = r
  }
  const out: number[] = []
  const seen = new Set<string>()
  for (let i = 0; i + 2 < idx.length; i += 3) {
    const a = rep[idx[i]!]!
    const b = rep[idx[i + 1]!]!
    const c = rep[idx[i + 2]!]!
    if (a === b || b === c || a === c) continue
    const k = [a, b, c].sort((x, y) => x - y).join(',')
    if (seen.has(k)) continue
    seen.add(k)
    out.push(a, b, c)
  }
  return out.length ? new Uint32Array(out) : null
}
