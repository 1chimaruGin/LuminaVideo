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
  StreamTarget,
  UrlSource,
  VideoSampleSink,
} from 'mediabunny'

import type { BlurOut, PlanStickerOut } from '@lumina/client'

import {
  backdrop,
  blurIn,
  card,
  blurOn,
  coverCrop,
  frameTimes,
  markRect,
  behindPicture,
  framePictures,
  pictureStretched,
  middleBand,
  pictureRect,
  sidePanels,
  stickerMoment,
  stickerOn,
  timedAt,
  type Plan,
  type Rect,
} from './plan'

/** Where each file the description names is fetched from, and whether it takes the session. */
export type Links = Record<string, { url: string; credentials: boolean }>

/** `file`, where the creator chose to save it: written as it is made, so a long video never
 *  sits whole in this tab's memory. Without one, the video is built in memory and handed back. */
export type ToWorker = { plan: Plan; links: Links; file?: FileSystemFileHandle }
export type FromWorker =
  | { kind: 'progress'; done: number }
  | { kind: 'done'; video: ArrayBuffer | null; hardware: boolean }
  | { kind: 'failed'; message: string }

const post = (m: FromWorker, transfer: Transferable[] = []) =>
  (self as unknown as Worker).postMessage(m, transfer)

const init = (l: { credentials: boolean }): RequestInit =>
  l.credentials ? { credentials: 'include' } : { credentials: 'omit' }

/**
 * A whole file the export needs — a caption, a sticker, a picture — fetched past the browser's
 * cache: a picture the editor showed in an `<img>` is cached for a year without the CORS
 * headers this fetch needs, and handed back, it failed the export with "Failed to fetch".
 * Each is fetched once an export.
 */
async function blobOf(links: Links, id: string): Promise<Blob> {
  const link = links[id]
  if (!link) throw new Error(`no link for ${id}`)
  const r = await fetch(link.url, { ...init(link), cache: 'reload' })
  if (!r.ok) throw new Error(`a file could not be fetched (${r.status})`)
  return r.blob()
}

/** A blur region's outline — `ffmpeg.blur_chain`'s shapes: a rectangle, one with corners a
 *  quarter of its short side round, or an oval. (The server feathers the last two by a couple
 *  of pixels; a clip's edge is close enough at that size.) */
function outline(ctx: OffscreenCanvasRenderingContext2D, r: Rect, shape: BlurOut['shape']): void {
  ctx.beginPath()
  if (shape === 'ellipse') ctx.ellipse(r.x + r.w / 2, r.y + r.h / 2, r.w / 2, r.h / 2, 0, 0, Math.PI * 2)
  else if (shape === 'rounded') ctx.roundRect(r.x, r.y, r.w, r.h, Math.min(r.w, r.h) * 0.25)
  else ctx.rect(r.x, r.y, r.w, r.h)
}

/** A sticker's frames, decoded once — cropped and scaled to where it is drawn, transparency
 *  kept — each with the moment of its file it shows. Small: a few hundred frames of a corner. */
type StickerFrames = { at: number[]; frames: ImageBitmap[]; length: number }

async function stickerFrames(s: PlanStickerOut, links: Links): Promise<StickerFrames> {
  const [cx, cy, cw, ch] = s.crop as [number, number, number, number]
  const canvas = new OffscreenCanvas(s.w, s.h)
  const ctx = canvas.getContext('2d')!
  if (!s.animated) {
    const image = await createImageBitmap(await blobOf(links, s.asset_id))
    ctx.drawImage(image, cx, cy, cw, ch, 0, 0, s.w, s.h)
    image.close()
    return { at: [0], frames: [await createImageBitmap(canvas)], length: 0 }
  }
  const link = links[s.asset_id]!
  const input = new Input({ formats: ALL_FORMATS, source: new UrlSource(link.url, { requestInit: init(link) }) })
  const track = await input.getPrimaryVideoTrack()
  if (!track) throw new Error('a sticker has no picture')
  const at: number[] = []
  const frames: ImageBitmap[] = []
  let length = 0
  //: Its transparency kept (the default): the server decodes these with libvpx for the same.
  for await (const sample of new VideoSampleSink(track).samples()) {
    ctx.clearRect(0, 0, s.w, s.h)
    sample.draw(ctx, cx, cy, cw, ch, 0, 0, s.w, s.h)
    at.push(sample.timestamp * 1000)
    length = (sample.timestamp + sample.duration) * 1000
    frames.push(await createImageBitmap(canvas))
    sample.close()
  }
  return { at, frames, length }
}

/** The frame of a sticker's file to show at `moment` of it: the last one begun. */
function frameAt(s: StickerFrames, moment: number): ImageBitmap | null {
  let lo = 0
  let hi = s.at.length - 1
  if (hi < 0) return null
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1
    if (s.at[mid]! <= moment) lo = mid
    else hi = mid - 1
  }
  return s.frames[lo]!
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

async function make({ plan, links, file }: ToWorker): Promise<void> {
  const hardware = await encoder(plan)
  if (hardware === null) throw new Error('This browser cannot encode a video this size.')
  //: The chosen file, written at positions as the video is made — its index last
  //: (`fastStart: false`), since moving it to the front would hold the whole video back.
  const writable = file ? await file.createWritable() : null
  try {
    await makeInto(plan, links, writable, hardware)
  } catch (err) {
    //: Discarded, not committed: a half-made video is not left where the creator saves files.
    await writable?.abort().catch(() => undefined)
    throw err
  }
}

async function makeInto(
  plan: Plan,
  links: Links,
  writable: FileSystemWritableFileStream | null,
  hardware: boolean,
): Promise<void> {

  const canvas = new OffscreenCanvas(plan.width, plan.height)
  const ctx = canvas.getContext('2d', { alpha: false })!
  ctx.imageSmoothingQuality = 'high'
  const small = backdrop(plan)
  const back = new OffscreenCanvas(small.w, small.h)
  const backCtx = back.getContext('2d')!
  const blurred = new OffscreenCanvas(small.w, small.h)
  const blurredCtx = blurred.getContext('2d')!
  blurredCtx.filter = small.filter

  const output = new Output({
    format: new Mp4OutputFormat({ fastStart: writable ? false : 'in-memory' }),
    target: writable ? new StreamTarget(writable, { chunked: true }) : new BufferTarget(),
  })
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
  const layers = await Promise.all((plan.layers ?? []).map((c) => blobOf(links, c.asset_id)))
  const stickers = await Promise.all((plan.stickers ?? []).map((s) => stickerFrames(s, links)))
  const cover = plan.cover ? blurIn(plan.cover, { x: 0, y: 0, w: plan.width, h: plan.height }, Math.min(plan.width, plan.height), 1) : null
  const mark = plan.mark ? await createImageBitmap(await blobOf(links, plan.mark.asset_id)) : null
  const markAt = plan.mark && mark ? markRect(plan, plan.mark, mark.width, mark.height) : null
  //: The side panels' and the background's pictures, decoded once: the same under every frame.
  const panelImages = new Map<string, ImageBitmap>()
  for (const id of framePictures(plan)) {
    if (!panelImages.has(id)) panelImages.set(id, await createImageBitmap(await blobOf(links, id)))
  }
  const sizeOf = (id: string | null) => {
    const b = id ? panelImages.get(id) : undefined
    return b ? { w: b.width, h: b.height } : undefined
  }
  const behind = behindPicture(plan)
  const behindImage = behind ? (panelImages.get(behind) ?? null) : null
  /** The background picture drawn into `at`: stretched to it, or its middle cropped to cover
   *  it — the server's `_fitted`. */
  const stretched = pictureStretched(plan)
  const fitted = (c: OffscreenCanvasRenderingContext2D, image: ImageBitmap, at: Rect) => {
    if (stretched) return c.drawImage(image, at.x, at.y, at.w, at.h)
    const crop = coverCrop(image.width, image.height, at.w, at.h)
    c.drawImage(image, crop.x, crop.y, crop.w, crop.h, at.x, at.y, at.w, at.h)
  }
  const pictureSizes = {
    top: sizeOf(plan.framing.top_image || null),
    bottom: sizeOf(plan.framing.bottom_image || null),
  }

  await output.start()

  const pictureTask = (async () => {
    const frames = frameTimes(plan)
    const fill = plan.framing.background === 'color' ? plan.framing.color : '#000000'
    const flip = plan.framing.flip === true
    const edge = card(plan)
    const middle = middleBand(plan)
    let shown = -1
    let shownImage: ImageBitmap | null = null
    let searchFrom = 0
    let layerShown = -1
    let layerImage: ImageBitmap | null = null
    let layerFrom = 0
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
            //: A centred cover, so mirroring it about the frame's middle is the server's
            //: `hflip` before the backdrop is made.
            ctx.save()
            if (flip) ctx.setTransform(-1, 0, 0, 1, plan.width, 0)
            ctx.drawImage(blurred, middle.x, middle.y, middle.w, middle.h)
            ctx.restore()
          } else if (behindImage) {
            //: The background picture in the middle band, cropped to cover it or stretched,
            //: on black, never mirrored — `place`'s `movie`, `_fitted`.
            ctx.fillStyle = '#000000'
            ctx.fillRect(middle.x, middle.y, middle.w, middle.h)
            fitted(ctx, behindImage, middle)
          }
          const r = pictureRect(plan, sw, sh)
          /** The upload at `at`, mirrored about its own middle if it is, with its blur regions
           *  at this moment of it — the picture, or a side panel's. */
          const picture = (at: Rect) => {
            ctx.save()
            if (flip) ctx.setTransform(-1, 0, 0, 1, 2 * at.x + at.w, 0)
            sample.draw(ctx, at.x, at.y, at.w, at.h)
            //: The regions blurred on this upload, at this moment of it: the whole picture
            //: drawn again blurred, inside each region's outline — so the blur has the picture
            //: around the region to spread from, as the server's margin gives it.
            for (const blur of p.blurs) {
              if (!blurOn(blur, frame.source)) continue
              const b = blurIn(blur, at, Math.min(sw, sh), at.w / sw)
              ctx.save()
              outline(ctx, b, blur.shape)
              ctx.clip()
              ctx.filter = `blur(${b.radius}px)`
              sample.draw(ctx, at.x, at.y, at.w, at.h)
              ctx.restore()
            }
            ctx.restore()
          }
          //: The card and the picture kept inside the middle band, as the server frames them
          //: there — the whole frame without panels.
          ctx.save()
          ctx.beginPath()
          ctx.rect(middle.x, middle.y, middle.w, middle.h)
          ctx.clip()
          //: The card under the picture, as the server lays it: the picture's own colours
          //: blurred out past its edges, then the border round it.
          if (edge.glow) {
            ctx.save()
            if (flip) ctx.setTransform(-1, 0, 0, 1, 2 * r.x + r.w, 0)
            ctx.filter = `blur(${edge.glow}px)`
            sample.draw(ctx, r.x, r.y, r.w, r.h)
            ctx.restore()
          }
          if (edge.border) {
            const b = edge.border
            ctx.fillStyle = edge.color
            ctx.fillRect(r.x - b, r.y - b, r.w + 2 * b, r.h + 2 * b)
          }
          //: Mirrored about the picture's own middle — the box it sits in is the same either
          //: way — with its blur regions inside the mirror, on what they cover.
          picture(r)
          ctx.restore()
          //: Three panels: above and below, each covering its band — the same moment, or the
          //: picture put there, on black and never mirrored or blurred, as the server lays it.
          for (const s of sidePanels(plan, sw, sh, pictureSizes)) {
            ctx.save()
            ctx.beginPath()
            ctx.rect(s.band.x, s.band.y, s.band.w, s.band.h)
            ctx.clip()
            const image = s.image ? panelImages.get(s.image) : undefined
            if (s.fill) {
              ctx.fillStyle = s.fill
              ctx.fillRect(s.band.x, s.band.y, s.band.w, s.band.h)
            } else if (image) {
              ctx.fillStyle = '#000000'
              ctx.fillRect(s.band.x, s.band.y, s.band.w, s.band.h)
              ctx.drawImage(image, s.picture.x, s.picture.y, s.picture.w, s.picture.h)
            } else picture(s.picture)
            ctx.restore()
          }
          sample.close()
        }
        //: The footage's own subtitles hidden: the framed picture, blurred, under the cover.
        if (cover && plan.cover) {
          ctx.save()
          outline(ctx, cover, plan.cover.shape)
          ctx.clip()
          ctx.filter = `blur(${cover.radius}px)`
          ctx.drawImage(canvas, 0, 0)
          ctx.restore()
        }
        //: What is on the picture follows the video as laid out (`shown`), which stands still
        //: through a hold; the frame's own time (`at`) does not.
        const layerNow = timedAt(plan.layers ?? [], frame.shown, layerFrom)
        if (layerNow !== layerShown) {
          layerImage?.close()
          layerImage = layerNow >= 0 ? await createImageBitmap(layers[layerNow]!) : null
          layerShown = layerNow
          if (layerNow >= 0) layerFrom = layerNow
        }
        if (layerImage) ctx.drawImage(layerImage, 0, 0, plan.width, plan.height)
        ;(plan.stickers ?? []).forEach((s, n) => {
          if (!stickerOn(s, frame.shown)) return
          const image = frameAt(stickers[n]!, stickerMoment(s, frame.shown, stickers[n]!.length))
          if (image) ctx.drawImage(image, s.x, s.y)
        })
        const now = timedAt(plan.captions, frame.shown, searchFrom)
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
    layerImage?.close()
    for (const s of stickers) for (const f of s.frames) f.close()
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
  if (writable) {
    post({ kind: 'done', video: null, hardware })
    return
  }
  const buffer = (output.target as BufferTarget).buffer
  if (!buffer) throw new Error('the video came out empty')
  post({ kind: 'done', video: buffer, hardware }, [buffer])
}

self.onmessage = (e: MessageEvent<ToWorker>) => {
  make(e.data).catch((err: unknown) =>
    post({ kind: 'failed', message: err instanceof Error ? err.message : String(err) }),
  )
}
