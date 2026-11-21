/** Headless render: same file, same frame → the same PNG bytes. Needs Playwright's Chromium
 *  (headless shell 1.62, already installed for apps/web's e2e tests); set PREVIS_SKIP_BROWSER=1
 *  to skip where there is none. */
import { createHash } from 'node:crypto'
import { join } from 'node:path'
import { chromium, type Browser, type Page } from 'playwright-core'
import { afterAll, beforeAll, describe, expect, it } from 'vitest'
import { bundleBrowser, CHROMIUM_ARGS } from '../src/node/browser'
import { PACKAGE_DIR } from '../src/node/load'
import { existsSync, readFileSync } from 'node:fs'
import { entries, example } from './helpers'

const MODELS = ['assets/person/ual1_standard.glb', 'assets/person/base_male_quaternius.glb', 'assets/quadruped/horse_quaternius.glb']
const haveModels = MODELS.every((f) => existsSync(join(PACKAGE_DIR, f)))
const files = () => Object.fromEntries(MODELS.map((f) => [f, readFileSync(join(PACKAGE_DIR, f)).toString('base64')]))
const CC0 = Object.fromEntries(['soldier', 'archer', 'bannerman', 'mahout', 'guard', 'general', 'king'].map((r) => [r, 'person/base_male_cc0']))

const skip = process.env.PREVIS_SKIP_BROWSER === '1'

describe.skipIf(skip)('headless render', () => {
  let browser: Browser
  let page: Page

  beforeAll(async () => {
    const bundle = await bundleBrowser(join(PACKAGE_DIR, 'out', '.bundle-test'))
    browser = await chromium.launch({ args: CHROMIUM_ARGS })
    page = await browser.newPage()
    await page.setContent('<!doctype html><canvas id="c"></canvas>')
    await page.addScriptTag({ path: bundle })
  })

  afterAll(async () => {
    await browser?.close()
  })

  const init = (name: string) => {
    const l = example(name)
    return page.evaluate((p) => window.previs.init(p), { shot: l.shot, scene: l.scene, entries, size: { width: 320, height: 180 } })
  }
  const hash = async (pass: string, i: number) => {
    const url = await page.evaluate(([p, k]) => window.previs.frame(p as never, k as number), [pass, i] as const)
    return createHash('sha256').update(url).digest('hex')
  }

  it('S02 builds fast and renders the same frame identically, again and after a fresh build', async () => {
    const info = await init('anawrahta_p2_s02_march.json')
    expect(info.planMs + info.buildMs).toBeLessThan(2000)
    expect(info.crowdMembers).toBeGreaterThan(190)
    const a = await hash('ref', 40)
    await hash('depth', 3)
    const b = await hash('ref', 40)
    expect(b).toBe(a)
    await init('anawrahta_p2_s02_march.json')
    expect(await hash('ref', 40)).toBe(a)
    expect(await hash('ref', 41)).not.toBe(a)
  })

  it.skipIf(!haveModels)('rigged models render identically again and after a fresh build', async () => {
    const l = example('horse_ride.json')
    const go = () => page.evaluate((p) => window.previs.init(p), { shot: l.shot, entries, files: files(), size: { width: 320, height: 180 } })
    await go()
    const a = await hash('ref', 100)
    await hash('depth', 5)
    expect(await hash('ref', 100)).toBe(a)
    await go()
    expect(await hash('ref', 100)).toBe(a)
  })

  it.skipIf(!haveModels)('S02 with 239 CC0 soldiers: scene build < 5 s, frame < 1 s at 1024×576', async () => {
    const l = example('anawrahta_p2_s02_march.json')
    const shot = { ...l.shot, cast: { ...l.shot.cast, ...CC0 } }
    const info = await page.evaluate((p) => window.previs.init(p), { shot, entries, files: files() })
    expect(info.crowdMembers).toBe(239)
    const build = info.loadMs + info.planMs + info.buildMs + info.compileMs
    expect(build).toBeLessThan(5000)
    const ms: number[] = []
    for (const i of [20, 21, 22]) {
      const t = performance.now()
      await page.evaluate((k) => window.previs.frame('ref', k), i)
      ms.push(performance.now() - t)
    }
    const perFrame = ms.reduce((x, y) => x + y) / ms.length
    console.log(`S02 CC0: models ${info.loadMs.toFixed(0)} ms + plan ${info.planMs.toFixed(0)} + three ${info.buildMs.toFixed(0)} + compile ${info.compileMs.toFixed(0)} = ${build.toFixed(0)} ms; ${perFrame.toFixed(0)} ms per frame (render + PNG + transfer)`)
    expect(perFrame).toBeLessThan(1000)
  })

  it('depth, masks and normals are stable too', async () => {
    await init('ad_bottle_orbit.json')
    for (const pass of ['depth', 'masks', 'normals', 'edges']) expect(await hash(pass, 30)).toBe(await hash(pass, 30))
  })
})
