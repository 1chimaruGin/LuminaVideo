/** Preview: pick an example shot, scrub its frames, switch passes. Same engine as the CLI. */
import { Catalogue } from '../src/catalogue'
import { loadGltfAssets, referencedAssets, type AssetResolver } from '../src/gltf/load'
import { resolveShot } from '../src/resolve'
import { makePlan, frameTime } from '../src/timeline'
import { PrevisView, type RenderPass } from '../src/render/view'
import type { AssetEntry, SceneFile, ShotFile } from '../src/types'

const files = import.meta.glob<{ default: ShotFile | SceneFile }>('../examples/*.json', { eager: true })
const assets = import.meta.glob<{ default: AssetEntry }>('../catalogue/**/*.json', { eager: true })
const entries = Object.values(assets).map((m) => m.default)
// the local model cache (gitignored): served by Vite, fetched by catalogue path, sha256-checked
const modelUrls = import.meta.glob<string>('../assets/**/*.glb', { query: '?url', import: 'default', eager: true })
const resolver: AssetResolver = async (file) => {
  const url = modelUrls[`../${file}`]
  if (!url) throw new Error(`${file} is not in the local model cache (see assets.manifest.json)`)
  return (await fetch(url)).arrayBuffer()
}
const casts = import.meta.glob<{ default: { cast: Record<string, unknown> } }>('../examples/casts/*.json', { eager: true })
const scenes = Object.entries(files).filter(([, m]) => m.default.version === 'previs-scene/1')
const shots = Object.entries(files).filter(([, m]) => m.default.version === 'previs/1')

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T
const shotSel = $<HTMLSelectElement>('shot')
const castSel = $<HTMLSelectElement>('cast')
const passSel = $<HTMLSelectElement>('pass')
const scrub = $<HTMLInputElement>('scrub')
const info = $<HTMLDivElement>('info')
const timeEl = $<HTMLSpanElement>('time')
for (const [path, m] of shots) shotSel.add(new Option(m.default.id, path))
castSel.add(new Option('shot’s own cast', ''))
for (const path of Object.keys(casts)) castSel.add(new Option(path.split('/').pop()!.replace('.json', ''), path))

function sceneFor(shot: ShotFile): SceneFile | undefined {
  if (!shot.scene) return undefined
  const name = shot.scene.split('/').pop()!
  const hit = scenes.find(([p, m]) => p.endsWith(`/${name}`) || m.default.id === shot.scene)
  return hit?.[1].default as SceneFile | undefined
}

let view: PrevisView | null = null
let playing = 0

async function load(): Promise<void> {
  view?.dispose()
  view = null
  const base = files[shotSel.value]!.default as ShotFile
  const extra = castSel.value ? (casts[castSel.value]!.default.cast as ShotFile['cast']) : undefined
  const shot = extra ? { ...base, cast: { ...(base.cast ?? {}), ...extra } } : base
  try {
    const t0 = performance.now()
    const cat = new Catalogue(entries)
    const scene = sceneFor(shot)
    info.textContent = 'loading models…'
    await loadGltfAssets(cat, referencedAssets(cat, shot, scene), resolver)
    const doc = resolveShot(shot, scene)
    const plan = makePlan(doc, cat)
    const canvas = $<HTMLCanvasElement>('c')
    const fresh = canvas.cloneNode() as HTMLCanvasElement
    canvas.replaceWith(fresh)
    fresh.width = doc.width
    fresh.height = doc.height
    view = new PrevisView(plan, fresh)
    const depth = view.fitDepth()
    scrub.max = String(doc.frames - 1)
    scrub.value = '0'
    info.className = ''
    info.textContent =
      `${doc.frames} frames @ ${doc.fps} fps, ${doc.width}×${doc.height}, built in ${(performance.now() - t0).toFixed(0)} ms, ` +
      `${view.stats.instances} instances, depth ${depth.near.toFixed(2)}–${depth.far.toFixed(2)} m` +
      (doc.warnings.length ? `\n${doc.warnings.join('\n')}` : '')
    draw()
  } catch (e) {
    info.className = 'err'
    info.textContent = String(e)
  }
}

function draw(): void {
  if (!view) return
  const i = Number(scrub.value)
  view.setFrame(i)
  view.render(passSel.value as RenderPass)
  timeEl.textContent = `frame ${i + 1} · t ${frameTime(view.plan.doc, i).toFixed(3)} s`
}

shotSel.onchange = () => void load()
castSel.onchange = () => void load()
passSel.onchange = draw
scrub.oninput = draw
$<HTMLButtonElement>('play').onclick = () => {
  if (playing) {
    clearInterval(playing)
    playing = 0
    return
  }
  playing = window.setInterval(() => {
    if (!view) return
    scrub.value = String((Number(scrub.value) + 1) % view.plan.doc.frames)
    draw()
  }, 1000 / 24)
}
void load()
