/**
 * Checking files before anything is built: JSON Schema (Ajv, draft 2020-12) for shots, scenes and
 * catalogue entries, then cross-references the schema can't see (assets exist, roles are cast,
 * sockets, kit parts, avoid and attach targets, licences). Every problem has a path and a reason.
 */
import Ajv2020, { type ErrorObject } from 'ajv/dist/2020'
import assetSchema from '../schema/asset.schema.json'
import sceneSchema from '../schema/scene.schema.json'
import shotSchema from '../schema/shot.schema.json'
import { PROC_CLIPS, BUILDERS } from './builders/index'
import { ALLOWED_LICENSES, Catalogue } from './catalogue'
import { TARGETS } from './resolve'
import type { Actor, AssetEntry, CastEntry, Hold, PointRef, Problem, SceneContent, SceneFile, ShotFile } from './types'

const ajv = new Ajv2020({ allErrors: true, strict: false })
ajv.addSchema(shotSchema as object)
ajv.addSchema(sceneSchema as object)
const shotV = ajv.getSchema('https://lumina-video.app/schema/previs/shot-1.json')!
const sceneV = ajv.getSchema('https://lumina-video.app/schema/previs/scene-1.json')!
const assetV = ajv.compile(assetSchema as object)

/** Ajv reports every failed branch of a oneOf. Branches picked by a `type` const that didn't
 *  match (motion segments, camera moves) are dropped, so the problem left is the real one. */
function ajvProblems(file: string, errors: ErrorObject[] | null | undefined): Problem[] {
  if (!errors?.length) return []
  const wrong = new Set<string>()
  for (const e of errors) {
    if (e.keyword === 'const' && e.instancePath.endsWith('/type')) {
      const m = e.schemaPath.match(/^(.*\/oneOf\/\d+)\//)
      if (m) wrong.add(m[1]!)
    }
  }
  const out: Problem[] = []
  const seen = new Set<string>()
  for (const e of errors) {
    if (e.keyword === 'oneOf' || e.keyword === 'anyOf' || e.keyword === 'if') continue
    if ([...wrong].some((w) => e.schemaPath.startsWith(w + '/'))) continue
    let msg = e.message ?? 'invalid'
    if (e.keyword === 'additionalProperties') msg = `unknown field "${(e.params as { additionalProperty: string }).additionalProperty}"`
    if (e.keyword === 'enum') msg += `: ${(e.params as { allowedValues: unknown[] }).allowedValues.join(', ')}`
    if (e.keyword === 'const') msg += ` ${JSON.stringify((e.params as { allowedValue: unknown }).allowedValue)}`
    const path = `${file}:${jsonPath(e.instancePath)}`
    if (seen.has(path + msg)) continue
    seen.add(path + msg)
    out.push({ path, message: msg })
  }
  if (!out.length) out.push({ path: `${file}:${jsonPath(errors[0]!.instancePath)}`, message: errors[0]!.message ?? 'invalid' })
  return out
}

export function jsonPath(pointer: string): string {
  if (!pointer) return '(root)'
  return pointer
    .split('/')
    .slice(1)
    .map((s, i) => (/^\d+$/.test(s) ? `[${s}]` : (i ? '.' : '') + s.replace(/~1/g, '/').replace(/~0/g, '~')))
    .join('')
}

export function validateAsset(entry: unknown, file = 'asset'): Problem[] {
  return assetV(entry) ? [] : ajvProblems(file, assetV.errors)
}

export function validateShotSchema(shot: unknown, file = 'shot'): Problem[] {
  return shotV(shot) ? [] : ajvProblems(file, shotV.errors)
}

export function validateSceneSchema(scene: unknown, file = 'scene'): Problem[] {
  return sceneV(scene) ? [] : ajvProblems(file, sceneV.errors)
}

/** Catalogue-wide checks: file path = id, builders and clip sources exist, kit parts sit on real
 *  sockets, and licences are ones v1 accepts. */
export function checkCatalogue(entries: { file: string; entry: AssetEntry }[]): Problem[] {
  const out: Problem[] = []
  const cat = new Catalogue(entries.map((e) => e.entry))
  for (const { file, entry } of entries) {
    out.push(...validateAsset(entry, file))
    if (!file.endsWith(`catalogue/${entry.id}.json`)) out.push({ path: file, message: `file must be catalogue/${entry.id}.json (its id)` })
    const s = entry.source
    if (s?.kind === 'builder' && !BUILDERS[s.builder]) out.push({ path: `${file}:source.builder`, message: `no builder named "${s.builder}"` })
    for (const [name, c] of Object.entries(entry.clips ?? {}))
      if (c.source?.startsWith('proc:') && !PROC_CLIPS.has(c.source.slice(5)))
        out.push({ path: `${file}:clips.${name}.source`, message: `no procedural clip "${c.source}"` })
    if (entry.license && !ALLOWED_LICENSES.has(entry.license.name))
      out.push({ path: `${file}:license.name`, message: `licence "${entry.license.name}" is not allowed in v1 (CC0-1.0, own or user)` })
    if (s?.kind === 'composite') {
      if (!cat.has(s.base)) out.push({ path: `${file}:source.base`, message: `unknown asset "${s.base}"` })
      for (const [name, part] of Object.entries(s.parts)) {
        const where = `${file}:source.parts.${name}`
        if (!part.role && !part.asset) out.push({ path: where, message: 'needs a role or an asset' })
        if (part.asset && !cat.has(part.asset)) out.push({ path: `${where}.asset`, message: `unknown asset "${part.asset}"` })
        const [first, sock] = part.on.includes('.') ? [part.on.split('.')[0]!, part.on.split('.')[1]!] : [null, part.on]
        const holder = first ? s.parts[first]?.asset : s.base
        if (first && !s.parts[first]) out.push({ path: `${where}.on`, message: `no part "${first}" in this kit` })
        else if (holder && !(sock in cat.socketsOf(holder)))
          out.push({ path: `${where}.on`, message: `${holder} has no socket "${sock}" (has ${Object.keys(cat.socketsOf(holder)).join(', ')})` })
        for (const [hs, it] of Object.entries(part.hold ?? {})) {
          const item = typeof it === 'string' ? it : it.item
          if (item.includes('/') && !cat.has(item)) out.push({ path: `${where}.hold.${hs}`, message: `unknown asset "${item}"` })
        }
      }
    }
  }
  return out
}

/** Ids every actor (and kit part) offers to references, with the asset behind it. */
function refTable(content: SceneContent, cat: Catalogue): Map<string, string | null> {
  const t = new Map<string, string | null>()
  const castAsset = (role: string) => {
    const c = content.cast?.[role]
    return c === undefined ? null : typeof c === 'string' ? c : c.asset
  }
  for (const a of content.actors ?? []) {
    const asset = a.role ? castAsset(a.role) : (a.asset ?? null)
    t.set(a.id, asset)
    if (asset && cat.isKit(asset)) {
      for (const [name, part] of Object.entries(cat.kitParts(asset))) {
        const o = a.parts?.[name]
        if (o?.absent) continue
        const role = o?.role ?? part.role
        t.set(`${a.id}.${name}`, o?.asset ?? (role ? castAsset(role) : (part.asset ?? null)))
      }
    }
  }
  if (content.world?.set) t.set('set', content.world.set.asset)
  return t
}

function checkRef(
  ref: string,
  table: Map<string, string | null>,
  cat: Catalogue,
  where: string,
  out: Problem[],
  opts: { ctx?: string; needSocket?: boolean } = {},
): void {
  const tokens = ref.split('.')
  for (let k = tokens.length; k >= 1; k--) {
    const head = tokens.slice(0, k).join('.')
    for (const id of opts.ctx ? [`${opts.ctx}.${head}`, head] : [head]) {
      if (!table.has(id)) continue
      const socket = tokens.slice(k).join('.')
      if (!socket) {
        if (opts.needSocket) out.push({ path: where, message: `"${ref}" names ${id} but no socket` })
        return
      }
      const asset = table.get(id)
      if (!asset) return
      const sockets = cat.socketsOf(asset)
      if (!(socket in sockets))
        out.push({ path: where, message: `${id} (${asset}) has no socket "${socket}"; it has ${Object.keys(sockets).join(', ') || 'none'}` })
      return
    }
  }
  out.push({ path: where, message: `"${ref}" does not name an actor${opts.ctx ? ` or a part of ${opts.ctx}` : ''}` })
}

function checkPoint(p: PointRef | undefined, table: Map<string, string | null>, cat: Catalogue, where: string, out: Problem[], ctx?: string) {
  if (p === undefined || Array.isArray(p)) return
  checkRef(typeof p === 'string' ? p : p.of, table, cat, where, out, { ctx })
}

export interface CheckOptions {
  file?: string
  /** the scene a shot points at, already loaded */
  scene?: SceneFile
  sceneFile?: string
}

/** Everything about one shot (with its scene, if any). */
export function checkShot(shot: ShotFile, cat: Catalogue, o: CheckOptions = {}): Problem[] {
  const file = o.file ?? shot.id ?? 'shot'
  const out = validateShotSchema(shot, file)
  if (out.length) return out
  if (shot.scene && !o.scene) return [{ path: `${file}:scene`, message: `scene "${shot.scene}" not found` }]
  if (o.scene) {
    const sf = o.sceneFile ?? o.scene.id
    out.push(...validateSceneSchema(o.scene, sf))
    if (out.length) return out
    const ids = new Set([...(o.scene.actors ?? []).map((a) => a.id), ...(o.scene.crowds ?? []).map((c) => c.id)])
    ;(shot.hide ?? []).forEach((h, i) => ids.has(h) || out.push({ path: `${file}:hide[${i}]`, message: `the scene has no actor or crowd "${h}"` }))
    if (shot.t && o.scene.duration !== undefined && shot.t[1] > o.scene.duration + 1e-9)
      out.push({ path: `${file}:t`, message: `ends at ${shot.t[1]} s but the scene lasts ${o.scene.duration} s` })
  }
  if (shot.t && shot.t[1] <= shot.t[0]) out.push({ path: `${file}:t`, message: 'end must come after start' })
  if (shot.target && !TARGETS[shot.target]) out.push({ path: `${file}:target`, message: `unknown target "${shot.target}" (${Object.keys(TARGETS).join(', ')})` })
  const content: SceneContent = o.scene
    ? { ...o.scene, cast: { ...(o.scene.cast ?? {}), ...(shot.cast ?? {}) }, world: { ...(o.scene.world ?? {}), ...(shot.world ?? {}) } }
    : shot
  const contentFile = o.scene ? (o.sceneFile ?? o.scene.id) : file
  out.push(...checkContent(content, cat, contentFile, o.scene ? shot.cast : undefined, file))
  // camera references
  const table = refTable(content, cat)
  const hidden = new Set(shot.hide ?? [])
  for (const h of hidden) for (const k of [...table.keys()]) if (k === h || k.startsWith(`${h}.`)) table.delete(k)
  const mv = shot.camera.move as Record<string, unknown>
  for (const key of ['look', 'from', 'to', 'center'])
    if (mv[key] !== undefined && typeof mv[key] !== 'number') checkPoint(mv[key] as PointRef, table, cat, `${file}:camera.move.${key}`, out)
  if (mv.type === 'follow' && !table.has(mv.target as string))
    out.push({ path: `${file}:camera.move.target`, message: `no actor "${mv.target as string}"` })
  if (mv.type === 'keys') (mv.keys as { look: PointRef }[]).forEach((k, i) => checkPoint(k.look, table, cat, `${file}:camera.move.keys[${i}].look`, out))
  return out
}

export function checkScene(scene: SceneFile, cat: Catalogue, file = scene.id): Problem[] {
  const out = validateSceneSchema(scene, file)
  if (out.length) return out
  return checkContent(scene, cat, file)
}

function checkContent(c: SceneContent, cat: Catalogue, file: string, shotCast?: Record<string, CastEntry>, shotFile?: string): Problem[] {
  const out: Problem[] = []
  const cast = c.cast ?? {}
  const castWhere = (role: string) => (shotCast && role in shotCast ? `${shotFile}:cast.${role}` : `${file}:cast.${role}`)
  const assetOk = (id: string, where: string): boolean => {
    if (!cat.has(id)) {
      out.push({ path: where, message: `unknown asset "${id}"` })
      return false
    }
    try {
      cat.checkLicense(id)
    } catch (e) {
      out.push({ path: where, message: (e as Error).message })
      return false
    }
    return true
  }
  const paramsOk = (asset: string, params: unknown, where: string) => {
    const why = cat.checkParams(asset, params)
    if (why) out.push({ path: where, message: `params rejected by ${asset}: ${why}` })
  }
  for (const [role, e] of Object.entries(cast)) {
    const asset = typeof e === 'string' ? e : e.asset
    if (assetOk(asset, castWhere(role)) && typeof e !== 'string' && e.params) paramsOk(asset, e.params, `${castWhere(role)}.params`)
  }
  const roleOk = (role: string, where: string) => {
    if (!(role in cast)) out.push({ path: where, message: `role "${role}" is not in the cast (cast has ${Object.keys(cast).join(', ') || 'nothing'})` })
  }
  const what = (x: { role?: string; asset?: string; params?: unknown }, where: string): string | null => {
    if (x.role) {
      roleOk(x.role, `${where}.role`)
      const e = cast[x.role]
      const asset = e === undefined ? null : typeof e === 'string' ? e : e.asset
      if (asset && x.params) paramsOk(asset, x.params, `${where}.params`)
      return asset
    }
    if (x.asset && assetOk(x.asset, `${where}.asset`)) {
      if (x.params) paramsOk(x.asset, x.params, `${where}.params`)
      return x.asset
    }
    return null
  }
  if (c.world?.set) {
    const s = c.world.set
    if (assetOk(s.asset, `${file}:world.set.asset`)) {
      if (cat.get(s.asset)!.family !== 'set') out.push({ path: `${file}:world.set.asset`, message: `${s.asset} is not a set` })
      if (s.params) paramsOk(s.asset, s.params, `${file}:world.set.params`)
    }
  }
  ;(c.scenery ?? []).forEach((s, i) => what(s, `${file}:scenery[${i}]`))
  const ids = new Map<string, string>()
  const dup = (id: string, where: string) => {
    if (ids.has(id)) out.push({ path: where, message: `id "${id}" is used twice (also ${ids.get(id)})` })
    else ids.set(id, where)
  }
  const table = refTable(c, cat)
  const actorIds = new Set((c.actors ?? []).map((a) => a.id))
  const holdOk = (h: Hold | undefined, holderAsset: string | null, where: string, ctx?: string, crowd = false) => {
    for (const [sock, it] of Object.entries(h ?? {})) {
      const item = typeof it === 'string' ? it : it.item
      const w = `${where}.${sock}`
      if (holderAsset && cat.has(holderAsset) && !(sock in cat.socketsOf(holderAsset)))
        out.push({ path: w, message: `${holderAsset} has no socket "${sock}"` })
      if (item.startsWith('@')) roleOk(item.slice(1), w)
      else if (item.includes('/')) assetOk(item, w)
      else if (crowd) out.push({ path: w, message: `a crowd can hold a role or an asset, not the actor "${item}"` })
      else if (!actorIds.has(item)) out.push({ path: w, message: `"${item}" is not a role (@name), asset (family/name) or actor` })
      if (typeof it !== 'string') checkPoint(it.aim, table, cat, `${w}.aim`, out, ctx)
    }
  }
  ;(c.actors ?? []).forEach((a: Actor, i) => {
    const where = `${file}:actors[${i}]`
    dup(a.id, `${where}.id`)
    const asset = what(a, where)
    const entry = asset ? cat.get(asset) : undefined
    if (a.on) checkRef(a.on, table, cat, `${where}.on`, out, { needSocket: true })
    if (a.on && a.at) out.push({ path: where, message: 'give "at" or "on", not both' })
    if (a.pose && entry?.poses && !entry.poses.includes(a.pose))
      out.push({ path: `${where}.pose`, message: `${asset} has no pose "${a.pose}" (${entry.poses.join(', ')})` })
    const kit = asset && cat.isKit(asset) ? asset : null
    holdOk(a.hold, kit ? cat.baseOf(kit) : asset, `${where}.hold`, kit ? a.id : undefined)
    if (a.parts && !kit) out.push({ path: `${where}.parts`, message: `${asset ?? 'this actor'} is not a kit; it has no parts` })
    if (kit) {
      const parts = cat.kitParts(kit)
      for (const [name, o] of Object.entries(a.parts ?? {})) {
        if (!parts[name]) {
          out.push({ path: `${where}.parts.${name}`, message: `kit ${kit} has no part "${name}" (${Object.keys(parts).join(', ')})` })
          continue
        }
        if (o.role) roleOk(o.role, `${where}.parts.${name}.role`)
        if (o.asset) assetOk(o.asset, `${where}.parts.${name}.asset`)
        if (o.absent && !parts[name]!.optional) out.push({ path: `${where}.parts.${name}.absent`, message: `part "${name}" of ${kit} is not optional` })
      }
      for (const [name, part] of Object.entries(parts)) {
        const o = a.parts?.[name]
        if (o?.absent) continue
        const role = o?.role ?? part.role
        if (role && !(role in cast))
          out.push({ path: `${where}.parts.${name}`, message: `kit part "${name}" needs role "${role}" in the cast` })
        const pa = table.get(`${a.id}.${name}`) ?? null
        holdOk({ ...(part.hold ?? {}), ...(o?.hold ?? {}) }, pa, `${where}.parts.${name}.hold`, a.id)
      }
    }
    ;(a.motion ?? []).forEach((seg, j) => {
      const w = `${where}.motion[${j}]`
      if (seg.t[1] < seg.t[0]) out.push({ path: `${w}.t`, message: 'end comes before start' })
      const clips = entry ? (cat.get(cat.baseOf(entry.id))?.clips ?? entry.clips ?? {}) : {}
      switch (seg.type) {
        case 'attach':
          checkRef(seg.to, table, cat, `${w}.to`, out, { needSocket: true, ctx: kit ? a.id : undefined })
          if (seg.to.split('.')[0] === a.id) out.push({ path: `${w}.to`, message: 'an actor cannot attach to itself' })
          checkPoint(seg.aim, table, cat, `${w}.aim`, out)
          break
        case 'follow':
          if (!actorIds.has(seg.target)) out.push({ path: `${w}.target`, message: `no actor "${seg.target}"` })
          break
        case 'orbit':
          checkPoint(seg.center, table, cat, `${w}.center`, out)
          break
        case 'ballistic':
          if (!seg.velocity && !(seg.hit && seg.speed)) out.push({ path: w, message: 'ballistic needs velocity, or hit and speed' })
          if (seg.velocity && seg.hit) out.push({ path: w, message: 'give velocity or hit, not both' })
          checkPoint(seg.hit, table, cat, `${w}.hit`, out)
          if (seg.point && asset && !(seg.point in cat.socketsOf(asset)))
            out.push({ path: `${w}.point`, message: `${asset} has no socket "${seg.point}" (${Object.keys(cat.socketsOf(asset)).join(', ') || 'none'})` })
          break
        case 'clip':
          if (entry && !clips[seg.clip]) out.push({ path: `${w}.clip`, message: `${asset} has no clip "${seg.clip}" (${Object.keys(clips).join(', ') || 'none'})` })
          break
        case 'path':
          if (seg.gait && seg.gait !== 'auto' && seg.gait !== 'none' && entry && !clips[seg.gait])
            out.push({ path: `${w}.gait`, message: `${asset} has no clip "${seg.gait}" (${Object.keys(clips).join(', ') || 'none'})` })
          break
        case 'keys':
          seg.keys.forEach((k, m) => {
            if (k.pose && entry?.poses && !entry.poses.includes(k.pose)) out.push({ path: `${w}.keys[${m}].pose`, message: `${asset} has no pose "${k.pose}"` })
          })
          break
      }
    })
    if (a.visible && a.visible[1] < a.visible[0]) out.push({ path: `${where}.visible`, message: 'end comes before start' })
  })
  ;(c.crowds ?? []).forEach((cr, i) => {
    const where = `${file}:crowds[${i}]`
    dup(cr.id, `${where}.id`)
    let asset: string | null = null
    if (cr.mix) {
      cr.mix.forEach((m, j) => {
        roleOk(m.role, `${where}.mix[${j}].role`)
        const e = cast[m.role]
        const a = e === undefined ? null : typeof e === 'string' ? e : e.asset
        asset ??= a
        holdOk(m.hold, a, `${where}.mix[${j}].hold`, undefined, true)
      })
    } else asset = what(cr, where)
    holdOk(cr.hold, asset, `${where}.hold`, undefined, true)
    if (asset && cat.isKit(asset)) out.push({ path: where, message: `crowds of kits (${asset}) are not supported; use the base asset` })
    for (const [j, av] of (cr.formation.avoid ?? []).entries())
      if (!actorIds.has(av.actor)) out.push({ path: `${where}.formation.avoid[${j}].actor`, message: `no actor "${av.actor}"` })
    const action = cr.action
    if (action && action !== 'stand' && action !== 'idle' && asset && cat.has(asset)) {
      const clips = cat.get(asset)!.clips ?? {}
      if (!clips[action]) out.push({ path: `${where}.action`, message: `${asset} has no clip "${action}" (${Object.keys(clips).join(', ')})` })
    }
    if (cr.march?.t && cr.march.t[1] < cr.march.t[0]) out.push({ path: `${where}.march.t`, message: 'end comes before start' })
  })
  return out
}
