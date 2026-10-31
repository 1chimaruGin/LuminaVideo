/**
 * Made once per run: a short video for the projects the tests open. Drawn by ffmpeg rather
 * than checked in, so the repository carries no media and the clip is always a valid file.
 */
import { execFileSync } from 'node:child_process'
import { existsSync, mkdirSync } from 'node:fs'

import { CLIP, RUN_DIR } from './helpers'

export default function setup(): void {
  mkdirSync(RUN_DIR, { recursive: true })
  if (existsSync(CLIP)) return
  execFileSync(
    'ffmpeg',
    [
      '-hide_banner',
      '-loglevel',
      'error',
      '-f',
      'lavfi',
      '-i',
      'testsrc2=size=640x360:rate=30:duration=12',
      '-f',
      'lavfi',
      '-i',
      'sine=frequency=440:duration=12',
      '-c:v',
      'libx264',
      '-preset',
      'ultrafast',
      '-pix_fmt',
      'yuv420p',
      '-c:a',
      'aac',
      '-shortest',
      CLIP,
    ],
    { stdio: 'inherit' },
  )
}
