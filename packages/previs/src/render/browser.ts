/**
 * Browser entry for headless rendering: the Node CLI bundles this file, loads it into Chromium
 * and drives it frame by frame through window.previs. No clock: a frame is rendered when asked.
 */
import { Catalogue } from '../catalogue'
import { loadGltfAssets, memoryResolver, referencedAssets } from '../gltf/load'
import { resolveShot } from '../resolve'
import { makePlan } from '../timeline'
import type { AssetEntry, SceneFile, ShotFile } from '../types'
import { PrevisView, type RenderPass } from './view'

export interface InitPayload {
  shot: ShotFile
  scene?: SceneFile
  entries: AssetEntry[]
  allowPending?: boolean
  shadows?: boolean
  logDepth?: boolean
  /** override the shot's resolution (preview, tests) */
  size?: { width: number; height: number }
  /** model files by catalogue path, base64 (the CLI reads and sha256-checks them) */
  files?: Record<string, string>
}

export interface InitResult {
  /** glTF parse time */
  loadMs: number
  frames: number
  fps: number
  width: number
  height: number
  t0: number
  planMs: number
  buildMs: number
  compileMs: number
  depthFitMs: number
  instances: number
  batches: number
  crowdMembers: number
  depth: { near: number; far: number }
  passes: string[]
  warnings: string[]
  renderer: string
}

let view: PrevisView | null = null

async function init(p: InitPayload): Promise<InitResult> {
  view?.dispose()
  const tl = performance.now()
  const cat = new Catalogue(p.entries, { allowPending: p.allowPending })
  const files: Record<string, ArrayBuffer> = {}
  for (const [k, v] of Object.entries(p.files ?? {})) files[k] = Uint8Array.from(atob(v), (c) => c.charCodeAt(0)).buffer
  await loadGltfAssets(cat, referencedAssets(cat, p.shot, p.scene), memoryResolver(files))
  const loadMs = performance.now() - tl
  const t0 = performance.now()
  const doc = resolveShot(p.shot, p.scene)
  if (p.size) {
    doc.width = p.size.width
    doc.height = p.size.height
  }
  const plan = makePlan(doc, cat)
  const planMs = performance.now() - t0
  const canvas = document.getElementById('c') as HTMLCanvasElement
  canvas.width = doc.width
  canvas.height = doc.height
  view = new PrevisView(plan, canvas, { shadows: p.shadows, logDepth: p.logDepth })
  const t1 = performance.now()
  view.setFrame(0)
  view.compile()
  const compileMs = performance.now() - t1
  const t2 = performance.now()
  const depth = doc.passes.includes('depth') || doc.passes.includes('edges') ? view.fitDepth() : view.depthRange
  const depthFitMs = performance.now() - t2
  const gl = view.renderer.getContext()
  const dbg = gl.getExtension('WEBGL_debug_renderer_info')
  return {
    loadMs,
    frames: doc.frames,
    fps: doc.fps,
    width: doc.width,
    height: doc.height,
    t0: doc.t0,
    planMs,
    buildMs: view.stats.buildMs,
    compileMs,
    depthFitMs,
    instances: view.stats.instances,
    batches: view.stats.batches,
    crowdMembers: view.stats.crowdMembers,
    depth,
    passes: doc.passes,
    warnings: doc.warnings,
    renderer: dbg ? String(gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL)) : 'webgl',
  }
}

/** Render frame i of a pass; returns a PNG data URL. */
function frame(pass: RenderPass, i: number): string {
  if (!view) throw new Error('call init first')
  view.setFrame(i)
  view.render(pass)
  return (view.renderer.domElement as HTMLCanvasElement).toDataURL('image/png')
}

declare global {
  interface Window {
    previs: { init: typeof init; frame: typeof frame; view: () => PrevisView | null }
  }
}

window.previs = { init, frame, view: () => view }
