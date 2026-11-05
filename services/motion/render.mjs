/**
 * Render one Series episode: `node render.mjs <props.json> <files-dir> <out.mp4>`.
 *
 * The episode's pictures, voice and music are in <files-dir>; they are served to the composition as
 * `public/ep/`, beside the sounds and the mark every episode shares. Progress goes to stdout as
 * `progress <0..1>` lines, the last line is `done <out>`.
 */
import { bundle } from '@remotion/bundler'
import { renderMedia, selectComposition } from '@remotion/renderer'
import { cpSync, mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = fileURLToPath(new URL('.', import.meta.url))
const [propsPath, filesDir, out] = process.argv.slice(2)
if (!propsPath || !filesDir || !out) {
  console.error('usage: node render.mjs <props.json> <files-dir> <out.mp4>')
  process.exit(2)
}
const inputProps = { ...JSON.parse(readFileSync(propsPath, 'utf8')), dir: 'ep' }
const pub = mkdtempSync(join(tmpdir(), 'lumina-motion-'))
try {
  cpSync(join(here, 'public'), pub, { recursive: true })
  cpSync(resolve(filesDir), join(pub, 'ep'), { recursive: true })
  const serveUrl = await bundle({ entryPoint: join(here, 'src/index.ts'), publicDir: pub })
  //: Which composition draws it: the episode's props name it; Could You Survive? is the default.
  const composition = await selectComposition({ serveUrl, id: inputProps.composition || 'Survive', inputProps })
  let last = -1
  await renderMedia({
    composition,
    serveUrl,
    codec: 'h264',
    crf: 20,
    outputLocation: resolve(out),
    inputProps,
    concurrency: 2,
    onProgress: ({ progress }) => {
      const p = Math.floor(progress * 20) / 20
      if (p !== last) {
        last = p
        console.log(`progress ${p}`)
      }
    },
  })
  console.log(`done ${resolve(out)}`)
} finally {
  rmSync(pub, { recursive: true, force: true })
}
