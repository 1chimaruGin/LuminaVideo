/**
 * Turn a shot (self-contained, or pointing at a scene) into one flat document with its timing,
 * size and passes worked out. Every time in it is scene time: frame i shows t0 + i / fps.
 */
import targetsJson from '../schema/targets.json'
import type { Camera, CastEntry, Crowd, Actor, Marker, Outputs, PassName, Scenery, SceneFile, ShotFile, TargetPreset, World } from './types'

export const TARGETS = Object.fromEntries(
  Object.entries(targetsJson as Record<string, unknown>).filter(([k]) => !k.startsWith('_')),
) as Record<string, TargetPreset>

const ASPECT_SIZE: Record<string, [number, number]> = {
  '16:9': [1280, 720],
  '9:16': [720, 1280],
  '1:1': [1024, 1024],
  '4:3': [1024, 768],
  '3:4': [768, 1024],
}

export interface Resolved {
  id: string
  sceneId?: string
  seed: number
  world: World
  cast: Record<string, CastEntry>
  scenery: Scenery[]
  actors: Actor[]
  crowds: Crowd[]
  markers: Marker[]
  camera: Camera
  outputs: Outputs
  passes: PassName[]
  target?: string
  fps: number
  frames: number
  width: number
  height: number
  aspect: string
  /** scene time of frame 0 */
  t0: number
  /** scene time of the last frame's end: t0 + frames / fps */
  t1: number
  warnings: string[]
}

export function resolveShot(shot: ShotFile, scene?: SceneFile): Resolved {
  const warnings: string[] = []
  const preset = shot.target ? TARGETS[shot.target] : undefined
  const fps = shot.fps ?? preset?.fps ?? 24
  const aspect = shot.aspect ?? (shot.resolution ? closestAspect(shot.resolution.width, shot.resolution.height) : (preset?.aspects?.[0] ?? '16:9'))
  const t0 = shot.t?.[0] ?? 0
  let frames: number
  if (shot.frames) frames = shot.frames
  else if (shot.duration) frames = Math.round(shot.duration * fps)
  else if (shot.t) frames = Math.max(1, Math.round((shot.t[1] - shot.t[0]) * fps))
  else if (preset?.frames) frames = preset.frames
  else if (scene?.duration) frames = Math.round(scene.duration * fps)
  else frames = Math.round(5 * fps)
  const dur = frames / fps
  if (shot.t && dur > shot.t[1] - shot.t[0] + 1 / fps + 1e-9)
    warnings.push(`shot is ${dur.toFixed(3)} s but its span t is ${(shot.t[1] - shot.t[0]).toFixed(3)} s`)
  if (preset?.max_duration && dur > preset.max_duration + 1e-9)
    warnings.push(`target ${shot.target} takes at most ${preset.max_duration} s; this shot is ${dur.toFixed(2)} s`)
  if (preset?.min_duration && dur < preset.min_duration - 1e-9)
    warnings.push(`target ${shot.target} needs at least ${preset.min_duration} s; this shot is ${dur.toFixed(2)} s`)
  let [width, height] = shot.resolution ? [shot.resolution.width, shot.resolution.height] : (preset?.resolution?.[aspect] ?? ASPECT_SIZE[aspect] ?? [1280, 720])
  width = even(width)
  height = even(height)
  const outputs = shot.outputs ?? {}
  const passes = outputs.passes ?? preset?.passes ?? ['ref', 'first_frame']
  if (preset?.passes) {
    const unused = passes.filter((p) => !preset.passes!.includes(p) && p !== 'last_frame' && p !== 'first_frame')
    if (unused.length) warnings.push(`target ${shot.target} does not take ${unused.join(', ')} (rendered anyway)`)
  }
  const base = scene ?? shot
  const hide = new Set(shot.hide ?? [])
  const world: World = { ...(scene?.world ?? {}), ...(shot.world ?? {}) }
  const cast = { ...(scene?.cast ?? {}), ...(shot.cast ?? {}) }
  return {
    id: shot.id,
    sceneId: scene?.id,
    seed: shot.seed ?? scene?.seed ?? 1,
    world,
    cast,
    scenery: base.scenery ?? [],
    actors: (base.actors ?? []).filter((a) => !hide.has(a.id)),
    crowds: (base.crowds ?? []).filter((c) => !hide.has(c.id)),
    markers: [...(scene?.markers ?? []), ...(shot.markers ?? [])],
    camera: shot.camera,
    outputs,
    passes,
    target: shot.target,
    fps,
    frames,
    width,
    height,
    aspect,
    t0,
    t1: t0 + dur,
    warnings,
  }
}

function even(n: number): number {
  return n % 2 === 0 ? n : n + 1
}

function closestAspect(w: number, h: number): string {
  const r = w / h
  let best = '16:9'
  let d = Infinity
  for (const [k, [aw, ah]] of Object.entries(ASPECT_SIZE)) {
    const e = Math.abs(aw / ah - r)
    if (e < d) {
      d = e
      best = k
    }
  }
  return best
}

/** Is this scene reference a path (rather than an id)? */
export function isScenePath(ref: string): boolean {
  return ref.includes('/') || ref.endsWith('.json')
}
