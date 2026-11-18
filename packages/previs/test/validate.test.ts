import { readdirSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { Catalogue, LicenseError } from '../src/catalogue'
import { PACKAGE_DIR, readJson } from '../src/node/load'
import type { AssetEntry, SceneFile, ShotFile } from '../src/types'
import { checkCatalogue, checkScene, checkShot, validateShotSchema } from '../src/validate'
import { baseShot, cat, catFiles, clone, entries, example } from './helpers'

const EXAMPLES = readdirSync(join(PACKAGE_DIR, 'examples')).filter((f) => f.endsWith('.json'))

describe('examples and catalogue', () => {
  it('catalogue has no problems', () => {
    expect(checkCatalogue(catFiles)).toEqual([])
    expect(catFiles.length).toBe(26) // 21 stand-ins and sets, 4 CC0 models, 1 stand-in horse
  })

  it.each(EXAMPLES)('%s validates', (name) => {
    const path = join(PACKAGE_DIR, 'examples', name)
    const doc = readJson<{ version: string }>(path)
    if (doc.version === 'previs-scene/1') {
      expect(checkScene(doc as SceneFile, cat(), name)).toEqual([])
      return
    }
    const l = example(name)
    expect(l.shot.scene === undefined || l.scene !== undefined).toBe(true)
    expect(checkShot(l.shot, cat(), { file: name, scene: l.scene })).toEqual([])
  })

  it('the lance scene is filmed by three shots', () => {
    const shots = EXAMPLES.filter((n) => example(n).shot.scene)
    expect(shots).toHaveLength(3)
    for (const n of shots) expect(example(n).scene?.id).toBe('anawrahta_p2_lance')
  })
})

/** Schema-level rejections: each mutation must produce at least one problem. */
const NEGATIVE: [string, (s: ShotFile & Record<string, unknown>) => void, RegExp][] = [
  ['unknown top-level field', (s) => (s.colour = 'red'), /unknown field "colour"/],
  ['wrong version', (s) => ((s as { version: string }).version = 'previs/2'), /constant/],
  ['duration and frames together', (s) => (s.frames = 24), /must NOT be valid|not/],
  ['no camera', (s) => delete (s as Partial<ShotFile>).camera, /camera/],
  ['path without points', (s) => (s.actors![0]!.motion = [{ type: 'path', t: [0, 1] } as never]), /points/],
  ['yaw as text', (s) => ((s.actors![0] as { yaw: unknown }).yaw = 'north'), /number/],
  ['fps not offered', (s) => (s.fps = 23 as never), /allowed values|equal to one of/],
  ['uppercase id', (s) => (s.actors![0]!.id = 'Hero'), /pattern/],
  ['camera move of unknown type', (s) => (s.camera.move = { type: 'zoom' } as never), /allowed values|equal to one of/],
  ['scene shot that also has actors', (s) => (s.scene = 'x'), /must NOT be valid|not/],
  ['hide without a scene', (s) => (s.hide = ['a']), /must NOT be valid|not/],
  ['negative avoid clearance', (s) => (s.crowds = [{ id: 'c', role: 'hero', formation: { type: 'block', center: [0, 0, 0], avoid: [{ actor: 'a', clearance: -1 }] } }]), />= 0/],
  ['ballistic stick on water', (s) => (s.actors![0]!.motion = [{ type: 'ballistic', t: [0, 1], velocity: [1, 0, 0], stick: { on: 'water' as never } }]), /allowed values|equal to one of/],
  ['span with one number', (s) => (s.actors![0]!.visible = [1] as never), /fewer than 2|must NOT have fewer/],
  ['resolution too small', (s) => (s.resolution = { width: 10, height: 10 }), />= 64/],
]

describe('schema rejects bad shots', () => {
  it('the base shot is valid', () => {
    expect(checkShot(baseShot(), cat())).toEqual([])
  })
  it.each(NEGATIVE)('%s', (_, mutate, pattern) => {
    const s = baseShot() as ShotFile & Record<string, unknown>
    mutate(s)
    const problems = validateShotSchema(s, 'neg.json')
    expect(problems.length).toBeGreaterThan(0)
    expect(problems.map((p) => `${p.path} ${p.message}`).join('\n')).toMatch(pattern)
    for (const p of problems) expect(p.path).toMatch(/^neg\.json:/)
  })
})

describe('cross-references', () => {
  const run = (mutate: (s: ShotFile) => void, c: Catalogue = cat()) => {
    const s = baseShot()
    mutate(s)
    return checkShot(s, c, { file: 'x.json' })
  }
  const expectProblem = (problems: { path: string; message: string }[], path: string, msg: RegExp) => {
    expect(problems.some((p) => p.path === path && msg.test(p.message)), JSON.stringify(problems, null, 1)).toBe(true)
  }

  it('unknown asset', () => {
    expectProblem(run((s) => (s.cast!.hero = 'person/ghost')), 'x.json:cast.hero', /unknown asset "person\/ghost"/)
  })
  it('role not in the cast', () => {
    expectProblem(run((s) => (s.actors![0]!.role = 'villain')), 'x.json:actors[0].role', /role "villain" is not in the cast/)
  })
  it('missing socket on an attach', () => {
    expectProblem(
      run((s) => s.actors!.push({ id: 'l', asset: 'prop/spear', motion: [{ type: 'attach', t: [0, 1], to: 'a.hand_x' }] })),
      'x.json:actors[1].motion[0].to',
      /no socket "hand_x"/,
    )
  })
  it('attach to an actor that does not exist', () => {
    expectProblem(
      run((s) => s.actors!.push({ id: 'l', asset: 'prop/spear', motion: [{ type: 'attach', t: [0, 1], to: 'nobody.hand_r' }] })),
      'x.json:actors[1].motion[0].to',
      /does not name an actor/,
    )
  })
  it('kit part that does not exist, and a kit role not cast', () => {
    const p = run((s) => s.actors!.push({ id: 'el', asset: 'kit/war_elephant', at: [5, 0, 0], parts: { pilot: { role: 'hero' } } }))
    expectProblem(p, 'x.json:actors[1].parts.pilot', /has no part "pilot"/)
    expectProblem(p, 'x.json:actors[1].parts.mahout', /needs role "mahout"/)
  })
  it('avoid names a missing actor', () => {
    expectProblem(
      run((s) => (s.crowds = [{ id: 'c', role: 'hero', formation: { type: 'block', center: [0, 0, 0], avoid: [{ actor: 'el9', clearance: 1 }] } }])),
      'x.json:crowds[0].formation.avoid[0].actor',
      /no actor "el9"/,
    )
  })
  it('mix role not cast, and a crowd holding an actor', () => {
    const p = run(
      (s) =>
        (s.crowds = [
          { id: 'c', mix: [{ role: 'archer', weight: 1, hold: { hand_l: 'a' } }], formation: { type: 'block', center: [0, 0, 0] } },
        ]),
    )
    expectProblem(p, 'x.json:crowds[0].mix[0].role', /role "archer"/)
    expectProblem(p, 'x.json:crowds[0].mix[0].hold.hand_l', /not the actor/)
  })
  it('params rejected by the asset', () => {
    expectProblem(run((s) => (s.cast!.hero = { asset: 'person/standin', params: { height: 3.5 } })), 'x.json:cast.hero.params', /must be <= 2.2/)
  })
  it('clip and gait the asset does not have', () => {
    const p = run((s) => (s.actors![0]!.motion = [{ type: 'clip', t: [0, 1], clip: 'moonwalk' }, { type: 'path', t: [0, 1], points: [[0, 0, 0], [1, 0, 0]], gait: 'gallop' }]))
    expectProblem(p, 'x.json:actors[0].motion[0].clip', /no clip "moonwalk"/)
    expectProblem(p, 'x.json:actors[0].motion[1].gait', /no clip "gallop"/)
  })
  it('camera follows a missing actor', () => {
    expectProblem(run((s) => (s.camera.move = { type: 'follow', target: 'car', offset: [0, 2, -6] })), 'x.json:camera.move.target', /no actor "car"/)
  })
  it('unknown target preset', () => {
    expectProblem(run((s) => (s.target = 'sora-9')), 'x.json:target', /unknown target "sora-9"/)
  })
  it('scene shots: hide must name something in the scene', () => {
    const l = example('anawrahta_p2_s13_throw_wide.json')
    const shot = { ...clone(l.shot), hide: ['nobody'] }
    const p = checkShot(shot, cat(), { file: 's.json', scene: l.scene })
    expectProblem(p, 's.json:hide[0]', /no actor or crowd "nobody"/)
  })
})

describe('licences (v1: CC0 only, pending refused)', () => {
  const withEntry = (patch: Partial<AssetEntry>) => {
    const e: AssetEntry = { ...clone(entries.find((x) => x.id === 'prop/spear')!), id: 'prop/spear_cc', ...patch }
    return [...entries, e]
  }
  it('a pending asset is refused unless the dev flag is set', () => {
    const list = withEntry({ license: { name: 'CC0-1.0', status: 'pending' } })
    expect(() => new Catalogue(list).model('prop/spear_cc')).toThrow(LicenseError)
    expect(() => new Catalogue(list, { allowPending: true }).model('prop/spear_cc')).not.toThrow()
    const p = checkShot({ ...baseShot(), actors: [{ id: 's', asset: 'prop/spear_cc', at: [0, 0, 0] }] }, new Catalogue(list), { file: 'x.json' })
    expect(p.some((q) => /pending review/.test(q.message))).toBe(true)
  })
  it('CC-BY is refused in v1', () => {
    const list = withEntry({ license: { name: 'CC-BY-4.0', status: 'verified' } })
    expect(() => new Catalogue(list).model('prop/spear_cc')).toThrow(/not allowed in v1/)
  })
})
