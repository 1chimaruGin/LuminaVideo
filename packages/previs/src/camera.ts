/**
 * Camera: lens in mm on a full-frame 36 × 24 mm sensor. Landscape and square frames fit the
 * sensor's 36 mm horizontally; portrait frames fit it vertically (a phone held upright).
 */
import { Matrix4, Quaternion, Vector3 } from 'three'
import { forward } from './crowd'
import { ease, channel } from './motion'
import type { Resolved } from './resolve'
import { rng } from './rng'
import type { Evaluator } from './timeline'
import type { PointRef, Vec3 } from './types'

export const SENSOR = 36

export interface CameraFrame {
  pos: Vector3
  quat: Quaternion
  /** vertical field of view, degrees (what three.js wants) */
  fov: number
  lens: number
  near: number
}

/** Field of view (degrees) for a lens on a frame of this size. */
export function lensToFov(lens: number, width: number, height: number): { hfov: number; vfov: number } {
  const aspect = width / height
  const half = Math.atan(SENSOR / 2 / lens)
  if (aspect >= 1) {
    const h = half
    const v = Math.atan(Math.tan(h) / aspect)
    return { hfov: (2 * h * 180) / Math.PI, vfov: (2 * v * 180) / Math.PI }
  }
  const v = half
  const h = Math.atan(Math.tan(v) * aspect)
  return { hfov: (2 * h * 180) / Math.PI, vfov: (2 * v * 180) / Math.PI }
}

const UP = new Vector3(0, 1, 0)

/** Camera orientation looking from eye to target, with roll (degrees). Looking straight down or
 *  up, the top of the frame points to −Z. */
export function lookQuat(eye: Vector3, target: Vector3, roll = 0): Quaternion {
  const dir = target.clone().sub(eye)
  const up = dir.clone().normalize().cross(UP).lengthSq() < 1e-6 ? new Vector3(0, 0, -1) : UP
  const m = new Matrix4().lookAt(eye, target, up)
  const q = new Quaternion().setFromRotationMatrix(m)
  if (roll) q.multiply(new Quaternion().setFromAxisAngle(new Vector3(0, 0, 1), (-roll * Math.PI) / 180))
  return q
}

export function evalCamera(doc: Resolved, t: number, ev: Evaluator): CameraFrame {
  const cam = doc.camera
  const mv = cam.move
  const span = Math.max(1e-6, doc.t1 - doc.t0)
  const u = Math.min(1, Math.max(0, (t - doc.t0) / span))
  const pt = (p: PointRef) => ev.point(p, t)
  let lens = cam.lens ?? 35
  let eye: Vector3
  let target: Vector3
  let roll = 0
  switch (mv.type) {
    case 'static':
      eye = new Vector3(...mv.pos)
      target = pt(mv.look)
      break
    case 'pan': {
      eye = new Vector3(...mv.pos)
      const a = pt(mv.from).sub(eye).normalize()
      const b = pt(mv.to).sub(eye).normalize()
      target = eye.clone().add(a.lerp(b, ease(u, mv.ease)).normalize())
      break
    }
    case 'track': {
      const k = ease(u, mv.ease)
      const by = new Vector3(...mv.by).multiplyScalar(k)
      eye = new Vector3(...mv.pos).add(by)
      target = new Vector3(...mv.look).add(by)
      break
    }
    case 'dolly': {
      target = pt(mv.look)
      const start = new Vector3(...mv.pos)
      const f = 1 + (mv.distance - 1) * ease(u, mv.ease)
      eye = target.clone().add(start.sub(target).multiplyScalar(f))
      break
    }
    case 'orbit': {
      target = pt(mv.center)
      const a = mv.from + (mv.to - mv.from) * ease(u, mv.ease)
      eye = target.clone().addScaledVector(forward(a), mv.radius)
      eye.y = mv.height ?? target.y
      break
    }
    case 'crane': {
      eye = new Vector3(...mv.pos).add(new Vector3(0, mv.rise * ease(u, mv.ease), 0))
      target = pt(mv.look)
      break
    }
    case 'follow': {
      // the camera keeps its offset from where the actor is now, but turns with the heading the
      // actor had `lag` seconds ago, so it swings late into turns without drifting back
      const p = new Vector3().setFromMatrixPosition(ev.node(mv.target, t).world)
      const q = new Quaternion()
      ev.node(mv.target, Math.max(doc.t0, t - (mv.lag ?? 0))).world.decompose(new Vector3(), q, new Vector3())
      const fwd = new Vector3(0, 0, 1).applyQuaternion(q)
      const yawOnly = new Quaternion().setFromAxisAngle(UP, Math.atan2(fwd.x, fwd.z))
      eye = p.clone().add(new Vector3(...mv.offset).applyQuaternion(yawOnly))
      target = mv.look ? pt(mv.look) : p
      break
    }
    case 'keys': {
      const interp = mv.interp ?? 'linear'
      eye = new Vector3(...(channel(mv.keys.map((k) => ({ t: k.t, v: k.pos })), t, interp) as Vec3))
      target = new Vector3(...(channel(mv.keys.map((k) => ({ t: k.t, v: pt(k.look).toArray() })), t, interp) as Vec3))
      const lk = mv.keys.filter((k) => k.lens !== undefined)
      if (lk.length) lens = channel(lk.map((k) => ({ t: k.t, v: [k.lens!] })), t, interp)[0]!
      const rk = mv.keys.filter((k) => k.roll !== undefined)
      if (rk.length) roll = channel(rk.map((k) => ({ t: k.t, v: [k.roll!] })), t, interp)[0]!
      break
    }
  }
  let quat = lookQuat(eye, target, roll)
  if (cam.shake && (cam.shake.amount ?? 0) > 0) {
    const r = rng(doc.seed, 'shake')
    const ph = [r.range(0, 6.28), r.range(0, 6.28), r.range(0, 6.28), r.range(0, 6.28)]
    const rate = cam.shake.rate ?? 1.5
    const amt = ((cam.shake.amount ?? 0) * Math.PI) / 180
    const w = 2 * Math.PI * rate * t
    const yaw = (amt * (Math.sin(w + ph[0]!) + 0.5 * Math.sin(2.3 * w + ph[1]!))) / 1.5
    const pitch = (amt * (Math.sin(1.1 * w + ph[2]!) + 0.5 * Math.sin(2.7 * w + ph[3]!))) / 1.5
    quat = quat.multiply(new Quaternion().setFromAxisAngle(new Vector3(0, 1, 0), yaw)).multiply(new Quaternion().setFromAxisAngle(new Vector3(1, 0, 0), pitch))
  }
  const fov = lensToFov(lens, doc.width, doc.height).vfov
  const near = Math.min(0.5, Math.max(0.02, eye.distanceTo(target) / 200))
  return { pos: eye, quat, fov, lens, near }
}
