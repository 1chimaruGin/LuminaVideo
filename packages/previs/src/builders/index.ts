/** Builder registry: every `builder` name a catalogue entry may use. */
import type { Model } from '../model'
import type { AssetEntry, Look } from '../types'
import { buildPerson } from './person'
import { buildBanner, buildBow, buildHowdah, buildLance, buildPalm, buildPost, buildRod, buildRope, buildUmbrella } from './props'
import { buildQuadruped } from './quadruped'
import { buildAirfield, buildBottle, buildCityStreet, buildCyclorama, buildPalaceCourtyard, buildRiversideRoad } from './sets'
import { buildCar, buildPlane } from './vehicles'

export interface BuildCtx {
  entry: AssetEntry
  /** source.params, then the shot's params on top */
  params: Record<string, unknown>
  look?: Look
  seed?: number
}

export const BUILDERS: Record<string, (ctx: BuildCtx) => Model> = {
  'standin.person': buildPerson,
  'standin.quadruped': buildQuadruped,
  'standin.lance': buildLance,
  'standin.rod': buildRod,
  'standin.umbrella': buildUmbrella,
  'standin.banner': buildBanner,
  'standin.bow': buildBow,
  'standin.post': buildPost,
  'standin.rope_binding': buildRope,
  'standin.howdah': buildHowdah,
  'standin.palm': buildPalm,
  'standin.car': buildCar,
  'standin.plane': buildPlane,
  'product.bottle': buildBottle,
  'set.riverside_road': buildRiversideRoad,
  'set.palace_courtyard': buildPalaceCourtyard,
  'set.city_street': buildCityStreet,
  'set.airfield': buildAirfield,
  'set.cyclorama': buildCyclorama,
}

/** Procedural clip sources the engine can play (catalogue clips use `proc:<name>`). */
export const PROC_CLIPS = new Set(['walk', 'march', 'run', 'throw', 'wave', 'shoot_bow', 'quad_walk', 'quad_trot', 'wheels', 'propeller'])

/** Apply a look's tint (material slot → colour) to a model, in place. */
export function applyTint(model: Model, look?: Look): Model {
  if (!look?.tint) return model
  for (const p of model.parts) if (p.slot && look.tint[p.slot]) p.color = look.tint[p.slot]!
  return model
}
