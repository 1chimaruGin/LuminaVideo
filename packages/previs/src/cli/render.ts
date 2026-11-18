/**
 * pnpm --filter @lumina/previs render <shot.json> [--out <dir>] [--passes ref,depth,...]
 *        [--frames N] [--size 1024x576] [--no-shadows] [--allow-pending] [--cast casts/x.json]
 *
 * Checks the shot, bundles the engine for the browser, opens it in headless Chromium (Playwright,
 * WebGL on SwiftShader when there is no GPU) and renders every frame on request (no real-time
 * clock), writing <out>/<pass>/f_0001.png… and <out>/<pass>.mp4, plus first_frame.png /
 * last_frame.png. Paths are relative to where you ran pnpm.
 */
import { spawnSync } from 'node:child_process'
import { copyFileSync, mkdirSync, rmSync, writeFileSync } from 'node:fs'
import { join, relative, resolve } from 'node:path'
import { performance } from 'node:perf_hooks'
import { chromium } from 'playwright-core'
import { bundleBrowser, CHROMIUM_ARGS } from '../node/browser'
import { Catalogue } from '../catalogue'
import type { InitResult } from '../render/browser'
import type { RenderPass } from '../render/view'
import type { PassName, ShotFile } from '../types'
import { checkShot } from '../validate'
import { loadCatalogueFiles, loadShot, PACKAGE_DIR, readJson } from '../node/load'
import { cacheResolver } from '../node/assets'
import { gltfFiles, referencedAssets, verified } from '../gltf/load'

interface Args {
  shot: string
  out?: string
  passes?: PassName[]
  frames?: number
  size?: { width: number; height: number }
  shadows: boolean
  allowPending: boolean
  /** a cast file ({"cast": {...}}) merged over the shot's cast: switch stand-ins and CC0 models */
  cast?: string
}

function parseArgs(argv: string[]): Args {
  const base = process.env.INIT_CWD ?? process.cwd()
  const a: Args = { shot: '', shadows: true, allowPending: false }
  for (let i = 0; i < argv.length; i++) {
    const x = argv[i]!
    if (x === '--') continue
    else if (x === '--out') a.out = resolve(base, argv[++i]!)
    else if (x === '--passes') a.passes = argv[++i]!.split(',') as PassName[]
    else if (x === '--frames') a.frames = Number(argv[++i])
    else if (x === '--size') {
      const [w, h] = argv[++i]!.split('x').map(Number)
      a.size = { width: w!, height: h! }
    } else if (x === '--no-shadows') a.shadows = false
    else if (x === '--allow-pending') a.allowPending = true
    else if (x === '--cast') a.cast = resolve(base, argv[++i]!)
    else if (x.startsWith('--')) throw new Error(`unknown option ${x}`)
    else a.shot = resolve(base, x)
  }
  if (!a.shot) throw new Error('usage: render <shot.json> [--out dir] [--passes ref,depth] [--frames N] [--size WxH]')
  return a
}

function ffmpeg(dir: string, fps: number, out: string): void {
  const r = spawnSync('ffmpeg', ['-y', '-loglevel', 'error', '-framerate', String(fps), '-i', join(dir, 'f_%04d.png'), '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '14', '-movflags', '+faststart', out], {
    stdio: 'inherit',
  })
  if (r.status !== 0) throw new Error(`ffmpeg failed for ${out}`)
}

async function main(): Promise<void> {
  const args = parseArgs(process.argv.slice(2))
  const T0 = performance.now()
  const catFiles = loadCatalogueFiles()
  const cat = new Catalogue(
    catFiles.map((c) => c.entry),
    { allowPending: args.allowPending },
  )
  const l = loadShot(args.shot)
  if (args.cast) l.shot = { ...l.shot, cast: { ...(l.shot.cast ?? {}), ...readJson<{ cast: ShotFile['cast'] }>(args.cast).cast } }
  const problems = checkShot(l.shot, cat, { file: relative(process.env.INIT_CWD ?? process.cwd(), args.shot), scene: l.scene, sceneFile: l.scenePath })
  if (problems.length) {
    for (const p of problems) console.error(`✗ ${p.path}: ${p.message}`)
    process.exit(1)
  }
  // model files: from the local cache, sha256-checked here (and again in the browser)
  const files: Record<string, string> = {}
  const resolve = verified(cacheResolver())
  const used = referencedAssets(cat, l.shot, l.scene)
  for (const id of used) cat.checkLicense(id)
  for (const f of gltfFiles(cat, used)) {
    files[f.file] = Buffer.from(await resolve(f.file, f.sha256)).toString('base64')
  }
  const out = args.out ?? join(PACKAGE_DIR, 'out', l.shot.id + (args.cast ? `__${args.cast.split('/').pop()!.replace('.json', '')}` : ''))
  mkdirSync(out, { recursive: true })
  const bundle = await bundleBrowser(join(PACKAGE_DIR, 'out', '.bundle'))
  const browser = await chromium.launch({ args: CHROMIUM_ARGS })
  try {
    const page = await browser.newPage()
    page.on('pageerror', (e) => console.error('page error:', e.message))
    await page.setContent('<!doctype html><html><body style="margin:0;background:#000"><canvas id="c"></canvas></body></html>')
    await page.addScriptTag({ path: bundle })
    const shot = { ...l.shot, ...(args.passes ? { outputs: { ...(l.shot.outputs ?? {}), passes: args.passes } } : {}) }
    const info: InitResult = await page.evaluate(
      (p) => window.previs.init(p),
      { shot, scene: l.scene, entries: catFiles.map((c) => c.entry), allowPending: args.allowPending, shadows: args.shadows, size: args.size, files },
    )
    const frames = Math.min(info.frames, args.frames ?? info.frames)
    console.log(
      `${l.shot.id}: ${frames}/${info.frames} frames @ ${info.fps} fps, ${info.width}×${info.height} on ${info.renderer}\n` +
        `  models ${info.loadMs.toFixed(0)} ms, scene build ${(info.planMs + info.buildMs).toFixed(0)} ms (plan ${info.planMs.toFixed(0)} + three ${info.buildMs.toFixed(0)}), ` +
        `shader compile ${info.compileMs.toFixed(0)} ms, depth fit ${info.depthFitMs.toFixed(0)} ms ` +
        `[near ${info.depth.near.toFixed(2)} m, far ${info.depth.far.toFixed(2)} m]\n` +
        `  ${info.instances} instances in ${info.batches} instanced meshes, ${info.crowdMembers} crowd members`,
    )
    for (const w of info.warnings) console.log(`  warning: ${w}`)
    const passes = info.passes as PassName[]
    const videoPasses = passes.filter((p): p is RenderPass => p !== 'first_frame' && p !== 'last_frame')
    const timings: Record<string, number> = {}
    const write = (path: string, url: string) => writeFileSync(path, Buffer.from(url.slice(url.indexOf(',') + 1), 'base64'))
    for (const pass of videoPasses) {
      const dir = join(out, pass)
      rmSync(dir, { recursive: true, force: true })
      mkdirSync(dir, { recursive: true })
      const t = performance.now()
      for (let i = 0; i < frames; i++) {
        const url = await page.evaluate(([ps, k]) => window.previs.frame(ps as RenderPass, k as number), [pass, i] as const)
        write(join(dir, `f_${String(i + 1).padStart(4, '0')}.png`), url)
      }
      timings[pass] = (performance.now() - t) / frames
      ffmpeg(dir, info.fps, join(out, `${pass}.mp4`))
    }
    for (const [name, idx] of [
      ['first_frame', 0],
      ['last_frame', info.frames - 1],
    ] as const) {
      if (!passes.includes(name)) continue
      const f = name === 'first_frame' ? 1 : frames
      if (videoPasses.includes('ref') && (name === 'first_frame' || frames === info.frames)) copyFileSync(join(out, 'ref', `f_${String(f).padStart(4, '0')}.png`), join(out, `${name}.png`))
      else write(join(out, `${name}.png`), await page.evaluate((k) => window.previs.frame('ref', k), idx))
    }
    console.log(`  per frame: ${Object.entries(timings).map(([k, v]) => `${k} ${v.toFixed(0)} ms`).join(', ')} (render + PNG + transfer)`)
    console.log(`  wrote ${relative(process.env.INIT_CWD ?? process.cwd(), out)} in ${((performance.now() - T0) / 1000).toFixed(1)} s`)
  } finally {
    await browser.close()
  }
}

main().catch((e) => {
  console.error(e instanceof Error ? e.message : e)
  process.exit(1)
})
