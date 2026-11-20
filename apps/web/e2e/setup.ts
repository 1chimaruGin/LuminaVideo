/**
 * Made once per run: the videos the tests open. Drawn by ffmpeg rather than checked in, so the
 * repository carries no media and every clip is always a valid file.
 */
import { execFileSync } from 'node:child_process'
import { existsSync, mkdirSync } from 'node:fs'

import { CLIP, LONG_CLIP, RUN_DIR } from './helpers'

/** A test picture and a tone, `seconds` long, with a keyframe every `gop` frames if given. */
function draw(out: string, seconds: number, gop?: number): void {
  if (existsSync(out)) return
  execFileSync(
    'ffmpeg',
    [
      '-hide_banner',
      '-loglevel',
      'error',
      '-f',
      'lavfi',
      '-i',
      `testsrc2=size=640x360:rate=30:duration=${seconds}`,
      '-f',
      'lavfi',
      '-i',
      `sine=frequency=440:duration=${seconds}`,
      '-c:v',
      'libx264',
      '-preset',
      'ultrafast',
      ...(gop ? ['-g', String(gop), '-keyint_min', String(gop)] : []),
      '-pix_fmt',
      'yuv420p',
      '-c:a',
      'aac',
      '-shortest',
      out,
    ],
    { stdio: 'inherit' },
  )
}

export default function setup(): void {
  mkdirSync(RUN_DIR, { recursive: true })
  draw(CLIP, 12)
  //: Long enough to split into episodes of at least ten seconds, and a place to cut every
  //: second: a typed time then lands exactly where it was typed.
  draw(LONG_CLIP, 36, 30)
}
