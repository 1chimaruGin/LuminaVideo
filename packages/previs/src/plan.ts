/**
 * The planner turns a resolved shot into nodes (actors, kit parts, held props), crowds and static
 * things. It is pure: no renderer, no clock. timeline.ts evaluates the plan at any time.
 */
import { Matrix4, Vector3 } from 'three'
import type { Catalogue } from './catalogue'
import { layoutCrowd, type CrowdPlan } from './crowd'
import { compose, GROUND, PALETTE, Parts, partBounds, tileParts, ypr, type Model } from './model'
import type { Flight } from './motion'
import type { Resolved } from './resolve'
import { rng } from './rng'
import type { Actor, CastEntry, Hold, HoldItem, Look, PointRef, Segment, Span, Vec3 } from './types'

export interface HoldRef {
  /** the item node held */
  item: string
  aim?: PointRef
  gripName: string
  /** only during this span (attach segments); always when absent */
  span?: Span
  /** kit actor whose part names an aim may use ("rider.head") */
  ctx?: string
}

export interface PlanNode {
  id: string
  model: Model
  /** top-level actor id: masks per_actor */
  top: string
  /** role (or asset id): masks per_role */
  role: string
  kit?: string
  parent?: { node: string; socket: string }
  at: Vec3
  yaw: number
  scale: number
  pose: string
  straddle?: number
  motion: Segment[]
  visible?: Span
  /** what this node holds, per hand socket */
  hands: Record<string, HoldRef[]>
  /** ballistic flights, solved once per segment */
  flights: Map<number, Flight>
}

export interface StaticThing {
  id: string
  kind: 'ground' | 'set' | 'scenery'
  model: Model
  matrix: Matrix4
}

export interface Plan {
  doc: Resolved
  cat: Catalogue
  nodes: Map<string, PlanNode>
  /** node ids in creation order */
  order: string[]
  crowds: CrowdPlan[]
  statics: StaticThing[]
}

export class PlanError extends Error {}

interface Pick {
  asset: string
  params: Record<string, unknown>
  look?: Look
  role: string
}

export function castPick(doc: Resolved, role: string): Pick {
  const c: CastEntry | undefined = doc.cast[role]
  if (c === undefined) throw new PlanError(`role "${role}" is not in the cast`)
  if (typeof c === 'string') return { asset: c, params: {}, role }
  return { asset: c.asset, params: c.params ?? {}, look: c.look, role }
}

function mergeLook(a?: Look, b?: Look): Look | undefined {
  if (!a) return b
  if (!b) return a
  return { variant: b.variant ?? a.variant, tint: { ...a.tint, ...b.tint }, texture: { ...a.texture, ...b.texture } }
}

export function buildPlan(doc: Resolved, cat: Catalogue, footprint?: (plan: Plan, id: string, t: number) => FootBox | null): Plan {
  const plan: Plan = { doc, cat, nodes: new Map(), order: [], crowds: [], statics: [] }
  const actorIds = new Set(doc.actors.map((a) => a.id))

  const add = (n: Omit<PlanNode, 'hands' | 'flights' | 'motion' | 'scale' | 'at' | 'yaw'> & Partial<PlanNode>): PlanNode => {
    if (plan.nodes.has(n.id)) throw new PlanError(`duplicate id "${n.id}"`)
    const node: PlanNode = { hands: {}, flights: new Map(), motion: [], scale: 1, at: [0, 0, 0], yaw: 0, ...n }
    plan.nodes.set(node.id, node)
    plan.order.push(node.id)
    return node
  }

  const pickWhat = (x: { role?: string; asset?: string; params?: Record<string, unknown>; look?: Look }): Pick => {
    if (x.role) {
      const p = castPick(doc, x.role)
      return { ...p, params: { ...p.params, ...(x.params ?? {}) }, look: mergeLook(p.look, x.look) }
    }
    if (!x.asset) throw new PlanError('needs a role or an asset')
    return { asset: x.asset, params: x.params ?? {}, look: x.look, role: x.asset }
  }

  const model = (p: Pick): Model => {
    const why = cat.checkParams(p.asset, p.params)
    if (why) throw new PlanError(`params for ${p.asset}: ${why}`)
    return cat.model(p.asset, p.params, p.look, doc.seed)
  }

  /** hold → item nodes on a holder's sockets */
  const addHolds = (holder: PlanNode, hold: Hold | undefined, ctx: string | undefined) => {
    for (const [socket, h] of Object.entries(hold ?? {})) {
      const spec: { item: string; aim?: PointRef; grip?: string } = typeof h === 'string' ? { item: h } : h
      const itemId = `${holder.id}.${socket}`
      let itemNode: PlanNode | undefined
      if (spec.item.startsWith('@') || spec.item.includes('/')) {
        const pick = spec.item.startsWith('@') ? castPick(doc, spec.item.slice(1)) : { asset: spec.item, params: {}, role: spec.item }
        itemNode = add({
          id: itemId,
          model: model(pick),
          top: holder.top,
          role: pick.role,
          kit: holder.kit,
          parent: { node: holder.id, socket },
          pose: 'stand',
        })
      } else if (actorIds.has(spec.item)) {
        // an existing actor goes into the hand; it is attached once all actors exist
        pendingHeld.push({ actor: spec.item, holder: holder.id, socket })
      } else {
        throw new PlanError(`${holder.id}.hold.${socket}: "${spec.item}" is not a role, asset or actor`)
      }
      ;(holder.hands[socket] ??= []).push({ item: itemNode?.id ?? spec.item, aim: spec.aim, gripName: spec.grip ?? 'grip', ctx })
    }
  }
  const pendingHeld: { actor: string; holder: string; socket: string }[] = []

  // ---- actors (kits expand into parts)
  for (const a of doc.actors) addActor(a)

  function addActor(a: Actor) {
    const pick = pickWhat(a)
    const entry = cat.get(pick.asset)
    if (!entry) throw new PlanError(`actor ${a.id}: unknown asset ${pick.asset}`)
    const base = add({
      id: a.id,
      model: model(pick),
      top: a.id,
      role: pick.role,
      kit: entry.source.kind === 'composite' ? a.id : undefined,
      at: a.at ?? [0, 0, 0],
      yaw: a.yaw ?? 0,
      scale: a.scale ?? 1,
      pose: a.pose ?? 'stand',
      motion: [...(a.motion ?? [])].sort((x, y) => x.t[0] - y.t[0]),
      visible: a.visible,
    })
    if (entry.source.kind === 'composite') {
      const parts = entry.source.parts
      const overrides = a.parts ?? {}
      for (const name of Object.keys(overrides))
        if (!parts[name]) throw new PlanError(`actor ${a.id}: kit ${entry.id} has no part "${name}"`)
      const done = new Set<string>()
      const absent = new Set(Object.entries(overrides).filter(([, o]) => o.absent).map(([n]) => n))
      // parts on base sockets first, then parts on other parts
      const queue = Object.keys(parts)
      let guard = 0
      while (queue.length && guard++ < 100) {
        const name = queue.shift()!
        const part = parts[name]!
        const [first, rest] = part.on.includes('.') ? [part.on.split('.')[0]!, part.on.split('.').slice(1).join('.')] : [null, part.on]
        if (first && !done.has(first) && !absent.has(first)) {
          queue.push(name)
          continue
        }
        if (absent.has(name) || (first && absent.has(first))) {
          absent.add(name)
          continue
        }
        const o = overrides[name] ?? {}
        const role = o.role ?? part.role
        const p: Pick = o.asset
          ? { asset: o.asset, params: {}, look: o.look, role: o.asset }
          : role
            ? (() => {
                const c = castPick(doc, role)
                return { ...c, look: mergeLook(c.look, o.look) }
              })()
            : { asset: part.asset!, params: {}, look: o.look, role: part.asset! }
        const parentId = first ? `${a.id}.${first}` : a.id
        const parentNode = plan.nodes.get(parentId)!
        const sk = parentNode.model.sockets[rest]
        if (!sk) throw new PlanError(`kit ${entry.id} part ${name}: socket "${part.on}" does not exist`)
        const node = add({
          id: `${a.id}.${name}`,
          model: model(p),
          top: a.id,
          role: p.role,
          kit: a.id,
          parent: { node: parentId, socket: rest },
          pose: o.pose ?? part.pose ?? sk.pose ?? 'stand',
          straddle: sk.straddle,
        })
        addHolds(node, { ...(part.hold ?? {}), ...(o.hold ?? {}) }, a.id)
        done.add(name)
      }
    }
    addHolds(base, a.hold, base.kit)
  }

  // ---- `on`, held actors and attach segments
  for (const a of doc.actors) {
    const n = plan.nodes.get(a.id)!
    if (a.on) {
      const r = resolveSocketRef(plan, a.on)
      n.parent = r
      const sk = plan.nodes.get(r.node)!.model.sockets[r.socket]
      if (!a.pose && sk?.pose) n.pose = sk.pose
      n.straddle = sk?.straddle
      if (isHand(r.socket)) (plan.nodes.get(r.node)!.hands[r.socket] ??= []).push({ item: n.id, gripName: 'grip' })
    }
    for (const seg of n.motion) {
      if (seg.type !== 'attach') continue
      const r = resolveSocketRef(plan, seg.to)
      if (isHand(r.socket)) (plan.nodes.get(r.node)!.hands[r.socket] ??= []).push({ item: n.id, gripName: 'grip', span: seg.t, aim: seg.aim })
    }
  }
  for (const h of pendingHeld) {
    const n = plan.nodes.get(h.actor)!
    n.parent = { node: h.holder, socket: h.socket }
  }

  // ---- world: ground and set
  const ground = doc.world.ground ?? 'sand'
  if (ground !== 'none') {
    const P = new Parts()
    P.add('plane', 'ground', GROUND[ground] ?? PALETTE.sand, [0, 0, 0], [4000, 1, 4000])
    const tiles = tileParts(P.list, 200)
    plan.statics.push({
      id: 'ground',
      kind: 'ground',
      model: { key: 'ground', assetId: 'ground', family: 'set', rig: 'none', parts: tiles, sockets: {}, clips: {}, poses: [], holdStyle: 'carry', info: {}, bounds: partBounds(P.list) },
      matrix: new Matrix4(),
    })
  }
  if (doc.world.set) {
    const s = doc.world.set
    const m = model({ asset: s.asset, params: s.params ?? {}, look: s.look, role: s.asset })
    plan.statics.push({ id: 'set', kind: 'set', model: { ...m, parts: tileParts(m.parts) }, matrix: new Matrix4() })
    // a set's sockets are reachable as set.<socket>
    add({ id: 'set', model: { ...m, parts: [] }, top: 'set', role: s.asset, pose: 'stand' })
  }

  // ---- scenery
  doc.scenery.forEach((sc, i) => {
    const pick = pickWhat(sc)
    const m = model(pick)
    const id = sc.id ?? `scenery${i}`
    const r = rng(doc.seed, id)
    const place = (p: Vector3, yaw: number) =>
      plan.statics.push({ id, kind: 'scenery', model: m, matrix: compose(p, ypr(yaw), [sc.scale ?? 1, sc.scale ?? 1, sc.scale ?? 1]) })
    if (sc.along) {
      const pts = sc.along.points.map((p) => new Vector3(...p))
      const j = sc.along.jitter ?? 0
      let carry = 0
      for (let k = 0; k < pts.length - 1; k++) {
        const a = pts[k]!
        const b = pts[k + 1]!
        const L = a.distanceTo(b)
        const dir = b.clone().sub(a).normalize()
        const side = new Vector3(dir.z, 0, -dir.x)
        for (let d = carry; d <= L + 1e-6; d += sc.along.spacing) {
          const p = a.clone().addScaledVector(dir, d + r.range(-j, j)).addScaledVector(side, r.range(-j, j))
          place(p, sc.yaw ?? r.range(0, 360))
          carry = d + sc.along.spacing - L
        }
      }
    } else if (sc.scatter) {
      const { center, size, count } = sc.scatter
      for (let k = 0; k < count; k++)
        place(new Vector3(center[0] + r.range(-size[0] / 2, size[0] / 2), center[1], center[2] + r.range(-size[1] / 2, size[1] / 2)), sc.yaw ?? r.range(0, 360))
    } else {
      place(new Vector3(...(sc.at ?? [0, 0, 0])), sc.yaw ?? 0)
    }
  })

  // ---- crowds (laid out after the actors, so they can keep clear of them)
  for (const c of doc.crowds) {
    plan.crowds.push(
      layoutCrowd(c, doc, (role) => {
        const p = castPick(doc, role)
        return { pick: p, model: model(p) }
      }, (asset) => model({ asset, params: {}, role: asset }), (item) => {
        if (item.startsWith('@')) return model(castPick(doc, item.slice(1)))
        if (item.includes('/')) return model({ asset: item, params: {}, role: item })
        throw new PlanError(`crowd ${c.id}: a crowd can only hold roles (@role) or assets, not "${item}"`)
      }, (id, t) => (footprint ? footprint(plan, id, t) : null)),
    )
  }
  return plan
}

export interface FootBox {
  /** world → the actor's local frame */
  inv: Matrix4
  min: Vec3
  max: Vec3
}

export function isHand(socket: string): boolean {
  return socket === 'hand_l' || socket === 'hand_r'
}

/** "king.hand_r", "el0.rider.head", or within a kit "rider.head" → node id + socket name. */
export function resolveSocketRef(plan: Plan, ref: string, ctx?: string): { node: string; socket: string } {
  const tokens = ref.split('.')
  for (let k = tokens.length; k >= 1; k--) {
    const head = tokens.slice(0, k).join('.')
    const ids = ctx ? [`${ctx}.${head}`, head] : [head]
    for (const id of ids) {
      if (plan.nodes.has(id)) {
        const socket = tokens.slice(k).join('.')
        const n = plan.nodes.get(id)!
        if (socket && !n.model.sockets[socket] && !(isHand(socket) && n.model.rig === 'person'))
          throw new PlanError(`"${ref}": ${id} has no socket "${socket}" (has ${Object.keys(n.model.sockets).join(', ') || 'none'})`)
        return { node: id, socket }
      }
    }
  }
  throw new PlanError(`"${ref}" does not name an actor${ctx ? ` or a part of ${ctx}` : ''}`)
}

export type { HoldItem }
