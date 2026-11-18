/**
 * Types for the previs formats. They mirror schema/*.schema.json; the schemas stay the source of
 * truth (validate() checks files against them before anything here trusts the shape).
 */

export type Vec3 = [number, number, number]
export type Span = [number, number]
export type Ease = 'none' | 'in' | 'out' | 'in_out'

export type PointRef = Vec3 | string | { of: string; offset?: Vec3 }

export interface Look {
  variant?: string
  tint?: Record<string, string>
  texture?: Record<string, string>
}

export type CastEntry = string | { asset: string; look?: Look; params?: Record<string, unknown> }

export type HoldItem = string | { item: string; aim?: PointRef; grip?: string }
export type Hold = Record<string, HoldItem>

export interface World {
  set?: { asset: string; params?: Record<string, unknown>; look?: Look }
  ground?: string
  sky?: string
  sun?: { azimuth?: number; elevation?: number }
  fog?: number
}

export interface Scenery {
  id?: string
  role?: string
  asset?: string
  params?: Record<string, unknown>
  look?: Look
  at?: Vec3
  yaw?: number
  scale?: number
  along?: { points: Vec3[]; spacing: number; jitter?: number }
  scatter?: { center: Vec3; size: [number, number]; count: number }
}

export interface PartOverride {
  role?: string
  asset?: string
  pose?: string
  hold?: Hold
  look?: Look
  absent?: boolean
}

export type Segment =
  | { type: 'hold'; t: Span }
  | {
      type: 'path'
      t: Span
      points: Vec3[]
      curve?: 'linear' | 'smooth'
      speed?: number
      ease?: Ease
      face?: 'along' | 'keep'
      gait?: string
      bank?: number
    }
  | {
      type: 'keys'
      t: Span
      keys: KeyFrame[]
      interp?: 'linear' | 'smooth' | 'step'
    }
  | { type: 'clip'; t: Span; clip: string; loop?: boolean; rate?: number }
  | { type: 'attach'; t: Span; to: string; aim?: PointRef }
  | {
      type: 'ballistic'
      t: Span
      velocity?: Vec3
      hit?: PointRef
      speed?: number
      gravity?: number
      orient?: 'along_flight' | 'spin' | 'keep'
      point?: string
      stick?: { depth?: number; on?: 'ground' | 'any' }
    }
  | { type: 'follow'; t: Span; target: string; offset?: Vec3; lag?: number }
  | {
      type: 'orbit'
      t: Span
      center: PointRef
      radius: number
      height?: number
      from?: number
      to?: number
    }

export interface KeyFrame {
  t: number
  at?: Vec3
  yaw?: number
  pitch?: number
  roll?: number
  pose?: string
}

export interface Actor {
  id: string
  role?: string
  asset?: string
  params?: Record<string, unknown>
  look?: Look
  at?: Vec3
  on?: string
  yaw?: number
  scale?: number
  pose?: string
  hold?: Hold
  parts?: Record<string, PartOverride>
  visible?: Span
  motion?: Segment[]
}

export interface Formation {
  type: 'block' | 'column' | 'line' | 'scatter' | 'ring'
  center: Vec3
  yaw?: number
  length?: number
  abreast?: number
  spacing?: [number, number]
  jitter?: number
  radius?: number
  avoid?: { actor: string; clearance: number }[]
}

export interface Crowd {
  id: string
  role?: string
  asset?: string
  mix?: { role: string; weight: number; hold?: Hold }[]
  count?: number
  formation: Formation
  action?: string
  march?: { t?: Span; speed?: number; yaw?: number }
  hold?: Hold
  variants?: number
  look?: Look
}

export type CameraMove =
  | { type: 'static'; pos: Vec3; look: PointRef }
  | { type: 'pan'; pos: Vec3; from: PointRef; to: PointRef; ease?: Ease }
  | { type: 'track'; pos: Vec3; look: Vec3; by: Vec3; ease?: Ease }
  | { type: 'dolly'; pos: Vec3; look: PointRef; distance: number; ease?: Ease }
  | {
      type: 'orbit'
      center: PointRef
      radius: number
      height?: number
      from: number
      to: number
      ease?: Ease
    }
  | { type: 'crane'; pos: Vec3; rise: number; look: PointRef; ease?: Ease }
  | { type: 'follow'; target: string; offset: Vec3; look?: PointRef; lag?: number }
  | {
      type: 'keys'
      interp?: 'linear' | 'smooth'
      keys: { t: number; pos: Vec3; look: PointRef; lens?: number; roll?: number }[]
    }

export interface Camera {
  lens?: number
  move: CameraMove
  shake?: { amount?: number; rate?: number }
}

export type PassName =
  | 'ref'
  | 'depth'
  | 'edges'
  | 'normals'
  | 'masks'
  | 'first_frame'
  | 'last_frame'

export interface Outputs {
  passes?: PassName[]
  depth?: { near?: number; far?: number }
  masks?: 'per_actor' | 'per_role'
}

export interface Marker {
  t: number
  label: string
}

/** The fields a scene file and a self-contained shot share: what is in the world and what it does. */
export interface SceneContent {
  seed?: number
  world?: World
  cast?: Record<string, CastEntry>
  scenery?: Scenery[]
  actors?: Actor[]
  crowds?: Crowd[]
  markers?: Marker[]
}

export interface SceneFile extends SceneContent {
  version: 'previs-scene/1'
  id: string
  title?: string
  note?: string
  meta?: Record<string, string | number>
  duration?: number
}

export interface ShotFile extends SceneContent {
  version: 'previs/1'
  id: string
  title?: string
  note?: string
  meta?: Record<string, string | number>
  /** A scene id or a path relative to this file. */
  scene?: string
  /** [start, end] on the scene timeline. */
  t?: Span
  /** Actors and crowds of the scene to leave out of this shot. */
  hide?: string[]
  target?: string
  duration?: number
  frames?: number
  fps?: number
  aspect?: '16:9' | '9:16' | '1:1' | '4:3' | '3:4'
  resolution?: { width: number; height: number }
  camera: Camera
  outputs?: Outputs
}

export interface Socket {
  at: Vec3
  rot?: Vec3
  bone?: string
  kind?: 'grip' | 'seat' | 'mount' | 'tip' | 'look' | 'surface'
  pose?: string
  straddle?: number
}

export interface Clip {
  source?: string
  loop?: boolean
  stride?: number
  speed?: [number, number]
  duration?: number
}

export interface KitPart {
  role?: string
  asset?: string
  on: string
  pose?: string
  hold?: Hold
  optional?: boolean
}

export type AssetSource =
  | { kind: 'builder'; builder: string; params?: Record<string, unknown> }
  | {
      kind: 'gltf'
      file: string
      sha256?: string
      node?: string
      fix?: { yaw?: number; scale?: number; offset?: Vec3 }
      /** more clips on the same skeleton, from other files (matched by bone name) */
      animations?: { file: string; sha256?: string }[]
    }
  | { kind: 'composite'; base: string; parts: Record<string, KitPart> }

export interface AssetEntry {
  version: 'previs-asset/1'
  id: string
  name?: string
  family: string
  tags?: string[]
  source: AssetSource
  params?: Record<string, unknown>
  size: { height?: number; length?: number; width?: number; fit?: 'height' | 'length' | 'box' | 'none' }
  sockets?: Record<string, Socket>
  poses?: string[]
  clips?: Record<string, Clip>
  materials?: string[]
  variants?: string[]
  instancing?: 'auto' | 'never'
  /** how the engine drives a glTF: humanoid bone names, vehicle wheel nodes */
  rig?: { kind?: 'humanoid' | 'quadruped' | 'vehicle' | 'static'; bones?: Record<string, string>; wheels?: string[] }
  license: {
    name: string
    status: 'verified' | 'pending'
    author?: string
    url?: string
    attribution?: string
    checked?: string
  }
  notes?: string
}

export interface TargetPreset {
  name: string
  fps?: number
  frames?: number
  max_duration?: number
  min_duration?: number
  aspects?: string[]
  resolution?: Record<string, [number, number]>
  passes?: PassName[]
  notes?: string
}

export interface Problem {
  /** Where: file plus a JSON path such as actors[0].motion[1].to */
  path: string
  message: string
}
