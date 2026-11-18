/**
 * Posing glTF models from the same states the stand-ins use, so a shot reads the same whether its
 * cast is a stand-in or a CC0 model.
 *
 * humanoid: a base clip (the gait clip at phase = distance / stride, or the pose's clip at scene
 * time), then procedural overrides from the stand-in's intents: pelvis height and folded legs for
 * seated poses, two-bone IK arms for holds and body clips (throw, wave, shoot_bow).
 * quadruped: gait clip by phase, else idle. vehicle: wheels turn with the distance driven.
 */
import { Box3, Matrix4, Quaternion, Vector3 } from 'three'
import { buildPerson, posePerson, twoBoneIK, type PersonState } from '../builders/person'
import { alongY, compose, type Model } from '../model'
import type { AssetEntry } from '../types'
import type { GltfAsset, GltfPoser } from './asset'

export type GltfKind = 'humanoid' | 'quadruped' | 'vehicle' | 'static'

/** Everything needed to pose a glTF model again, exactly, from scratch. */
export interface GltfPoseState {
  st?: PersonState
  gait?: { clip: string; phase: number; stride: number }
  pose: string
  time: number
  distance: number
}

export interface GltfPosed {
  bones: Record<string, Matrix4>
  sockets: Record<string, Matrix4>
  grip: Record<string, number>
  gltf: GltfPoseState
}

/** Default bone names (the Unreal / Quaternius universal humanoid). A catalogue `rig.bones`
 *  entry overrides any of them. */
export const HUMANOID_BONES: Record<string, string> = {
  hips: 'pelvis',
  upper_leg_l: 'thigh_l',
  lower_leg_l: 'calf_l',
  foot_l: 'foot_l',
  upper_leg_r: 'thigh_r',
  lower_leg_r: 'calf_r',
  foot_r: 'foot_r',
  upper_arm_l: 'upperarm_l',
  lower_arm_l: 'lowerarm_l',
  hand_l: 'hand_l',
  upper_arm_r: 'upperarm_r',
  lower_arm_r: 'lowerarm_r',
  hand_r: 'hand_r',
  head: 'Head',
}

export function gltfKind(entry: AssetEntry): GltfKind {
  const k = entry.rig?.kind
  if (k) return k as GltfKind
  if (entry.family === 'person') return 'humanoid'
  if (entry.family === 'quadruped') return 'quadruped'
  if (entry.family.startsWith('vehicle')) return 'vehicle'
  return 'static'
}

let STANDIN: Model | null = null
/** A default stand-in, used only for its intents (directions do not depend on proportions). */
function standin(): Model {
  STANDIN ??= buildPerson({
    entry: { version: 'previs-asset/1', id: 'person/_intent', family: 'person', source: { kind: 'builder', builder: 'standin.person' }, size: { height: 1.72 }, license: { name: 'own', status: 'verified' } },
    params: {},
  })
  return STANDIN
}

/** Per-asset cached measurements. */
const standHip = new WeakMap<GltfAsset, number>()
const wheelR = new WeakMap<GltfAsset, Map<string, number>>()

function bonesOf(entry: AssetEntry): Record<string, string> {
  return { ...HUMANOID_BONES, ...(entry.rig?.bones ?? {}) }
}

/** Pose `poser` to `state` and read its sockets. Pure function of (asset, state). */
export function poseGltf(model: Model, asset: GltfAsset, poser: GltfPoser, state: GltfPoseState): GltfPosed {
  const entry = asset.entry
  const kind = gltfKind(entry)
  const clips = entry.clips ?? {}
  const sockets: Record<string, Matrix4> = {}
  const grip: Record<string, number> = {}
  const src = (name: string | undefined) => (name ? clips[name]?.source : undefined)
  if (kind === 'humanoid' && state.st) {
    const st = state.st
    const B = bonesOf(entry)
    const intent = posePerson(standin(), st).intent!
    // base clip
    if (st.gait && src(st.gait.clip)) {
      const c = asset.clip(src(st.gait.clip)!)
      poser.sample(src(st.gait.clip), (((st.gait.phase % 1) + 1) % 1) * (c?.duration ?? 1))
    } else if (intent.legs) {
      poser.sample(src(intent.pose) ?? src('sit') ?? src('idle'), state.time)
    } else {
      poser.sample(src(intent.pose) ?? src('idle'), state.time)
    }
    const poseClip = !st.gait && !!src(intent.pose)
    // seated: hips to the seat height; folded legs along the stand-in's directions unless the
    // pose has its own clip (sit, drive)
    if (intent.legs) {
      if (!standHip.has(asset)) {
        const p = asset.poser()
        p.sample(src('idle'), 0)
        standHip.set(asset, (p.pos(B.upper_leg_l!).y + p.pos(B.upper_leg_r!).y) / 2)
      }
      const mid = poser.pos(B.upper_leg_l!).add(poser.pos(B.upper_leg_r!)).multiplyScalar(0.5)
      const want = new Vector3(0, intent.hip * standHip.get(asset)!, 0)
      const hips = poser.pos(B.hips!)
      poser.moveTo(B.hips!, hips.add(want.sub(mid)))
      if (!poseClip)
        (['l', 'r'] as const).forEach((side, i) => {
          poser.aim(B[`upper_leg_${side}`]!, B[`lower_leg_${side}`]!, intent.legs![i]!.thigh)
          poser.aim(B[`lower_leg_${side}`]!, B[`foot_${side}`]!, intent.legs![i]!.shin)
        })
    }
    // arms
    ;(['l', 'r'] as const).forEach((side, i) => {
      const arm = intent.arms[i]!
      const hand = `hand_${side}` as const
      const held = !!st.holds[hand]
      const ua = B[`upper_arm_${side}`]!
      const la = B[`lower_arm_${side}`]!
      const hb = B[`hand_${side}`]!
      if (held || st.act || (!arm.free && !poseClip)) {
        const S = poser.pos(ua)
        const L1 = poser.pos(la).distanceTo(S)
        const L2 = poser.pos(hb).distanceTo(poser.pos(la))
        const target = S.clone().addScaledVector(arm.dir, (L1 + L2) * arm.reach)
        const { elbow, hand: H } = twoBoneIK(S, target, L1, L2, arm.pole)
        poser.aim(ua, la, elbow.clone().sub(S))
        poser.aim(la, hb, H.clone().sub(elbow))
      }
      const wrist = poser.pos(hb)
      const fist = wrist.clone().addScaledVector(wrist.clone().sub(poser.pos(la)).normalize(), 0.07)
      const carry = arm.aim ? arm.aim.clone().sub(fist).normalize() : arm.carry
      sockets[hand] = compose(fist, alongY(carry))
      const h = st.holds[hand]
      if (h) grip[hand] = arm.slide ? Math.max(0.05, Math.min(h.grip, fist.y - 0.05)) : h.grip
    })
  } else if (kind === 'quadruped') {
    if (state.gait && src(state.gait.clip)) {
      const c = asset.clip(src(state.gait.clip)!)
      poser.sample(src(state.gait.clip), (((state.gait.phase % 1) + 1) % 1) * (c?.duration ?? 1))
    } else poser.sample(src(state.pose) ?? src('idle'), state.time)
  } else if (kind === 'vehicle') {
    poser.reset()
    const wheels = entry.rig?.wheels ?? []
    if (!wheelR.has(asset)) {
      const m = new Map<string, number>()
      for (const w of wheels) {
        const n = asset.template.getObjectByName(w)
        if (n) m.set(w, new Box3().setFromObject(n).getSize(new Vector3()).y / 2 || 0.3)
      }
      wheelR.set(asset, m)
    }
    for (const w of wheels) {
      const n = poser.node(w)
      if (!n) continue
      const r = wheelR.get(asset)!.get(w) ?? 0.3
      n.quaternion.multiply(new Quaternion().setFromAxisAngle(new Vector3(1, 0, 0), state.distance / r))
    }
    poser.update()
  } else {
    poser.reset()
    poser.update()
  }
  // catalogue sockets: on a bone if they name one, else fixed
  for (const [name, sk] of Object.entries(model.sockets)) {
    if (sockets[name]) continue
    sockets[name] = sk.bone ? poser.socketOnNode(sk.bone, sk.at) : compose(sk.at)
  }
  return { bones: { root: new Matrix4() }, sockets, grip, gltf: state }
}
