/** Node side of headless rendering: bundle the browser engine, and the Chromium flags we need. */
import { join } from 'node:path'
import { build } from 'vite'
import { PACKAGE_DIR } from './load'

/** Bundle src/render/browser.ts (with three and the engine) into one IIFE script. */
export async function bundleBrowser(outDir: string): Promise<string> {
  await build({
    root: PACKAGE_DIR,
    logLevel: 'warn',
    configFile: false,
    build: {
      outDir,
      emptyOutDir: true,
      minify: false,
      lib: { entry: join(PACKAGE_DIR, 'src/render/browser.ts'), formats: ['iife'], name: 'previsBundle', fileName: () => 'previs.js' },
    },
  })
  return join(outDir, 'previs.js')
}

export const CHROMIUM_ARGS = ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist', '--enable-webgl']

