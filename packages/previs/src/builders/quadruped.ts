/**
 * standin.quadruped — port of build_p2.py elephant() and buffalo(), plus a horse. Body presets are
 * built at their natural size, then scaled to the catalogue size. Faces +Z. Riders' sockets ride
 * on the body bone, so they bob with it.
 */
import { Matrix4, Quaternion, Vector3 } from 'three'
import { compose, PALETTE, Parts, partBounds, type Model } from '../model'
import type { Socket } from '../types'
import type { BuildCtx } from './index'

interface Preset {
  height: number
  length: number
  legTop: number
  legs: [number, number][] // [side, fwd] of each leg pivot: fl, fr, bl, br
  legR: number
  build(P: Parts, color: string, cloth: string | null): void
  sockets: Record<string, Socket>
}

const PRESETS: Record<string, Preset> = {
  elephant: {
    height: 3.0,
    length: 5.0,
    legTop: 1.4,
    legs: [
      [0.45, 0.9],
      [-0.45, 0.9],
      [0.45, -0.9],
      [-0.45, -0.9],
    ],
    legR: 0.22,
    build(P, c, cloth) {
      P.sphere('body', c, [0, 2.0, 0], [0.95, 1.0, 1.7], { bone: 'body', slot: 'skin' })
      P.sphere('head', c, [0, 2.4, 1.85], 0.62, { bone: 'body', slot: 'skin' })
      for (const x of [0.55, -0.55]) {
        const side = Math.sign(x)
        P.add('cyl', `ear${side}`, c, [x, 2.45, 1.6], [0.5, 0.08, 0.5], {
          bone: 'body',
          rot: new Quaternion().setFromAxisAngle(new Vector3(0, 0, 1), Math.PI / 2),
          slot: 'skin',
        })
        P.cone(`tusk${side}`, PALETTE.white, [x * 0.45, 1.95, 2.15], [x * 0.5, 1.6, 2.75], 0.06, { bone: 'body' })
      }
      // trunk hangs from the front of the head
      P.list.push({
        name: 'trunk',
        shape: 'cyl',
        bone: 'trunk',
        m: compose([0, -0.8, 0], undefined, [0.13, 1.6, 0.13]),
        color: c,
        slot: 'skin',
      })
      P.sphere('tail', c, [0, 1.6, -1.72], [0.05, 0.4, 0.05], { bone: 'body', slot: 'skin' })
      if (cloth) P.box('cloth', cloth, [0, 2.85, -0.15], [1.5, 0.25, 1.9], { bone: 'body', slot: 'saddle_cloth' })
    },
    sockets: {
      neck: { at: [0, 2.62, 1.3], kind: 'seat', pose: 'astride', straddle: 0.36 },
      back: { at: [0, 2.975, -0.14], kind: 'surface' },
      rump: { at: [0, 2.57, -1.4], kind: 'seat', pose: 'astride', straddle: 0.55 },
    },
  },
  horse: {
    height: 1.6,
    length: 2.4,
    legTop: 1.0,
    legs: [
      [0.17, 0.6],
      [-0.17, 0.6],
      [0.17, -0.55],
      [-0.17, -0.55],
    ],
    legR: 0.06,
    build(P, c, cloth) {
      P.sphere('body', c, [0, 1.22, 0], [0.3, 0.33, 0.8], { bone: 'body', slot: 'skin' })
      P.rod('neck', c, [0, 1.35, 0.6], [0, 1.75, 0.95], 0.13, { bone: 'body', slot: 'skin' })
      P.add('box', 'head', c, [0, 1.68, 1.15], [0.18, 0.22, 0.55], {
        bone: 'body',
        rot: new Quaternion().setFromAxisAngle(new Vector3(1, 0, 0), 0.7),
        slot: 'skin',
      })
      P.rod('tail', PALETTE.black, [0, 1.3, -0.78], [0, 0.8, -0.95], 0.05, { bone: 'body' })
      if (cloth) P.box('saddle', cloth, [0, 1.56, 0.05], [0.5, 0.08, 0.55], { bone: 'body', slot: 'saddle_cloth' })
    },
    sockets: {
      saddle: { at: [0, 1.58, 0.05], kind: 'seat', pose: 'astride', straddle: 0.3 },
      back: { at: [0, 1.55, -0.1], kind: 'surface' },
    },
  },
  buffalo: {
    height: 1.9,
    length: 3.4,
    legTop: 0.9,
    legs: [
      [0.35, 0.8],
      [-0.35, 0.8],
      [0.35, -0.8],
      [-0.35, -0.8],
    ],
    legR: 0.14,
    build(P, c, cloth) {
      P.sphere('body', c, [0, 1.15, 0], [0.7, 0.75, 1.4], { bone: 'body', slot: 'skin' })
      P.sphere('head', c, [0, 1.2, 1.5], 0.45, { bone: 'body', slot: 'skin' })
      for (const x of [1, -1]) P.cone(`horn${x}`, PALETTE.white, [x * 0.3, 1.45, 1.55], [x * 1.0, 1.75, 1.45], 0.07, { bone: 'body' })
      if (cloth) P.box('cloth', cloth, [0, 1.85, 0], [1.0, 0.1, 1.2], { bone: 'body', slot: 'saddle_cloth' })
    },
    sockets: {
      back: { at: [0, 1.9, 0], kind: 'seat', pose: 'astride', straddle: 0.5 },
      rump: { at: [0, 1.75, -0.9], kind: 'seat', pose: 'astride', straddle: 0.5 },
    },
  },
}

export function buildQuadruped(ctx: BuildCtx): Model {
  const body = String(ctx.params.body ?? 'elephant')
  const pre = PRESETS[body] ?? PRESETS.elephant!
  const size = ctx.entry.size
  const fit = size.fit ?? 'height'
  const k =
    fit === 'height' && size.height ? size.height / pre.height : fit === 'length' && size.length ? size.length / pre.length : 1
  const variant = ctx.look?.variant
  const color = variant === 'white' ? PALETTE.white : body === 'buffalo' ? '#262322' : body === 'horse' ? '#7a5034' : PALETTE.grey
  const cloth = variant === 'plain' ? null : body === 'elephant' ? PALETTE.red : body === 'horse' ? PALETTE.red : null
  const P = new Parts('body')
  pre.build(P, color, cloth)
  pre.legs.forEach((_, i) => {
    const name = ['fl', 'fr', 'bl', 'br'][i]!
    P.list.push({
      name: `leg_${name}`,
      shape: 'cyl',
      bone: `leg_${name}`,
      m: compose([0, -pre.legTop / 2, 0], undefined, [pre.legR, pre.legTop, pre.legR]),
      color,
      slot: 'skin',
    })
  })
  // scale every part to the catalogue size (the rig scales the bone pivots)
  const S = new Matrix4().makeScale(k, k, k)
  for (const p of P.list) p.m.premultiply(S)
  const sockets: Record<string, Socket> = {}
  for (const [n, sk] of Object.entries(pre.sockets)) sockets[n] = { ...sk, at: sk.at.map((v) => v * k) as Socket['at'] }
  for (const [n, sk] of Object.entries(ctx.entry.sockets ?? {})) sockets[n] = { ...sockets[n], ...sk }
  const model: Model = {
    key: '',
    assetId: ctx.entry.id,
    family: 'quadruped',
    rig: 'quadruped',
    parts: P.list,
    sockets,
    clips: ctx.entry.clips ?? {},
    poses: ctx.entry.poses ?? ['stand'],
    holdStyle: 'carry',
    info: { k, legTop: pre.legTop * k, height: pre.height * k, legs: pre.legs.length },
    bounds: { min: [0, 0, 0], max: [0, 0, 0] },
  }
  ;(model as Model & { legPivots: [number, number][] }).legPivots = pre.legs.map(([x, z]) => [x * k, z * k])
  if (body === 'elephant') model.info.trunkY = 2.23 * k
  model.info.trunkZ = (body === 'elephant' ? 2.42 : 0) * k
  model.bounds = partBounds(model.parts, poseQuadruped(model, { pose: 'stand' }).bones)
  return model
}

export interface QuadState {
  pose: string
  gait?: { clip: string; phase: number; stride: number }
  time?: number
}

const D = Math.PI / 180

export function poseQuadruped(model: Model, st: QuadState): { bones: Record<string, Matrix4>; sockets: Record<string, Matrix4> } {
  const legPivots = (model as Model & { legPivots: [number, number][] }).legPivots
  const { legTop, k } = model.info as Record<string, number>
  const bones: Record<string, Matrix4> = { root: new Matrix4() }
  let bob = 0
  let pitch = 0
  let amp = 0
  let phase = 0
  if (st.gait) {
    amp = Math.asin(Math.min(0.8, st.gait.stride / 4 / legTop!)) / D
    phase = st.gait.phase
    bob = -0.03 * k! * Math.abs(Math.sin(2 * Math.PI * phase * 2))
  }
  let lower = 0
  if (st.pose === 'rear') pitch = 18
  if (st.pose === 'kneel') lower = 0.45 * legTop!
  // the body pitches about the hind legs
  const pivotZ = legPivots[2]![1]
  const body = new Matrix4()
    .makeTranslation(0, bob - lower, pivotZ)
    .multiply(new Matrix4().makeRotationX(-pitch * D))
    .multiply(new Matrix4().makeTranslation(0, 0, -pivotZ))
  bones.body = body
  const names = ['fl', 'fr', 'bl', 'br']
  legPivots.forEach(([x, z], i) => {
    // diagonal pairs (fl+br, fr+bl) swing together
    const diag = i === 0 || i === 3 ? 0 : 0.5
    let a = amp * Math.sin(2 * Math.PI * (phase + diag))
    let fold = 0
    if (st.pose === 'kneel') fold = i < 2 ? 80 : 60
    if (st.pose === 'rear' && i < 2) a = 35
    const pivot = new Vector3(x, legTop!, z).applyMatrix4(body)
    const rot = new Matrix4().makeRotationX(-(a + fold) * D)
    bones[`leg_${names[i]}`] = new Matrix4().makeTranslation(pivot.x, pivot.y, pivot.z).multiply(rot)
  })
  const sway = st.gait ? 6 * Math.sin(2 * Math.PI * phase) : 2 * Math.sin((st.time ?? 0) * 1.3)
  const tp = new Vector3(0, model.info.trunkY ?? 0, model.info.trunkZ ?? 0).applyMatrix4(body)
  bones.trunk = new Matrix4()
    .makeTranslation(tp.x, tp.y, tp.z)
    .multiply(new Matrix4().makeRotationZ(sway * D))
    .multiply(new Matrix4().makeRotationX(-12 * D))
  const sockets: Record<string, Matrix4> = {}
  for (const [n, sk] of Object.entries(model.sockets)) {
    sockets[n] = body.clone().multiply(compose(sk.at))
  }
  return { bones, sockets }
}
