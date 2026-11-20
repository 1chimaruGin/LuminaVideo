/**
 * Phase 0 of exporting in the browser: how fast can this machine decode an upload, frame it
 * as an export does, and encode it — the work the render pool does now, measured here.
 *
 * A spike, not the feature. The picture is framed on a 2D canvas (the real one would be
 * WebGL), the sound is left out (the plan has the server mix it), and it runs on the page's
 * own thread (the real one would be a worker). Opened at /lab-export.html in the dev server;
 * not part of the app's build.
 */
import {
  ALL_FORMATS,
  BlobSource,
  BufferTarget,
  CanvasSource,
  Input,
  Mp4OutputFormat,
  Output,
  VideoSampleSink,
} from 'mediabunny'

/** Bits per pixel per frame for "Recommended" — `ffmpeg.BITS_PER_PIXEL` on the server. */
const RECOMMENDED_BPP = 0.065
const FPS = 30

export type LabResult = {
  width: number
  height: number
  seconds: number
  frames: number
  elapsed: number
  fps: number
  realtime: number
  bytes: number
  hardware: string
  error?: string
}

/** Whether this browser says it can encode the export in hardware, in software, or not. */
async function encoderSupport(width: number, height: number, bitrate: number): Promise<string> {
  const base = { codec: 'avc1.640028', width, height, bitrate, framerate: FPS }
  const ask = async (hardwareAcceleration: HardwareAcceleration) =>
    (await VideoEncoder.isConfigSupported({ ...base, hardwareAcceleration })).supported ?? false
  const [hw, sw] = await Promise.all([ask('prefer-hardware'), ask('prefer-software')])
  return hw ? 'hardware' : sw ? 'software only' : 'none'
}

export async function run(
  file: File,
  short: number,
  seconds: number,
  onProgress: (done: number) => void,
): Promise<{ result: LabResult; video: Blob | null }> {
  const width = short
  const height = Math.round((short * 16) / 9 / 2) * 2
  const bitrate = Math.round(width * height * FPS * RECOMMENDED_BPP)
  const hardware = await encoderSupport(width, height, bitrate)

  const input = new Input({ formats: ALL_FORMATS, source: new BlobSource(file) })
  const track = await input.getPrimaryVideoTrack()
  if (!track) throw new Error('no video track in that file')
  const start = await track.getFirstTimestamp()
  const end = start + Math.min(seconds, await track.computeDuration())

  //: The export's frame, and a small one the backdrop is blurred at — an eighth of the size,
  //: as the server's `place` does it, because blurring small is the same picture for less.
  const canvas = new OffscreenCanvas(width, height)
  const ctx = canvas.getContext('2d')!
  const small = new OffscreenCanvas(Math.round(width / 8), Math.round(height / 8))
  const sctx = small.getContext('2d')!

  const output = new Output({ format: new Mp4OutputFormat(), target: new BufferTarget() })
  const source = new CanvasSource(canvas, {
    codec: 'avc',
    bitrate,
    bitrateMode: 'variable',
    keyFrameInterval: 2,
    latencyMode: 'quality',
    //: Asked for only where the browser says it has it: asked for where it has not, the
    //: encoder refuses outright rather than falling back (Chrome on Linux, 21 November).
    hardwareAcceleration: hardware === 'hardware' ? 'prefer-hardware' : 'no-preference',
  })
  output.addVideoTrack(source, { frameRate: FPS })
  await output.start()

  //: The decoder left to choose: the library's advice, and hardware where there is some.
  const sink = new VideoSampleSink(track)
  const began = performance.now()
  let frames = 0
  for await (const sample of sink.samples(start, end)) {
    const sw = sample.displayWidth
    const sh = sample.displayHeight
    //: The backdrop: the picture covering the frame, blurred and darkened.
    const cover = Math.max(small.width / sw, small.height / sh)
    sctx.filter = 'blur(2px) brightness(0.88)'
    sample.draw(sctx, (small.width - sw * cover) / 2, (small.height - sh * cover) / 2, sw * cover, sh * cover)
    ctx.drawImage(small, 0, 0, width, height)
    //: The picture, fitted.
    const fit = Math.min(width / sw, height / sh)
    sample.draw(ctx, (width - sw * fit) / 2, (height - sh * fit) / 2, sw * fit, sh * fit)
    await source.add(sample.timestamp - start, sample.duration)
    sample.close()
    frames += 1
    if (frames % 30 === 0) onProgress((sample.timestamp - start) / (end - start))
  }
  await output.finalize()
  const elapsed = (performance.now() - began) / 1000
  const buffer = (output.target as BufferTarget).buffer
  const span = end - start
  return {
    result: {
      width,
      height,
      seconds: span,
      frames,
      elapsed,
      fps: frames / elapsed,
      realtime: span / elapsed,
      bytes: buffer?.byteLength ?? 0,
      hardware,
    },
    video: buffer ? new Blob([buffer], { type: 'video/mp4' }) : null,
  }
}

//: The page: a file, a size, a length, and the numbers.
const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T
const results: LabResult[] = []
;(window as unknown as { __lab: LabResult[] }).__lab = results

$('go').addEventListener('click', async () => {
  const file = $<HTMLInputElement>('file').files?.[0]
  if (!file) return
  const short = Number($<HTMLSelectElement>('size').value)
  const seconds = Number($<HTMLInputElement>('seconds').value)
  const log = $('log')
  log.textContent = 'Working…'
  try {
    const { result, video } = await run(file, short, seconds, (done) => {
      log.textContent = `Working… ${Math.round(done * 100)}%`
    })
    results.push(result)
    log.textContent =
      `${result.width}x${result.height}, ${result.seconds.toFixed(1)} s of video: ` +
      `${result.elapsed.toFixed(1)} s (${result.fps.toFixed(0)} frames/s, ` +
      `${result.realtime.toFixed(1)}x real time), ${(result.bytes / 2 ** 20).toFixed(1)} MB, ` +
      `encoder: ${result.hardware}`
    if (video) {
      const a = $<HTMLAnchorElement>('save')
      a.href = URL.createObjectURL(video)
      a.hidden = false
    }
  } catch (e) {
    const error = e instanceof Error ? e.message : String(e)
    results.push({ width: 0, height: 0, seconds: 0, frames: 0, elapsed: 0, fps: 0, realtime: 0, bytes: 0, hardware: '', error })
    log.textContent = `Failed: ${error}`
  }
})
