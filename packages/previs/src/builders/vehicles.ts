/** standin.car and standin.plane: boxes and cylinders at real size, faces +Z. */
import { Matrix4, Quaternion, Vector3 } from 'three'
import { compose, PALETTE, Parts, partBounds, type Model } from '../model'
import type { BuildCtx } from './index'

const AXIS_X = new Quaternion().setFromAxisAngle(new Vector3(0, 0, 1), Math.PI / 2)
const AXIS_Z = new Quaternion().setFromAxisAngle(new Vector3(1, 0, 0), Math.PI / 2)

const CAR_BODY: Record<string, { cabin: [number, number]; roof: number; lower: number }> = {
  sedan: { cabin: [-1.3, 0.75], roof: 1.45, lower: 0.92 },
  taxi: { cabin: [-1.3, 0.75], roof: 1.45, lower: 0.92 },
  hatchback: { cabin: [-1.75, 0.7], roof: 1.48, lower: 0.92 },
  suv: { cabin: [-1.9, 0.8], roof: 1.75, lower: 1.05 },
}

export function buildCar(ctx: BuildCtx): Model {
  const L = ctx.entry.size.length ?? 4.6
  const W = ctx.entry.size.width ?? 1.8
  const kind = String(ctx.look?.variant ?? ctx.params.body ?? 'sedan')
  const b = CAR_BODY[kind] ?? CAR_BODY.sedan!
  const k = L / 4.6
  const paint = kind === 'taxi' ? '#e8b923' : PALETTE.paint
  const P = new Parts()
  const low = 0.24 * k
  P.box('body', paint, [0, (low + b.lower * k) / 2, 0], [W, b.lower * k - low, L], { slot: 'paint' })
  const [c0, c1] = [b.cabin[0] * k, b.cabin[1] * k]
  const cz = (c0 + c1) / 2
  const roofY = (ctx.entry.size.height ?? b.roof) * (b.roof / 1.45)
  P.box('roof', paint, [0, roofY - 0.04, cz], [W * 0.86, 0.08, c1 - c0 - 0.3], { slot: 'paint' })
  P.box('glass', PALETTE.glass, [0, (b.lower * k + roofY - 0.08) / 2, cz], [W * 0.84, roofY - 0.08 - b.lower * k, c1 - c0], {
    slot: 'glass',
    alpha: 0.32,
  })
  for (const x of [1, -1])
    for (const z of [c0 + 0.08, c1 - 0.08]) P.box(`pillar_${x}_${z.toFixed(1)}`, paint, [(x * W * 0.42), (b.lower * k + roofY) / 2, z], [0.07, roofY - b.lower * k, 0.1], { slot: 'paint' })
  for (const x of [1, -1]) {
    P.box(`light_f${x}`, PALETTE.white, [x * W * 0.36, 0.72 * k, L / 2], [0.3, 0.1, 0.03])
    P.box(`light_b${x}`, PALETTE.red, [x * W * 0.38, 0.75 * k, -L / 2], [0.25, 0.1, 0.03])
  }
  P.torus('wheel_steer', PALETTE.black, [0.37 * k, 0.95 * k, 0.32 * k], 0.19, 0.19, 0.35, {
    rot: new Quaternion().setFromAxisAngle(new Vector3(1, 0, 0), Math.PI / 2 - 0.4),
  })
  const sockets = ctx.entry.sockets ?? {}
  const wheels: Record<string, [number, number, number]> = {}
  for (const name of ['wheel_fl', 'wheel_fr', 'wheel_rl', 'wheel_rr']) {
    const at = sockets[name]?.at ?? [name.endsWith('l') ? 0.78 : -0.78, 0.32, name.includes('f') ? 1.4 : -1.35]
    wheels[name] = at
    P.list.push({ name, shape: 'cyl', bone: name, m: compose([0, 0, 0], AXIS_X, [0.32 * k, 0.22, 0.32 * k]), color: PALETTE.tyre })
    P.list.push({ name: `${name}_hub`, shape: 'cyl', bone: name, m: compose([0, 0, 0], AXIS_X, [0.17 * k, 0.24, 0.17 * k]), color: PALETTE.steel })
  }
  const model: Model = {
    key: '',
    assetId: ctx.entry.id,
    family: ctx.entry.family,
    rig: 'car',
    parts: P.list,
    sockets: { ...sockets },
    clips: ctx.entry.clips ?? {},
    poses: [],
    holdStyle: 'carry',
    info: { wheelR: 0.32 * k },
    bounds: { min: [0, 0, 0], max: [0, 0, 0] },
  }
  ;(model as Model & { pivots: Record<string, [number, number, number]> }).pivots = wheels
  model.bounds = partBounds(model.parts, poseCar(model, 0).bones)
  return model
}

/** Wheels turn with the distance driven: angle = distance / radius. */
export function poseCar(model: Model, distance: number): { bones: Record<string, Matrix4> } {
  const pivots = (model as Model & { pivots: Record<string, [number, number, number]> }).pivots
  const bones: Record<string, Matrix4> = { root: new Matrix4() }
  const a = distance / (model.info.wheelR ?? 0.32)
  for (const [name, at] of Object.entries(pivots)) bones[name] = new Matrix4().makeTranslation(at[0], at[1], at[2]).multiply(new Matrix4().makeRotationX(a))
  return { bones }
}

/** A high-wing light propeller plane. */
export function buildPlane(ctx: BuildCtx): Model {
  const L = ctx.entry.size.length ?? 8.3
  const span = ctx.entry.size.width ?? 11
  const H = ctx.entry.size.height ?? 2.7
  const k = L / 8.3
  const paint = '#e9e6df'
  const P = new Parts()
  const fy = 1.3 * k
  P.add('cyl', 'fuselage', paint, [0, fy, 1.05 * k], [0.62 * k, 4.5 * k, 0.62 * k], { rot: AXIS_Z, slot: 'paint' })
  P.cone('tail', paint, [0, fy, -1.2 * k], [0, fy + 0.35 * k, -4.1 * k], 0.62 * k, { rz: 0.62 * k, slot: 'paint' })
  P.cone('nose', paint, [0, fy, 3.3 * k], [0, fy, 3.95 * k], 0.5 * k, { slot: 'paint' })
  P.box('cabin', PALETTE.glass, [0, fy + 0.45 * k, 0.55 * k], [1.1 * k, 0.6 * k, 1.6 * k], { alpha: 0.3, slot: 'glass' })
  P.box('wing', paint, [0, fy + 0.78 * k, 0.45 * k], [span, 0.12 * k, 1.5 * k], { slot: 'paint' })
  for (const x of [1, -1]) P.rod(`strut${x}`, PALETTE.steel, [x * 0.55 * k, fy - 0.3 * k, 0.45 * k], [x * 2.6 * k, fy + 0.72 * k, 0.45 * k], 0.03 * k)
  P.box('stab', paint, [0, fy + 0.3 * k, -3.75 * k], [3.4 * k, 0.08 * k, 0.9 * k], { slot: 'paint' })
  P.box('fin', paint, [0, (fy + H) / 2, -3.7 * k], [0.08 * k, H - fy, 1.1 * k], { slot: 'paint' })
  for (const [x, z] of [
    [1.2, -0.2],
    [-1.2, -0.2],
    [0, 3.0],
  ] as [number, number][]) {
    P.rod(`gear_${x}_${z}`, PALETTE.steel, [x * 0.5 * k, fy - 0.5 * k, z * k], [x * k, 0.3 * k, z * k], 0.035 * k)
    P.add('cyl', `tyre_${x}_${z}`, PALETTE.tyre, [x * k, 0.3 * k, z * k], [0.3 * k, 0.15, 0.3 * k], { rot: AXIS_X })
  }
  P.list.push({ name: 'spinner', shape: 'cone', bone: 'prop', m: compose([0, 0, 0.12], AXIS_Z, [0.16, 0.25, 0.16]), color: PALETTE.steel })
  P.list.push({ name: 'blades', shape: 'box', bone: 'prop', m: compose([0, 0, 0], undefined, [0.14, 1.85 * k, 0.04]), color: PALETTE.black })
  const model: Model = {
    key: '',
    assetId: ctx.entry.id,
    family: ctx.entry.family,
    rig: 'plane',
    parts: P.list,
    sockets: { ...(ctx.entry.sockets ?? {}) },
    clips: ctx.entry.clips ?? {},
    poses: [],
    holdStyle: 'carry',
    info: { propY: fy, propZ: 4.0 * k },
    bounds: { min: [0, 0, 0], max: [0, 0, 0] },
  }
  model.bounds = partBounds(model.parts, posePlane(model, 0).bones)
  return model
}

/** The propeller spins with time (about 40 rev/s at the 16–24 fps we render: it reads as a blur of positions). */
export function posePlane(model: Model, time: number): { bones: Record<string, Matrix4> } {
  const spin = time * 2 * Math.PI * 7.3
  return {
    bones: {
      root: new Matrix4(),
      prop: new Matrix4().makeTranslation(0, model.info.propY ?? 1.3, model.info.propZ ?? 4).multiply(new Matrix4().makeRotationZ(spin)),
    },
  }
}
