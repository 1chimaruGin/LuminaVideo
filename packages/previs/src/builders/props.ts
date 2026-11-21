/**
 * Props, after build_p2.py lance(), bow(), banner() and the war_elephant() howdah and shwe hti.
 * Long props stand along +Y from their butt at the origin; grip and tip are measured from it.
 */
import { Matrix4, Quaternion, Vector3 } from 'three'
import { PALETTE, Parts, partBounds, type HoldStyle, type Model } from '../model'
import type { BuildCtx } from './index'

function finish(ctx: BuildCtx, P: Parts, holdStyle: HoldStyle, info: Record<string, number> = {}): Model {
  return {
    key: '',
    assetId: ctx.entry.id,
    family: ctx.entry.family,
    rig: 'none',
    parts: P.list,
    sockets: { ...(ctx.entry.sockets ?? {}) },
    clips: ctx.entry.clips ?? {},
    poses: ctx.entry.poses ?? [],
    holdStyle,
    info,
    bounds: partBounds(P.list),
  }
}

function len(ctx: BuildCtx, fallback: number): number {
  return ctx.entry.size.length ?? ctx.entry.size.height ?? fallback
}

/** standin.lance: shaft, flattened blade, optional red tassel under the blade. */
export function buildLance(ctx: BuildCtx): Model {
  const L = len(ctx, 2.4)
  const P = new Parts()
  P.rod('shaft', PALETTE.wood, [0, 0, 0], [0, L - 0.28, 0], 0.025, { slot: 'shaft' })
  P.cone('blade', PALETTE.steel, [0, L - 0.28, 0], [0, L, 0], 0.045, { rz: 0.016, slot: 'blade' })
  if (ctx.params.tassel === true) P.sphere('tassel', PALETTE.red, [0, L - 0.36, 0], [0.065, 0.11, 0.065], { slot: 'tassel' })
  return finish(ctx, P, 'upright', { length: L })
}

/** standin.rod: a thin stick with a small hook (a mahout's goad). */
export function buildRod(ctx: BuildCtx): Model {
  const L = len(ctx, 0.6)
  const P = new Parts()
  P.rod('rod', PALETTE.wood, [0, 0, 0], [0, L, 0], 0.016)
  P.cone('hook', PALETTE.steel, [0, L - 0.02, 0], [0, L - 0.12, 0.06], 0.012)
  return finish(ctx, P, 'forward', { length: L })
}

/** standin.umbrella: the shwe hti. Pole, a wide canopy near the top, rim and finial. All gold. */
export function buildUmbrella(ctx: BuildCtx): Model {
  const L = len(ctx, 2.2)
  const W = ctx.entry.size.width ?? 1.7
  const tiers = typeof ctx.params.tiers === 'number' ? ctx.params.tiers : 1
  const top = L - 0.57
  const P = new Parts()
  P.rod('pole', PALETTE.gold, [0, 0, 0], [0, top, 0], 0.025, { slot: 'pole' })
  // the canopy rides a 'level' bone at the pole top that the timeline keeps upright, so it stays
  // flat over the king however the pole leans
  const lv = { bone: 'level', slot: 'canopy' }
  P.cyl('rim', PALETTE.gold, [0, 0, 0], W / 2, 0.08, lv)
  P.cone('canopy', PALETTE.gold, [0, -0.05, 0], [0, 0.3, 0], W / 2, lv)
  for (let i = 1; i < tiers; i++) P.cone(`canopy${i}`, PALETTE.gold, [0, 0.2 * i, 0], [0, 0.2 * i + 0.25, 0], (W / 2) * (1 - 0.25 * i), lv)
  P.cone('finial', PALETTE.gold, [0, 0.27, 0], [0, L - top, 0], 0.06, lv)
  const m = finish(ctx, P, 'aim', { length: L, levelY: top })
  m.bounds = partBounds(P.list, { level: new Matrix4().makeTranslation(0, top, 0) })
  return m
}

/** standin.banner: a tall pole with a red flag trailing behind it. */
export function buildBanner(ctx: BuildCtx): Model {
  const L = len(ctx, 3.0)
  const P = new Parts()
  P.rod('pole', PALETTE.wood, [0, 0, 0], [0, L, 0], 0.025, { slot: 'pole' })
  P.box('flag', PALETTE.red, [0, L - 0.5, -0.36], [0.03, 0.9, 0.7], { slot: 'flag' })
  P.sphere('knob', PALETTE.gold, [0, L + 0.03, 0], 0.04)
  return finish(ctx, P, 'upright', { length: L })
}

/** standin.bow: limbs in an arc, belly forward (+Z), with its string; the grip mid-way up. */
export function buildBow(ctx: BuildCtx): Model {
  const L = len(ctx, 1.25)
  const half = L / 2
  const P = new Parts()
  const pts = [-90, -50, -15, 15, 50, 90].map((d) => {
    const t = (d * Math.PI) / 180
    return [0, half + half * Math.sin(t), 0.13 * Math.cos(t) - 0.05] as [number, number, number]
  })
  for (let i = 0; i < pts.length - 1; i++) P.rod(`limb${i}`, PALETTE.wood, pts[i]!, pts[i + 1]!, 0.02)
  P.rod('string', PALETTE.white, pts[0]!, pts[pts.length - 1]!, 0.006)
  return finish(ctx, P, 'bow', { length: L })
}

/** standin.post: a wooden post with a cap. */
export function buildPost(ctx: BuildCtx): Model {
  const H = ctx.entry.size.height ?? 2.6
  const P = new Parts()
  P.cyl('post', PALETTE.wood, [0, H / 2, 0], 0.12, H)
  P.cyl('cap', PALETTE.wood, [0, H + 0.03, 0], 0.15, 0.06)
  return finish(ctx, P, 'carry', { height: H })
}

/** standin.rope_binding: rings round a person and the post behind him (variant tied, on his hip
 *  socket), or loose coils on the ground (variant cut). */
export function buildRope(ctx: BuildCtx): Model {
  const P = new Parts()
  const cut = ctx.look?.variant === 'cut'
  if (cut) {
    P.torus('coil0', PALETTE.rope, [0, 0.02, 0], 0.32, 0.26, 0.25)
    P.torus('coil1', PALETTE.rope, [0.12, 0.05, 0.05], 0.24, 0.2, 0.25)
    P.rod('end0', PALETTE.rope, [0.3, 0.02, 0.05], [0.75, 0.02, 0.2], 0.018)
    P.rod('end1', PALETTE.rope, [-0.25, 0.02, -0.1], [-0.6, 0.02, -0.45], 0.018)
  } else {
    for (const [i, y] of [0.05, 0.22, 0.4].entries()) P.torus(`ring${i}`, PALETTE.rope, [0, y, -0.1], 0.3, 0.28, 0.3)
  }
  return finish(ctx, P, 'carry')
}

/** standin.howdah: a low seat box (rails round the seat), plain wood or royal gold. */
export function buildHowdah(ctx: BuildCtx): Model {
  const L = ctx.entry.size.length ?? 1.75
  const W = ctx.entry.size.width ?? 1.3
  const rh = typeof ctx.params.rail_height === 'number' ? ctx.params.rail_height : 0.32
  const c = ctx.look?.variant === 'royal_gold' ? PALETTE.gold : PALETTE.lightwood
  const P = new Parts()
  P.box('floor', c, [0, 0.01, 0], [W, 0.02, L], { slot: 'body' })
  P.box('rail_f', c, [0, rh / 2, L / 2], [W, rh, 0.05], { slot: 'body' })
  P.box('rail_b', c, [0, rh / 2, -L / 2], [W, rh, 0.05], { slot: 'body' })
  for (const x of [1, -1]) {
    P.box(`rail_${x}`, c, [(x * W) / 2, rh / 2, 0], [0.05, rh, L], { slot: 'body' })
    for (const z of [1, -1]) P.cyl(`post_${x}_${z}`, c, [(x * W) / 2, (rh + 0.12) / 2, (z * L) / 2], 0.035, rh + 0.12)
  }
  return finish(ctx, P, 'carry', { length: L, width: W })
}

/** standin.palm: a toddy palm, trunk and a crown of fronds. */
export function buildPalm(ctx: BuildCtx): Model {
  const H = ctx.entry.size.height ?? 9
  const P = new Parts()
  P.rod('trunk', PALETTE.wood, [0, 0, 0], [0, H, 0], 0.2)
  P.sphere('crown', PALETTE.green, [0, H, 0], [1.2, 0.6, 1.2])
  for (let i = 0; i < 8; i++) {
    const a = (i / 8) * Math.PI * 2
    const dir = new Vector3(Math.sin(a), 0, Math.cos(a))
    const tip = new Vector3(0, H - 0.6, 0).add(dir.clone().multiplyScalar(2.1))
    P.add('box', `frond${i}`, PALETTE.green, [dir.x * 1.05, H - 0.2, dir.z * 1.05], [0.5, 0.06, 2.2], {
      rot: new Quaternion().setFromUnitVectors(new Vector3(0, 0, 1), tip.sub(new Vector3(0, H, 0)).normalize()),
    })
  }
  return finish(ctx, P, 'carry', { height: H })
}
