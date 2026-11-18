/**
 * evaluate(plan, t): where everything is at scene time t. Pure and deterministic: no clock, no
 * Math.random; the same plan and t give the same matrices every time.
 */
import { Box3, Matrix4, Quaternion, Vector3 } from 'three'
import { posePerson, type HandHold, type PersonState } from './builders/person'
import type { GltfAsset, GltfPoser } from './gltf/asset'
import { gltfKind, poseGltf, type GltfPosed, type GltfPoseState } from './gltf/pose'
import { poseQuadruped } from './builders/quadruped'
import { poseCar, posePlane } from './builders/vehicles'
import type { Catalogue } from './catalogue'
import { evalCamera, type CameraFrame } from './camera'
import { forward } from './crowd'
import { compose, ypr, type Model } from './model'
import { channel, ease, findContact, flightState, G, PathCurve, pathTiming, pickGait, solveLaunch, type Flight } from './motion'
import { buildPlan, isHand, PlanError, resolveSocketRef, type FootBox, type Plan, type PlanNode } from './plan'
import type { Resolved } from './resolve'
import type { KeyFrame, PointRef, Vec3 } from './types'

export interface NodeFrame {
  world: Matrix4
  bones: Record<string, Matrix4>
  sockets: Record<string, Matrix4>
  grip: Record<string, number>
  visible: boolean
  pose: string
  /** locomotion clip playing, if any */
  gait?: string
  /** how to pose this node's glTF skeleton again (the renderer re-poses its own copy) */
  gltf?: GltfPoseState
}

export interface CrowdFrame {
  /** per group, per variant: bones, sockets and grips */
  posed: { bones: Record<string, Matrix4>; sockets: Record<string, Matrix4>; grip: Record<string, number>; gltf?: GltfPoseState }[][]
  /** member world matrices */
  members: Matrix4[]
}

export interface FrameState {
  t: number
  nodes: Map<string, NodeFrame>
  crowds: CrowdFrame[]
  camera: CameraFrame
}

/** Plan a resolved shot: actors first, then crowds laid out clear of the actors' footprints. */
export function makePlan(doc: Resolved, cat: Catalogue): Plan {
  return buildPlan(doc, cat, (plan, id, t) => footprint(plan, id, t))
}

/** An actor's footprint (it and everything riding on it) in its own frame at time t. */
export function footprint(plan: Plan, id: string, t: number): FootBox | null {
  if (!plan.nodes.has(id)) return null
  const ev = new Evaluator(plan)
  const root = ev.node(id, t)
  const inv = root.world.clone().invert()
  const box = new Box3()
  for (const nid of plan.order) {
    if (nid !== id && !nid.startsWith(`${id}.`)) continue
    const n = plan.nodes.get(nid)!
    const f = ev.node(nid, t)
    const local = inv.clone().multiply(f.world)
    for (const p of n.model.parts) {
      const m = local.clone().multiply(f.bones[p.bone] ?? new Matrix4()).multiply(p.m)
      box.union(unitBox(p.shape).applyMatrix4(m))
    }
  }
  if (box.isEmpty()) return null
  return { inv, min: box.min.toArray() as Vec3, max: box.max.toArray() as Vec3 }
}

function unitBox(shape: string): Box3 {
  if (shape === 'box') return new Box3(new Vector3(-0.5, -0.5, -0.5), new Vector3(0.5, 0.5, 0.5))
  if (shape === 'sphere') return new Box3(new Vector3(-1, -1, -1), new Vector3(1, 1, 1))
  if (shape === 'plane') return new Box3(new Vector3(-0.5, 0, -0.5), new Vector3(0.5, 0, 0.5))
  if (shape === 'torus') return new Box3(new Vector3(-1.12, -0.12, -1.12), new Vector3(1.12, 0.12, 1.12))
  return new Box3(new Vector3(-1, -0.5, -1), new Vector3(1, 0.5, 1))
}

interface LocalState {
  pos: Vector3
  yaw: number
  pitch: number
  roll: number
  quat?: Quaternion
  pose: string
  attached?: { node: string; socket: string }
  gait?: { clip: string; phase: number; stride: number }
  act?: { clip: string; u: number; time: number; fade: number }
  distance: number
  /** world transform frozen at the end of an attach span */
  frozen?: Matrix4
}

const FADE = 0.4

/** One scratch poser per asset for evaluation: every call poses it from scratch, so sharing is safe. */
const scratchPosers = new WeakMap<GltfAsset, GltfPoser>()
function scratch(a: GltfAsset): GltfPoser {
  let p = scratchPosers.get(a)
  if (!p) {
    p = a.poser()
    scratchPosers.set(a, p)
  }
  return p
}
const D = Math.PI / 180

/** Evaluates nodes, points and sockets, caching within itself. Make one per frame. */
export class Evaluator {
  private cache = new Map<string, NodeFrame>()
  private stack = new Set<string>()
  private paths = new Map<string, PathCurve>()

  constructor(readonly plan: Plan) {}

  node(id: string, t: number, limit?: number): NodeFrame {
    const key = `${id}|${t}|${limit ?? ''}`
    const hit = this.cache.get(key)
    if (hit) return hit
    if (this.stack.has(key)) throw new PlanError(`"${id}" depends on itself (attach / aim / follow loop)`)
    const n = this.plan.nodes.get(id)
    if (!n) throw new PlanError(`unknown actor "${id}"`)
    this.stack.add(key)
    try {
      const f = this.compute(n, t, limit ?? n.motion.length)
      this.cache.set(key, f)
      return f
    } finally {
      this.stack.delete(key)
    }
  }

  /** World frame of a node's socket ('' = the node's own origin). */
  socket(node: string, socket: string, t: number): Matrix4 {
    const f = this.node(node, t)
    if (!socket) return f.world.clone()
    const local = f.sockets[socket] ?? this.staticSocket(this.plan.nodes.get(node)!.model, socket)
    return f.world.clone().multiply(local)
  }

  private staticSocket(m: Model, socket: string): Matrix4 {
    const sk = m.sockets[socket]
    if (!sk) throw new PlanError(`${m.assetId} has no socket "${socket}"`)
    return compose(sk.at, sk.rot ? ypr(...sk.rot) : undefined)
  }

  /** A point: coordinates, an actor / socket (followed), optionally offset. ctx = kit for part names. */
  point(ref: PointRef, t: number, ctx?: string): Vector3 {
    if (Array.isArray(ref)) return new Vector3(...ref)
    const of = typeof ref === 'string' ? ref : ref.of
    const off = typeof ref === 'string' ? undefined : ref.offset
    const r = resolveSocketRef(this.plan, of, ctx)
    const p = new Vector3().setFromMatrixPosition(this.socket(r.node, r.socket, t))
    if (off) p.add(new Vector3(...off))
    return p
  }

  private path(n: PlanNode, i: number, pts: Vec3[], smooth: boolean): PathCurve {
    const k = `${n.id}#${i}`
    let p = this.paths.get(k)
    if (!p) {
      p = new PathCurve(pts, smooth)
      this.paths.set(k, p)
    }
    return p
  }

  private local(n: PlanNode, t: number, limit: number): LocalState {
    const st: LocalState = { pos: new Vector3(...n.at), yaw: n.yaw, pitch: 0, roll: 0, pose: n.pose, attached: n.parent, distance: 0 }
    for (let i = 0; i < limit; i++) {
      const seg = n.motion[i]!
      const [a, b] = seg.t
      if (t < a) continue
      const tt = Math.min(t, b)
      switch (seg.type) {
        case 'hold':
          break
        case 'path': {
          const curve = this.path(n, i, seg.points, seg.curve === 'smooth')
          const tm = pathTiming(t, seg.t, curve.length, seg.speed, seg.ease)
          const at = curve.at(tm.s)
          st.attached = undefined
          st.frozen = undefined
          st.quat = undefined
          st.pos = at.pos
          if (seg.face !== 'keep') {
            st.yaw = Math.atan2(at.tangent.x, at.tangent.z) / D
            if (seg.bank) {
              const dt = 0.05
              const y0 = curve.at(pathTiming(t - dt, seg.t, curve.length, seg.speed, seg.ease).s).tangent
              const y1 = curve.at(pathTiming(t + dt, seg.t, curve.length, seg.speed, seg.ease).s).tangent
              const rate = (Math.atan2(y1.x, y1.z) - Math.atan2(y0.x, y0.z)) / (2 * dt)
              st.roll = -seg.bank * rate
            }
          }
          st.distance = tm.s
          const g = pickGait(n.model.clips, tm.avgSpeed, seg.gait)
          st.gait = tm.moving && g?.clip.stride ? { clip: g.name, phase: tm.s / g.clip.stride, stride: g.clip.stride } : undefined
          break
        }
        case 'keys': {
          const interp = seg.interp ?? 'linear'
          const ch = (pick: (k: KeyFrame) => number[] | undefined) =>
            seg.keys.filter((k) => pick(k) !== undefined).map((k) => ({ t: k.t, v: pick(k)! }))
          const pos = ch((k) => k.at)
          if (pos.length) {
            st.pos = new Vector3(...(channel(pos, tt, interp) as Vec3))
            st.attached = undefined
            st.frozen = undefined
          }
          const yaw = ch((k) => (k.yaw === undefined ? undefined : [k.yaw]))
          const pitch = ch((k) => (k.pitch === undefined ? undefined : [k.pitch]))
          const roll = ch((k) => (k.roll === undefined ? undefined : [k.roll]))
          if (yaw.length) st.yaw = channel(yaw, tt, interp)[0]!
          if (pitch.length) st.pitch = channel(pitch, tt, interp)[0]!
          if (roll.length) st.roll = channel(roll, tt, interp)[0]!
          if (yaw.length || pitch.length || roll.length) st.quat = undefined
          const poses = seg.keys.filter((k) => k.pose && k.t <= tt)
          if (poses.length) st.pose = poses[poses.length - 1]!.pose!
          break
        }
        case 'clip': {
          const dur = Math.max(1e-6, b - a)
          const rate = seg.rate ?? 1
          if (t <= b) st.act = { clip: seg.clip, u: Math.min(1, ((t - a) / dur) * rate), time: (t - a) * rate, fade: 1 }
          else if (!seg.loop && t - b < FADE) st.act = { clip: seg.clip, u: 1, time: (b - a) * rate, fade: 1 - (t - b) / FADE }
          else st.act = undefined
          break
        }
        case 'attach': {
          const r = resolveSocketRef(this.plan, seg.to, n.kit)
          if (t <= b) {
            st.attached = r
            st.frozen = undefined
          } else {
            st.attached = undefined
            st.frozen = this.attachedWorld(n, r, b)
          }
          break
        }
        case 'ballistic': {
          const fl = this.flight(n, i)
          const s = flightState(fl, tt - a)
          st.attached = undefined
          st.frozen = undefined
          st.pos = s.pos
          st.quat = s.quat
          break
        }
        case 'follow': {
          const tf = Math.max(0, tt - (seg.lag ?? 0))
          const w = this.node(seg.target, tf).world
          const p = new Vector3()
          const q = new Quaternion()
          const sc = new Vector3()
          w.decompose(p, q, sc)
          st.pos = p.add(new Vector3(...(seg.offset ?? [0, 0, 0])).applyQuaternion(q))
          st.quat = q
          st.attached = undefined
          st.frozen = undefined
          break
        }
        case 'orbit': {
          const c = this.point(seg.center, tt, n.kit)
          const u = (tt - a) / Math.max(1e-6, b - a)
          const from = seg.from ?? 0
          const to = seg.to ?? 360
          const ang = from + (to - from) * u
          st.pos = c.clone().addScaledVector(forward(ang), seg.radius)
          st.pos.y = seg.height ?? c.y
          st.yaw = ang + (to >= from ? 90 : -90)
          st.quat = undefined
          st.attached = undefined
          st.frozen = undefined
          break
        }
      }
    }
    return st
  }

  /** World of a node riding on a socket, with a held item's grip offset. */
  private attachedWorld(n: PlanNode, r: { node: string; socket: string }, t: number): Matrix4 {
    const parent = this.node(r.node, t)
    let frame = parent.world.clone()
    if (r.socket) frame.multiply(parent.sockets[r.socket] ?? this.staticSocket(this.plan.nodes.get(r.node)!.model, r.socket))
    if (isHand(r.socket)) {
      const g = n.model.sockets.grip?.at ?? [0, 0, 0]
      const grip = parent.grip[r.socket] ?? g[1]
      frame = frame.multiply(new Matrix4().makeTranslation(-g[0], -grip, -g[2]))
    }
    return frame
  }

  private flight(n: PlanNode, i: number): Flight {
    const hit = n.flights.get(i)
    if (hit) return hit
    const seg = n.motion[i]!
    if (seg.type !== 'ballistic') throw new Error('not ballistic')
    const start = this.node(n.id, seg.t[0], i).world
    const q0 = new Quaternion()
    start.decompose(new Vector3(), q0, new Vector3())
    // the flying point: the origin, or a socket (`point: "tip"`), where it is at release
    const pointAt = seg.point ? n.model.sockets[seg.point]?.at : undefined
    if (seg.point && !pointAt) throw new PlanError(`${n.id}: ballistic point "${seg.point}" is not a socket of ${n.model.assetId}`)
    const point = pointAt ? new Vector3(...pointAt) : undefined
    const p0 = (point ?? new Vector3()).clone().applyMatrix4(start)
    const g = seg.gravity ?? G
    let v0: Vector3
    if (seg.velocity) v0 = new Vector3(...seg.velocity)
    else if (seg.hit && seg.speed) {
      const target = this.point(seg.hit, seg.t[0], n.kit)
      const v = solveLaunch(p0, target, seg.speed, g)
      if (!v) throw new PlanError(`${n.id}: cannot reach the hit point at ${seg.speed} m/s`)
      v0 = v
    } else throw new PlanError(`${n.id}: ballistic needs velocity, or hit and speed`)
    const tip = n.model.sockets.tip?.at[1] ?? n.model.bounds.max[1]
    const base = { p0, v0, q0, g, orient: seg.orient ?? 'keep', tip: seg.orient === 'along_flight' ? tip : 0, depth: seg.stick?.depth ?? 0, point }
    const contact = findContact(base, seg.t[1] - seg.t[0])
    const f: Flight = { ...base, contact, depth: seg.stick ? (seg.stick.depth ?? 0) : 0 }
    n.flights.set(i, f)
    return f
  }

  private compute(n: PlanNode, t: number, limit: number): NodeFrame {
    const st = this.local(n, t, limit)
    let world: Matrix4
    if (st.frozen) world = st.frozen
    else if (st.attached) world = this.attachedWorld(n, st.attached, t)
    else world = compose(st.pos, st.quat ?? ypr(st.yaw, st.pitch, st.roll), [n.scale, n.scale, n.scale])
    let visible = !n.visible || (t >= n.visible[0] && t <= n.visible[1])
    if (st.attached && visible) visible = this.node(st.attached.node, t).visible
    const m = n.model
    let bones: Record<string, Matrix4> = { root: new Matrix4() }
    let sockets: Record<string, Matrix4> = {}
    let grip: Record<string, number> = {}
    let gltf: GltfPoseState | undefined
    const kind = m.gltf ? gltfKind(m.gltf.entry) : null
    if (m.rig === 'person' || kind === 'humanoid') {
      const holds: { hand_l?: HandHold; hand_r?: HandHold } = {}
      for (const hand of ['hand_l', 'hand_r'] as const) {
        const refs = (n.hands[hand] ?? []).filter((h) => !h.span || (t >= h.span[0] && t <= h.span[1]))
        const h = refs[refs.length - 1]
        if (!h) continue
        const item = this.plan.nodes.get(h.item)
        if (!item) continue
        const gs = item.model.sockets[h.gripName]?.at[1] ?? 0
        let aim: Vector3 | undefined
        if (h.aim) aim = this.point(h.aim, t, h.ctx).applyMatrix4(world.clone().invert())
        holds[hand] = { style: aim ? 'aim' : item.model.holdStyle, grip: gs, length: item.model.info.length ?? 1, aim }
      }
      const pst: PersonState = { pose: st.pose, gait: st.gait, act: st.act, holds, straddle: n.straddle }
      const posed = m.gltf ? poseGltf(m, m.gltf, scratch(m.gltf), { st: pst, pose: st.pose, time: t, distance: st.distance }) : posePerson(m, pst)
      bones = posed.bones
      sockets = posed.sockets
      grip = posed.grip
      gltf = (posed as GltfPosed).gltf
    } else if (m.gltf) {
      const posed = poseGltf(m, m.gltf, scratch(m.gltf), { gait: st.gait, pose: st.pose, time: t, distance: st.distance })
      bones = posed.bones
      sockets = posed.sockets
      gltf = posed.gltf
    } else if (m.rig === 'quadruped') {
      const posed = poseQuadruped(m, { pose: st.pose, gait: st.gait, time: t })
      bones = posed.bones
      sockets = posed.sockets
    } else if (m.rig === 'car') {
      bones = poseCar(m, st.distance).bones
    } else if (m.rig === 'plane') {
      bones = posePlane(m, t).bones
    }
    if (m.info.levelY !== undefined) {
      // a part that stays level (an umbrella's canopy): undo the tilt, keep the heading
      const q = new Quaternion()
      world.decompose(new Vector3(), q, new Vector3())
      const fwd = new Vector3(0, 0, 1).applyQuaternion(q)
      const yaw = Math.abs(fwd.y) > 0.999 ? 0 : Math.atan2(fwd.x, fwd.z)
      const level = q.clone().invert().multiply(new Quaternion().setFromAxisAngle(new Vector3(0, 1, 0), yaw))
      bones.level = new Matrix4().makeTranslation(0, m.info.levelY, 0).multiply(new Matrix4().makeRotationFromQuaternion(level))
    }
    return { world, bones, sockets, grip, visible, pose: st.pose, gait: st.gait?.clip, gltf }
  }

  crowd(i: number, t: number): CrowdFrame {
    const c = this.plan.crowds[i]!
    let d = 0
    let moving = false
    if (c.march) {
      d = c.march.speed * Math.min(Math.max(t - c.march.t0, 0), c.march.t1 - c.march.t0)
      moving = t >= c.march.t0 && t < c.march.t1 && c.march.speed > 0
    } else if (c.ownSpeed > 0) {
      d = c.ownSpeed * t
      moving = true
    }
    const stride = c.gait?.clip.stride ?? 1
    const posed = c.groups.map((g) => {
      const out = []
      for (let v = 0; v < c.variants; v++) {
        const phase = d / stride + v / c.variants
        const gk = g.model.gltf ? gltfKind(g.model.gltf.entry) : null
        const gait = moving && c.gait ? { clip: c.gait.name, phase, stride } : undefined
        if (g.model.rig === 'person' || gk === 'humanoid') {
          const holds: { hand_l?: HandHold; hand_r?: HandHold } = {}
          for (const it of g.items)
            if (isHand(it.socket))
              holds[it.socket as 'hand_l' | 'hand_r'] = { style: it.model.holdStyle === 'aim' ? 'upright' : it.model.holdStyle, grip: it.model.sockets[it.gripName]?.at[1] ?? 0, length: it.model.info.length ?? 1 }
          const pst: PersonState = { pose: 'stand', gait, holds }
          // idle crowds: each variant at its own point of the idle clip
          out.push(g.model.gltf ? poseGltf(g.model, g.model.gltf, scratch(g.model.gltf), { st: pst, pose: 'stand', time: t + v * 0.37, distance: d }) : posePerson(g.model, pst))
        } else if (g.model.gltf) {
          out.push({ ...poseGltf(g.model, g.model.gltf, scratch(g.model.gltf), { gait, pose: 'stand', time: t + v * 0.37, distance: d + v * 0.37 }), grip: {} })
        } else if (g.model.rig === 'quadruped') {
          out.push({ ...poseQuadruped(g.model, { pose: 'stand', gait: moving && c.gait ? { clip: c.gait.name, phase, stride } : undefined, time: t }), grip: {} })
        } else if (g.model.rig === 'car') {
          out.push({ ...poseCar(g.model, d + v * 0.37), sockets: {}, grip: {} })
        } else {
          out.push({ bones: { root: new Matrix4() } as Record<string, Matrix4>, sockets: {}, grip: {} })
        }
      }
      return out
    })
    const members = c.members.map((mb) => {
      const dir = c.march ? c.march.dir : forward(mb.yaw)
      return compose(mb.pos.clone().addScaledVector(dir, d), ypr(mb.yaw))
    })
    return { posed, members }
  }
}

export function evaluate(plan: Plan, t: number): FrameState {
  const ev = new Evaluator(plan)
  const nodes = new Map<string, NodeFrame>()
  for (const id of plan.order) nodes.set(id, ev.node(id, t))
  const crowds = plan.crowds.map((_, i) => ev.crowd(i, t))
  const camera = evalCamera(plan.doc, t, ev)
  return { t, nodes, crowds, camera }
}

/** Scene time of frame i. */
export function frameTime(doc: Resolved, i: number): number {
  return doc.t0 + i / doc.fps
}

export { ease }
