import { Matrix4, Quaternion, Vector3 } from 'three'
import { describe, expect, it } from 'vitest'
import { lensToFov } from '../src/camera'
import { inFootprint, memberRadius } from '../src/crowd'
import { findContact, flightState, PathCurve, pathTiming, pickGait, solveLaunch, timeToGround } from '../src/motion'
import { resolveShot } from '../src/resolve'
import { evaluate, Evaluator, footprint, frameTime, makePlan } from '../src/timeline'
import { cat, example, planOf } from './helpers'

const D = Math.PI / 180

function snapshot(plan: ReturnType<typeof planOf>['plan'], t: number): number[] {
  const f = evaluate(plan, t)
  const out: number[] = [...f.camera.pos.toArray(), ...f.camera.quat.toArray(), f.camera.fov]
  for (const id of plan.order) {
    const n = f.nodes.get(id)!
    out.push(...n.world.elements)
    for (const k of Object.keys(n.bones).sort()) out.push(...n.bones[k]!.elements)
  }
  for (const c of f.crowds) for (const m of c.members) out.push(...m.elements)
  return out
}

describe('determinism', () => {
  it('evaluate twice at the same time gives identical numbers', () => {
    const { plan, doc } = planOf('anawrahta_p2_s02_march.json')
    for (const i of [0, 40, 80]) expect(snapshot(plan, frameTime(doc, i))).toEqual(snapshot(plan, frameTime(doc, i)))
  })
  it('planning twice from the same file and seed lays the crowd out identically', () => {
    const a = planOf('anawrahta_p2_s02_march.json').plan
    const b = planOf('anawrahta_p2_s02_march.json').plan
    expect(a.crowds[0]!.members.map((m) => [...m.pos.toArray(), m.variant, m.group])).toEqual(b.crowds[0]!.members.map((m) => [...m.pos.toArray(), m.variant, m.group]))
    expect(snapshot(a, 2.5)).toEqual(snapshot(b, 2.5))
  })
  it('a different seed moves the crowd', () => {
    const l = example('anawrahta_p2_s02_march.json')
    const doc = resolveShot({ ...l.shot, seed: 8 })
    const other = makePlan(doc, cat())
    const base = planOf('anawrahta_p2_s02_march.json').plan
    expect(other.crowds[0]!.members[0]!.pos.toArray()).not.toEqual(base.crowds[0]!.members[0]!.pos.toArray())
  })
})

describe('ballistic', () => {
  // 24 m/s, 9.6° below horizontal, released 2.4 m above the ground
  const v = 24
  const a = 9.6 * D
  const v0 = new Vector3(v * Math.cos(a), -v * Math.sin(a), 0)
  const flight = { p0: new Vector3(0, 2.4, 0), v0, q0: new Quaternion(), g: 9.81, orient: 'keep' as const, tip: 0, depth: 0 }

  it('time to ground and range match the closed form', () => {
    const tc = findContact(flight, 3)!
    // 4.905 t² + 4.002 t − 2.4 = 0
    const closed = timeToGround(2.4, -v * Math.sin(a))
    expect(closed).toBeCloseTo((-4.0021 + Math.sqrt(4.0021 ** 2 + 4 * 4.905 * 2.4)) / (2 * 4.905), 3)
    expect(tc).toBeCloseTo(closed, 6)
    const land = flightState({ ...flight, contact: tc }, tc).pos
    expect(land.y).toBeCloseTo(0, 6)
    expect(land.x).toBeCloseTo(v * Math.cos(a) * closed, 5)
    expect(closed).toBeCloseTo(0.4018, 3)
    expect(land.x).toBeCloseTo(9.51, 2)
  })

  it('sticks: stays put after contact, pushed `depth` along its axis', () => {
    const f = { ...flight, orient: 'along_flight' as const, tip: 2.4, depth: 0.45 }
    const tc = findContact(f, 3)!
    const at = flightState({ ...f, contact: tc }, tc + 0.5)
    const later = flightState({ ...f, contact: tc }, tc + 1.5)
    expect(at.pos.toArray()).toEqual(later.pos.toArray())
    const tip = at.pos.clone().add(new Vector3(0, 2.4, 0).applyQuaternion(at.quat))
    const dir = new Vector3(0, 1, 0).applyQuaternion(at.quat)
    expect(tip.y).toBeCloseTo(0.45 * dir.y, 4)
  })

  it('hit + speed solves the low arc', () => {
    const from = new Vector3(0, 4, 0)
    const target = new Vector3(14, 0, 1)
    const vel = solveLaunch(from, target, 24)!
    expect(vel.length()).toBeCloseTo(24, 6)
    const t = Math.hypot(14, 1) / Math.hypot(vel.x, vel.z)
    const y = 4 + vel.y * t - 0.5 * 9.81 * t * t
    expect(y).toBeCloseTo(0, 6)
    expect(solveLaunch(from, new Vector3(500, 0, 0), 24)).toBeNull()
  })

})

describe('the lance scene matches the approved Blender physics', () => {
  const { plan } = planOf('anawrahta_p2_s13_throw_wide.json')
  const at = (id: string, t: number) => new Evaluator(plan).node(id, t)
  const tipAt = (t: number) => new Vector3(0, 2.4, 0).applyMatrix4(at('lance', t).world)
  const RELEASE = 1.0
  const ky = at('kyansittha', RELEASE)
  const kyPos = new Vector3().setFromMatrixPosition(ky.world)
  const left = new Vector3(1, 0, 0).transformDirection(ky.world) // a person's left is local +X
  const post = new Vector3().setFromMatrixPosition(at('post', RELEASE).world)
  const cross = (x: number) => {
    let lo = RELEASE
    let hi = 2
    for (let i = 0; i < 50; i++) {
      const m = (lo + hi) / 2
      if (tipAt(m).x < x) lo = m
      else hi = m
    }
    return hi
  }

  it('releases overhand: hand above the shoulder, blade tip about 1.57 m above the 2.4 m steps', () => {
    const hand = new Evaluator(plan).point('king.hand_r', RELEASE)
    const king = at('king', RELEASE)
    const shoulder = new Vector3(-0.24, 0.55, 0).applyMatrix4(king.bones.body!).applyMatrix4(king.world)
    expect(hand.y).toBeGreaterThan(shoulder.y + 0.2)
    expect(tipAt(RELEASE).y).toBeCloseTo(3.97, 1)
  })

  it('the blade crosses the post at 0.44 s, 0.29 m out on the outside of his left arm', () => {
    const tPost = cross(post.x)
    expect(tPost - RELEASE).toBeCloseTo(0.44, 1)
    expect(Math.abs(tPost - RELEASE - 0.44)).toBeLessThan(0.03)
    const tBody = cross(kyPos.x)
    const lateral = tipAt(tBody).clone().sub(kyPos).dot(left)
    expect(lateral).toBeGreaterThan(0) // his LEFT side
    expect(Math.abs(lateral - 0.29)).toBeLessThan(0.02)
    // the rope is cut, and the "rope cut" marker set, when the blade crosses his body plane
    const marker = plan.doc.markers.find((m) => m.label === 'rope cut')!.t
    expect(Math.abs(marker - tBody)).toBeLessThan(0.002)
    expect(plan.nodes.get('rope')!.visible![1]).toBe(marker)
    expect(plan.nodes.get('rope_cut')!.visible![0]).toBe(marker)
  })

  it('lands tip-first 3.4 m behind the post at 0.58 s and sticks at 22°, blade 0.45 m deep', () => {
    const flight = [...plan.nodes.get('lance')!.flights.values()][0]!
    const contact = flight.contact!
    expect(Math.abs(contact - 0.58)).toBeLessThan(0.03)
    const land = tipAt(RELEASE + contact - 1e-6)
    expect(land.y).toBeCloseTo(0, 3)
    expect(Math.abs(land.x - post.x - 3.4)).toBeLessThan(0.3)
    expect(Math.abs(plan.doc.markers.find((m) => m.label === 'lance lands')!.t - (RELEASE + contact))).toBeLessThan(0.002)
    const stuck = at('lance', 2.9).world
    expect(at('lance', 3.0).world.elements).toEqual(stuck.elements)
    const axis = new Vector3(0, 1, 0).transformDirection(stuck)
    const angle = (Math.asin(-axis.y) * 180) / Math.PI
    expect(Math.abs(angle - 22)).toBeLessThan(3)
    expect(-tipAt(2.9).y / -axis.y).toBeCloseTo(0.45, 3)
  })

  it('never touches his body or the post on the way', () => {
    // every part of Kyansittha and the post as a capsule (axis segment + radius)
    const capsules: { a: Vector3; b: Vector3; r: number; name: string }[] = []
    for (const id of ['kyansittha', 'post']) {
      const n = plan.nodes.get(id)!
      const f = at(id, RELEASE)
      for (const p of n.model.parts) {
        const m = f.world.clone().multiply(f.bones[p.bone] ?? new Matrix4()).multiply(p.m)
        const pos = new Vector3()
        const sc = new Vector3()
        m.decompose(pos, new Quaternion(), sc)
        if (p.shape === 'cyl' || p.shape === 'cone') {
          capsules.push({ a: new Vector3(0, -0.5, 0).applyMatrix4(m), b: new Vector3(0, 0.5, 0).applyMatrix4(m), r: Math.max(sc.x, sc.z), name: `${id}.${p.name}` })
        } else {
          const r = p.shape === 'sphere' ? Math.max(sc.x, sc.y, sc.z) : sc.length() / 2
          capsules.push({ a: pos, b: pos, r, name: `${id}.${p.name}` })
        }
      }
    }
    const segDist = (p: Vector3, a: Vector3, b: Vector3) => {
      const ab = b.clone().sub(a)
      const k = ab.lengthSq() ? Math.min(1, Math.max(0, p.clone().sub(a).dot(ab) / ab.lengthSq())) : 0
      return p.distanceTo(a.clone().addScaledVector(ab, k))
    }
    const SHAFT = 0.03 // shaft 0.025, blade 0.016 thick sideways
    let closest = Infinity
    let who = ''
    for (let t = RELEASE; t <= 2.0; t += 0.002) {
      const w = at('lance', t).world
      for (let s = 0; s <= 2.4; s += 0.04) {
        const q = new Vector3(0, s, 0).applyMatrix4(w)
        for (const c of capsules) {
          const d = segDist(q, c.a, c.b) - c.r - SHAFT
          if (d < closest) {
            closest = d
            who = c.name
          }
        }
      }
    }
    expect(closest, `closest: ${who}`).toBeGreaterThan(0)
    expect(closest).toBeLessThan(0.02) // close shave: it passes just outside his arm
  })
})

describe('paths and gaits', () => {
  it('speed sets the travel time; distance grows at that speed', () => {
    const curve = new PathCurve(
      [
        [0, 0, 0],
        [0, 0, 40],
      ],
      false,
    )
    const tm = pathTiming(1, [0, 6], curve.length, 12, 'none')
    expect(tm.s).toBeCloseTo(12, 9)
    expect(tm.travel).toBeCloseTo(40 / 12, 9)
    expect(pathTiming(5, [0, 6], curve.length, 12, 'none').moving).toBe(false)
    expect(pathTiming(5, [0, 6], curve.length, 12, 'none').s).toBeCloseTo(40, 9)
  })

  it('the car covers its curved path at 12 m/s', () => {
    const { plan } = planOf('car_city_drive.json')
    const ev = new Evaluator(plan)
    const p0 = new Vector3().setFromMatrixPosition(ev.node('car', 0).world)
    const p1 = new Vector3().setFromMatrixPosition(ev.node('car', 1).world)
    expect(p0.distanceTo(p1)).toBeCloseTo(12, 1)
  })

  it('gait is picked from speed and the clips, so feet do not slide', () => {
    const person = cat().get('person/standin')!.clips!
    const elephant = cat().get('quadruped/elephant_asian')!.clips!
    expect(pickGait(person, 1.0)?.name).toBe('walk')
    expect(pickGait(person, 3.5)?.name).toBe('run')
    expect(pickGait(person, 12)?.name).toBe('run')
    expect(pickGait(person, 1.5, 'march')?.name).toBe('march')
    expect(pickGait(person, 1.5, 'none')).toBeNull()
    expect(pickGait(elephant, 1.5)?.name).toBe('walk')
    expect(pickGait(elephant, 4)?.name).toBe('charge')
  })

  it('cycle phase advances one cycle per stride travelled', () => {
    const { plan } = planOf('anawrahta_p2_s02_march.json')
    const f0 = new Evaluator(plan).node('el0', 1)
    expect(f0.gait).toBe('walk')
    // elephant walk stride 2.0 m; el0 walks 7.59 m in 5.0625 s: legs repeat every stride travelled
    const speed = 7.59 / 5.0625
    const a = new Evaluator(plan).node('el0', 1).bones.leg_fl!.elements
    const b = new Evaluator(plan).node('el0', 1 + 2.0 / speed).bones.leg_fl!.elements
    a.forEach((x, i) => expect(b[i]! - x).toBeCloseTo(0, 5))
  })
})

describe('crowds', () => {
  it('S02: a 9-abreast column, about 200 soldiers once the elephants are cleared', () => {
    const { plan } = planOf('anawrahta_p2_s02_march.json')
    const c = plan.crowds[0]!
    // 31 ranks × 9 files = 279 slots, minus those beside the elephants
    expect(c.members.length + c.avoided).toBe(279)
    expect(c.members.length).toBeGreaterThan(190)
    expect(c.members.length).toBeLessThan(260)
    const groups = c.members.reduce((n, m) => ((n[m.group] = (n[m.group] ?? 0) + 1), n), [] as number[])
    expect(groups[0]).toBeGreaterThan(groups[1]!) // spearmen outnumber archers (18:4)
    expect(groups[2]).toBeGreaterThan(0) // some banners
    expect(new Set(c.members.map((m) => m.variant)).size).toBe(6)
  })

  it('every soldier keeps the clearance from every elephant footprint', () => {
    const { plan } = planOf('anawrahta_p2_s02_march.json')
    const c = plan.crowds[0]!
    const r = memberRadius(c.groups[0]!.model)
    for (const id of ['el0', 'el1', 'el2']) {
      const box = footprint(plan, id, 0)!
      // the footprint covers the elephant and its crew: about 5 m long
      expect(box.max[2] - box.min[2]).toBeGreaterThan(4.5)
      for (const m of c.members) expect(inFootprint(m.pos, box, 0.6 + r - 1e-6)).toBe(false)
    }
  })

  it('count caps a formation', () => {
    const { plan } = planOf('car_city_drive.json')
    expect(plan.crowds[0]!.members).toHaveLength(10)
    expect(plan.crowds[1]!.members).toHaveLength(60)
  })
})

describe('camera', () => {
  it('lens to field of view: 36 mm sensor, horizontal fit for landscape', () => {
    expect(lensToFov(38.6, 1024, 576).hfov).toBeCloseTo(50, 1)
    expect(lensToFov(18, 1920, 1080).hfov).toBeCloseTo(90, 6)
    const v = lensToFov(50, 1280, 720)
    expect(v.vfov).toBeCloseTo((2 * Math.atan(Math.tan(Math.atan(18 / 50)) / (1280 / 720))) / D, 6)
  })
  it('portrait frames fit the sensor vertically', () => {
    expect(lensToFov(18, 720, 1280).vfov).toBeCloseTo(90, 6)
    expect(lensToFov(36, 768, 1344).vfov).toBeCloseTo(2 * Math.atan(0.5) / D, 6)
  })
  it('S02 tracks by [7.59, 0, 0] over the shot', () => {
    const { plan, doc } = planOf('anawrahta_p2_s02_march.json')
    const a = evaluate(plan, doc.t0).camera.pos
    const b = evaluate(plan, doc.t1).camera.pos
    expect(b.clone().sub(a).toArray().map((x) => +x.toFixed(6))).toEqual([7.59, 0, 0])
  })
})

describe('kits and riders', () => {
  const { plan } = planOf('anawrahta_p2_s02_march.json')
  const ev = new Evaluator(plan)

  it('the shwe hti is on the king’s elephant only', () => {
    const umbrellas = [...plan.nodes.values()].filter((n) => n.model.assetId === 'prop/umbrella_shwe_hti')
    expect(umbrellas.map((n) => n.id)).toEqual(['el0.attendant.hand_l'])
    expect(plan.nodes.get('el0.rider')!.role).toBe('king')
    expect(plan.nodes.get('el1.rider')!.role).toBe('general')
    expect(plan.nodes.get('el1.attendant.hand_l')!.model.assetId).toBe('prop/spear')
    expect(plan.nodes.get('el1.rear.hand_l')!.model.assetId).toBe('prop/bow')
  })

  it('riders sit: hips just above their seat, poses from the sockets, facing the elephant’s way', () => {
    for (const [part, pose] of [
      ['mahout', 'astride'],
      ['rider', 'cross'],
      ['attendant', 'kneel_sit'],
      ['rear', 'astride'],
    ] as const) {
      const f = ev.node(`el0.${part}`, 0)
      expect(f.pose).toBe(pose)
      const root = new Vector3().setFromMatrixPosition(f.world)
      const hip = new Vector3().setFromMatrixPosition(f.world.clone().multiply(f.bones.body!))
      expect(hip.y - root.y).toBeLessThan(0.3)
      expect(root.y).toBeGreaterThan(2.5) // up on the elephant, not on the ground
      const fwd = new Vector3(0, 0, 1).applyQuaternion(new Quaternion().setFromRotationMatrix(new Matrix4().extractRotation(f.world)))
      expect(fwd.x).toBeCloseTo(1, 3) // the elephant faces +X
    }
  })

  it('a person is 1.72 m to the top of the head (plus the hair knot) and the elephant 3 m', () => {
    const m = plan.nodes.get('el0.mahout')!.model
    const p = m.bounds
    expect(p.min[1]).toBeCloseTo(0, 3) // soles on the ground
    const head = m.parts.find((x) => x.name === 'head')!
    const top = new Vector3(0, 1, 0).applyMatrix4(head.m).y + 0.85 // the body bone stands at the hip, 0.85 m
    expect(top).toBeCloseTo(1.72, 3)
    expect(p.max[1]).toBeLessThan(1.8)
    const e = plan.nodes.get('el0')!.model.bounds
    expect(e.max[1]).toBeCloseTo(3.0, 1)
  })

  it('the king’s lance is in his hand', () => {
    const lance = ev.node('el0.rider.hand_l', 0).world
    const hand = ev.socket('el0.rider', 'hand_l', 0)
    const grip = new Vector3().setFromMatrixPosition(hand)
    // the hand lies on the lance's shaft
    const butt = new Vector3().setFromMatrixPosition(lance)
    const axis = new Vector3(0, 1, 0).applyQuaternion(new Quaternion().setFromRotationMatrix(new Matrix4().extractRotation(lance)))
    const along = grip.clone().sub(butt).dot(axis)
    const off = grip.clone().sub(butt).sub(axis.multiplyScalar(along)).length()
    expect(off).toBeLessThan(1e-6)
    expect(along).toBeGreaterThan(0)
  })
})

describe('scene + shot', () => {
  it('a shot shows its window of the scene timeline', () => {
    const { doc } = planOf('anawrahta_p2_s14_cut_down.json')
    expect(doc.t0).toBe(1.25)
    expect(frameTime(doc, 0)).toBe(1.25)
    expect(doc.frames).toBe(Math.round(0.4 * 24))
    expect(doc.sceneId).toBe('anawrahta_p2_lance')
  })
  it('hide leaves an actor out', () => {
    const l = example('anawrahta_p2_s15_landing.json')
    const doc = resolveShot({ ...l.shot, hide: ['rope_cut'] }, l.scene)
    expect(makePlan(doc, cat()).nodes.has('rope_cut')).toBe(false)
  })
})
