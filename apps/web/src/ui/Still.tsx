/**
 * A video's frame as a sharp still picture, the size its box is drawn at.
 *
 * A `<video>` shrunk into a small box is drawn with the browser's quick filtering: a phone
 * video in a 28 px circle came out as noise ("so poor resolution"). Here the frame is taken
 * once, half a second in, and scaled down in halving steps with the best filtering the
 * browser has, to the box's size times the screen's pixel density — then shown as a plain
 * picture. Taken only once the box is on screen, a few at a time, and kept for the session.
 *
 * Should a frame not be readable (a browser refusing to hand over the pixels), the video is
 * shown as before: a soft picture beats none.
 *
 * An asset of ours is not opened in the browser at all: the server makes its poster once
 * (`/assets/{id}/poster`), a small JPEG at about the box's size, kept by the browser for good.
 * Opening the whole video for one frame — 30 MB for a card — left cards blank and pages slow
 * (8 Nov 2026, "I feel some delay and flicker"). The frame taken here is only the fallback.
 */
import { useEffect, useRef, useState } from 'react'

/** Frames being taken at once: each opens a video and decodes a frame. */
const AT_ONCE = 3
let running = 0
const waiting: (() => void)[] = []

function turn(): Promise<() => void> {
  return new Promise((resolve) => {
    const go = () => {
      running += 1
      resolve(() => {
        running -= 1
        waiting.shift()?.()
      })
    }
    if (running < AT_ONCE) go()
    else waiting.push(go)
  })
}

/** An asset's poster from the server, `width` pixels wide; null for any other source. */
const ASSET = /\/assets\/[0-9a-f-]{36}$/i
function posterOf(src: string, width: number, at: number): string | null {
  return ASSET.test(src) ? `${src}/poster?at=${at}&w=${width}` : null
}

/** Stills taken, by source and size, as picture addresses. */
const TAKEN = new Map<string, Promise<string>>()

function still(src: string, width: number, height: number, at: number): Promise<string> {
  const key = `${src}|${width}x${height}|${at}`
  let found = TAKEN.get(key)
  if (!found) {
    found = take(src, width, height, at)
    TAKEN.set(key, found)
    found.catch(() => TAKEN.delete(key))
  }
  return found
}

async function take(src: string, width: number, height: number, at: number): Promise<string> {
  const done = await turn()
  const video = document.createElement('video')
  try {
    video.crossOrigin = 'use-credentials'
    video.muted = true
    video.playsInline = true
    video.preload = 'auto'
    await new Promise<void>((resolve, reject) => {
      video.onloadedmetadata = () => {
        video.currentTime = Math.min(at, (video.duration || at * 2) / 2)
      }
      video.onseeked = () => resolve()
      video.onerror = () => reject(new Error('the video could not be read'))
      video.src = src
    })
    return await draw(video, width, height)
  } finally {
    video.removeAttribute('src')
    video.load()
    done()
  }
}

/** The frame, cropped to fill `width` × `height` from its middle, scaled down in halves. */
async function draw(video: HTMLVideoElement, width: number, height: number): Promise<string> {
  const vw = video.videoWidth
  const vh = video.videoHeight
  if (!vw || !vh) throw new Error('no frame')
  const want = width / height
  let sw = vw
  let sh = vh
  if (vw / vh > want) sw = vh * want
  else sh = vw / want
  let source: CanvasImageSource = video
  let sx = (vw - sw) / 2
  let sy = (vh - sh) / 2
  //: Halving until within twice the size wanted: one big jump skips most of the pixels.
  while (sw / 2 >= width * 1.5) {
    const step = document.createElement('canvas')
    step.width = Math.round(sw / 2)
    step.height = Math.round(sh / 2)
    const c = step.getContext('2d')!
    c.imageSmoothingQuality = 'high'
    c.drawImage(source, sx, sy, sw, sh, 0, 0, step.width, step.height)
    source = step
    sx = 0
    sy = 0
    sw = step.width
    sh = step.height
  }
  const out = document.createElement('canvas')
  out.width = width
  out.height = height
  const c = out.getContext('2d')!
  c.imageSmoothingQuality = 'high'
  c.drawImage(source, sx, sy, sw, sh, 0, 0, width, height)
  //: Reading the pixels is where a refused frame shows itself.
  const blob = await new Promise<Blob | null>((resolve) => out.toBlob(resolve, 'image/webp', 0.9))
  if (!blob) throw new Error('the frame could not be kept')
  return URL.createObjectURL(blob)
}

export function Still({
  src,
  at = 0.5,
  tint,
  className,
  onFail,
}: {
  src: string
  /** Seconds in: frame zero of real footage is often black, or a fade from it. */
  at?: number
  tint?: string
  className?: string
  onFail?: () => void
}) {
  const box = useRef<HTMLSpanElement>(null)
  const [url, setUrl] = useState<string | null>(null)
  //: The picture is drawn: it fades in then, never half-loaded.
  const [shown, setShown] = useState(false)
  const [fallback, setFallback] = useState(false)
  //: The server's poster failed (an old asset, a file gone): the frame is taken here instead.
  const [own, setOwn] = useState(false)

  useEffect(() => {
    const el = box.current
    if (!el) return
    let live = true
    const view = new IntersectionObserver(
      ([e]) => {
        if (!e?.isIntersecting) return
        view.disconnect()
        const dpr = Math.min(window.devicePixelRatio || 1, 3)
        const w = Math.max(1, Math.round(el.clientWidth * dpr))
        const h = Math.max(1, Math.round(el.clientHeight * dpr))
        const poster = own ? null : posterOf(src, w, at)
        if (poster) {
          setUrl(poster)
          return
        }
        still(src, w, h, at).then(
          (u) => live && setUrl(u),
          () => live && setFallback(true),
        )
      },
      { rootMargin: '200px' },
    )
    view.observe(el)
    return () => {
      live = false
      view.disconnect()
    }
  }, [src, at, own])

  return (
    <span
      ref={box}
      className={`ui-img${className ? ` ${className}` : ''}`}
      data-state={url && shown ? 'ready' : fallback ? undefined : 'wait'}
      style={{ background: tint }}
    >
      {url ? (
        <img
          src={url}
          alt=""
          aria-hidden="true"
          decoding="async"
          onLoad={() => setShown(true)}
          onError={() => {
            setUrl(null)
            setShown(false)
            if (own) setFallback(true)
            else setOwn(true)
          }}
        />
      ) : fallback ? (
        <video
          src={`${src}#t=${at}`}
          muted
          playsInline
          preload="metadata"
          aria-hidden="true"
          onError={onFail}
        />
      ) : null}
    </span>
  )
}
