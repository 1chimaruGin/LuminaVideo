/** Motion maths: easing, paths with arc length, keyframe channels, ballistic flight. All pure. */
import { CatmullRomCurve3, Quaternion, Vector3 } from 'three'
import type { Clip, Ease, Vec3 } from './types'

export function ease(u: number, e: Ease | undefined): number {
  const x = Math.min(1, Math.max(0, u))
  switch (e) {
    case 'in':
      return x * x
    case 'out':
      return 1 - (1 - x) * (1 - x)
    case 'in_out':
      return x * x * (3 - 2 * x)
    default:
      return x
  }
}

/** A path through points with an arc-length table, so position by distance is exact enough
 *  that feet don't slide. */
export class PathCurve {
  readonly pts: Vector3[] = []
  readonly cum: number[] = []
  readonly length: number

  constructor(points: Vec3[], smooth: boolean) {
    const P = points.map((p) => new Vector3(...p))
    if (smooth && P.length > 2) {
      const c = new CatmullRomCurve3(P, false, 'centripetal')
      const n = 64 * (P.length - 1)
      for (let i = 0; i <= n; i++) this.pts.push(c.getPoint(i / n))
    } else {
      this.pts.push(...P)
    }
    let L = 0
    this.cum.push(0)
    for (let i = 1; i < this.pts.length; i++) {
      L += this.pts[i]!.distanceTo(this.pts[i - 1]!)
      this.cum.push(L)
    }
    this.length = L
  }

  /** Position and unit tangent at distance s along the path. */
  at(s: number): { pos: Vector3; tangent: Vector3 } {
    const d = Math.min(this.length, Math.max(0, s))
    let lo = 0
    let hi = this.cum.length - 1
    while (hi - lo > 1) {
      const mid = (lo + hi) >> 1
      if (this.cum[mid]! <= d) lo = mid
      else hi = mid
    }
    const a = this.pts[lo]!
    const b = this.pts[hi] ?? a
    const segL = this.cum[hi]! - this.cum[lo]!
    const f = segL > 0 ? (d - this.cum[lo]!) / segL : 0
    const tangent = b.clone().sub(a)
    if (tangent.lengthSq() < 1e-12) tangent.set(0, 0, 1)
    return { pos: a.clone().lerp(b, f), tangent: tangent.normalize() }
  }
}

/** Timing of a path segment: when the move ends and the distance covered at time t. */
export function pathTiming(
  t: number,
  span: [number, number],
  length: number,
  speed: number | undefined,
  e: Ease | undefined,
): { s: number; moving: boolean; travel: number; avgSpeed: number } {
  const travel = speed ? length / speed : Math.max(1e-6, span[1] - span[0])
  const tEnd = Math.min(span[1], span[0] + travel)
  const tt = Math.min(Math.max(t, span[0]), tEnd)
  const u = (tt - span[0]) / travel
  return { s: ease(u, e) * length, moving: t >= span[0] && t < tEnd, travel, avgSpeed: length / travel }
}

/** Pick the locomotion clip for a speed: the first clip (in catalogue order) whose speed range
 *  holds it, else the nearest range. `want` names one explicitly; 'none' turns it off. */
export function pickGait(clips: Record<string, Clip>, speed: number, want?: string): { name: string; clip: Clip } | null {
  if (want === 'none') return null
  if (want && want !== 'auto') {
    const c = clips[want]
    return c ? { name: want, clip: c } : null
  }
  const moving = Object.entries(clips).filter(([, c]) => c.loop && c.speed && c.stride)
  if (!moving.length) return null
  const inside = moving.find(([, c]) => speed >= c.speed![0] && speed <= c.speed![1])
  if (inside) return { name: inside[0], clip: inside[1] }
  let best = moving[0]!
  let gap = Infinity
  for (const m of moving) {
    const [lo, hi] = m[1].speed!
    const g = speed < lo ? lo - speed : speed - hi
    if (g < gap) {
      gap = g
      best = m
    }
  }
  return { name: best[0], clip: best[1] }
}

/** Interpolate one keyframe channel at t. Values are numbers or vectors (arrays). */
export function channel(keys: { t: number; v: number[] }[], t: number, interp: 'linear' | 'smooth' | 'step' = 'linear'): number[] {
  if (keys.length === 0) return []
  if (t <= keys[0]!.t) return keys[0]!.v.slice()
  const last = keys[keys.length - 1]!
  if (t >= last.t) return last.v.slice()
  let i = 0
  while (keys[i + 1]!.t <= t) i++
  const a = keys[i]!
  const b = keys[i + 1]!
  const h = b.t - a.t
  const u = h > 0 ? (t - a.t) / h : 1
  if (interp === 'step') return a.v.slice()
  if (interp === 'linear') return a.v.map((x, j) => x + (b.v[j]! - x) * u)
  // cubic Hermite with monotone tangents (Fritsch–Carlson): smooth through the keys, never
  // overshooting them (a plane rolling at y = 0 must not dip below the ground); the first and
  // last keys ease (zero tangent)
  const tan = (k: number, j: number): number => {
    if (k <= 0 || k >= keys.length - 1) return 0
    const p = keys[k - 1]!
    const c = keys[k]!
    const n = keys[k + 1]!
    const d0 = (c.v[j]! - p.v[j]!) / (c.t - p.t)
    const d1 = (n.v[j]! - c.v[j]!) / (n.t - c.t)
    if (d0 * d1 <= 0) return 0
    const m = (n.v[j]! - p.v[j]!) / (n.t - p.t)
    return Math.sign(m) * Math.min(Math.abs(m), 3 * Math.abs(d0), 3 * Math.abs(d1))
  }
  const u2 = u * u
  const u3 = u2 * u
  return a.v.map((x, j) => {
    const m0 = tan(i, j) * h
    const m1 = tan(i + 1, j) * h
    return (2 * u3 - 3 * u2 + 1) * x + (u3 - 2 * u2 + u) * m0 + (-2 * u3 + 3 * u2) * b.v[j]! + (u3 - u2) * m1
  })
}

export const G = 9.81

/** Launch velocity to hit `target` from `from` at `speed` (the low arc). null if out of range. */
export function solveLaunch(from: Vector3, target: Vector3, speed: number, g = G): Vector3 | null {
  const d = target.clone().sub(from)
  const flat = new Vector3(d.x, 0, d.z)
  const x = flat.length()
  const y = d.y
  if (x < 1e-6) return new Vector3(0, Math.sign(y || 1) * speed, 0)
  const v2 = speed * speed
  const disc = v2 * v2 - g * (g * x * x + 2 * y * v2)
  if (disc < 0) return null
  const theta = Math.atan((v2 - Math.sqrt(disc)) / (g * x))
  flat.normalize()
  return flat.multiplyScalar(speed * Math.cos(theta)).add(new Vector3(0, speed * Math.sin(theta), 0))
}

/** Closed form: time for a point released at height h with vertical speed vy to reach the ground. */
export function timeToGround(h: number, vy: number, g = G): number {
  return (vy + Math.sqrt(vy * vy + 2 * g * h)) / g
}

export interface Flight {
  /** where the flying point starts (world) */
  p0: Vector3
  v0: Vector3
  q0: Quaternion
  g: number
  orient: 'along_flight' | 'spin' | 'keep'
  /** distance from the origin to the tip along local +Y (the end that sticks) */
  tip: number
  /** seconds after release when the tip touches the ground, or null */
  contact: number | null
  depth: number
  /** the point (in the object's own space) that flies the parabola; the origin when absent.
   *  A javelin thrown "by the tip" lands tip-first exactly where a point mass would. */
  point?: Vector3
}

const UP = new Vector3(0, 1, 0)

export function flightState(f: Flight, tau: number): { pos: Vector3; quat: Quaternion; vel: Vector3 } {
  const t = f.contact !== null ? Math.min(tau, f.contact) : tau
  const vel = f.v0.clone().add(new Vector3(0, -f.g * t, 0))
  const pos = f.p0.clone().addScaledVector(f.v0, t).add(new Vector3(0, -0.5 * f.g * t * t, 0))
  let quat: Quaternion
  if (f.orient === 'along_flight' && vel.lengthSq() > 1e-9) quat = new Quaternion().setFromUnitVectors(UP, vel.clone().normalize())
  else if (f.orient === 'spin') quat = f.q0.clone().multiply(new Quaternion().setFromAxisAngle(new Vector3(1, 0, 0), t * 4 * Math.PI))
  else quat = f.q0.clone()
  // the object hangs off its flying point
  if (f.point) pos.sub(f.point.clone().applyQuaternion(quat))
  if (f.contact !== null && tau >= f.contact && f.depth > 0) {
    // stuck: pushed `depth` further along its own axis into the ground
    pos.addScaledVector(UP.clone().applyQuaternion(quat), f.depth)
  }
  return { pos, quat, vel }
}

/** First time (≤ maxT) the tip reaches the ground plane y = groundY. Scans in 1 ms steps, then
 *  bisects: deterministic, no closed form needed when the object turns in flight. */
export function findContact(f: Omit<Flight, 'contact'>, maxT: number, groundY = 0): number | null {
  const probe = (tau: number) => {
    const s = flightState({ ...f, contact: null, depth: 0 }, tau)
    return s.pos.y + UP.clone().applyQuaternion(s.quat).y * f.tip - groundY
  }
  if (probe(0) <= 0) return 0
  const dt = 0.001
  let prev = 0
  for (let tau = dt; tau <= maxT + 1e-9; tau += dt) {
    if (probe(tau) <= 0) {
      let lo = prev
      let hi = tau
      for (let i = 0; i < 40; i++) {
        const mid = (lo + hi) / 2
        if (probe(mid) <= 0) hi = mid
        else lo = mid
      }
      return hi
    }
    prev = tau
  }
  return null
}
