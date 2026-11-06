/**
 * Made once per run: a short video for the projects the tests open. Drawn by ffmpeg rather
 * than checked in, so the repository carries no media and the clip is always a valid file.
 */
import { execFileSync } from 'node:child_process'
import { existsSync, mkdirSync } from 'node:fs'

import { CLIP, LONG_CLIP, RUN_DIR } from './helpers'

export default function setup(): void {
  mkdirSync(RUN_DIR, { recursive: true })
  if (!existsSync(LONG_CLIP)) long()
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

/** The video split into episodes: a tone with a pause in the middle, where the cut belongs. */
function long(): void {
  execFileSync(
    'ffmpeg',
    [
      '-hide_banner',
      '-loglevel',
      'error',
      '-f',
      'lavfi',
      '-i',
      'testsrc2=size=640x360:rate=30:duration=40',
      '-f',
      'lavfi',
      '-i',
      'sine=frequency=330:duration=40',
      '-af',
      "volume='if(between(t,18,22),0,1)':eval=frame",
      '-c:v',
      'libx264',
      '-preset',
      'ultrafast',
      '-g',
      '30',
      '-keyint_min',
      '30',
      '-sc_threshold',
      '0',
      '-pix_fmt',
      'yuv420p',
      '-c:a',
      'aac',
      '-shortest',
      LONG_CLIP,
    ],
    { stdio: 'inherit' },
  )
}
