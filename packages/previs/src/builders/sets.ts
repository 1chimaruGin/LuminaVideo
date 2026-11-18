/** Sets (ready-made places) and product.bottle. A set is static: one model, placed at the origin. */
import { Quaternion, Vector3 } from 'three'
import { GROUND, PALETTE, Parts, partBounds, type Model } from '../model'
import { rng } from '../rng'
import type { BuildCtx } from './index'

function setModel(ctx: BuildCtx, P: Parts, sockets = ctx.entry.sockets ?? {}): Model {
  return {
    key: '',
    assetId: ctx.entry.id,
    family: ctx.entry.family,
    rig: 'none',
    parts: P.list,
    sockets: { ...sockets },
    clips: {},
    poses: [],
    holdStyle: 'carry',
    info: {},
    bounds: partBounds(P.list),
  }
}

function num(v: unknown, d: number): number {
  return typeof v === 'number' ? v : d
}

/** Road along X, the river on −Z beyond river_at. */
export function buildRiversideRoad(ctx: BuildCtx): Model {
  const p = ctx.params
  const length = num(p.length, ctx.entry.size.length ?? 200)
  const roadW = num(p.road_width, 8)
  const riverAt = num(p.river_at, 14)
  const riverW = num(p.river_width, 46)
  const P = new Parts()
  P.box('road', '#b89466', [0, 0.004, 0], [length, 0.008, roadW])
  for (const z of [roadW / 2, -roadW / 2]) P.box(`verge${z}`, '#a48456', [0, 0.006, z], [length, 0.012, 0.5])
  P.box('river', PALETTE.water, [0, 0.01, -(riverAt + riverW / 2)], [Math.max(length, 400), 0.01, riverW], { slot: 'water' })
  P.box('bank_near', '#a8875a', [0, 0.008, -riverAt + 0.6], [Math.max(length, 400), 0.016, 1.2])
  return setModel(ctx, P)
}

/** Palace on a brick platform; the steps come down toward +X from top_of_steps at the origin. */
export function buildPalaceCourtyard(ctx: BuildCtx): Model {
  const p = ctx.params
  const steps = num(p.steps_height, 2.4)
  const court = num(p.courtyard, 30)
  const P = new Parts()
  P.box('courtyard', '#b8a58a', [court / 2 - 3, 0.005, 0], [court + 6, 0.01, court])
  P.box('base', PALETTE.brick, [-3, steps / 2, 0], [6, steps, 14])
  for (let i = 0; i < 8; i++) {
    const d = 0.3 * (8 - i)
    P.box(`step${i}`, PALETTE.brick, [d / 2, (steps * (i + 0.5)) / 8, 0], [d, steps / 8, 5])
  }
  P.box('hall', PALETTE.wood, [-3.5, steps + 2, 0], [4, 4, 10])
  for (let i = 0; i < 5; i++) {
    const w = 5.5 - i * 0.9
    P.box(`roof${i}`, PALETTE.brick, [-3.5, steps + 4.2 + i * 0.9, 0], [w * 0.8, 0.35, w * 1.6])
  }
  P.cone('spire', PALETTE.gold, [-3.5, steps + 8.2, 0], [-3.5, steps + 10.2, 0], 0.4)
  // brick walls round the yard, with merlons
  const far = court - 3
  const walls: [number, number, number, number][] = [
    [0, -court / 2, far, -court / 2],
    [0, court / 2, far, court / 2],
    [far, -court / 2, far, court / 2],
  ]
  walls.forEach(([x0, z0, x1, z1], i) => {
    const L = Math.hypot(x1 - x0, z1 - z0)
    const along = new Vector3(x1 - x0, 0, z1 - z0).normalize()
    const rot = new Quaternion().setFromUnitVectors(new Vector3(1, 0, 0), along)
    P.box(`wall${i}`, PALETTE.brick, [(x0 + x1) / 2, 1.6, (z0 + z1) / 2], [L, 3.2, 1], { rot })
    const n = Math.floor(L / 1.6)
    for (let j = 0; j < n; j++) {
      const f = (j + 0.5) / n
      P.box(`wall${i}_m${j}`, PALETTE.brick, [x0 + (x1 - x0) * f, 3.5, z0 + (z1 - z0) * f], [0.7, 0.6, 1], { rot })
    }
  })
  const sockets = { ...(ctx.entry.sockets ?? {}) }
  if (sockets.top_of_steps) sockets.top_of_steps = { ...sockets.top_of_steps, at: [0, steps, 0] }
  return setModel(ctx, P, sockets)
}

const BUILDING_H: Record<string, [number, number]> = {
  shophouses: [9, 14],
  apartments: [18, 30],
  offices: [28, 60],
  mixed: [9, 45],
}

/** Road along Z: lanes of 3.4 m, raised sidewalks, buildings on both sides. */
export function buildCityStreet(ctx: BuildCtx): Model {
  const p = ctx.params
  const lanes = num(p.lanes, 2)
  const walk = num(p.sidewalk, 3)
  const length = ctx.entry.size.length ?? 300
  const kind = typeof p.buildings === 'string' ? p.buildings : 'mixed'
  const roadW = lanes * 3.4
  const P = new Parts()
  P.box('road', PALETTE.asphalt, [0, 0.005, 0], [roadW, 0.01, length])
  for (let z = -length / 2; z < length / 2; z += 6) P.box(`dash${z}`, PALETTE.white, [0, 0.012, z], [0.15, 0.004, 3])
  for (let l = 1; l < lanes; l++) {
    if (l === lanes / 2) continue
    const x = -roadW / 2 + l * 3.4
    for (let z = -length / 2; z < length / 2; z += 9) P.box(`lane${l}_${z}`, '#d8d8d8', [x, 0.012, z], [0.12, 0.004, 2])
  }
  const r = rng(hashSeed(ctx), 'city')
  const [h0, h1] = BUILDING_H[kind] ?? BUILDING_H.mixed!
  for (const side of [1, -1]) {
    const xw = side * (roadW / 2 + walk / 2)
    P.box(`sidewalk${side}`, PALETTE.concrete, [xw, 0.075, 0], [walk, 0.15, length])
    let z = -length / 2
    let i = 0
    while (z < length / 2) {
      const w = kind === 'shophouses' ? r.range(4, 6) : r.range(8, 22)
      const h = r.range(h0, h1)
      const d = r.range(10, 16)
      const x = side * (roadW / 2 + walk + d / 2)
      const shade = ['#b9ab98', '#c9bfae', '#a99a86', '#d1c6b6', '#9f9384'][i % 5]!
      P.box(`bld${side}_${i}`, shade, [x, h / 2, z + w / 2], [d, h, w - 0.3])
      z += w
      i++
    }
  }
  return setModel(ctx, P)
}

function hashSeed(ctx: BuildCtx): number {
  return ctx.seed ?? 1
}

/** A runway along Z, centred on the origin, with a few hangars. */
export function buildAirfield(ctx: BuildCtx): Model {
  const L = num(ctx.params.runway_length, 800)
  const P = new Parts()
  P.box('runway', '#55575b', [0, 0.005, 0], [30, 0.01, L])
  for (let z = -L / 2 + 10; z < L / 2 - 10; z += 30) P.box(`cl${z}`, PALETTE.white, [0, 0.012, z], [0.9, 0.004, 15])
  for (const x of [13, -13]) P.box(`edge${x}`, PALETTE.white, [x, 0.012, 0], [0.5, 0.004, L])
  for (let i = 0; i < 3; i++) {
    P.box(`hangar${i}`, '#9aa0a6', [-70, 5, -60 + i * 40], [24, 10, 30])
    P.cyl(`hangar_roof${i}`, '#868c92', [-70, 10, -60 + i * 40], 12, 30, {
      rz: 4,
      rot: new Quaternion().setFromAxisAngle(new Vector3(1, 0, 0), Math.PI / 2),
    })
  }
  P.box('tower', '#c9c3b8', [-55, 9, 70], [5, 18, 5])
  P.box('tower_cab', PALETTE.glass, [-55, 19.5, 70], [6.5, 3, 6.5])
  P.rod('sock_pole', PALETTE.steel, [22, 0, 40], [22, 6, 40], 0.06)
  P.cone('sock', '#f07a1a', [22, 6, 40], [22, 5.8, 42.5], 0.35)
  return setModel(ctx, P)
}

/** A studio: floor and backdrop in one colour, optional pedestal at the origin (top at 0.9 m). */
export function buildCyclorama(ctx: BuildCtx): Model {
  const color = typeof ctx.params.color === 'string' ? ctx.params.color : '#e8e4dc'
  const W = ctx.entry.size.width ?? 8
  const P = new Parts()
  P.box('floor', color, [0, -0.005, 0], [W, 0.01, W], { slot: 'backdrop' })
  P.box('backdrop', color, [0, 3, -W / 2], [W, 6, 0.1], { slot: 'backdrop' })
  const ped = ctx.params.pedestal
  if (ped === 'round') P.cyl('pedestal', '#f4f1ea', [0, 0.45, 0], 0.3, 0.9)
  else if (ped === 'square') P.box('pedestal', '#f4f1ea', [0, 0.45, 0], [0.6, 0.9, 0.6])
  return setModel(ctx, P)
}

/** product.bottle: body, shoulder, neck, cap, label band, at the advertiser's real size. */
export function buildBottle(ctx: BuildCtx): Model {
  const p = ctx.params
  const H = num(p.height, ctx.entry.size.height ?? 0.25)
  const D = num(p.diameter, H * 0.28)
  const shape = typeof p.shape === 'string' ? p.shape : 'round'
  const cap = typeof p.cap === 'string' ? p.cap : 'screw'
  const r = D / 2
  const glass = '#3f7a5a'
  const P = new Parts()
  const bodyH = H * 0.62
  if (shape === 'square') {
    P.box('body', glass, [0, bodyH / 2, 0], [D, bodyH, D], { slot: 'glass' })
    P.box('label', PALETTE.white, [0, bodyH * 0.5, 0], [D * 1.02, bodyH * 0.5, D * 1.02], { slot: 'label' })
  } else if (shape === 'flask') {
    P.cyl('body', glass, [0, bodyH / 2, 0], r, bodyH, { rz: r * 0.45, slot: 'glass' })
    P.cyl('label', PALETTE.white, [0, bodyH * 0.5, 0], r * 1.02, bodyH * 0.5, { rz: r * 0.47, slot: 'label' })
  } else {
    P.cyl('body', glass, [0, bodyH / 2, 0], r, bodyH, { slot: 'glass' })
    P.cyl('label', PALETTE.white, [0, bodyH * 0.5, 0], r * 1.02, bodyH * 0.5, { slot: 'label' })
  }
  P.sphere('shoulder', glass, [0, bodyH, 0], [r, H * 0.1, shape === 'flask' ? r * 0.45 : r], { slot: 'glass' })
  P.cyl('neck', glass, [0, bodyH + H * 0.15, 0], r * 0.36, H * 0.24, { slot: 'glass' })
  const top = bodyH + H * 0.27
  if (cap === 'screw') P.cyl('cap', '#20242a', [0, top + H * 0.04, 0], r * 0.42, H * 0.08, { slot: 'cap' })
  else if (cap === 'cork') P.cyl('cap', '#b08a5a', [0, top + H * 0.04, 0], r * 0.33, H * 0.08, { slot: 'cap' })
  else if (cap === 'pump') {
    P.cyl('cap', '#20242a', [0, top + H * 0.03, 0], r * 0.42, H * 0.06, { slot: 'cap' })
    P.cyl('pump', '#20242a', [0, top + H * 0.1, 0], r * 0.12, H * 0.1, { slot: 'cap' })
    P.box('nozzle', '#20242a', [0, top + H * 0.15, r * 0.25], [r * 0.2, r * 0.2, r * 0.6], { slot: 'cap' })
  }
  return {
    key: '',
    assetId: ctx.entry.id,
    family: ctx.entry.family,
    rig: 'none',
    parts: P.list,
    sockets: { ...(ctx.entry.sockets ?? {}) },
    clips: {},
    poses: [],
    holdStyle: 'carry',
    info: { height: H },
    bounds: partBounds(P.list),
  }
}

export { GROUND }
