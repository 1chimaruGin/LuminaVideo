/**
 * The picture of an export, made in this browser from the server's description
 * (`./plan.ts`): every frame decoded from its upload, framed, captioned, marked, encoded —
 * and put with the sound the server mixed for it. A worker, so the editor stays responsive.
 *
 * The uploads are read as they are needed, by range, never fetched whole; the captions are
 * fetched as files but decoded only while on screen — three hundred full-frame captions held
 * decoded would be over a gigabyte. The sound is the server's packets copied in, not decoded
 * and encoded again.
 */
import {
  ALL_FORMATS,
  BufferTarget,
  CanvasSource,
  EncodedAudioPacketSource,
  EncodedPacketSink,
  Input,
  Mp4OutputFormat,
  Output,
  UrlSource,
  VideoSampleSink,
} from 'mediabunny'

import { backdrop, captionAt, coverCrop, frameTimes, markRect, pictureRect, type Plan } from './plan'

/** Where each file the description names is fetched from, and whether it takes the session. */
export type Links = Record<string, { url: string; credentials: boolean }>

export type ToWorker = { plan: Plan; links: Links }
export type FromWorker =
  | { kind: 'progress'; done: number }
  | { kind: 'done'; video: ArrayBuffer; hardware: boolean }
  | { kind: 'failed'; message: string }

const post = (m: FromWorker, transfer: Transferable[] = []) =>
  (self as unknown as Worker).postMessage(m, transfer)

const init = (l: { credentials: boolean }): RequestInit =>
  l.credentials ? { credentials: 'include' } : { credentials: 'omit' }

async function blobOf(links: Links, id: string): Promise<Blob> {
  const link = links[id]
  if (!link) throw new Error(`no link for ${id}`)
  const r = await fetch(link.url, init(link))
  if (!r.ok) throw new Error(`a file could not be fetched (${r.status})`)
  return r.blob()
}

/** Whether this browser encodes the export in hardware; null when it cannot encode it at all. */
async function encoder(plan: Plan): Promise<boolean | null> {
  const base = { codec: 'avc1.640028', width: plan.width, height: plan.height, bitrate: plan.bitrate, framerate: plan.fps }
  const ask = async (hardwareAcceleration: HardwareAcceleration) =>
    (await VideoEncoder.isConfigSupported({ ...base, hardwareAcceleration })).supported === true
  if (await ask('prefer-hardware')) return true
  if (await ask('no-preference')) return false
  return null
}

async function make({ plan, links }: ToWorker): Promise<void> {
  const hardware = await encoder(plan)
  if (hardware === null) throw new Error('This browser cannot encode a video this size.')

  const canvas = new OffscreenCanvas(plan.width, plan.height)
  const ctx = canvas.getContext('2d', { alpha: false })!
  ctx.imageSmoothingQuality = 'high'
  const small = backdrop(plan)
  const back = new OffscreenCanvas(small.w, small.h)
  const backCtx = back.getContext('2d')!
  const blurred = new OffscreenCanvas(small.w, small.h)
  const blurredCtx = blurred.getContext('2d')!
  //: `eq=brightness=-0.12` on the server is a shift; a filter can only scale, and this is the
  //: nearest a canvas comes to it.
  blurredCtx.filter = `blur(${small.sigma}px) brightness(0.88)`

  const output = new Output({ format: new Mp4OutputFormat({ fastStart: 'in-memory' }), target: new BufferTarget() })
  const video = new CanvasSource(canvas, {
    codec: 'avc',
    bitrate: plan.bitrate,
    bitrateMode: 'variable',
    keyFrameInterval: 2,
    latencyMode: 'quality',
    //: Asked for only where the browser has it: asked for where it has not, Chrome refuses.
    hardwareAcceleration: hardware ? 'prefer-hardware' : 'no-preference',
  })
  output.addVideoTrack(video, { frameRate: plan.fps })

  //: The server's sound, copied in packet by packet.
  let soundInput: Input | null = null
  let sound: EncodedAudioPacketSource | null = null
  let soundSink: EncodedPacketSink | null = null
  let soundConfig: AudioDecoderConfig | null = null
  if (plan.sound_asset_id) {
    const link = links[plan.sound_asset_id]!
    soundInput = new Input({ formats: ALL_FORMATS, source: new UrlSource(link.url, { requestInit: init(link) }) })
    const track = await soundInput.getPrimaryAudioTrack()
    if (track?.codec) {
      sound = new EncodedAudioPacketSource(track.codec)
      soundSink = new EncodedPacketSink(track)
      soundConfig = await track.getDecoderConfig()
      output.addAudioTrack(sound)
    }
  }

  //: Every upload once, read by range as its frames are wanted.
  const uploads = new Map<string, Input>()
  for (const p of plan.pieces) {
    if (!uploads.has(p.asset_id)) {
      const link = links[p.asset_id]!
      uploads.set(p.asset_id, new Input({ formats: ALL_FORMATS, source: new UrlSource(link.url, { requestInit: init(link) }) }))
    }
  }

  const captions = await Promise.all(plan.captions.map((c) => blobOf(links, c.asset_id)))
  const mark = plan.mark ? await createImageBitmap(await blobOf(links, plan.mark.asset_id)) : null
  const markAt = plan.mark && mark ? markRect(plan, plan.mark, mark.width, mark.height) : null

  await output.start()

  const pictureTask = (async () => {
    const frames = frameTimes(plan)
    const fill = plan.framing.background === 'color' ? plan.framing.color : '#000000'
    let shown = -1
    let shownImage: ImageBitmap | null = null
    let searchFrom = 0
    let done = 0
    for (let piece = 0; piece < plan.pieces.length; piece++) {
      const p = plan.pieces[piece]!
      const track = await uploads.get(p.asset_id)!.getPrimaryVideoTrack()
      if (!track) throw new Error('an upload has no picture')
      const mine = frames.filter((f) => f.piece === piece)
      const sink = new VideoSampleSink(track)
      let i = 0
      for await (const sample of sink.samplesAtTimestamps(mine.map((f) => f.source / 1000))) {
        const frame = mine[i++]!
        ctx.fillStyle = fill
        ctx.fillRect(0, 0, plan.width, plan.height)
        if (sample) {
          const sw = sample.displayWidth
          const sh = sample.displayHeight
          if (plan.framing.background === 'blur') {
            const c = coverCrop(sw, sh, small.w, small.h)
            sample.draw(backCtx, c.x, c.y, c.w, c.h, 0, 0, small.w, small.h)
            blurredCtx.drawImage(back, 0, 0)
            ctx.drawImage(blurred, 0, 0, plan.width, plan.height)
          }
          const r = pictureRect(plan, sw, sh)
          sample.draw(ctx, r.x, r.y, r.w, r.h)
          sample.close()
        }
        const now = captionAt(plan, frame.at, searchFrom)
        if (now !== shown) {
          shownImage?.close()
          shownImage = now >= 0 ? await createImageBitmap(captions[now]!) : null
          shown = now
          if (now >= 0) searchFrom = now
        }
        if (shownImage) ctx.drawImage(shownImage, 0, 0, plan.width, plan.height)
        if (mark && markAt) ctx.drawImage(mark, markAt.x, markAt.y, markAt.w, markAt.h)
        await video.add(frame.at / 1000, 1 / plan.fps)
        done++
        if (done % 15 === 0) post({ kind: 'progress', done: done / frames.length })
      }
    }
    shownImage?.close()
    video.close()
  })()

  const soundTask = (async () => {
    if (!sound || !soundSink) return
    const end = plan.duration_ms / 1000
    let first = true
    for await (const packet of soundSink.packets()) {
      //: Cut at the picture's end, as the server's `-shortest` cuts a longer voice.
      if (packet.timestamp >= end) break
      await sound.add(packet, first && soundConfig ? { decoderConfig: soundConfig } : undefined)
      first = false
    }
    sound.close()
  })()

  await Promise.all([pictureTask, soundTask])
  await output.finalize()
  const buffer = (output.target as BufferTarget).buffer
  if (!buffer) throw new Error('the video came out empty')
  post({ kind: 'done', video: buffer, hardware }, [buffer])
}

self.onmessage = (e: MessageEvent<ToWorker>) => {
  make(e.data).catch((err: unknown) =>
    post({ kind: 'failed', message: err instanceof Error ? err.message : String(err) }),
  )
}
