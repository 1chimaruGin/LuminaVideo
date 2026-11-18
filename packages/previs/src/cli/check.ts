/**
 * pnpm --filter @lumina/previs check [files…]
 * Checks the catalogue and every example (or the given shot / scene files), plans each shot and
 * evaluates its first and last frame. Exits 1 on any problem.
 */
import { readdirSync } from 'node:fs'
import { join, relative, resolve } from 'node:path'
import { performance } from 'node:perf_hooks'
import { Catalogue } from '../catalogue'
import { resolveShot } from '../resolve'
import { evaluate, frameTime, makePlan } from '../timeline'
import type { Problem, SceneFile, ShotFile } from '../types'
import { checkCatalogue, checkScene, checkShot } from '../validate'
import { loadCatalogueFiles, loadShot, PACKAGE_DIR, readJson } from '../node/load'

const args = process.argv.slice(2).filter((a) => a !== '--')
const allowPending = args.includes('--allow-pending')
const base = process.env.INIT_CWD ?? process.cwd()
const files = args.filter((a) => !a.startsWith('--')).map((f) => resolve(base, f))
const targets = files.length ? files : readdirSync(join(PACKAGE_DIR, 'examples')).filter((f) => f.endsWith('.json')).map((f) => join(PACKAGE_DIR, 'examples', f))

const catFiles = loadCatalogueFiles()
const problems: Problem[] = checkCatalogue(catFiles)
const cat = new Catalogue(
  catFiles.map((c) => c.entry),
  { allowPending },
)
let shots = 0
for (const path of targets.sort()) {
  const rel = relative(PACKAGE_DIR, path)
  const doc = readJson<{ version?: string }>(path)
  if (doc.version === 'previs-scene/1') {
    problems.push(...checkScene(doc as SceneFile, cat, rel))
    continue
  }
  const l = loadShot(path)
  const ps = checkShot(l.shot as ShotFile, cat, { file: rel, scene: l.scene, sceneFile: l.scenePath && relative(PACKAGE_DIR, l.scenePath) })
  problems.push(...ps)
  if (ps.length) continue
  shots++
  try {
    const t0 = performance.now()
    const r = resolveShot(l.shot, l.scene)
    const plan = makePlan(r, cat)
    const tp = performance.now() - t0
    evaluate(plan, frameTime(r, 0))
    evaluate(plan, frameTime(r, r.frames - 1))
    const crowd = plan.crowds.reduce((s, c) => s + c.members.length, 0)
    console.log(
      `${rel}: ${r.frames} frames @ ${r.fps} fps, ${r.width}×${r.height}, ${plan.nodes.size} nodes, ${crowd} in crowds, plan ${tp.toFixed(0)} ms` +
        (r.warnings.length ? `\n  warning: ${r.warnings.join('\n  warning: ')}` : ''),
    )
  } catch (e) {
    problems.push({ path: rel, message: (e as Error).message })
  }
}
for (const p of problems) console.log(`✗ ${p.path}: ${p.message}`)
console.log(`${catFiles.length} assets, ${shots} shots, ${problems.length} problems`)
process.exit(problems.length ? 1 : 0)
