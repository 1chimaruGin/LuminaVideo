/**
 * standin.person — port of build_p2.py person(): a plain figure 1.72 m tall, faces +Z, left hand
 * on +X. Every leg is a thigh plus a shin, so seated poses fold at the knee like a real person:
 * astride (a leg down each side of a neck, back or rump), cross (cross-legged in a howdah),
 * kneel_sit (on the heels), sit / drive (on a seat, shins down), kneel, crouch, lie, tied.
 */
import { Matrix4, Quaternion, Vector3 } from 'three'
import { alongNegY, alongY, compose, PALETTE, Parts, partBounds, type HoldStyle, type Model } from '../model'
import type { BuildCtx } from './index'

export const PERSON_POSES = [
  'stand',
  'sit',
  'kneel',
  'kneel_sit',
  'cross',
  'lie',
  'astride',
  'drive',
  'crouch',
  'tied',
] as const

const SEATED = new Set(['astride', 'cross', 'kneel_sit', 'sit', 'drive'])
export function isSeated(pose: string): boolean {
  return SEATED.has(pose)
}

export function buildPerson(ctx: BuildCtx): Model {
  const p = ctx.params
  const h = typeof p.height === 'number' ? p.height : (ctx.entry.size.height ?? 1.72)
  const s = h / 1.72
  const w = p.build === 'slim' ? 0.88 : p.build === 'broad' ? 1.14 : 1
  const monk = p.monk === true
  const outfit = typeof p.outfit === 'string' ? p.outfit : monk ? PALETTE.monk : PALETTE.soldier
  const skin = PALETTE.skin
  const hw = typeof p.headwear === 'string' ? p.headwear : 'none'
  const P = new Parts('body')
  // body bone origin = the hip joint centre
  P.cyl('torso', monk ? outfit : skin, [0, 0.3 * s, 0], 0.17 * s * 1.15 * w, 0.6 * s, { rz: 0.17 * s * 0.7, slot: monk ? 'outfit' : 'skin' })
  P.cyl('paso', outfit, [0, -0.05 * s, 0], 0.18 * s * 1.18 * w, 0.2 * s, { rz: 0.18 * s * 0.72, slot: 'outfit' })
  P.sphere('head', skin, [0, 0.75 * s, 0], 0.12 * s, { slot: 'skin' })
  P.cone('nose', outfit, [0, 0.75 * s, 0.1 * s], [0, 0.75 * s, 0.17 * s], 0.035 * s)
  if (!monk && (hw === 'none' || hw === 'crown' || hw === 'headband'))
    P.sphere('knot', PALETTE.black, [0, 0.89 * s, -0.02 * s], 0.05 * s, { slot: 'hair' })
  if (hw === 'crown') {
    P.cyl('crown', PALETTE.gold, [0, 0.86 * s, 0], 0.11 * s, 0.07 * s)
    P.cone('crown_spire', PALETTE.gold, [0, 0.89 * s, 0], [0, 1.05 * s, 0], 0.07 * s)
  } else if (hw === 'headband') {
    P.cyl('headband', PALETTE.white, [0, 0.79 * s, 0], 0.123 * s, 0.035 * s)
  } else if (hw === 'helmet') {
    P.sphere('helmet', PALETTE.steel, [0, 0.8 * s, 0], [0.13 * s, 0.1 * s, 0.13 * s])
  } else if (hw === 'hat') {
    P.cyl('hat_brim', PALETTE.lightwood, [0, 0.84 * s, 0], 0.24 * s, 0.025 * s)
    P.cone('hat', PALETTE.lightwood, [0, 0.84 * s, 0], [0, 1.0 * s, 0], 0.13 * s)
  } else if (hw === 'turban') {
    P.sphere('turban', PALETTE.white, [0, 0.84 * s, 0], [0.135 * s, 0.09 * s, 0.135 * s])
  }
  const thigh = 0.43 * s
  const shin = 0.42 * s
  const arm = 0.6 * s
  for (const side of ['l', 'r']) {
    P.limb(`arm_${side}`, skin, `arm_${side}`, UPPER * s, 0.047 * s)
    P.limb(`fore_${side}`, skin, `fore_${side}`, FORE * s, 0.04 * s)
    P.list.push({ name: `hand_${side}`, shape: 'sphere', bone: `fore_${side}`, m: compose([0, -FORE * s - 0.03 * s, 0], undefined, [0.042 * s, 0.05 * s, 0.03 * s]), color: skin, slot: 'skin' })
    P.limb(`thigh_${side}`, outfit, `thigh_${side}`, thigh, 0.075 * s)
    P.limb(`shin_${side}`, outfit, `shin_${side}`, shin, 0.06 * s)
    P.list.push({
      name: `foot_${side}`,
      shape: 'box',
      bone: `shin_${side}`,
      m: compose([0, -shin + 0.03 * s, 0.05 * s], undefined, [0.09 * s, 0.06 * s, 0.22 * s]),
      color: PALETTE.black,
    })
  }
  for (const part of P.list) if (part.slot === undefined && part.color === outfit) part.slot = 'outfit'
  const model: Model = {
    key: '',
    assetId: ctx.entry.id,
    family: 'person',
    rig: 'person',
    parts: P.list,
    sockets: { ...(ctx.entry.sockets ?? {}) },
    clips: ctx.entry.clips ?? {},
    poses: ctx.entry.poses ?? [...PERSON_POSES],
    holdStyle: 'carry',
    info: { s, w, hip: 0.85 * s, thigh, shin, arm, shoulder: 0.24 * s * w, height: h },
    bounds: { min: [0, 0, 0], max: [0, 0, 0] },
  }
  model.bounds = partBounds(model.parts, posePerson(model, { pose: 'stand', holds: {} }).bones)
  return model
}

export interface HandHold {
  style: HoldStyle
  /** grip distance from the item's origin (its butt) along +Y */
  grip: number
  length: number
  /** aim point in the person's own space */
  aim?: Vector3
}

export interface PersonState {
  pose: string
  /** locomotion: clip name and cycle phase (cycles, not 0–1) */
  gait?: { clip: string; phase: number; stride: number }
  /** body clip: progress u 0–1 for one-shots, time for loops; fade 0–1 blends back to rest */
  act?: { clip: string; u: number; time: number; fade: number }
  holds: { hand_l?: HandHold; hand_r?: HandHold }
  straddle?: number
}

export interface Posed {
  bones: Record<string, Matrix4>
  /** socket frames in the model's space; for hands the frame sits at the hand, +Y along the carry */
  sockets: Record<string, Matrix4>
  /** effective grip (m from the item's origin) for what each hand holds */
  grip: Record<string, number>
  /** the pose as intents, for skeletons other than the stand-in's */
  intent?: PoseIntent
}

const D = Math.PI / 180
/** Upper arm and forearm lengths for a 1.72 m figure (shoulder to wrist 0.6 m, as build_p2.py's arm). */
export const UPPER = 0.32
export const FORE = 0.28

/** Two-bone IK: elbow and reached hand for a shoulder S, a target T, segment lengths and a pole
 *  (the way the elbow should point). Targets out of reach are clamped. */
export function twoBoneIK(S: Vector3, T: Vector3, L1: number, L2: number, pole: Vector3): { elbow: Vector3; hand: Vector3 } {
  const d = T.clone().sub(S)
  const dist = Math.min(Math.max(d.length(), Math.abs(L1 - L2) + 1e-4), L1 + L2 - 1e-5)
  const dir = d.lengthSq() > 1e-12 ? d.normalize() : new Vector3(0, -1, 0)
  const a = (L1 * L1 - L2 * L2 + dist * dist) / (2 * dist)
  const h = Math.sqrt(Math.max(0, L1 * L1 - a * a))
  const p = pole.clone().addScaledVector(dir, -pole.dot(dir))
  if (p.lengthSq() < 1e-9) p.set(dir.y, -dir.x, 0).lengthSq() < 1e-9 && p.set(0, 0, -1)
  p.normalize()
  return { elbow: S.clone().addScaledVector(dir, a).addScaledVector(p, h), hand: S.clone().addScaledVector(dir, dist) }
}

/** What an arm should do, independent of whose skeleton carries it out: the direction from the
 *  shoulder (person space), how far along the arm's length the hand is (1 = straight), where the
 *  elbow points, and how a held item is carried. `free` = let a body clip move the arm. */
export interface ArmIntent {
  dir: Vector3
  reach: number
  pole: Vector3
  carry: Vector3
  free: boolean
  /** long upright prop: its butt rests on the seat / ground (grip slides down the shaft) */
  slide: boolean
  /** carry toward this point (person space) */
  aim?: Vector3
}

export interface PoseIntent {
  pose: string
  /** hip height as a fraction of the standing hip */
  hip: number
  lean: number
  /** folded legs (seated, kneeling…): thigh and shin directions per side [l, r]; null = clip / walk */
  legs: { thigh: Vector3; shin: Vector3 }[] | null
  arms: ArmIntent[]
  throwPitch: number | null
}

/** Limb direction from a forward raise `a` (0 = hanging, 90 = forward, 180 = up) and an outward
 *  splay `b`, for side +1 (left, +X) or −1 (right). */
function armDir(a: number, b: number, side: number): Vector3 {
  return new Vector3(side * Math.sin(b * D), -Math.cos(a * D) * Math.cos(b * D), Math.sin(a * D) * Math.cos(b * D)).normalize()
}

function legDir(fwdDeg: number): Vector3 {
  return new Vector3(0, -Math.cos(fwdDeg * D), Math.sin(fwdDeg * D))
}

/** Knee and foot offsets from the hip joint for the folded poses, as [out, up, fwd] (from build_p2.py). */
function seatedLeg(pose: string, straddle: number): [Vector3, Vector3] | null {
  switch (pose) {
    case 'astride':
      return [new Vector3(straddle, -0.12, 0.22), new Vector3(straddle + 0.1, -0.55, 0.12)]
    case 'cross':
      return [new Vector3(0.3, -0.02, 0.3), new Vector3(-0.12, -0.06, 0.28)]
    case 'kneel_sit':
      return [new Vector3(0.12, -0.1, 0.42), new Vector3(0.12, -0.12, 0.02)]
    case 'sit':
    case 'drive':
      return [new Vector3(0.02, 0, 0.43), new Vector3(0.03, -0.42, 0.47)]
    case 'kneel':
      return [new Vector3(0.02, -0.43, 0.02), new Vector3(0.02, -0.45, -0.4)]
    case 'crouch':
      return [new Vector3(0.05, -0.28, 0.33), new Vector3(0.05, -0.68, 0.21)]
    default:
      return null
  }
}

const HIP: Record<string, number> = {
  stand: 0.85,
  tied: 0.85,
  lie: 0.85,
  astride: 0.12,
  cross: 0.12,
  kneel_sit: 0.22,
  sit: 0.08,
  drive: 0.08,
  kneel: 0.5,
  crouch: 0.72,
}
const LEAN: Record<string, number> = { sit: -10, drive: -14, crouch: 22 }

function smooth(x: number): number {
  const c = Math.min(1, Math.max(0, x))
  return c * c * (3 - 2 * c)
}
function lerp(a: number, b: number, t: number): number {
  return a + (b - a) * t
}

export function posePerson(model: Model, st: PersonState): Posed {
  const { s, hip, thigh, shin, arm, shoulder } = model.info as Record<string, number>
  const pose = HIP[st.pose] !== undefined ? st.pose : 'stand'
  let hipY = (HIP[pose] ?? 0.85) * s
  let lean = LEAN[pose] ?? 0
  const bones: Record<string, Matrix4> = {}
  const seated = seatedLeg(pose, st.straddle ?? 0.36)

  // ---- locomotion cycle
  let thighA = [0, 0]
  let knee = [0, 0]
  let armSwing = [0, 0]
  const g = st.gait
  if (g && !seated) {
    const run = g.clip === 'run'
    const legLen = thigh! + shin!
    const amp = Math.asin(Math.min(0.9, g.stride / 4 / legLen)) / D
    for (let i = 0; i < 2; i++) {
      const ph = 2 * Math.PI * (g.phase + i * 0.5)
      thighA[i] = amp * Math.sin(ph)
      knee[i] = (run ? 1.6 : 0.9) * amp * Math.max(0, Math.cos(ph)) + (run ? 15 : 3)
    }
    armSwing = [-0.8 * thighA[1]!, -0.8 * thighA[0]!].map((a) => a * (g.clip === 'march' ? 1.2 : 1))
    const bob = Math.abs(Math.cos(2 * Math.PI * g.phase * 2))
    hipY -= (run ? 0.05 : 0.025) * s * (1 - bob)
    if (run) lean += 10
  }

  // ---- one-shot / looping body clips
  const act = st.act
  let armA: (number | null)[] = [null, null] // forced raise per side [l, r]
  let armB: number[] = [6, 6]
  const armReach: (number | undefined)[] = [undefined, undefined]
  const armPole: (Vector3 | undefined)[] = [undefined, undefined]
  let throwPitch: number | null = null
  if (act) {
    const u = act.u
    const f = act.fade
    if (act.clip === 'throw') {
      // overhand javelin throw: wind-up with the arm back and up, the lance level over the
      // shoulder; then the swing forward over the top, accelerating (ease-in) to the release at
      // the clip's end with the hand above and in front of the shoulder (raise 155°)
      const w = u < 0.55 ? smooth(u / 0.55) : 1
      const sw = u < 0.55 ? 0 : ((u - 0.55) / 0.45) ** 2
      const aR = lerp(lerp(30, 235, w), 155, sw)
      armA[1] = lerp(30, aR, f)
      armB[1] = lerp(6, 12, f)
      armA[0] = lerp(0, lerp(70, 25, sw) * w, f)
      throwPitch = lerp(lerp(0, 6, w), -9.6, sw)
      // elbow bent in the wind-up, the arm whips straight through the release
      armReach[1] = lerp(lerp(0.97, 0.8, w), 0.98, sw)
      armPole[1] = new Vector3(-0.4, -0.6, -1)
      lean += f * lerp(lerp(0, -12, w), 14, sw)
    } else if (act.clip === 'wave') {
      // upper arm out to the side, forearm up and waving
      armA[1] = lerp(0, 125, f)
      armB[1] = lerp(6, 30 + 14 * Math.sin(act.time * 2 * Math.PI * 1.5), f)
      armReach[1] = lerp(0.97, 0.62, f)
      armPole[1] = new Vector3(-1, -0.4, 0)
    } else if (act.clip === 'shoot_bow') {
      // bow arm straight out in front; the string hand drawn back to the chin, elbow high behind
      armA[0] = lerp(20, 90, f)
      armB[0] = 0
      armReach[0] = 1
      armA[1] = lerp(0, 92, f)
      armB[1] = lerp(6, -38, f)
      armReach[1] = lerp(0.97, lerp(0.9, 0.42, smooth(u * 2.5)), f)
      armPole[1] = new Vector3(-0.8, 0.2, -1)
    }
  }

  // ---- body (torso) bone
  const root = new Matrix4()
  if (pose === 'lie') {
    root.copy(compose([0, 0.13 * s, 0.85 * s], new Quaternion().setFromAxisAngle(new Vector3(1, 0, 0), -Math.PI / 2)))
  }
  const body = root.clone().multiply(compose([0, hipY, 0], new Quaternion().setFromAxisAngle(new Vector3(1, 0, 0), lean * D)))
  bones.body = body
  bones.root = root.clone()

  // ---- legs
  for (let i = 0; i < 2; i++) {
    const side = i === 0 ? 1 : -1
    const name = i === 0 ? 'l' : 'r'
    const joint = new Vector3(side * 0.1 * s, hipY, 0)
    let tDir: Vector3
    let sDir: Vector3
    if (seated) {
      const kn = seated[0].clone().multiplyScalar(s)
      const ft = seated[1].clone().multiplyScalar(s)
      kn.x *= side
      ft.x *= side
      tDir = kn.clone().normalize()
      sDir = ft.clone().sub(kn).normalize()
    } else {
      tDir = legDir(thighA[i]!)
      sDir = legDir(thighA[i]! - knee[i]!)
      if (pose === 'tied') tDir = legDir(0)
    }
    const kneeAt = joint.clone().add(tDir.clone().multiplyScalar(thigh!))
    bones[`thigh_${name}`] = root.clone().multiply(compose(joint, alongNegY(tDir)))
    // the foot box rides on the shin: keep it pointing forward by building the shin frame from
    // a yaw-free basis
    bones[`shin_${name}`] = root.clone().multiply(compose(kneeAt, alongNegY(sDir)))
  }

  // ---- arms and what the hands hold: an intent per arm, solved by two-bone IK
  const sockets: Record<string, Matrix4> = {}
  const grip: Record<string, number> = {}
  const seatedPose = isSeated(pose) || pose === 'kneel'
  const bodyQ = new Quaternion().setFromRotationMatrix(body)
  const arms: ArmIntent[] = []
  for (let i = 0; i < 2; i++) {
    const side = i === 0 ? 1 : -1
    const name = i === 0 ? 'l' : 'r'
    const hand = `hand_${name}` as 'hand_l' | 'hand_r'
    const hold = st.holds[hand]
    // tied to a post, the arms are pulled back round it: shoulders drawn back and in
    const sh = (pose === 'tied' ? new Vector3(side * shoulder! * 0.88, 0.55 * s, -0.03 * s) : new Vector3(side * shoulder!, 0.55 * s, 0)).applyMatrix4(body)
    let a = pose === 'cross' || pose === 'kneel_sit' ? 22 : pose === 'astride' ? 30 : pose === 'tied' ? -25 : 0
    let b = pose === 'tied' ? -18 : 6
    let reach = pose === 'cross' || pose === 'kneel_sit' || pose === 'astride' ? 0.8 : 0.97
    let pole = new Vector3(side * 0.3, -0.3, -1)
    if (pose === 'drive') {
      a = 62
      b = -12
      reach = 0.82
      pole = new Vector3(side * 0.6, -1, -0.2)
    }
    let dir: Vector3 | null = null
    let carry = new Vector3(0, 1, 0)
    let free = !hold && !seated && pose !== 'tied' && pose !== 'drive'
    let style = hold?.style
    if (hold) {
      if (style === 'aim' && !hold.aim) style = 'upright'
      switch (style) {
        case 'upright':
          a = seatedPose ? 45 : 30
          b = 4
          reach = 0.82
          carry = new Vector3(0, Math.cos(4 * D), Math.sin(4 * D))
          break
        case 'bow':
          a = seatedPose ? 62 : 20
          b = 4
          reach = 0.9
          carry = seatedPose ? new Vector3(0, Math.cos(30 * D), Math.sin(30 * D)) : new Vector3(0, 1, 0)
          break
        case 'forward':
          a = 50
          b = 2
          reach = 0.82
          carry = new Vector3(0, Math.sin(25 * D), Math.cos(25 * D))
          break
        case 'carry':
          a = 55
          b = 4
          reach = 0.75
          break
        case 'aim': {
          dir = hold.aim!.clone().sub(sh).normalize()
          reach = 0.92
          break
        }
      }
    } else if (g && !seated) {
      a = armSwing[i]!
    }
    if (armA[i] !== null) {
      a = armA[i]!
      b = armB[i]!
      reach = armReach[i] ?? 0.97
      pole = armPole[i] ?? pole
      dir = null
      free = false
    }
    if (pose === 'lie' && !hold) a = 0
    const d = dir ?? armDir(a, b, side).applyQuaternion(bodyQ)
    const poleW = side === 1 ? pole.clone() : pole.clone()
    const { elbow, hand: handAt } = twoBoneIK(sh, sh.clone().addScaledVector(d, arm! * reach), UPPER * s, FORE * s, poleW.applyQuaternion(bodyQ))
    bones[`arm_${name}`] = compose(sh, alongNegY(elbow.clone().sub(sh)))
    bones[`fore_${name}`] = compose(elbow, alongNegY(handAt.clone().sub(elbow)))
    if (throwPitch !== null && i === 1) {
      carry = new Vector3(0, Math.sin(throwPitch * D), Math.cos(throwPitch * D))
    } else if (hold && style === 'aim') {
      carry = hold.aim!.clone().sub(handAt).normalize()
    }
    // the grip sits in the fist, a little past the wrist
    const fist = handAt.clone().addScaledVector(handAt.clone().sub(elbow).normalize(), 0.04 * s)
    sockets[hand] = compose(fist, alongY(carry))
    if (hold) {
      let gp = hold.grip
      // long props rest their butt on the seat or the ground: slide the grip down the shaft
      if (style === 'upright' && throwPitch === null) gp = Math.max(0.05, Math.min(hold.grip, fist.y - 0.05))
      if (throwPitch !== null && i === 1) gp = hold.grip
      grip[hand] = gp
    }
    arms.push({
      dir: d.clone(),
      reach,
      pole: poleW,
      carry: carry.clone(),
      free,
      slide: !!hold && style === 'upright' && !(throwPitch !== null && i === 1),
      aim: hold && style === 'aim' ? hold.aim!.clone() : undefined,
    })
  }
  const legs = seated
    ? [0, 1].map((i) => {
        const side = i === 0 ? 1 : -1
        const kn = seated[0].clone()
        const ft = seated[1].clone()
        kn.x *= side
        ft.x *= side
        return { thigh: kn.clone().normalize(), shin: ft.clone().sub(kn).normalize() }
      })
    : null
  const intent: PoseIntent = { pose, hip: hipY / (0.85 * s), lean, legs, arms, throwPitch }

  // ---- other sockets ride on the body
  const hipRest = hip!
  for (const [name, sk] of Object.entries(model.sockets)) {
    if (name === 'hand_l' || name === 'hand_r') continue
    const local = new Vector3(sk.at[0] * s, sk.at[1] * s - hipRest, sk.at[2] * s)
    sockets[name] = body.clone().multiply(compose(local))
  }
  return { bones, sockets, grip, intent }
}
