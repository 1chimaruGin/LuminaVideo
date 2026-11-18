/**
 * pnpm --filter @lumina/previs clips <asset id> [clip …] [--feet bone,bone]
 * Measures a glTF asset's looping locomotion clips at its catalogue size: the speed the planted
 * foot slides back at when the clip plays in place, and stride = speed × duration. Put stride (and
 * a speed range) in the catalogue's clips so the engine plays the clip at phase = distance / stride
 * and feet don't slide. Default feet: ball_l, ball_r (humanoid); FF.L, FFB.L, FF.R, FFB.R (quadruped).
 */
import { Catalogue } from '../catalogue'
import { measureClip } from '../gltf/asset'
import { loadGltfAssets } from '../gltf/load'
import { cacheResolver } from '../node/assets'
import { loadCatalogueFiles } from '../node/load'

const args = process.argv.slice(2).filter((a) => a !== '--')
const fi = args.indexOf('--feet')
const feetArg = fi >= 0 ? args.splice(fi, 2)[1]!.split(',') : undefined
const [id, ...names] = args
if (!id) {
  console.error('usage: clips <asset id> [clip …] [--feet bone,bone]')
  process.exit(1)
}
const cat = new Catalogue(loadCatalogueFiles().map((c) => c.entry), { allowPending: true })
await loadGltfAssets(cat, [id], cacheResolver(), { textures: false })
const asset = cat.gltf.get(id)
if (!asset) throw new Error(`${id} is not a glTF asset`)
const feet = feetArg ?? (asset.entry.family === 'quadruped' ? ['FF.L', 'FFB.L', 'FF.R', 'FFB.R'] : ['ball_l', 'ball_r'])
const list = names.length ? names : [...asset.clips.keys()].filter((n) => /walk|run|jog|sprint|gallop|trot/i.test(n) && !n.includes('|'))
for (const n of list) {
  const m = measureClip(asset, n, feet)
  console.log(`${n}: speed ${m.speed.toFixed(3)} m/s, stride ${m.stride.toFixed(3)} m, duration ${m.duration.toFixed(3)} s`)
}
