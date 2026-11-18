/** glTF models: loading, fit, facing, sockets on bones, sha256 and licence gates, deterministic
 *  skinned animation, gait without foot sliding. Uses the local model cache (packages/previs/
 *  assets/, see assets.manifest.json); skipped where the cache is absent (CI). */
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { Matrix4, Vector3 } from 'three'
import { beforeAll, describe, expect, it } from 'vitest'
import { Catalogue, LicenseError } from '../src/catalogue'
import { GltfAsset, Sha256Error } from '../src/gltf/asset'
import { loadGltfAssets, referencedAssets, sha256, sha256Hex, type AssetResolver } from '../src/gltf/load'
import { poseGltf } from '../src/gltf/pose'
import { cacheResolver } from '../src/node/assets'
import { PACKAGE_DIR } from '../src/node/load'
import { resolveShot } from '../src/resolve'
import { Evaluator, evaluate, makePlan } from '../src/timeline'
import type { ShotFile } from '../src/types'
import { clone, entries, example } from './helpers'

const CACHE = ['assets/person/ual1_standard.glb', 'assets/person/base_male_quaternius.glb', 'assets/quadruped/horse_quaternius.glb', 'assets/vehicle_land/sedan_kenney.glb']
const haveCache = CACHE.every((f) => existsSync(join(PACKAGE_DIR, f)))

describe('sha256', () => {
  it('the pure-JS fallback matches the standard', async () => {
    const enc = new TextEncoder()
    const hex = (b: Uint8Array) => [...b].map((x) => x.toString(16).padStart(2, '0')).join('')
    expect(hex(sha256(enc.encode('')))).toBe('e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855')
    expect(hex(sha256(enc.encode('abc')))).toBe('ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad')
    const big = new Uint8Array(1000).map((_, i) => i * 7)
    expect(hex(sha256(big))).toBe(await sha256Hex(big.buffer))
  })
})

describe.skipIf(!haveCache)('glTF models (local cache)', () => {
  const resolve = cacheResolver()
  let cat: Catalogue

  beforeAll(async () => {
    cat = new Catalogue(entries)
    await loadGltfAssets(cat, ['person/mannequin_cc0', 'person/base_male_cc0', 'quadruped/horse_cc0', 'vehicle_land/car_sedan_cc0'], resolve, { textures: false })
  }, 60_000)

  it('fits the catalogue size, origin at the feet, centred', () => {
    for (const [id, axis, size] of [
      ['person/mannequin_cc0', 'y', 1.72],
      ['person/base_male_cc0', 'y', 1.72],
      ['quadruped/horse_cc0', 'y', 2.3],
      ['vehicle_land/car_sedan_cc0', 'z', 4.6],
    ] as const) {
      const b = cat.gltf.get(id)!.bounds
      expect(b.min.y, id).toBeCloseTo(0, 3)
      expect(b.max[axis] - b.min[axis], id).toBeCloseTo(size, 2)
      expect((b.min.x + b.max.x) / 2, id).toBeCloseTo(0, 3)
    }
    const car = cat.gltf.get('vehicle_land/car_sedan_cc0')!.bounds
    expect(car.max.x - car.min.x).toBeCloseTo(1.8, 2) // fit box: every axis to the real sedan
    expect(car.max.y - car.min.y).toBeCloseTo(1.45, 2)
  })

  it('faces +Z with its left on +X', () => {
    const p = cat.gltf.get('person/base_male_cc0')!.poser()
    p.sample('Idle_Loop', 0)
    expect(p.pos('ball_l').z).toBeGreaterThan(p.pos('foot_l').z) // toes point +Z
    expect(p.pos('upperarm_l').x).toBeGreaterThan(0.1) // left arm on +X
    const h = cat.gltf.get('quadruped/horse_cc0')!.poser()
    h.sample('Idle', 0)
    expect(h.pos('Head').z).toBeGreaterThan(h.pos('Tail1').z + 1.5)
  })

  it('a socket on a bone rides with it: the saddle bobs with the walk', () => {
    const asset = cat.gltf.get('quadruped/horse_cc0')!
    const model = cat.model('quadruped/horse_cc0')
    const p = asset.poser()
    p.reset()
    p.update()
    const at = model.sockets.saddle!.at
    const rest = new Vector3().setFromMatrixPosition(p.socketOnNode('Torso2', at))
    expect(rest.toArray().map((v) => +v.toFixed(5))).toEqual(at)
    const ys: number[] = []
    for (let i = 0; i < 12; i++) {
      const g = poseGltf(model, asset, p, { gait: { clip: 'walk', phase: i / 12, stride: 1.373 }, pose: 'stand', time: 0, distance: 0 })
      ys.push(new Vector3().setFromMatrixPosition(g.sockets.saddle!).y)
    }
    expect(Math.max(...ys) - Math.min(...ys)).toBeGreaterThan(0.005)
  })

  it('refuses a file whose sha256 does not match the catalogue', async () => {
    const tampered: AssetResolver = async (file) => {
      const b = new Uint8Array(await resolve(file))
      b[b.length - 1] ^= 0xff
      return b.buffer
    }
    const c = new Catalogue(entries)
    await expect(loadGltfAssets(c, ['quadruped/horse_cc0'], tampered, { textures: false })).rejects.toThrow(Sha256Error)
    expect(c.gltf.has('quadruped/horse_cc0')).toBe(false)
  })

  it('refuses a model whose licence is pending, unless the dev flag is set', async () => {
    const list = entries.map((e) => (e.id === 'quadruped/horse_cc0' ? { ...clone(e), license: { ...e.license, status: 'pending' as const } } : e))
    await expect(loadGltfAssets(new Catalogue(list), ['quadruped/horse_cc0'], resolve, { textures: false })).rejects.toThrow(LicenseError)
    const dev = new Catalogue(list, { allowPending: true })
    await loadGltfAssets(dev, ['quadruped/horse_cc0'], resolve, { textures: false })
    expect(dev.gltf.has('quadruped/horse_cc0')).toBe(true)
  })

  it('skinned animation is deterministic: same state, same baked vertices', () => {
    const asset = cat.gltf.get('person/base_male_cc0')!
    const model = cat.model('person/base_male_cc0')
    const a = asset.poser()
    const b = asset.poser()
    const bake = (p: ReturnType<GltfAsset['poser']>) => {
      const n = asset.meshes[2]!.geometry.attributes.position!.count
      const pos = new Float32Array(n * 3)
      p.bake(2, pos, new Float32Array(n * 3))
      return pos
    }
    const st = { st: { pose: 'stand', gait: { clip: 'walk', phase: 0.37, stride: 1.223 }, holds: {} }, pose: 'stand', time: 3.1, distance: 0 }
    poseGltf(model, asset, a, st)
    const first = bake(a)
    // pose `b` elsewhere first: no state may leak between poses
    poseGltf(model, asset, b, { ...st, st: { ...st.st, pose: 'astride', gait: undefined } })
    poseGltf(model, asset, b, st)
    expect(bake(b)).toEqual(first)
    poseGltf(model, asset, a, st)
    expect(bake(a)).toEqual(first)
  })

  it('a whole shot with rigged models evaluates identically twice', () => {
    const l = example('horse_ride.json')
    const plan = makePlan(resolveShot(l.shot), cat)
    const snap = (t: number) => {
      const f = evaluate(plan, t)
      return [...f.nodes.values()].flatMap((n) => [...n.world.elements, ...Object.values(n.sockets).flatMap((m) => m.elements)])
    }
    for (const t of [0.5, 3.4, 6.2]) expect(snap(t)).toEqual(snap(t))
  })

  /** Planted feet must not slide: during ground contact a foot's world speed stays near zero. */
  function footSlip(shot: ShotFile, actor: string, feet: string[], from: number, to: number): { speed: number; slip: number } {
    const plan = makePlan(resolveShot(shot), cat)
    const n = plan.nodes.get(actor)!
    const asset = n.model.gltf!
    const p = asset.poser()
    const dt = 1 / 120
    const track = feet.map(() => [] as Vector3[])
    const body: Vector3[] = []
    for (let t = from; t <= to; t += dt) {
      const f = new Evaluator(plan).node(actor, t)
      poseGltf(n.model, asset, p, f.gltf!)
      feet.forEach((ft, k) => track[k]!.push(p.pos(ft).applyMatrix4(f.world)))
      body.push(new Vector3().setFromMatrixPosition(f.world))
    }
    const speed = body[0]!.distanceTo(body[body.length - 1]!) / (to - from)
    const slips: number[] = []
    for (const tr of track) {
      const minY = Math.min(...tr.map((v) => v.y))
      for (let i = 1; i < tr.length; i++)
        if (tr[i]!.y < minY + 0.015 && tr[i - 1]!.y < minY + 0.015) slips.push(Math.hypot(tr[i]!.x - tr[i - 1]!.x, tr[i]!.z - tr[i - 1]!.z) / dt)
    }
    slips.sort((a, b) => a - b)
    return { speed, slip: slips[Math.floor(slips.length / 2)]! }
  }

  it('gait: stride and speed keep planted feet still (person walking at 1.2 m/s)', () => {
    const shot: ShotFile = {
      version: 'previs/1',
      id: 'walk',
      duration: 4,
      fps: 24,
      cast: { man: 'person/mannequin_cc0' },
      actors: [{ id: 'm', role: 'man', at: [0, 0, 0], motion: [{ type: 'path', t: [0, 4], points: [[0, 0, 0], [0, 0, 4.8]], gait: 'walk' }] }],
      camera: { move: { type: 'static', pos: [5, 1.6, 2], look: [0, 1, 2] } },
    }
    const r = footSlip(shot, 'm', ['ball_l', 'ball_r'], 0.5, 3.5)
    expect(r.speed).toBeCloseTo(1.2, 1)
    expect(r.slip).toBeLessThan(0.15 * r.speed)
  })

  it('gait: the horse walks, then gallops; its strides are the ones that keep hooves still', () => {
    const l = example('horse_ride.json')
    const walk = footSlip(l.shot, 'horse', ['FF.L', 'FFB.L', 'FF.R', 'FFB.R'], 0.4, 2.8)
    expect(walk.speed).toBeCloseTo(1.5, 1)
    // the authored clip never plants its hooves perfectly; what drift is left is the clip's own
    expect(walk.slip).toBeLessThan(0.25 * walk.speed)
    const f = new Evaluator(makePlan(resolveShot(l.shot), cat)).node('horse', 5)
    expect(f.gait).toBe('gallop')
    const gallop = footSlip(l.shot, 'horse', ['FF.L', 'FFB.L', 'FF.R', 'FFB.R'], 4.2, 6.8)
    expect(gallop.speed).toBeCloseTo(10, 0)
    expect(gallop.slip).toBeLessThan(0.25 * gallop.speed)
    // and the catalogue stride beats a stride 15 % off either way
    const asset = cat.gltf.get('quadruped/horse_cc0')!
    const model = cat.model('quadruped/horse_cc0')
    const p = asset.poser()
    const slipAt = (clip: string, v: number, stride: number) => {
      const dt = 1 / 240
      const feet = ['FF.L', 'FFB.L', 'FF.R', 'FFB.R']
      const tr = feet.map(() => [] as Vector3[])
      for (let t = 0; t < 3; t += dt) {
        const d = v * t
        poseGltf(model, asset, p, { gait: { clip, phase: d / stride, stride }, pose: 'stand', time: t, distance: d })
        feet.forEach((ft, k) => tr[k]!.push(p.pos(ft).add(new Vector3(0, 0, d))))
      }
      const sl: number[] = []
      for (const T of tr) {
        const m = Math.min(...T.map((x) => x.y))
        for (let i = 1; i < T.length; i++) if (T[i]!.y < m + 0.015 && T[i - 1]!.y < m + 0.015) sl.push(Math.abs(T[i]!.z - T[i - 1]!.z) / dt)
      }
      sl.sort((a, b) => a - b)
      return sl[Math.floor(sl.length / 2)]!
    }
    for (const [clip, v] of [
      ['walk', 1.5],
      ['gallop', 10],
    ] as const) {
      const stride = model.clips[clip]!.stride!
      const best = slipAt(clip, v, stride)
      expect(best).toBeLessThan(slipAt(clip, v, stride * 0.85))
      expect(best).toBeLessThan(slipAt(clip, v, stride * 1.15))
    }
  })

  it('riders sit on rigged models: hips just above the saddle, legs astride', () => {
    const l = example('horse_ride.json')
    const plan = makePlan(resolveShot(l.shot), cat)
    const ev = new Evaluator(plan)
    const rider = plan.nodes.get('rider')!
    const f = ev.node('rider', 1)
    expect(f.pose).toBe('astride')
    const p = rider.model.gltf!.poser()
    poseGltf(rider.model, rider.model.gltf!, p, f.gltf!)
    const seat = new Vector3().setFromMatrixPosition(f.world)
    const hips = p.pos('pelvis').applyMatrix4(f.world)
    expect(hips.y - seat.y).toBeGreaterThan(0)
    expect(hips.y - seat.y).toBeLessThan(0.3)
    const kl = p.pos('calf_l').applyMatrix4(f.world)
    const kr = p.pos('calf_r').applyMatrix4(f.world)
    expect(kl.distanceTo(kr)).toBeGreaterThan(0.5) // a knee down each side of the horse
  })

  it('a CC0 crowd plans the same 239 soldiers and holds spears in its hands', () => {
    const l = example('anawrahta_p2_s02_march.json')
    const shot = { ...l.shot, cast: { ...l.shot.cast, ...Object.fromEntries(['soldier', 'archer', 'bannerman', 'mahout', 'guard', 'general', 'king'].map((r) => [r, 'person/base_male_cc0'])) } }
    expect(referencedAssets(cat, shot)).toContain('person/base_male_cc0')
    const plan = makePlan(resolveShot(shot), cat)
    expect(plan.crowds[0]!.members.length).toBe(239)
    const f = evaluate(plan, 1)
    const g = f.crowds[0]!.posed[0]![0]!
    const hand = new Vector3().setFromMatrixPosition(g.sockets.hand_l!)
    expect(hand.y).toBeGreaterThan(0.6)
    expect(hand.y).toBeLessThan(1.3)
    expect(new Matrix4().copy(g.sockets.hand_l!).elements[5]).toBeGreaterThan(0.9) // the spear stands up
  })
})
