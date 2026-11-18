/**
 * A model is plain data: a list of primitive parts riding on named bones, plus sockets. Builders
 * make models without touching a renderer, so plans, footprints and timelines stay pure and
 * testable in Node. The renderer turns each primitive shape into ONE shared unit geometry and
 * draws every copy of it in the shot through a single InstancedMesh.
 */
import { Box3, Euler, Matrix4, Quaternion, Vector3 } from 'three'
import type { GltfAsset } from './gltf/asset'
import type { Clip, Socket, Vec3 } from './types'

/** Unit shapes. box 1×1×1, cyl/cone radius 1 height 1 along +Y, sphere radius 1, torus ring
 *  radius 1 around +Y, plane 1×1 facing +Y. All centred on the origin. */
export type Shape = 'box' | 'cyl' | 'cone' | 'sphere' | 'torus' | 'plane'

export interface Part {
  name: string
  shape: Shape
  /** Bone the part rides on; 'root' for rigid things. */
  bone: string
  /** Part matrix in its bone's space (includes the size). */
  m: Matrix4
  color: string
  /** Material slot a look.tint can recolour (outfit, paint, canopy…). */
  slot?: string
  /** Below 1 = see-through glass: drawn in ref only. */
  alpha?: number
}

export type RigKind = 'none' | 'person' | 'quadruped' | 'car' | 'plane' | 'gltf'

/** How a person carries this thing when it is put in a hand. */
export type HoldStyle = 'upright' | 'bow' | 'forward' | 'aim' | 'carry'

export interface Model {
  key: string
  assetId: string
  family: string
  rig: RigKind
  parts: Part[]
  sockets: Record<string, Socket>
  clips: Record<string, Clip>
  poses: string[]
  holdStyle: HoldStyle
  /** Rig numbers: person scale, leg length, wheel radius, quadruped leg pivots… */
  info: Record<string, number>
  /** Bounds of the model at rest, in its own space. */
  bounds: { min: Vec3; max: Vec3 }
  /** Things a set marks as ground-like (excluded from depth fitting). */
  ground?: boolean
  /** a loaded glTF (rig 'gltf'); the renderer draws its meshes, the timeline poses its skeleton */
  gltf?: GltfAsset
  /** material slot → colour, for glTF models (stand-ins bake their tint into parts) */
  tint?: Record<string, string>
}

const UP = new Vector3(0, 1, 0)
const DOWN = new Vector3(0, -1, 0)

export function v3(a: Vec3 | Vector3): Vector3 {
  return a instanceof Vector3 ? a.clone() : new Vector3(a[0], a[1], a[2])
}

/** Rotation from yaw / pitch / roll in degrees. yaw about +Y (0 faces +Z, 90 faces +X), pitch
 *  positive = nose up, roll positive = right side (−X) down. Applied yaw, then pitch, then roll. */
export function ypr(yaw = 0, pitch = 0, roll = 0): Quaternion {
  const d = Math.PI / 180
  return new Quaternion().setFromEuler(new Euler(-pitch * d, yaw * d, roll * d, 'YXZ'))
}

export function compose(pos: Vec3 | Vector3, q?: Quaternion, s?: Vec3 | Vector3): Matrix4 {
  return new Matrix4().compose(v3(pos), q ?? new Quaternion(), s ? v3(s) : new Vector3(1, 1, 1))
}

/** Quaternion turning +Y onto dir. */
export function alongY(dir: Vector3): Quaternion {
  return new Quaternion().setFromUnitVectors(UP, dir.clone().normalize())
}

/** Quaternion turning −Y onto dir (limbs hang along −Y from their joint). */
export function alongNegY(dir: Vector3): Quaternion {
  return new Quaternion().setFromUnitVectors(DOWN, dir.clone().normalize())
}

export interface PartOpts {
  bone?: string
  rot?: Quaternion
  slot?: string
  alpha?: number
}

/** Collects parts for a builder. Positions are part centres in the bone's space. */
export class Parts {
  readonly list: Part[] = []
  constructor(private defaultBone = 'root') {}

  add(shape: Shape, name: string, color: string, center: Vec3 | Vector3, scale: Vec3, o: PartOpts = {}): this {
    this.list.push({
      name,
      shape,
      bone: o.bone ?? this.defaultBone,
      m: compose(center, o.rot, scale),
      color,
      slot: o.slot,
      alpha: o.alpha,
    })
    return this
  }

  box(name: string, color: string, center: Vec3, size: Vec3, o?: PartOpts): this {
    return this.add('box', name, color, center, size, o)
  }

  /** Upright cylinder; rx/rz allow an oval section. */
  cyl(name: string, color: string, center: Vec3, r: number, h: number, o?: PartOpts & { rz?: number }): this {
    return this.add('cyl', name, color, center, [r, h, o?.rz ?? r], o)
  }

  sphere(name: string, color: string, center: Vec3, r: number | Vec3, o?: PartOpts): this {
    const s: Vec3 = typeof r === 'number' ? [r, r, r] : r
    return this.add('sphere', name, color, center, s, o)
  }

  torus(name: string, color: string, center: Vec3, rx: number, rz: number, thick = 1, o?: PartOpts): this {
    return this.add('torus', name, color, center, [rx, thick, rz], o)
  }

  /** Cylinder from a to b. */
  rod(name: string, color: string, a: Vec3, b: Vec3, r: number, o?: PartOpts & { rz?: number }): this {
    const A = v3(a)
    const B = v3(b)
    const d = B.clone().sub(A)
    const mid = A.clone().add(B).multiplyScalar(0.5)
    return this.add('cyl', name, color, mid, [r, d.length(), o?.rz ?? r], { ...o, rot: alongY(d) })
  }

  /** Cone with its base at `base` and its point at `tip`. */
  cone(name: string, color: string, base: Vec3, tip: Vec3, r: number, o?: PartOpts & { rz?: number }): this {
    const A = v3(base)
    const B = v3(tip)
    const d = B.clone().sub(A)
    const mid = A.clone().add(B).multiplyScalar(0.5)
    return this.add('cone', name, color, mid, [r, d.length(), o?.rz ?? r], { ...o, rot: alongY(d) })
  }

  /** A limb hanging from its bone origin along −Y for `len` metres (the rig aims the bone). */
  limb(name: string, color: string, bone: string, len: number, r: number, rz = r): this {
    this.list.push({
      name,
      shape: 'cyl',
      bone,
      m: compose([0, -len / 2, 0], undefined, [r, len, rz]),
      color,
    })
    return this
  }
}

/** Bounds of parts at rest (bones at identity unless rest matrices are given). */
export function partBounds(parts: Part[], rest: Record<string, Matrix4> = {}): { min: Vec3; max: Vec3 } {
  const box = new Box3()
  const unit = new Box3(new Vector3(-0.5, -0.5, -0.5), new Vector3(0.5, 0.5, 0.5))
  const unitR = new Box3(new Vector3(-1, -0.5, -1), new Vector3(1, 0.5, 1))
  const unitS = new Box3(new Vector3(-1, -1, -1), new Vector3(1, 1, 1))
  const unitT = new Box3(new Vector3(-1.12, -0.12, -1.12), new Vector3(1.12, 0.12, 1.12))
  const unitP = new Box3(new Vector3(-0.5, 0, -0.5), new Vector3(0.5, 0, 0.5))
  const m = new Matrix4()
  for (const p of parts) {
    const base =
      p.shape === 'box' ? unit : p.shape === 'sphere' ? unitS : p.shape === 'torus' ? unitT : p.shape === 'plane' ? unitP : unitR
    m.copy(rest[p.bone] ?? new Matrix4()).multiply(p.m)
    box.union(base.clone().applyMatrix4(m))
  }
  if (box.isEmpty()) return { min: [0, 0, 0], max: [0, 0, 0] }
  return { min: box.min.toArray() as Vec3, max: box.max.toArray() as Vec3 }
}

/** Colours (sRGB hex). Taken from build_p2.py's palette, scaled to 0–255. */
export const PALETTE = {
  sand: '#cca36b',
  brick: '#944529',
  wood: '#4d2e17',
  lightwood: '#8a6a45',
  gold: '#d9a826',
  skin: '#dba880',
  grey: '#73737a',
  white: '#ebebe6',
  red: '#bf140f',
  water: '#4073a6',
  green: '#33732e',
  rope: '#bf9e66',
  black: '#0f0d0d',
  steel: '#bfc7d1',
  clay: '#9e5233',
  soldier: '#8c5940',
  monk: '#731a14',
  glass: '#6f8fa8',
  tyre: '#222222',
  asphalt: '#3d3f42',
  concrete: '#a6a39c',
  paint: '#b8bcc2',
} as const

export const GROUND: Record<string, string> = {
  sand: '#cca36b',
  grass: '#5e8a3a',
  dirt: '#9a7650',
  stone: '#9a9690',
  asphalt: '#3d3f42',
  water: '#4073a6',
  studio_floor: '#d8d4cc',
}

export const SKY: Record<string, string> = {
  day: '#8cadd9',
  golden_hour: '#f2b873',
  dusk: '#c77359',
  night: '#0d0f24',
  dawn: '#bfb3bf',
  overcast: '#a8adb3',
  studio: '#e8e4dc',
}

/** Default sun per sky: azimuth uses the yaw convention (0 = light from +Z, 90 = from +X). */
export const SUN: Record<string, { azimuth: number; elevation: number }> = {
  day: { azimuth: 150, elevation: 55 },
  golden_hour: { azimuth: 250, elevation: 18 },
  dusk: { azimuth: 260, elevation: 6 },
  night: { azimuth: 200, elevation: 40 },
  dawn: { azimuth: 80, elevation: 8 },
  overcast: { azimuth: 160, elevation: 60 },
  studio: { azimuth: 30, elevation: 50 },
}

/** Split long axis-aligned boxes and planes into tiles no longer than `max` metres. Software
 *  rasterisers (SwiftShader, used headless) drop triangles that reach far outside the view, so a
 *  single 800 m runway quad can vanish when seen side-on; tiles keep every triangle small. */
export function tileParts(parts: Part[], max = 50): Part[] {
  const out: Part[] = []
  const pos = new Vector3()
  const q = new Quaternion()
  const sc = new Vector3()
  for (const p of parts) {
    if (p.shape !== 'box' && p.shape !== 'plane') {
      out.push(p)
      continue
    }
    p.m.decompose(pos, q, sc)
    const axisAligned = Math.abs(q.x) + Math.abs(q.y) + Math.abs(q.z) < 1e-9
    const nx = Math.ceil(sc.x / max)
    const nz = Math.ceil(sc.z / max)
    if (!axisAligned || (nx <= 1 && nz <= 1)) {
      out.push(p)
      continue
    }
    const tx = sc.x / nx
    const tz = sc.z / nz
    for (let i = 0; i < nx; i++)
      for (let k = 0; k < nz; k++)
        out.push({
          ...p,
          name: `${p.name}_${i}_${k}`,
          m: compose([pos.x - sc.x / 2 + tx * (i + 0.5), pos.y, pos.z - sc.z / 2 + tz * (k + 0.5)], undefined, [tx, sc.y, tz]),
        })
  }
  return out
}
