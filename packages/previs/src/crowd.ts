/**
 * Crowds: formations (block, column, line, scatter, ring), seeded jitter, keeping clear of actors'
 * footprints, a weighted mix of roles each holding its own thing, and N animation phase variants
 * (members of one variant share a pose, so the rig runs N times per frame, not once per member).
 */
import { Vector3 } from 'three'
import type { Model } from './model'
import type { FootBox } from './plan'
import { pickGait } from './motion'
import type { Resolved } from './resolve'
import { rng } from './rng'
import type { Clip, Crowd, Formation } from './types'

export interface CrowdGroup {
  role: string
  model: Model
  /** held items: hand socket → model and grip socket name */
  items: { socket: string; model: Model; gripName: string }[]
}

export interface Member {
  /** position at the crowd's start */
  pos: Vector3
  yaw: number
  variant: number
  group: number
}

export interface CrowdPlan {
  id: string
  groups: CrowdGroup[]
  members: Member[]
  /** body clip everyone plays while moving (march, walk, drive…) or null */
  gait: { name: string; clip: Clip } | null
  /** moving the whole formation along `dir` */
  march: { t0: number; t1: number; speed: number; dir: Vector3 } | null
  /** no march but a locomotion action: each member walks its own way at this speed */
  ownSpeed: number
  variants: number
  /** members dropped to keep clear of actors */
  avoided: number
}

const D = Math.PI / 180

export function forward(yaw: number): Vector3 {
  return new Vector3(Math.sin(yaw * D), 0, Math.cos(yaw * D))
}

/** Grid / ring / scatter slots in front-to-back order, before avoidance and the count cap. */
export function formationSlots(f: Formation, want: number | undefined, r: ReturnType<typeof rng>): { pos: Vector3; yaw: number }[] {
  const yaw = f.yaw ?? 0
  const fwd = forward(yaw)
  const side = new Vector3(fwd.z, 0, -fwd.x) // the crowd's left
  const c = new Vector3(...f.center)
  const [sx, sz] = f.spacing ?? (f.type === 'scatter' ? [1.2, 1.2] : [1, 1.5])
  const out: { pos: Vector3; yaw: number }[] = []
  if (f.type === 'block' || f.type === 'column' || f.type === 'line') {
    const abreast = f.type === 'line' ? 1 : (f.abreast ?? (f.type === 'block' ? Math.max(1, Math.ceil(Math.sqrt(want ?? 25))) : 4))
    const length = f.length ?? (Math.ceil((want ?? abreast * 6) / abreast) - 1) * sz
    const ranks = Math.floor(length / sz + 1e-6) + 1
    for (let k = 0; k < ranks; k++) {
      const along = length / 2 - k * sz
      for (let j = 0; j < abreast; j++) {
        const across = (j - (abreast - 1) / 2) * sx
        out.push({ pos: c.clone().addScaledVector(fwd, along).addScaledVector(side, across), yaw })
      }
    }
  } else if (f.type === 'ring') {
    const radius = f.radius ?? 5
    const n = want ?? Math.max(3, Math.floor((2 * Math.PI * radius) / sx))
    for (let k = 0; k < n; k++) {
      const a = (k / n) * 360
      out.push({ pos: c.clone().addScaledVector(forward(a), radius), yaw: a + 180 })
    }
  } else {
    // scatter: a strip `length` long and 2·radius wide, or a disc of `radius`
    const radius = f.radius ?? 5
    const area = f.length ? f.length * 2 * radius : Math.PI * radius * radius
    const n = want ?? Math.max(1, Math.floor(area / (sx * sz)))
    for (let k = 0; k < n; k++) {
      if (f.length) {
        const p = c.clone().addScaledVector(fwd, r.range(-f.length / 2, f.length / 2)).addScaledVector(side, r.range(-radius, radius))
        out.push({ pos: p, yaw: r.next() < 0.5 ? yaw : yaw + 180 })
      } else {
        const a = r.range(0, 2 * Math.PI)
        const d = radius * Math.sqrt(r.next())
        out.push({ pos: c.clone().add(new Vector3(Math.sin(a) * d, 0, Math.cos(a) * d)), yaw: r.range(0, 360) })
      }
    }
  }
  const j = f.jitter ?? 0
  if (j > 0) for (const s of out) s.pos.add(new Vector3(r.range(-j, j), 0, r.range(-j, j)))
  return out
}

/** Is p (world) closer than `clear` to the footprint box? */
export function inFootprint(p: Vector3, box: FootBox, clear: number): boolean {
  const q = p.clone().applyMatrix4(box.inv)
  return q.x > box.min[0] - clear && q.x < box.max[0] + clear && q.z > box.min[2] - clear && q.z < box.max[2] + clear
}

/** Half the width of a member's body (its model without props), for clearance. */
export function memberRadius(m: Model): number {
  // people: a body's half width, not a T-pose's arm span (rigged models are bound in T-pose)
  if (m.family === 'person') return 0.29 * ((m.bounds.max[1] - m.bounds.min[1]) / 1.72 || 1)
  return Math.max(m.bounds.max[0] - m.bounds.min[0], m.bounds.max[2] - m.bounds.min[2]) / 2
}

export function layoutCrowd(
  c: Crowd,
  doc: Resolved,
  roleModel: (role: string) => { pick: { asset: string }; model: Model },
  assetModel: (asset: string) => Model,
  itemModel: (item: string) => Model,
  footprint: (actor: string, t: number) => FootBox | null,
): CrowdPlan {
  const r = rng(doc.seed, c.id)
  // groups: a mix, or a single role / asset
  const mix = c.mix ?? [{ role: c.role ?? '', weight: 1, hold: c.hold }]
  const groups: CrowdGroup[] = mix.map((m) => {
    const model = c.mix || c.role ? roleModel(m.role).model : assetModel(c.asset!)
    const hold = { ...(c.hold ?? {}), ...(m.hold ?? {}) }
    const items = Object.entries(hold).map(([socket, h]) => {
      const spec = typeof h === 'string' ? { item: h } : h
      return { socket, model: itemModel(spec.item), gripName: spec.grip ?? 'grip' }
    })
    return { role: m.role || c.asset || '', model, items }
  })
  const t0 = c.march?.t?.[0] ?? 0
  const slots = formationSlots(c.formation, c.count, r)
  const boxes = (c.formation.avoid ?? []).map((a) => ({ box: footprint(a.actor, t0), clear: a.clearance }))
  const rad = memberRadius(groups[0]!.model)
  let avoided = 0
  const kept = slots.filter((s) => {
    for (const b of boxes) {
      if (b.box && inFootprint(s.pos, b.box, b.clear + rad)) {
        avoided++
        return false
      }
    }
    return true
  })
  const capped = c.count ? kept.slice(0, c.count) : kept
  const variants = c.variants ?? 6
  const weights = mix.map((m) => m.weight)
  const members: Member[] = capped.map((s) => ({ pos: s.pos, yaw: s.yaw, group: r.pick(weights), variant: Math.floor(r.next() * variants) }))
  const clips = groups[0]!.model.clips
  const action = c.action ?? 'stand'
  let gait: CrowdPlan['gait'] = null
  if (action !== 'stand' && action !== 'idle') {
    const clip = clips[action]
    if (clip && clip.loop) gait = { name: action, clip }
    else if (!clip) gait = pickGait(clips, c.march?.speed ?? 1.2, undefined)
  }
  let march: CrowdPlan['march'] = null
  let ownSpeed = 0
  const mid = gait?.clip.speed ? (gait.clip.speed[0] + gait.clip.speed[1]) / 2 : 1.2
  if (c.march) {
    const speed = c.march.speed ?? mid
    march = {
      t0,
      t1: c.march.t?.[1] ?? Number.POSITIVE_INFINITY,
      speed,
      dir: forward(c.march.yaw ?? c.formation.yaw ?? 0),
    }
  } else if (gait) {
    ownSpeed = action === 'walk' ? 1.3 : mid
  }
  return { id: c.id, groups, members, gait, march, ownSpeed, variants, avoided }
}
