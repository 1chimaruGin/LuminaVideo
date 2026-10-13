/**
 * The subtitle editor — the Subtitle lane's whole screen.
 *
 * A working surface, not a document, and laid out like one: it fills the window, the video is
 * the largest thing on it, and the only thing that scrolls is the list of lines.
 *
 * The version before this was built as an article — a display heading, a paragraph of
 * explanation, a 380px video stranded beside a column of very tall rows, and a third of a wide
 * monitor left empty. Everything the creator was meant to be checking was the smallest element
 * on screen, five cues fitted at a time, and the timecodes were raw seconds, so a cue three
 * minutes in read `202.5` and had to be typed that way.
 *
 * Two things here go past what the established tools do, and both fall out of work the rest of
 * the product had already done:
 *
 *   - **Reading speed in the creator's actual language.** The warning threshold comes from the
 *     language pack, and comfortable reading speed varies about threefold across the six we
 *     ship. Tools that hardcode ~17 characters per second are hardcoding English, and would
 *     tell a Burmese creator that a caption they cannot possibly read is fine.
 *   - **Overlap is impossible, not warned about.** These captions burn into the picture, so
 *     two at once means one drawn on top of the other. Editing a cue's end clamps against its
 *     neighbour rather than letting the creator author a frame that cannot be rendered.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { assetUrl, fetchDubPreview } from '../../api/client'
import type {
  BlurIn,
  CaptionLayoutOut,
  ClipIn,
  SequenceOut,
  TextLayerIn,
  TextStyleOut,
  TypefaceOut,
} from '@lumina/client'
import {
  useCaptionLayout,
  useFixTiming,
  useFonts,
  useLanguages,
  useTextStyles,
} from '../../api/queries'
import watermarkMark from '../../assets/lumina-watermark.png'
import { cssFamily, languageOf, registerFonts } from '../fonts'
import { CAPTION_STYLES, RECIPES } from '../data'
import type { Studio } from '../live'
import { Pipeline } from '../Pipeline'
import { Voices } from '../Voices'
import { View } from '../Shell'
import { IconClose, IconInfo, IconPlay, IconSpark } from '../icons'

/**
 * Where the video is going, and the shape that implies.
 *
 * Named by destination, not by ratio. "9:16" is a fact about the file; "TikTok" is the
 * decision the creator is actually making, and most people posting a Short could not tell you
 * which number theirs is. The ratio stays visible underneath for the people who do care.
 *
 * Vertical first because it is what short-form is, and because it is the crop that loses the
 * most: a 16:9 upload exported to 9:16 keeps a third of its width, so a caption that fitted
 * comfortably across the source wraps to four lines in the export. Seeing that before paying
 * for the render is the point of previewing at all.
 */
const SHAPES = [
  { id: '9:16', name: 'TikTok', also: 'Reels, Shorts, FB Reels' },
  { id: '1:1', name: 'Instagram', also: 'Feed posts, Facebook' },
  { id: '16:9', name: 'YouTube', also: 'Telegram, X, LinkedIn' },
]

/** Where the picture sits inside an export shape. Mirrors `ffmpeg.Framing` on the server. */
type Framing = {
  x: number
  y: number
  /** Measured from fit: 1 shows the whole picture, larger grows it to fill and then crops. */
  zoom: number
  background: 'black' | 'blur' | 'color'
  /** The fill when `background` is 'color'. */
  color: string
}
const FITTED: Framing = {
  x: 0.5,
  y: 0.5,
  zoom: 1,
  background: 'black',
  color: '#000000',
}
const MAX_ZOOM = 10
const RATIO: Record<string, number> = { '9:16': 9 / 16, '1:1': 1, '16:9': 16 / 9 }

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v))

/**
 * A moment safely inside a window, for jumping the preview to it.
 *
 * Not the start itself: the player reports its time back as a float, and a seek to 1.500 that
 * comes back as 1.4999 lands on the line *before* — the preview shows the wrong caption for
 * the one the creator just picked. A few frames in is unambiguously inside.
 */
const inside = (startMs: number, endMs: number | null | undefined) =>
  startMs + (endMs == null ? 80 : Math.min(80, Math.max(0, (endMs - startMs) / 2)))

/**
 * The picture's box inside the frame, in frame widths and heights.
 *
 * The same arithmetic as `ffmpeg.place`, which is the whole point: fit, multiply by the zoom,
 * then put it at the chosen share of whatever room is left — negative room once it overflows.
 * What the creator drags here is therefore exactly the export, not a CSS approximation of it.
 */
function framed(source: number, frame: number, f: Framing) {
  const fit = source > frame ? { w: 1, h: frame / source } : { w: source / frame, h: 1 }
  const w = fit.w * f.zoom
  const h = fit.h * f.zoom
  return { w, h, left: (1 - w) * f.x, top: (1 - h) * f.y }
}

/** The zoom at which a fitted picture just covers the frame — what "Fill" means. */
const fillZoom = (source: number, frame: number) =>
  source > frame ? source / frame : frame / source

/*
 * The edit's arithmetic — the same as `domain/sequence.py` on the server, so what plays here
 * is what renders. A clip is a stretch [in, out) of one upload; `at` is where it starts in
 * the finished video.
 */
type Placed = ClipIn & { at: number }

function placedOf(clips: ClipIn[]): Placed[] {
  let at = 0
  return clips.map((c) => {
    const p = { ...c, at }
    at += c.out_ms - c.in_ms
    return p
  })
}

/** Where a stretch of one upload lands in the finished video — every time it does. */
function placeIn(placed: Placed[], asset: string, start: number, end: number) {
  const out: { span: [number, number]; clip: Placed }[] = []
  for (const c of placed) {
    if (c.asset_id !== asset) continue
    const lo = Math.max(start, c.in_ms)
    const hi = Math.min(end, c.out_ms)
    if (hi > lo) out.push({ span: [c.at + lo - c.in_ms, c.at + hi - c.in_ms], clip: c })
  }
  return out
}

/** Which clip plays at a moment of the finished video, and the moment in its upload. Past the
 *  end is the last clip's last frame. */
function clipAt(placed: Placed[], ms: number): { index: number; src: number } | null {
  if (!placed.length) return null
  for (let i = 0; i < placed.length; i++) {
    const c = placed[i]!
    if (ms < c.at + c.out_ms - c.in_ms) return { index: i, src: c.in_ms + Math.max(0, ms - c.at) }
  }
  const last = placed.length - 1
  return { index: last, src: placed[last]!.out_ms - 1 }
}

/** A cue as this screen thinks about it: text, and the window it is on screen for. */
type Cue = {
  id: string
  /** The scene this is — `id` differs only when one line shows twice (a reused stretch). */
  sceneId: string
  /** The clip it is shown in, when the video has been edited. Its times map back through it. */
  clip: Placed | null
  text: string
  startMs: number
  endMs: number
  /** The same line in the other burnt-in languages. */
  translations: Record<string, string>
  /**
   * Which language this line is in, which is not always the project's source language: a
   * file can change language part way through, and the project records only the commonest.
   */
  spokenLanguage: string | null
}

export function Captions({ s }: { s: Studio }) {
  const video = useRef<HTMLVideoElement>(null)
  const [at, setAt] = useState(0)
  const [playing, setPlaying] = useState(false)
  /*
   * Which export shape the preview is showing.
   *
   * Not the source's shape. Captions are sized and placed against the frame they burn into,
   * so previewing a 16:9 upload in a 16:9 box shows a caption that is nothing like the one a
   * TikTok export produces — different crop, different proportion, different wrap. The whole
   * complaint about the export "not matching" starts here.
   */
  //: YouTube first, matching the Deliver screen. It is the shape whose crop can lose the
  //: sides of the picture rather than the top and bottom, so it is the one worth checking
  //: before the others.
  const [shape, setShape] = useState('16:9')
  //: The pack's line spacing, so a wrapped caption breaks here exactly as it does in the
  //: render. Burmese needs 1.75 where English needs 1.4.
  const langs = useLanguages()
  const leading = langs.data?.find((l) => l.code === s.planLanguage)?.line_height ?? 1.4
  //: Still an array, and the cue rows still render one box per entry, so restoring the
  //: picker is putting the control back rather than rebuilding the screen around it.
  const tracks = s.captionLanguages.length ? s.captionLanguages : [s.planLanguage]

  /**
   * Whether to show the source line under each caption at all.
   *
   * A whole-file switch, because that is the only thing it can honestly be: on a file that
   * changed language part way through there is no single "compare against" language. Which
   * *language* a particular line is shown in is decided on that line — see the tag in `Row`.
   */
  const showSource = Boolean(s.sourceLanguage && s.sourceLanguage !== s.planLanguage)
  const [reference, setReference] = useState(true)

  /**
   * Lines the creator has asked to see in English.
   *
   * Per line, not per file. Most of this track is already English and needs no switch; six
   * lines are Japanese and are the only ones worth flipping. A global control would translate
   * English into English for the other thirty-five.
   */
  const [inEnglish, setInEnglish] = useState<ReadonlySet<string>>(() => new Set())
  const flip = useCallback(
    (id: string) => {
      setInEnglish((was) => {
        const next = new Set(was)
        if (next.has(id)) next.delete(id)
        else next.add(id)
        return next
      })
      //: Nothing stored yet, so ask — translated for reading, never burnt into the video.
      if (!s.scenes.some((x) => x.translations?.en)) s.readIn('en')
    },
    [s],
  )

  /*
   * The plan's scenes *are* the cues. There is no second transcript document — `transcribe`
   * produced these lines, `plan` wrote one scene per line, and the caption stage reads them
   * back. A local copy would give the screen something to disagree with.
   */
  /*
   * Where each line sits, and the two lanes disagree about it.
   *
   * A lane that keeps the creator's footage has a timestamp per scene — the moment it was
   * said — and the cue belongs there. A lane that *writes* its video has none: the scenes are
   * laid end to end, so a line starts where the one before it ended.
   *
   * Falling back to zero for the second case put every cue at 0:00.0 — thirty lines all
   * claiming to start at the beginning, a timeline with one mark on it, and a preview that
   * drew every caption at once on top of itself.
   */
  /*
   * Once the video has been edited, a line is shown where its stretch of its upload lands —
   * nowhere if it was cut out, twice if that stretch was used twice. The scene keeps the time
   * it was said at; only where it appears is worked out here.
   */
  const own = s.sourceAssetId
  const placed = useMemo(
    () => (s.sequence?.clips.length ? placedOf(s.sequence.clips) : null),
    [s.sequence],
  )
  const cues: Cue[] = useMemo(() => {
    if (placed) {
      const out: Cue[] = []
      for (const scene of s.scenes) {
        const asset = scene.sourceAssetId ?? own
        if (scene.sourceStartMs == null || !asset) continue
        const start = scene.sourceStartMs
        placeIn(placed, asset, start, start + scene.durationMs).forEach(({ span, clip }, k) =>
          out.push({
            id: k ? `${scene.id}~${k}` : scene.id,
            sceneId: scene.id,
            clip,
            text: scene.line,
            startMs: span[0],
            endMs: span[1],
            translations: scene.translations,
            spokenLanguage: scene.spokenLanguage,
          }),
        )
      }
      return out.sort((a, b) => a.startMs - b.startMs)
    }
    let at = 0
    return s.scenes.map((scene) => {
      const start = scene.sourceStartMs ?? at
      at = start + scene.durationMs
      return {
        id: scene.id,
        sceneId: scene.id,
        clip: null,
        text: scene.line,
        startMs: start,
        endMs: start + scene.durationMs,
        translations: scene.translations,
        spokenLanguage: scene.spokenLanguage,
      }
    })
  }, [s.scenes, placed, own])

  const duration = placed
    ? (s.sequence?.total_ms ?? 0)
    : s.durationMs || cues.at(-1)?.endMs || 0
  const live = cues.find((c) => at >= c.startMs && at < c.endMs) ?? null
  /*
   * The captions as the renderer draws them, for this shape and look — see `ExportFrame`.
   * Keyed on the words of every line, so an edit reaches the preview.
   */
  const layoutVersion = useMemo(
    () => s.scenes.map((x) => `${x.id}:${x.line}:${JSON.stringify(x.translations)}`).join('|'),
    [s.scenes],
  )
  const layout = useCaptionLayout(
    s.projectId,
    {
      aspect: shape,
      style: s.captionStyle,
      bottom: s.captionBottom,
      scale: s.captionScale,
      typeface: s.captionTypeface,
    },
    layoutVersion,
  ).data

  //: Whether the video has been cut at all — then "comes back whole" is no longer true.
  const edited = Boolean(
    placed &&
      !(placed.length === 1 && placed[0]!.in_ms === 0 && placed[0]!.asset_id === own &&
        (s.sequence?.videos.find((v) => v.asset_id === own)?.duration_ms ?? 0) <= placed[0]!.out_ms),
  )

  /** A time in the finished video, as the time in the cue's own upload. */
  const toSource = (cue: Cue, ms: number) =>
    cue.clip ? clamp(cue.clip.in_ms + (ms - cue.clip.at), cue.clip.in_ms, cue.clip.out_ms) : ms
  /** Retime a line given finished-video times — stored in the time it was said. */
  const retimeCue = (id: string, startMs: number, durationMs: number) => {
    const cue = cues.find((c) => c.id === id)
    if (!cue) return
    const a = toSource(cue, startMs)
    const b = toSource(cue, startMs + durationMs)
    s.setCueTime(cue.sceneId, a, Math.max(200, b - a))
  }
  const retime = useRef(retimeCue)
  retime.current = retimeCue

  /*
   * Which lines are on screen too briefly to be read.
   *
   * Measured against the *target* language's reading rate, which is the whole point: a cue
   * keeps the window of the speech it was translated from, and English sustains about 17
   * characters a second where Burmese sustains 9. So a faithful translation of a line that
   * fitted comfortably in English routinely needs twice the time it inherited — and nothing
   * about it looks broken, because the words are right and the timing is still in sync.
   *
   * The rate comes from the server with the language list rather than a constant here; it
   * varies about threefold across the languages Lumina renders.
   */
  const cps = langs.data?.find((l) => l.code === s.planLanguage)?.cps ?? 17
  const tooFast = useMemo(
    () =>
      new Set(
        cues
          .filter((c) => rushedAt(burntIn(c, tracks[0]), cps, c.endMs - c.startMs))
          .map((c) => c.id),
      ),
    [cues, cps, tracks],
  )
  const fixTiming = useFixTiming(s.projectId ?? '')

  const dubbing = s.recipe === 'dub'
  const narrating = s.recipe === 'narrate'
  /** The scene whose line is on screen — its picture is what the frame should show. */
  const beat = useMemo(() => s.scenes.find((x) => x.id === live?.id) ?? null, [s.scenes, live])
  const plate = useRef<HTMLVideoElement>(null)

  //: A clip on a beat follows the preview's own clock rather than running on its own — the
  //: beat is as long as its line takes to say, and the render cuts the clip to exactly that.
  useEffect(() => {
    const el = plate.current
    if (!el) return
    if (playing) void el.play().catch(() => {})
    else el.pause()
  }, [playing, beat?.pictureUrl])
  //: Hearing the dub instead of the original. Off by default: the creator is checking the
  //: words against what was actually said for most of this screen's life, and that needs the
  //: original audio.
  const [hearDub, setHearDub] = useState(false)
  const speech = useRef<HTMLAudioElement>(null)
  /*
   * Playing the edit. The video element holds one upload at a time; which one, and from where,
   * comes from the clip at the playhead. At a clip's end it jumps — within the same upload
   * by seeking, to another by switching source — so the preview plays the finished video, not
   * the raw upload with the cut-out parts still in it.
   */
  const [clipIndex, setClipIndex] = useState(0)
  const clipNow = placed ? (placed[Math.min(clipIndex, placed.length - 1)] ?? null) : null
  const playingSrc = clipNow ? assetUrl(clipNow.asset_id) : s.sourceVideo
  const placedRef = useRef(placed)
  placedRef.current = placed
  const indexRef = useRef(clipIndex)
  indexRef.current = clipIndex
  const durationRef = useRef(0)
  //: A seek waiting for the next upload to load: where to land, and whether to keep playing.
  const pendingSeek = useRef<{ src: number; play: boolean } | null>(null)
  useEffect(() => {
    if (placed && clipIndex >= placed.length) setClipIndex(Math.max(0, placed.length - 1))
  }, [placed, clipIndex])

  /** Keep the playhead in the edit: map the element's time to the finished video's, and step
   *  over every cut. Called on each frame while playing and on every time update. */
  const follow = useCallback((el: HTMLVideoElement) => {
    const list = placedRef.current
    if (!list?.length) {
      setAt(Math.round(el.currentTime * 1000))
      return
    }
    if (pendingSeek.current) return
    const c = list[Math.min(indexRef.current, list.length - 1)]!
    const t = el.currentTime * 1000
    if (t >= c.out_ms - 10) {
      const nextIndex = indexRef.current + 1
      const next = list[nextIndex]
      if (!next) {
        el.pause()
        setAt(durationRef.current)
        return
      }
      if (next.asset_id === c.asset_id) {
        el.currentTime = next.in_ms / 1000
      } else {
        pendingSeek.current = { src: next.in_ms, play: !el.paused }
      }
      indexRef.current = nextIndex
      setClipIndex(nextIndex)
      setAt(next.at)
      return
    }
    if (t < c.in_ms - 150) {
      el.currentTime = c.in_ms / 1000
      return
    }
    setAt(Math.round(c.at + Math.max(0, t - c.in_ms)))
  }, [])

  const dub = useDubTrack(video, speech, {
    upload: clipNow?.asset_id ?? null,
    //: Narrate speaks too — it was left out when the row below was opened up to it, so the
    //: button toggled, the label changed, and nothing was ever fetched or played.
    on: (dubbing || narrating) && hearDub,
    projectId: s.projectId,
    voice: s.voiceId,
  })

  /*
   * Framing: where the footage sits in the shape being previewed.
   *
   * CapCut's model — the frame is the export, and the picture inside it is moved by dragging
   * it and magnified by scrolling — but always a fill: it can be moved and zoomed, never
   * shrunk to leave bars. Kept per shape, because the crop that puts a face in a 9:16 frame
   * has nothing to say about the 16:9 one.
   *
   * `moving` is the position under the hand. It outlives the release until the saved value
   * catches up, so the picture never jumps back for the length of a round trip.
   */
  const [natural, setNatural] = useState<number | null>(null)
  const stored: Framing = { ...FITTED, ...(s.framing[shape] as Partial<Framing> | undefined) }
  const storedKey = JSON.stringify([shape, stored])
  const [moving, setMoving] = useState<Framing | null>(null)
  useEffect(() => setMoving(null), [storedKey])
  const frame = moving ?? stored
  const ratio = RATIO[shape] ?? 16 / 9
  const framable = Boolean(s.sourceVideo) && !narrating && natural !== null
  const box = framable && natural ? framed(natural, ratio, frame) : null
  const filled = natural ? fillZoom(natural, ratio) : 1
  const isFit = frame.zoom === 1
  const isFill = Math.abs(frame.zoom - filled) < 0.01

  //: Read through refs by the listeners below, which are bound once rather than per render.
  const latest = useRef(frame)
  latest.current = frame
  const save = useRef(s.setFraming)
  save.current = s.setFraming
  const shapeNow = useRef(shape)
  shapeNow.current = shape
  const settle = useRef<number | undefined>(undefined)

  /** Show a framing now, and save it once the hand has stopped moving. */
  const nudge = useCallback((next: Framing) => {
    setMoving(next)
    window.clearTimeout(settle.current)
    const aspect = shapeNow.current
    settle.current = window.setTimeout(() => save.current(aspect, next), 350)
  }, [])
  useEffect(() => () => window.clearTimeout(settle.current), [])

  /**
   * Drag the picture. It follows the hand: moving right moves it right — along the room left
   * beside it when it is fitted, and across the part hanging outside when it is filled.
   */
  const grab = (e: React.PointerEvent<HTMLVideoElement>) => {
    if (!box || e.button !== 0) return
    const el = e.currentTarget
    const rect = (el.parentElement ?? el).getBoundingClientRect()
    const from = { x: e.clientX, y: e.clientY, f: frame }
    //: Pixels of travel per unit of x/y. Nothing to move along an axis the picture exactly
    //: spans — a fitted 16:9 picture in a 9:16 frame only travels up and down.
    const spanX = (1 - box.w) * rect.width
    const spanY = (1 - box.h) * rect.height
    el.setPointerCapture(e.pointerId)
    let last = from.f
    el.onpointermove = (m) => {
      last = {
        ...from.f,
        x: Math.abs(spanX) > 0.5 ? clamp(from.f.x + (m.clientX - from.x) / spanX, 0, 1) : from.f.x,
        y: Math.abs(spanY) > 0.5 ? clamp(from.f.y + (m.clientY - from.y) / spanY, 0, 1) : from.f.y,
      }
      setMoving(last)
    }
    const done = () => {
      el.onpointermove = null
      el.onpointerup = null
      el.onpointercancel = null
      if (last !== from.f) save.current(shapeNow.current, last)
    }
    el.onpointerup = done
    el.onpointercancel = done
  }

  /*
   * How close the editor is looking — a magnifier on the preview, not the export. Enlarges the
   * frame itself (not a CSS transform), so every caption, layer, blur box and handle stays
   * where it belongs and every drag keeps working; the stage scrolls once it is bigger than
   * the space it has. Ctrl/⌘ + scroll — which is what a trackpad pinch sends — zooms it around
   * the pointer.
   */
  const [view, setView] = useState(1)
  const viewNow = useRef(1)
  viewNow.current = view
  const fit = useRef<HTMLDivElement>(null)
  const anchor = useRef<{ x: number; y: number; ratio: number } | null>(null)
  const zoomView = useCallback((next: number, at?: { x: number; y: number }) => {
    const to = clamp(Math.round(next * 100) / 100, 1, 4)
    const el = fit.current
    if (el && to !== viewNow.current) {
      //: Keep the point under the pointer (or the middle) where it is as the view grows.
      const x = at?.x ?? el.clientWidth / 2
      const y = at?.y ?? el.clientHeight / 2
      anchor.current = { x, y, ratio: to / viewNow.current }
    }
    setView(to)
  }, [])
  useEffect(() => {
    const el = fit.current
    const a = anchor.current
    if (!el || !a) return
    anchor.current = null
    el.scrollLeft = (el.scrollLeft + a.x) * a.ratio - a.x
    el.scrollTop = (el.scrollTop + a.y) * a.ratio - a.y
  }, [view])
  useEffect(() => {
    const el = fit.current
    if (!el) return
    const onWheel = (e: WheelEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return
      e.preventDefault()
      const box = el.getBoundingClientRect()
      zoomView(viewNow.current * Math.exp(-e.deltaY * 0.0025), {
        x: e.clientX - box.left,
        y: e.clientY - box.top,
      })
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [zoomView])

  //: Scroll over the picture adjusts the framing zoom — at 100% view. Once the view is zoomed
  //: in, plain scrolling pans around it instead, and Ctrl/⌘ + scroll belongs to the view.
  //: Bound by hand because React's wheel listener is passive.
  const stage = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = stage.current
    if (!el || !framable) return
    const onWheel = (e: WheelEvent) => {
      if (!(e.target instanceof HTMLVideoElement)) return
      if (e.ctrlKey || e.metaKey || viewNow.current > 1) return
      e.preventDefault()
      const f = latest.current
      nudge({ ...f, zoom: clamp(f.zoom * Math.exp(-e.deltaY * 0.0015), 1, MAX_ZOOM) })
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [framable, nudge])

  /*
   * The blurred backdrop, drawn from the playing video so it moves with it. Drawn small and
   * stretched, which is what the export does too (`ffmpeg.place`) — a blur at an eighth of the
   * size is the same picture at a fraction of the cost.
   */
  const backdrop = useRef<HTMLCanvasElement>(null)
  const blurring = Boolean(box) && frame.background === 'blur'
  useEffect(() => {
    const canvas = backdrop.current
    const el = video.current
    if (!blurring || !canvas || !el || !natural) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    canvas.height = 48
    canvas.width = Math.max(2, Math.round(48 * ratio))
    let raf = 0
    const draw = () => {
      if (el.readyState >= 2) {
        //: Cover, centred — the backdrop is never letterboxed itself.
        const scale = Math.max(canvas.width / natural, canvas.height / 1)
        const w = natural * scale
        const h = scale
        ctx.filter = 'blur(2px) brightness(0.88)'
        ctx.drawImage(el, (canvas.width - w) / 2, (canvas.height - h) / 2, w, h)
      }
      raf = requestAnimationFrame(draw)
    }
    draw()
    return () => cancelAnimationFrame(raf)
  }, [blurring, natural, ratio])

  /*
   * Text layers — as many as the creator wants, like subtitles: each its own words, look, size,
   * colour and time on screen, dragged to where it sits in the shape being previewed.
   *
   * Held here while being edited so a keystroke or a drag shows at once, and written as one
   * list when the editing pauses. The server's copy wins again once nothing is mid-edit.
   */
  const textStyles = useTextStyles()
  const fontData = useFonts()
  useEffect(() => {
    if (fontData.data) registerFonts(fontData.data)
  }, [fontData.data])
  /** The renderer's family list for a line, so the preview draws it in the export's face. */
  const familyOf = (l: TextLayerIn) => {
    const langs = fontData.data?.languages ?? []
    const code = languageOf(l.text ?? '', langs, s.planLanguage)
    const stack = langs.find((x) => x.code === code)?.stacks[l.typeface ?? 'sans']
    return stack ? cssFamily(stack) : undefined
  }
  const leadingOf = (l: TextLayerIn) => {
    const code = languageOf(l.text ?? '', fontData.data?.languages ?? [], s.planLanguage)
    return langs.data?.find((x) => x.code === code)?.line_height
  }
  const [layers, setLayers] = useState<TextLayerIn[]>(s.textLayers)
  const layersKey = JSON.stringify(s.textLayers)
  const editingLayers = useRef(false)
  useEffect(() => {
    if (!editingLayers.current) setLayers(s.textLayers)
  }, [layersKey])
  const saveLayers = useRef(s.setTextLayers)
  saveLayers.current = s.setTextLayers
  const layerTimer = useRef<number | undefined>(undefined)
  const editLayers = useCallback((next: TextLayerIn[]) => {
    setLayers(next)
    editingLayers.current = true
    window.clearTimeout(layerTimer.current)
    layerTimer.current = window.setTimeout(() => {
      editingLayers.current = false
      saveLayers.current(next)
    }, 400)
  }, [])
  useEffect(() => () => window.clearTimeout(layerTimer.current), [])
  const [chosenLayer, setChosenLayer] = useState<string | null>(null)

  /** Where a layer sits in the shape on screen, borrowing another shape's spot if it has none
   *  here — the same fallback the renderer uses. */
  const spotOf = (l: TextLayerIn) =>
    l.at?.[shape] ?? Object.values(l.at ?? {})[0] ?? { x: 0.5, y: 0.15 }
  const addLayer = () => {
    //: Into the band above a fitted picture, stepping down so new layers do not stack exactly.
    const top = box ? Math.max(0.08, box.top / 2) : 0.15
    const y = clamp(top + 0.07 * (layers.length % 6), 0.05, 0.95)
    const id = Math.random().toString(36).slice(2, 10)
    editLayers([
      ...layers,
      {
        id,
        text: 'Your text',
        style: 'title',
        size: 1,
        color: null,
        bold: false,
        typeface: 'sans',
        start_ms: 0,
        end_ms: null,
        at: { [shape]: { x: 0.5, y } },
      },
    ])
    setChosenLayer(id)
  }
  /** Pick a layer — and, if it is not on screen at the playhead, go to where it is. */
  const chooseLayer = (id: string) => {
    setChosenLayer(id)
    const l = layers.find((x) => x.id === id)
    if (!l) return
    const start = l.start_ms ?? 0
    if (at < start || (l.end_ms != null && at >= l.end_ms)) seek(inside(start, l.end_ms))
  }
  const patchLayer = (id: string, patch: Partial<TextLayerIn>) =>
    editLayers(layers.map((l) => (l.id === id ? { ...l, ...patch } : l)))
  const moveLayer = (id: string, spot: { x: number; y: number }) =>
    editLayers(layers.map((l) => (l.id === id ? { ...l, at: { ...l.at, [shape]: spot } } : l)))
  const showing = layers.filter(
    (l) =>
      (l.text ?? '').trim() && at >= (l.start_ms ?? 0) && (l.end_ms == null || at < l.end_ms),
  )

  /*
   * Blur regions: parts of the footage to hide — an old subtitle, a logo, a username. Placed
   * on the picture rather than the frame (the renderer blurs the source before framing it),
   * so a region drawn on the TikTok preview covers the same thing in the YouTube export.
   */
  const [blurs, setBlurs] = useState<BlurIn[]>(s.blurRegions)
  const blursKey = JSON.stringify(s.blurRegions)
  const editingBlurs = useRef(false)
  useEffect(() => {
    if (!editingBlurs.current) setBlurs(s.blurRegions)
  }, [blursKey])
  const saveBlurs = useRef(s.setBlurRegions)
  saveBlurs.current = s.setBlurRegions
  const blurTimer = useRef<number | undefined>(undefined)
  const editBlurs = useCallback((next: BlurIn[]) => {
    setBlurs(next)
    editingBlurs.current = true
    window.clearTimeout(blurTimer.current)
    blurTimer.current = window.setTimeout(() => {
      editingBlurs.current = false
      saveBlurs.current(next)
    }, 400)
  }, [])
  useEffect(() => () => window.clearTimeout(blurTimer.current), [])
  const [chosenBlur, setChosenBlur] = useState<string | null>(null)
  //: A blur is on an upload, timed in that upload's clock — so it is matched against the clip
  //: playing now, and its times are read and set in that clip's own time.
  const blurAsset = clipNow?.asset_id ?? own
  const blurAt = clipNow ? clipNow.in_ms + Math.max(0, at - clipNow.at) : at
  const addBlur = () => {
    //: Across the bottom of the picture, where a burnt-in subtitle nearly always is.
    const id = Math.random().toString(36).slice(2, 10)
    editBlurs([
      ...blurs,
      {
        id,
        shape: 'rect',
        x: 0.1,
        y: 0.78,
        w: 0.8,
        h: 0.14,
        strength: 40,
        start_ms: 0,
        end_ms: null,
        asset_id: placed ? blurAsset : null,
      },
    ])
    setChosenBlur(id)
  }
  const patchBlur = (id: string, patch: Partial<BlurIn>) =>
    editBlurs(blurs.map((b) => (b.id === id ? { ...b, ...patch } : b)))
  const chooseBlur = (id: string) => {
    setChosenBlur(id)
    const b = blurs.find((x) => x.id === id)
    if (!b) return
    const start = b.start_ms ?? 0
    const upload = b.asset_id ?? own
    const showing = upload === blurAsset && blurAt >= start && (b.end_ms == null || blurAt < b.end_ms)
    if (showing) return
    if (!placed) {
      seek(inside(start, b.end_ms))
      return
    }
    //: Where its window lands in the edit, if anywhere is still in it.
    const hit = upload ? placeIn(placed, upload, start, b.end_ms ?? Number.MAX_SAFE_INTEGER)[0] : null
    if (hit) seek(inside(hit.span[0], hit.span[1]))
  }
  const visibleBlurs = blurs.filter(
    (b) =>
      (b.asset_id ?? own) === blurAsset &&
      blurAt >= (b.start_ms ?? 0) &&
      (b.end_ms == null || blurAt < b.end_ms),
  )

  /**
   * A new line after line `i` (or before the first, for -1). Before any edit that is "after
   * scene i"; once the video is edited, the gap is found in the finished video and turned
   * back into a moment of the upload playing there, which is what a line is stored as.
   */
  const insertAfter = (i: number) => {
    if (!placed) return s.insertCue(i)
    const prev = cues[i]
    const next = cues[i + 1]
    const opens = prev ? prev.endMs : 0
    const closes = next ? next.startMs : Math.min(duration, opens + 2000)
    const gap = closes - opens
    const start = gap >= 400 ? opens : Math.max(0, closes - 1000)
    const length = Math.max(400, Math.min(gap > 0 ? gap : 1000, 6000))
    const hit = clipAt(placed, Math.min(start, Math.max(0, duration - 1)))
    if (!hit) return
    const clip = placed[hit.index]!
    const end = Math.min(clip.out_ms, hit.src + length)
    s.addLine(hit.src, Math.max(200, end - hit.src), clip.asset_id)
  }

  /*
   * Find and replace across every line — a name the speech engine got wrong is usually wrong
   * in thirty places. Matched against the words that will be burnt in (the primary track),
   * replaced literally, and written as one request so it lands everywhere or nowhere.
   */
  const [find, setFind] = useState('')
  const [swap, setSwap] = useState('')
  const [matchCase, setMatchCase] = useState(false)
  const [replaced, setReplaced] = useState<{
    count: number
    lines: number
    undo: { scene_id: string; text: string }[]
  } | null>(null)
  const [replacing, setReplacing] = useState(false)
  const [findError, setFindError] = useState<string | null>(null)
  const finder = useMemo(
    () =>
      find
        ? new RegExp(find.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), matchCase ? 'g' : 'gi')
        : null,
    [find, matchCase],
  )
  const primaryOf = (cue: Cue) => lineIn(cue, tracks[0]!, s.sourceLanguage)
  const hits = useMemo(() => {
    const out = new Map<string, number>()
    if (!finder) return out
    for (const cue of cues) {
      const n = primaryOf(cue).match(finder)?.length ?? 0
      if (n) out.set(cue.id, n)
    }
    return out
  }, [finder, cues, tracks, s.sourceLanguage])
  const hitCount = [...hits.values()].reduce((a, b) => a + b, 0)
  const replaceAll = async () => {
    if (!finder || !hitCount) return
    const changes = cues
      .filter((cue) => hits.has(cue.id))
      //: A function, so `$1` or `$&` in the replacement is text rather than a pattern.
      .map((cue) => ({ cue, text: primaryOf(cue).replace(finder, () => swap) }))
    setReplacing(true)
    setFindError(null)
    try {
      await s.editLines(
        [...new Map(changes.map(({ cue, text }) => [cue.sceneId, text])).entries()].map(
          ([scene_id, text]) => ({ scene_id, text }),
        ),
      )
      setReplaced({
        count: hitCount,
        lines: changes.length,
        undo: [
          ...new Map(changes.map(({ cue }) => [cue.sceneId, primaryOf(cue)])).entries(),
        ].map(([scene_id, text]) => ({ scene_id, text })),
      })
    } catch (e) {
      setFindError(e instanceof Error ? e.message : 'That did not save.')
    } finally {
      setReplacing(false)
    }
  }
  const undoReplace = async () => {
    if (!replaced) return
    setReplacing(true)
    try {
      await s.editLines(replaced.undo)
      setReplaced(null)
    } catch (e) {
      setFindError(e instanceof Error ? e.message : 'That did not save.')
    } finally {
      setReplacing(false)
    }
  }

  durationRef.current = duration
  const seek = useCallback(
    (ms: number) => {
      const el = video.current
      const list = placedRef.current
      if (list?.length) {
        //: Into the edit: the clip at that moment, and the moment in its upload.
        const hit = clipAt(list, clamp(ms, 0, Math.max(0, durationRef.current - 1)))
        if (hit) {
          if (hit.index !== indexRef.current) {
            const sameUpload = list[hit.index]!.asset_id === list[indexRef.current]?.asset_id
            if (sameUpload && el) el.currentTime = hit.src / 1000
            else pendingSeek.current = { src: hit.src, play: el ? !el.paused : false }
            indexRef.current = hit.index
            setClipIndex(hit.index)
          } else if (el) {
            el.currentTime = hit.src / 1000
          }
          const speech = dub.ref.current
          if (speech && dub.ready) speech.currentTime = hit.src / 1000
        }
        setAt(ms)
        return
      }
      if (el) el.currentTime = Math.max(0, ms / 1000)
      //: Scrubbing has to move the voice as well, or the picture jumps and the speech
      //: carries on from where it was.
      const speech = dub.ref.current
      if (speech && dub.ready) speech.currentTime = Math.max(0, ms / 1000)
      setAt(ms)
    },
    [dub.ref, dub.ready],
  )

  //: Every frame while playing, so a cut is stepped over on time — a time update fires only a
  //: few times a second, which would show a quarter-second of what was cut out.
  useEffect(() => {
    if (!playing || !placed) return
    let raf = 0
    const tick = () => {
      if (video.current) follow(video.current)
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [playing, placed, follow])

  const toggle = useCallback(() => {
    const el = video.current
    if (el) {
      if (el.paused) {
        //: From the start again once the end has been reached.
        if (placedRef.current?.length && at >= durationRef.current - 50) seek(0)
        void el.play()
      } else el.pause()
      return
    }
    //: No video on a narrated project — the pictures are stills. If the narration is loaded
    //: it is the thing being played, and the pictures follow it; otherwise the bare clock
    //: below runs so the preview still moves before any voice has been made.
    const speech = dub.ref.current
    if (speech && dub.ready) {
      if (speech.paused) void speech.play().catch(() => {})
      else speech.pause()
      setPlaying(speech.paused)
      return
    }
    setPlaying((was) => !was)
  }, [dub.ref, dub.ready, at, seek])

  /*
   * The clock, when there is no video to be one.
   *
   * Every other lane inherits time from the footage it is previewing. A narrated video has no
   * footage yet — it is a script, a voice and a pile of pictures — so pressing play advanced
   * nothing and the preview sat on the first line forever.
   *
   * Real time, sampled, rather than a frame counter: the beats come from measured speech, so
   * the preview should drift the same way the render will.
   */
  /*
   * The narration drives everything when it is playing.
   *
   * One clock or the pictures and the voice drift apart — they were two independent timers,
   * so a line could be on screen while a different one was being spoken. The audio is the
   * authority because it is the thing whose length is real: a beat lasts exactly as long as
   * its line took to say.
   */
  useEffect(() => {
    const speech = dub.ref.current
    if (!speech || !dub.ready) return
    const follow = () => setAt(Math.round(speech.currentTime * 1000))
    const started = () => setPlaying(true)
    const stopped = () => setPlaying(false)
    speech.addEventListener('timeupdate', follow)
    speech.addEventListener('play', started)
    speech.addEventListener('pause', stopped)
    speech.addEventListener('ended', stopped)
    return () => {
      speech.removeEventListener('timeupdate', follow)
      speech.removeEventListener('play', started)
      speech.removeEventListener('pause', stopped)
      speech.removeEventListener('ended', stopped)
    }
  }, [dub.ref, dub.ready])

  useEffect(() => {
    //: Only when nothing else is keeping time — a video, or a narration that has loaded.
    if (!playing || video.current || (dub.ref.current && dub.ready)) return
    const started = Date.now() - at
    const tick = setInterval(() => {
      const now = Date.now() - started
      if (now >= duration) {
        setAt(duration)
        setPlaying(false)
        return
      }
      setAt(now)
    }, 100)
    return () => clearInterval(tick)
  }, [playing, duration, at, dub.ref, dub.ready])

  // Space plays and pauses, the arrows step a second — the shortcuts every editor has, and
  // the reason a captioner can work without reaching for the mouse. Ignored while typing, or
  // space would insert a character instead of pausing.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null
      if (el && (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT')) return
      if (e.code === 'Space') {
        e.preventDefault()
        toggle()
      } else if (e.code === 'ArrowRight') seek(Math.min(duration, at + 1000))
      else if (e.code === 'ArrowLeft') seek(Math.max(0, at - 1000))
      /*
       * Mark in and out while listening — the way captioning is actually done. You hear the
       * line begin, you press `[`. Both act on the cue currently on screen, or on the next
       * one when the playhead is in a gap, so marking the start of a line you can hear
       * approaching works without selecting it first.
       */
      else if (e.key === '[' || e.key === ']') {
        const target = live ?? cues.find((c) => c.startMs >= at)
        if (!target) return
        e.preventDefault()
        const i = cues.indexOf(target)
        if (e.key === '[') {
          const floor = cues[i - 1]?.endMs ?? 0
          const start = Math.min(Math.max(at, floor), target.endMs - 200)
          retime.current(target.id, start, target.endMs - start)
        } else {
          const ceiling = cues[i + 1]?.startMs ?? duration
          const end = Math.max(Math.min(at, ceiling), target.startMs + 200)
          retime.current(target.id, target.startMs, end - target.startMs)
        }
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [toggle, seek, at, duration, cues, live, s])

  return (
    <View
      full
      action={
        <>
          <div className="why">
            {/*
             * What this screen is about to do, in the words of the lane it is in.
             *
             * Dub and Subtitle share this editor because they share the work — read back
             * what was heard, fix it, commit — but they do not share the outcome. Telling a
             * creator dubbing their video into Burmese that "only the captions are drawn on"
             * describes a different product from the one they are buying.
             */}
            <span>
              {narrating
                ? NARRATE_WHY
                : edited
                  ? `Your video comes back as you cut it — ${placed?.length ?? 0} ${
                      placed?.length === 1 ? 'clip' : 'clips'
                    }, ${clock(duration)}.${dubbing ? ' The original speech is replaced.' : ''}`
                  : dubbing
                    ? DUB_WHY
                    : SUBTITLE_WHY}
            </span>
            <b>{s.formats[shape] === 'ready' ? 'Up to date' : '2 credits'}</b>
          </div>
          {/*
           * Export: exactly what is in the editor, in the shape on screen — then the delivery
           * page, on that shape, to watch it being made and download it.
           */}
          <button
            className="btn primary block"
            onClick={() => s.exportVideo(shape)}
            disabled={(dubbing || narrating) && !s.voiceId}
          >
            <IconSpark size={19} />
            {(dubbing || narrating) && !s.voiceId
              ? 'Choose a voice first'
              : s.formats[shape] === 'ready'
                ? `Open the ${SHAPES.find((x) => x.id === shape)?.name ?? shape} video`
                : `Export the ${SHAPES.find((x) => x.id === shape)?.name ?? shape} video`}
          </button>
        </>
      }
    >
        <div className="ed">
          {/*
           * Two rows, because the header does two jobs.
           *
           * What this is and how far along it is belong together and change rarely; the
           * controls are used constantly and need room. Sharing one row made a strip of
           * eleven controls that wrapped, and putting the pipeline on a line of its own left
           * it stranded at a third of the page width beside empty space.
           */}
          <header className="ed-top">
            <span className="ed-what">
              {/* The lane's own name, from the one table that has it — so a lane added
                  later is not a third special case here. */}
              <b>{RECIPES.find((r) => r.id === s.recipe)?.name ?? 'Subtitles'}</b>
              <span>
                {cues.length} lines · {clock(duration)}
              </span>
            </span>
            <span className="ed-flow">
              <Pipeline used={s.stages} state={s.progress} exported={s.exported} links={s.stepLinks} />
            </span>
          </header>

          {/*
           * The dub itself: who says it, and hearing them say it over the footage.
           *
           * On its own row above the caption controls rather than among them, because it is
           * a different kind of decision — those adjust how the words *look*, this decides
           * what the video *sounds* like, which is the whole product on this lane.
           */}
          {dubbing || narrating ? (
            <div className="ed-dub">
              {/*
               * `planLanguage`, not `language`. The second is the *channel's* language — what
               * this creator usually works in — and passing it here asked for voices for the
               * wrong language and previewed them reading the wrong one: a creator dubbing
               * into Burmese pressed play on a voice and heard an English sentence.
               */}
              <Voices projectId={s.projectId ?? ''} language={s.planLanguage} picked={s.voiceId} />
              {/*
               * Which language is burnt onto a dub.
               *
               * Not the same question as which language it is spoken in, and a dub is where
               * they come apart: the audio is Burmese, and the creator may still want English
               * on screen for viewers who have it muted — or their own language, for viewers
               * reading along. Empty means the project's own, which is why the current value
               * falls back to it.
               */}
              <label className="lang ed-subs">
                <span>Subtitled in</span>
                <select
                  value={tracks[0] ?? s.planLanguage}
                  onChange={(e) => {
                    const next = e.target.value
                    for (const was of tracks) if (was !== next) s.setTrack(was, false)
                    s.setTrack(next, true)
                  }}
                >
                  {(langs.data ?? [])
                    .filter((l) => l.can_render)
                    .map((l) => (
                      <option key={l.code} value={l.code}>
                        {l.code === l.english.toLowerCase() ? l.name : `${l.name} · ${l.english}`}
                      </option>
                    ))}
                </select>
              </label>

              <div className="ed-hear">
                <button
                  type="button"
                  className="chip"
                  aria-pressed={hearDub}
                  disabled={!s.voiceId}
                  title={
                    s.voiceId
                      ? 'Play the video with the dub instead of the original audio'
                      : 'Pick a voice first'
                  }
                  onClick={() => setHearDub((was) => !was)}
                >
                  {dub.working ? (
                    <>
                      <span className="spinner" aria-hidden="true" />
                      Preparing
                    </>
                  ) : hearDub ? (
                    narrating ? 'Hearing it' : 'Hearing the dub'
                  ) : narrating ? (
                    'Hear it'
                  ) : (
                    'Hear the dub'
                  )}
                </button>
                <small>
                  {dub.problem
                    ? dub.problem
                    : dub.working
                      ? `Speaking ${cues.length} ${cues.length === 1 ? 'line' : 'lines'}… ${dub.elapsed}s`
                      : hearDub
                        ? 'The original is muted. This is the whole video in that voice.'
                        : narrating ? 'Reads your script aloud in the voice you picked.' : 'Plays the whole video in the voice you picked.'}
                </small>
              </div>
            </div>
          ) : null}

          <div className="ed-bar">
            {/* Where it is going. The preview crops exactly as ffmpeg does for that shape. */}
            <span className="ed-shapes" role="group" aria-label="Where you are posting it">
              {SHAPES.map((x) => (
                <button
                  key={x.id}
                  aria-pressed={shape === x.id}
                  onClick={() => setShape(x.id)}
                  title={`${x.name} — also ${x.also} · ${x.id}`}
                >
                  <b>{x.name}</b>
                  <small>{x.id}</small>
                </button>
              ))}
            </span>

            {/*
             * Framing for the shape on screen, CapCut's way: Fit shows the whole picture over a
             * black or blurred background, Fill covers the frame, and the zoom runs between and
             * past them. The drag itself happens on the picture.
             */}
            {framable ? (
              <span className="ed-frame" role="group" aria-label="Position the picture">
                <span className="ed-seg">
                  <button
                    type="button"
                    aria-pressed={isFit}
                    onClick={() => nudge({ ...frame, zoom: 1, x: 0.5, y: 0.5 })}
                    title="The whole picture, with a background around it"
                  >
                    Fit
                  </button>
                  <button
                    type="button"
                    aria-pressed={isFill}
                    onClick={() => nudge({ ...frame, zoom: filled, x: 0.5, y: 0.5 })}
                    title="Cover the frame — the edges are cropped"
                  >
                    Fill
                  </button>
                </span>
                <span className="ed-seg" aria-label="Background">
                  <button
                    type="button"
                    aria-pressed={frame.background === 'black'}
                    disabled={isFill || frame.zoom > filled}
                    onClick={() => nudge({ ...frame, background: 'black' })}
                  >
                    Black
                  </button>
                  <button
                    type="button"
                    aria-pressed={frame.background === 'blur'}
                    disabled={isFill || frame.zoom > filled}
                    onClick={() => nudge({ ...frame, background: 'blur' })}
                  >
                    Blur
                  </button>
                  {/* Any colour: picking one selects it, clicking the swatch picks again. */}
                  <label
                    className="ed-swatch"
                    aria-pressed={frame.background === 'color'}
                    data-disabled={isFill || frame.zoom > filled || undefined}
                    title="A colour of your own"
                  >
                    <i style={{ background: frame.color }} />
                    Colour
                    <input
                      type="color"
                      value={frame.color}
                      disabled={isFill || frame.zoom > filled}
                      onChange={(e) => nudge({ ...frame, background: 'color', color: e.target.value })}
                      onClick={() => {
                        if (frame.background !== 'color') nudge({ ...frame, background: 'color' })
                      }}
                    />
                  </label>
                </span>
                <small>Zoom</small>
                <input
                  type="range"
                  min={1}
                  max={MAX_ZOOM}
                  step={0.05}
                  value={frame.zoom}
                  aria-label="Zoom"
                  onChange={(e) => nudge({ ...frame, zoom: Number(e.target.value) })}
                />
              </span>
            ) : null}

            {/*
             * Reading pace. Shown only when something is actually wrong with it, because a
             * control that says "0 lines too fast" every time is a control people stop
             * reading — and this one needs to be noticed the once it matters.
             */}
            {tooFast.size ? (
              <span className="ed-pace">
                <b>{tooFast.size}</b>
                <small>
                  {tooFast.size === 1 ? 'line is' : 'lines are'} too fast to read
                </small>
                <button
                  className="chip"
                  disabled={fixTiming.isPending}
                  title="Widen each caption into the silence around it, and shorten the ones still too long"
                  onClick={() => fixTiming.mutate(true)}
                >
                  {fixTiming.isPending ? 'Fixing…' : 'Fix the pace'}
                </button>
              </span>
            ) : null}

            {/*
             * The face, as a list rather than buttons: the server says which there are, and
             * more are coming. Each language pack decides what "serif" means for its script.
             */}
            <label className="lang ed-font">
              <span>Font</span>
              <select
                value={s.captionTypeface}
                onChange={(e) => s.setCaptionTypeface(e.target.value)}
              >
                {(fontData.data?.typefaces ?? [{ id: 'sans', name: 'Sans' }]).map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}
                  </option>
                ))}
              </select>
            </label>

            <span className="ed-size" role="group" aria-label="Caption size">
              <button
                onClick={() => s.setCaptionScale(s.captionScale - 0.1)}
                disabled={s.captionScale <= 0.6}
                aria-label="Smaller captions"
              >
                A
              </button>
              <button
                onClick={() => s.setCaptionScale(s.captionScale + 0.1)}
                disabled={s.captionScale >= 1.8}
                aria-label="Bigger captions"
              >
                A
              </button>
            </span>

            <span className="ed-styles" role="group" aria-label="Caption style">
              {CAPTION_STYLES.map((c) => (
                <button
                  key={c.id}
                  aria-pressed={s.captionStyle === c.id}
                  onClick={() => s.setCaptionStyle(c.id)}
                  title={c.name}
                >
                  {/* Drawn in the style it selects. A list of names cannot be compared. */}
                  <em style={styleOf(c.id, true)}>Aa</em>
                </button>
              ))}
            </span>

            {/*
             * How the caption moves, which is a separate decision from how it looks.
             *
             * Word-by-word is the short-form convention and what this shipped with — but it
             * is a distraction on anything a viewer reads rather than skims, and there was no
             * way to turn it off. Still is also the cheaper render: one image per line
             * instead of one per word.
             */}
            <span className="ed-motion" role="group" aria-label="Caption motion">
              <button
                className="chip"
                aria-pressed={s.captionKaraoke}
                onClick={() => s.setCaptionKaraoke(true)}
                title="Each word lights up as it is spoken"
              >
                Word by word
              </button>
              <button
                className="chip"
                aria-pressed={!s.captionKaraoke}
                onClick={() => s.setCaptionKaraoke(false)}
                title="The whole line stays still"
              >
                Still
              </button>
            </span>

            {/*
             * The language-track picker lived here: a chip per language, burning a second set
             * of captions in under the first. It works — `POST /projects/{id}/tracks/{lang}`
             * and the stacked rasterizer are still there — but it was the loudest control on a
             * toolbar most people will never translate anything with, and translation wants to
             * be a deliberate act rather than a row of switches. Hidden until it comes back in
             * a shape that earns the space.
             */}
            {/*
             * What to show under each caption for checking.
             *
             * Only on a translation, and off by default: most of the time the caption is the
             * only text that matters, and a permanent second line halves how many cues fit on
             * screen. It earns its space the moment you are checking a translation you cannot
             * read back — which is the whole reason it exists.
             */}
            {/*
             * Whether the source line shows at all — a whole-file switch, because that is the
             * only honest one. *Which language* each line shows in is decided on the line
             * itself: see the tag in `Row`.
             */}
            {showSource ? (
              <span className="ref-pick">
                <button
                  type="button"
                  aria-pressed={reference}
                  onClick={() => setReference((v) => !v)}
                >
                  Show original
                </button>
              </span>
            ) : null}

            <Glossary terms={s.glossary} onChange={s.setGlossary} />
          </div>

          {/* The server's own words. The usual reason is one an operator has to fix, and the
              creator needs to be told rather than left clicking a button that does nothing. */}
          {s.trackError ? (
            <p className="ed-error" role="alert">
              {s.trackError}
            </p>
          ) : null}

          <div className="ed-main">
            <div className="ed-stage">
              {/*
                * Sizes the frame to fit the row in *both* axes.
                *
                * The frame carries an aspect ratio and a height budget, and those two
                * fought: `max-height` clamped the height while nothing clamped the width,
                * so the box kept its width and stopped being the shape it claims to
                * export — a 9:16 frame measured 1.4:1, landscape, on a short window. The
                * video inside still sized itself against the *unclamped* height and hung
                * up to 235px past the bottom of its own box, where `overflow: hidden` cut
                * the picture off above the play bar.
                *
                * A size container is what lets the frame see the height it was given, so
                * one dimension can be derived from the other instead of the two being
                * declared independently and disagreeing.
                */}
              <div className="ed-viewzoom" role="group" aria-label="Zoom the preview">
                <button
                  type="button"
                  onClick={() => zoomView(view - 0.25)}
                  disabled={view <= 1}
                  aria-label="Zoom out"
                  title="Zoom out · Ctrl/⌘ + scroll"
                >
                  −
                </button>
                <span>{Math.round(view * 100)}%</span>
                <button
                  type="button"
                  onClick={() => zoomView(view + 0.25)}
                  disabled={view >= 4}
                  aria-label="Zoom in"
                  title="Zoom in · Ctrl/⌘ + scroll"
                >
                  +
                </button>
                <button type="button" onClick={() => zoomView(1)} disabled={view === 1}>
                  Fit
                </button>
              </div>
              <div className="ed-fit" ref={fit} style={{ ['--view' as string]: view }}>
                <div
                  ref={stage}
                  className="ed-video"
                  data-shape={shape}
                  // `cqmin` is 1% of the frame's smaller side, which is exactly what the
                  // rasterizer sizes from — so the caption here is the caption that burns in,
                  // at any preview size, with no measuring in JavaScript.
                  style={{
                    ['--cap' as string]: s.captionScale,
                    ['--lead' as string]: leading,
                    //: The band colour the creator picked, as the export will fill it.
                    ...(box && frame.background === 'color' ? { background: frame.color } : {}),
                  }}
                >
                  {/*
                   * What the frame shows, and it is not the same question on every lane.
                   *
                   * A lane that keeps the creator's footage previews that footage: the video is
                   * the subject and the clock. A narrated video has no such thing — it is a
                   * sequence of pictures, one per line, and the source is only the first of
                   * them. Playing it linearly showed the whole clip running under captions cut
                   * from a script, which is not the video that will be rendered.
                   */}
                  {/* The narration. Rendered rather than constructed, so it belongs to the
                      tree that owns it and its state can be seen from outside this file. */}
                  <audio ref={speech} hidden />

                  {narrating ? (
                    <div className="ed-plate">
                      {/*
                       * A still is drawn; a clip is played.
                       *
                       * Both arrive as `/assets/<uuid>` with no extension, so the kind comes
                       * from the server. Handing an mp4 to `background-image` renders a black
                       * frame and reports nothing — which is exactly what a creator saw after
                       * narrating over a video clip.
                       */}
                      {beat?.pictureIsClip && beat.pictureUrl ? (
                        <video
                          key={beat.pictureUrl}
                          ref={plate}
                          src={beat.pictureUrl}
                          muted
                          loop
                          playsInline
                        />
                      ) : beat?.pictureUrl ? (
                        <span
                          className="ed-plate-still"
                          style={{ backgroundImage: `url("${beat.pictureUrl}")` }}
                        />
                      ) : (
                        <span className="ed-novideo">
                          <IconInfo size={20} />
                          <span>No picture on this line yet.</span>
                        </span>
                      )}
                    </div>
                  ) : s.sourceVideo ? (
                    <>
                    {blurring ? <canvas ref={backdrop} className="ed-backdrop" aria-hidden /> : null}
                    <video
                      ref={video}
                      src={playingSrc ?? undefined}
                      playsInline
                      onLoadedMetadata={(e) => {
                        const el = e.currentTarget
                        const { videoWidth: w, videoHeight: h } = el
                        setNatural(w && h ? w / h : null)
                        //: A clip in another upload has loaded: land where the edit says.
                        const wait = pendingSeek.current
                        if (wait) {
                          pendingSeek.current = null
                          el.currentTime = wait.src / 1000
                          if (wait.play) void el.play().catch(() => {})
                        } else if (clipNow && el.currentTime * 1000 < clipNow.in_ms) {
                          el.currentTime = clipNow.in_ms / 1000
                        }
                      }}
                      data-framed={box ? true : undefined}
                      data-moving={moving ? true : undefined}
                      title={box ? 'Drag to move · scroll to zoom' : undefined}
                      onPointerDown={grab}
                      style={
                        box
                          ? {
                              width: `${box.w * 100}%`,
                              height: `${box.h * 100}%`,
                              left: `${box.left * 100}%`,
                              top: `${box.top * 100}%`,
                            }
                          : undefined
                      }
                      onTimeUpdate={(e) => follow(e.currentTarget)}
                      onPlay={() => setPlaying(true)}
                      onPause={() => setPlaying(false)}
                    />
                    {box && blurs.length ? (
                      <BlurArea
                        box={box}
                        regions={visibleBlurs}
                        chosen={chosenBlur}
                        onPick={setChosenBlur}
                        onChange={(id, patch) => patchBlur(id, patch)}
                      />
                    ) : null}
                    </>
                  ) : (
                    <div className="ed-novideo">
                      <IconInfo size={20} />
                      <span>The video is still uploading.</span>
                    </div>
                  )}
                  {/*
                   * Every burnt-in language, drawn where it will burn in — and draggable.
                   *
                   * Caption height was hardcoded at 16% from the bottom, which is right for a
                   * talking head and wrong the moment the subject is in the lower third. Dragging
                   * it here is the only way to judge it, because whether a caption is in the way
                   * is a fact about *this* footage.
                   */}
                  {/*
                   * Everything burnt on top of the picture, drawn at export size and scaled to
                   * the preview — text layers, the caption, the mark — so lines break and sit
                   * exactly where the renderer puts them.
                   */}
                  <ExportFrame width={layout?.width ?? EXPORT[shape]![0]} height={layout?.height ?? EXPORT[shape]![1]}>
                    {(short) => (
                      <>
                        {showing.map((l) => (
                          <LayerBox
                            key={l.id}
                            layer={l}
                            spot={spotOf(l)}
                            short={short}
                            css={textStyles.data?.find((x) => x.id === l.style)?.css ?? ''}
                            family={familyOf(l)}
                            leading={leadingOf(l)}
                            chosen={chosenLayer === l.id}
                            onPick={() => setChosenLayer(l.id)}
                            onMove={(spot) => moveLayer(l.id, spot)}
                          />
                        ))}
                        {layout ? (
                          <CaptionPage
                            layout={layout}
                            cue={live}
                            at={at}
                            karaoke={s.captionKaraoke}
                            bottom={s.captionBottom}
                            onMove={s.setCaptionBottom}
                            hint={cues.length > 0}
                          />
                        ) : null}
                        {s.watermark !== 'none' ? (
                          <img
                            className="ed-mark"
                            alt=""
                            src={
                              s.watermark === 'own' && s.logoAssetId
                                ? assetUrl(s.logoAssetId)
                                : watermarkMark
                            }
                            //: `captions._brand`: 11% of the short edge, inset 4.5%, 72%.
                            style={{
                              width: `${Math.max(48, Math.round(short * 0.11))}px`,
                              right: `${Math.round(short * 0.045)}px`,
                              bottom: `${Math.round(short * 0.045)}px`,
                            }}
                          />
                        ) : null}
                      </>
                    )}
                  </ExportFrame>
                </div>
              </div>

              <div className="ed-transport">
                <button className="ed-play" onClick={toggle} aria-label={playing ? 'Pause' : 'Play'}>
                  {playing ? <Pause /> : <IconPlay size={20} />}
                </button>

                <Timeline
                  cues={cues}
                  at={at}
                  duration={duration}
                  live={live?.id ?? null}
                  onSeek={seek}
                  onTime={(id, startMs, endMs) => retimeCue(id, startMs, endMs - startMs)}
                  aside={
                    //: Moving every line sits with the timeline it moves, not up with the looks.
                    <span className="ed-shift" role="group" aria-label="Move every line">
                      <small>Shift all</small>
                      {[-500, -100, 100, 500].map((by) => (
                        <button key={by} onClick={() => s.shiftCues(by)}>
                          {by > 0 ? '+' : '−'}
                          {Math.abs(by) / 1000}s
                        </button>
                      ))}
                    </span>
                  }
                />

                <span className="ed-clock">
                  {clock(at)} <i>/</i> {clock(duration)}
                </span>
              </div>
              {s.sequence && placed && !narrating ? (
                <ClipStrip
                  sequence={s.sequence}
                  placed={placed}
                  at={at}
                  playing={clipIndex}
                  joining={s.joining}
                  onSeek={seek}
                  onChange={s.setSequence}
                  onAdd={s.joinClip}
                />
              ) : null}
            </div>

            <div className="ed-list">
              <TextLayers
                layers={layers}
                styles={textStyles.data ?? []}
                typefaces={fontData.data?.typefaces ?? []}
                chosen={chosenLayer}
                at={at}
                duration={duration}
                onChoose={chooseLayer}
                onAdd={addLayer}
                onPatch={patchLayer}
                onRemove={(id) => editLayers(layers.filter((l) => l.id !== id))}
              />
              <BlurPanel
                regions={blurs}
                chosen={chosenBlur}
                at={blurAt}
                duration={duration}
                available={framable}
                onChoose={chooseBlur}
                onAdd={addBlur}
                onPatch={patchBlur}
                onRemove={(id) => editBlurs(blurs.filter((b) => b.id !== id))}
              />
                {/*
                  * Find and replace sits between the text layers and the lines it changes — in
                  * the column where lines are edited, rather than up in the toolbar with the
                  * controls for how they look.
                  */}
                <div className="ed-find" role="search">
                <input
                  type="text"
                  placeholder="Find"
                  value={find}
                  onChange={(e) => {
                    setFind(e.target.value)
                    setReplaced(null)
                  }}
                  aria-label="Find"
                />
                <span className="ed-find-arrow">→</span>
                <input
                  type="text"
                  placeholder="Replace with"
                  value={swap}
                  onChange={(e) => setSwap(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') void replaceAll()
                  }}
                  aria-label="Replace with"
                />
                <button
                  type="button"
                  className="ed-find-case"
                  aria-pressed={matchCase}
                  onClick={() => setMatchCase((v) => !v)}
                  title="Match upper and lower case exactly"
                >
                  Aa
                </button>
                <small className="ed-find-count">
                  {find
                    ? hitCount
                      ? `${hitCount} in ${hits.size} ${hits.size === 1 ? 'line' : 'lines'}`
                      : 'No matches'
                    : ''}
                </small>
                <button
                  type="button"
                  className="ed-find-go"
                  disabled={!hitCount || replacing}
                  onClick={() => void replaceAll()}
                >
                  Replace all
                </button>
                {replaced ? (
                  <span className="ed-find-done">
                    Replaced {replaced.count} in {replaced.lines}{' '}
                    {replaced.lines === 1 ? 'line' : 'lines'}
                    <button type="button" disabled={replacing} onClick={() => void undoReplace()}>
                      Undo
                    </button>
                  </span>
                ) : null}
                {findError ? <small className="ed-find-error">{findError}</small> : null}
              </div>
              <div className="ed-rows">
                <div className="ed-head" aria-hidden="true">
                  <span>#</span>
                  <span>Line</span>
                  <span>
                    <i>In</i>
                    <i>Out</i>
                    <u>Length</u>
                  </span>
                </div>
                {/*
                  * A line can be added before the first cue too — a title, or something said
                  * before the first thing the engine heard.
                  */}
                <Insert onAdd={() => insertAfter(-1)} />
                {cues.map((cue, i) => (
                  <Row
                    key={cue.id}
                    cue={cue}
                    index={i}
                    spoken={s.sourceLanguage}
                    tracks={tracks}
                    reference={reference}
                    inEnglish={inEnglish.has(cue.id)}
                    cps={cps}
                    burnt={burntIn(cue, tracks[0])}
                    onFlip={() => flip(cue.id)}
                    live={live?.id === cue.id}
                    // A cue may not run past the one after it: burnt-in captions cannot overlap,
                    // so the second would be drawn on top of the first.
                    ceiling={cues[i + 1]?.startMs ?? duration}
                    floor={cues[i - 1]?.endMs ?? 0}
                    onSeek={() => seek(inside(cue.startMs, cue.endMs))}
                    onPeek={seek}
                    glossary={s.glossary}
                    onText={(text) => s.setCaptionText(cue.sceneId, text)}
                    onTime={(startMs, endMs) => retimeCue(cue.id, startMs, endMs - startMs)}
                    onKeep={(term) => s.setGlossary([...s.glossary, term])}
                    match={hits.has(cue.id)}
                    onRemove={() => s.removeScene(cue.sceneId)}
                    onInsert={() => insertAfter(i)}
                  />
                ))}
              </div>
            </div>
          </div>
        </div>
      </View>
    )
  }

/** One cue: when it shows, what it says, and whether it can be read in the time given. */
function Insert({ onAdd }: { onAdd: () => void }) {
  /*
   * "Put a line here."
   *
   * A thin strip between two cues rather than one button at the end of the list, because the
   * position is the whole request: a line the engine missed belongs at a particular moment,
   * and adding it at the end and dragging it into place is the same job done twice.
   *
   * Quiet until hovered. Forty of these down the side of a caption list would otherwise be
   * the loudest thing on the screen.
   */
  return (
    <button className="ed-insert" onClick={onAdd} title="Add a line here">
      <span>+ line</span>
    </button>
  )
}

function Row({
  cue,
  index,
  spoken,
  tracks,
  reference,
  inEnglish,
  cps,
  burnt,
  onFlip,
  live,
  ceiling,
  floor,
  glossary,
  onSeek,
  onPeek,
  onText,
  onTime,
  onKeep,
  onRemove,
  onInsert,
  match = false,
}: {
  /** Whether find-and-replace has a hit in this line. */
  match?: boolean
  cue: Cue
  index: number
  /** What was said, when that differs from what is written. `null` when not a translation. */
  spoken: string | null
  tracks: string[]
  /** Whether to show the source line underneath for checking. */
  reference: boolean
  /** Whether this line's source is shown in English rather than as it was spoken. */
  inEnglish: boolean
  /** Characters per second this language sustains, from the server — see `readableMs`. */
  cps: number
  /** The text that will actually be burnt in, which is what has to be readable. */
  burnt: string
  /** Switch this one line between as-spoken and English. */
  onFlip: () => void
  live: boolean
  ceiling: number
  floor: number
  glossary: string[]
  onSeek: () => void
  /** Put the preview at a moment, to show what a timing change did. */
  onPeek: (ms: number) => void
  onText: (text: string) => void
  onTime: (startMs: number, endMs: number) => void
  onKeep: (term: string) => void
  /** Throw this line away. */
  onRemove: () => void
  /** Add a line in the gap after this one. */
  onInsert: () => void
}) {
  const row = useRef<HTMLDivElement>(null)
  /*
   * Whatever is selected inside this row's primary line.
   *
   * Selecting the word is how a creator notices the problem in the first place — they are
   * reading the line, they hit "Computer", and they think "not that one". Offering it right
   * there beats making them retype it into a panel.
   */
  const [picked, setPicked] = useState('')
  const catchSelection = (e: React.SyntheticEvent<HTMLTextAreaElement>) => {
    const el = e.currentTarget
    const term = el.value.slice(el.selectionStart, el.selectionEnd).trim()
    setPicked(term.length > 1 && term.length < 60 ? term : '')
  }
  /*
   * The timing as the creator has just set it.
   *
   * Held here until the saved cue catches up, so three quick clicks on + move the line three
   * tenths rather than one: each step builds on the last instead of on a value the server has
   * not echoed back yet.
   */
  const [pending, setPending] = useState<{ start: number; end: number } | null>(null)
  useEffect(() => {
    if (pending && pending.start === cue.startMs && pending.end === cue.endMs) setPending(null)
  }, [pending, cue.startMs, cue.endMs])
  const startMs = pending?.start ?? cue.startMs
  const endMs = pending?.end ?? cue.endMs
  const retime = (start: number, end: number, show: number) => {
    setPending({ start, end })
    onTime(start, end)
    onPeek(show)
  }
  const shown = endMs - startMs

  /*
   * Comfortable reading time for this text, in this language.
   *
   * From the language pack's characters-per-second, which ranges from 7.5 for Chinese to 17
   * for English. A fixed threshold — what most tools use — is an English threshold, and it
   * tells a Chinese or Burmese creator that a caption they cannot possibly read is fine.
   */
  const rushed = burnt.trim().length > 0 && rushedAt(burnt, cps, shown)

  // Follow playback. Without this the list and the video drift apart the moment the track is
  // longer than the window, and the creator is hunting for the line they can hear.
  useEffect(() => {
    if (live) row.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [live])

  return (
    <>
      {/*
        * Selecting a line shows it. Clicking or tabbing anywhere into a row puts the preview on
        * the frames it is burnt into, so checking how a line looks is one click rather than a
        * scrub. Not when it is already the line on screen: editing it must not yank the video
        * back to its first frame on every keystroke-click.
        */}
      <div
        className="ed-cue"
        data-live={live}
        data-rushed={rushed}
        data-match={match || undefined}
        ref={row}
        onPointerDownCapture={() => {
          if (!live) onSeek()
        }}
        onFocusCapture={() => {
          if (!live) onSeek()
        }}
      >
        <button className="ed-n" onClick={onSeek} title="Jump the video here">
          {String(index + 1).padStart(2, '0')}
        </button>

        {/*
          * Throwing a line away.
          *
          * Needed as much as adding one: a speech engine writes lines over music that nobody
          * said, and until now there was no way to remove them from the editor at all.
          */}
        <button
          className="ed-drop"
          onClick={onRemove}
          title="Remove this line"
          aria-label="Remove this line"
        >
          ×
        </button>

        <div className="ed-cue-lines">
          {tracks.map((code, t) => (
            <CueText
              key={code}
              code={code}
              secondary={t > 0}
              text={lineIn(cue, code, spoken)}
              // Only the primary is editable: the others are translations of it, and letting
              // them drift apart silently is how a bilingual track stops being bilingual.
              onText={t === 0 ? onText : undefined}
              onSelect={t === 0 ? catchSelection : undefined}
              onBlur={t === 0 ? () => setPicked('') : undefined}
              label={`Line ${index + 1}${t > 0 ? ` in ${code}` : ''}`}
            />
          ))}
          {/*
           * What the caption is being checked against.
           *
           * Not a track — it is never burnt in — so it is a paragraph rather than another
           * textarea, and visibly not editable. Hidden when it would only repeat the caption.
           */}
          {reference ? (
            <p className="ed-cue-ref" lang={inEnglish ? 'en' : (cue.spokenLanguage ?? undefined)}>
              {/*
               * The tag is the switch.
               *
               * It says which language this line is showing in, and pressing it swaps between
               * as-spoken and English. Per line because that is where the need is: most of a
               * track is already readable and only the odd line is in a script the creator
               * cannot read — a whole-file control would translate English into English for
               * everything else.
               */}
              {cue.spokenLanguage && cue.spokenLanguage !== 'en' ? (
                <button
                  type="button"
                  className="cue-lang"
                  onClick={onFlip}
                  aria-pressed={inEnglish}
                  title={inEnglish ? 'Show it as spoken' : 'Show it in English'}
                >
                  {inEnglish ? 'EN' : cue.spokenLanguage.toUpperCase()}
                </button>
              ) : null}
              {(inEnglish ? (cue.translations.en ?? '') : cue.text) || '…'}
            </p>
          ) : null}
          {picked && !glossary.some((g) => g.toLowerCase() === picked.toLowerCase()) ? (
            <button
              className="ed-keep"
              // `onMouseDown`, not `onClick`: clicking blurs the textarea first, which clears
              // the selection and unmounts this button before the click ever lands.
              onMouseDown={(e) => {
                e.preventDefault()
                onKeep(picked)
                setPicked('')
              }}
            >
              Keep &ldquo;{picked}&rdquo; untranslated
            </button>
          ) : null}
      </div>

      <div className="ed-cue-time">
        {/*
          * Each edge has its own − and +: a tenth of a second per click, a whole second with
          * Shift. After each step the preview goes to the edge that moved — the frame the line
          * now appears on, or the moment just before it goes — so the change is seen, not
          * imagined.
          */}
        <Nudge
          ms={startMs}
          min={floor}
          max={endMs - 200}
          label={`Line ${index + 1} starts`}
          onChange={(at) => retime(at, endMs, inside(at, endMs))}
        />
        <i className="ed-arrow">→</i>
        <Nudge
          ms={endMs}
          min={startMs + 200}
          max={ceiling}
          label={`Line ${index + 1} ends`}
          onChange={(at) => retime(startMs, at, Math.max(startMs, at - 400))}
        />
        <span
          className="ed-len"
          data-warn={rushed}
          title={rushed ? 'Too fast to read comfortably in this language' : undefined}
        >
          {(shown / 1000).toFixed(1)}s
        </span>
      </div>
      </div>
      {/* The gap after this line, offered as somewhere to put another. */}
      <Insert onAdd={onInsert} />
    </>
  )
}

/** Intervals people count video in. The smallest that keeps the ruler under ten labels wins. */
const TICKS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800] .map((s) => s * 1000)

/**
 * The timeline: every cue as a block you can drag.
 *
 * This replaces a row of typed timecodes, and it is the difference between describing a
 * timing and adjusting one. Typing `0:12.8` asks the creator to convert what they *saw* —
 * "it comes in a beat late" — into a number, then check the result by playing it again.
 * Dragging the block is the same edit with the conversion and the check removed.
 *
 * Three grabs, which is what every editor that does this well settles on:
 *
 *   - the **body** moves the cue, keeping its length;
 *   - the **left edge** moves when it comes in;
 *   - the **right edge** moves when it goes out.
 *
 * Everything clamps against the neighbouring cues, because burnt-in captions cannot overlap —
 * two at once means one drawn on top of the other. Dragging commits on release, so one gesture
 * is one save rather than one per frame, and the block follows the pointer meanwhile.
 */
function Timeline({
  cues,
  at,
  duration,
  live,
  onSeek,
  onTime,
  aside,
}: {
  cues: Cue[]
  at: number
  duration: number
  live: string | null
  onSeek: (ms: number) => void
  onTime: (id: string, startMs: number, endMs: number) => void
  /** Controls shown in the row above the track, beside the zoom. */
  aside?: React.ReactNode
}) {
  const track = useRef<HTMLDivElement>(null)
  const scroller = useRef<HTMLDivElement>(null)
  const [drag, setDrag] = useState<{ id: string; startMs: number; endMs: number } | null>(null)
  /**
   * How many screens wide the track is drawn.
   *
   * Not decoration. A 3:21 video in an 870px strip is 4.3 pixels a second, and the drag
   * handler converts pixels to time — so one pixel is 231ms and a cue edge cannot be placed
   * finer than a quarter of a second, which is visible as a caption landing late. Zooming
   * raises the resolution of the *edit*, not just of the picture.
   */
  const [zoom, setZoom] = useState(1)
  //: The track's real width in pixels, which is what decides whether a label fits. Measured
  //: rather than assumed: it changes with the window, with the zoom, and with the sidebar.
  const [width, setWidth] = useState(0)

  useEffect(() => {
    const el = track.current
    if (!el) return
    const watch = new ResizeObserver(([entry]) => setWidth(entry?.contentRect.width ?? 0))
    watch.observe(el)
    return () => watch.disconnect()
  }, [])

  const pct = (ms: number) => (duration ? (ms / duration) * 100 : 0)

  /**
   * Which cues get their number drawn.
   *
   * Asking each block whether *it* is wide enough is the wrong question: it drops the number
   * from a three-second cue with empty track either side, where there was plenty of room, and
   * keeps it on a wide cue in a crowd. The right question is whether the label would collide
   * with the last one drawn, which is what a reader actually experiences.
   *
   * So numbers thin out through a dense passage and fill back in as you zoom — always as
   * complete as the space honestly allows, rather than all-or-nothing.
   */
  const numbered = useMemo(() => {
    const keep = new Set<string>()
    if (!width || !duration) return keep
    let last = -Infinity
    for (const cue of cues) {
      const x = (cue.startMs / duration) * width
      if (x - last >= LABEL_PX) {
        keep.add(cue.id)
        last = x
      }
    }
    return keep
  }, [cues, duration, width])

  //: Keep the playhead in view while it moves, but never fight a scroll the creator is
  //: making themselves — only nudge when it has actually left the window.
  useEffect(() => {
    const box = scroller.current
    if (!box || zoom === 1 || !duration) return
    const x = (at / duration) * box.scrollWidth
    const edge = box.clientWidth * 0.15
    if (x < box.scrollLeft + edge || x > box.scrollLeft + box.clientWidth - edge) {
      box.scrollTo({ left: x - box.clientWidth / 2, behavior: 'smooth' })
    }
  }, [at, zoom, duration])

  const grab = (
    e: React.PointerEvent<HTMLElement>,
    cue: Cue,
    edge: 'in' | 'out' | 'move',
    floor: number,
    ceiling: number,
  ) => {
    const box = track.current?.getBoundingClientRect()
    if (!box || !duration) return
    e.stopPropagation()
    const el = e.currentTarget
    el.setPointerCapture(e.pointerId)

    const from = e.clientX
    const span = cue.endMs - cue.startMs
    let next = { id: cue.id, startMs: cue.startMs, endMs: cue.endMs }

    el.onpointermove = (m) => {
      const by = ((m.clientX - from) / box.width) * duration
      if (edge === 'move') {
        // Keeps its length, and stops at the neighbours rather than pushing through them.
        const startMs = Math.min(Math.max(cue.startMs + by, floor), ceiling - span)
        next = { id: cue.id, startMs, endMs: startMs + span }
      } else if (edge === 'in') {
        next = {
          id: cue.id,
          startMs: Math.min(Math.max(cue.startMs + by, floor), cue.endMs - 200),
          endMs: cue.endMs,
        }
      } else {
        next = {
          id: cue.id,
          startMs: cue.startMs,
          endMs: Math.max(Math.min(cue.endMs + by, ceiling), cue.startMs + 200),
        }
      }
      setDrag(next)
    }
    el.onpointerup = () => {
      el.onpointermove = null
      el.onpointerup = null
      setDrag(null)
      const moved =
        Math.round(next.startMs) !== cue.startMs || Math.round(next.endMs) !== cue.endMs
      if (moved) onTime(cue.id, Math.round(next.startMs), Math.round(next.endMs))
      //: A press that did not move is a click: go to that line, the same as selecting its row.
      //: After a drag, go there too — the point of moving a caption is seeing where it now
      //: lands. Not when it is already the line on screen and nothing changed: the playhead
      //: should stay where the creator left it.
      if (moved || live !== cue.id) onSeek(inside(Math.round(next.startMs), Math.round(next.endMs)))
    }
  }

  /*
   * A readable scale.
   *
   * Without one the track is a strip with some blocks near the left and no way to tell
   * whether that is the first ten seconds or the first two minutes — which for a file whose
   * captions all sit in the opening minute of a three-minute video is the single most useful
   * thing it could say. The step is chosen so there are six to nine labels at any length,
   * from a set of intervals people actually count in.
   */
  const step = TICKS.find((t) => duration / t <= 9) ?? TICKS.at(-1)!
  const marks: number[] = []
  // Stops short of the end: a label is drawn to the right of its tick, so one at the very
  // edge hangs outside the track and scrolls it sideways on a phone.
  for (let mark = 0; mark < duration * 0.93; mark += step) marks.push(mark)

  return (
    <div className="ed-timeline">
      {/*
       * Zoom, centred above the track and pinned there rather than scrolling away with it.
       *
       * Steps rather than a slider: the useful question is "can I see the whole thing" or
       * "can I place this edge", and two or three answers cover both. `Fit` is named rather
       * than called 1x because that is what it is for.
       */}
      {/* One row above the track: other controls on the left, the zoom centred. */}
      <div className="ed-tl-head">
        <div className="ed-tl-aside">{aside}</div>
        <span className="ed-zoom" role="group" aria-label="Zoom the timeline">
          {ZOOMS.map((z) => (
            <button
              key={z}
              type="button"
              aria-pressed={zoom === z}
              onClick={() => setZoom(z)}
              title={
                z === 1
                  ? 'The whole video at once'
                  : `${z}x — finer placement when cues are close together`
              }
            >
              {z === 1 ? 'Fit' : `${z}×`}
            </button>
          ))}
        </span>
      </div>
      <div className="ed-scroll" ref={scroller}>
        <div
          className="ed-track"
          ref={track}
          style={{ width: `${zoom * 100}%` }}
          /*
           * Scrubbing, not just seeking.
           *
           * This used to seek once on press and then let go of the pointer, so the playhead
           * jumped where you clicked and stopped — you could pick a moment but not *look for*
           * one, which is what a timeline is mostly used for. Holding and dragging now follows
           * the pointer, including past the ends of the track, because a scrub that stops when
           * your finger leaves the strip is a scrub that fights you.
           *
           * A press that lands on a cue never reaches here: those stop propagation so a block
           * can still be dragged.
           */
          onPointerDown={(e) => {
            const box = track.current?.getBoundingClientRect()
            if (!box || !duration) return
            const el = e.currentTarget
            el.setPointerCapture(e.pointerId)

            const to = (x: number) =>
              onSeek(Math.max(0, Math.min(1, (x - box.left) / box.width)) * duration)
            to(e.clientX)

            el.onpointermove = (m) => to(m.clientX)
            el.onpointerup = () => {
              el.onpointermove = null
              el.onpointerup = null
            }
          }}
        >
          {/*
           * The cue numbers, in a lane of their own.
           *
           * They used to be inside the block, which cannot work: a block six pixels wide
           * carries twelve pixels of padding and clips its own label, so the number vanished
           * exactly where the track was busiest and identifying a cue mattered most.
           *
           * Out here they are positioned by the cue's start and bounded only by their
           * neighbours — which `numbered` has already spaced them against.
           */}
          <span className="ed-nums" aria-hidden="true">
            {cues.map((cue, i) =>
              numbered.has(cue.id) || live === cue.id ? (
                <b
                  key={cue.id}
                  data-live={live === cue.id}
                  style={{ insetInlineStart: `${pct(cue.startMs)}%` }}
                >
                  {i + 1}
                </b>
              ) : null,
            )}
          </span>

          <span className="ed-ruler" aria-hidden="true">
            {marks.map((at) => (
              <i key={at} style={{ insetInlineStart: `${pct(at)}%` }}>
                <b>{clock(at)}</b>
              </i>
            ))}
          </span>

          {cues.map((cue, i) => {
            const shown = drag?.id === cue.id ? drag : cue
            const floor = cues[i - 1]?.endMs ?? 0
            const ceiling = cues[i + 1]?.startMs ?? duration
            return (
              <div
                key={cue.id}
                className="ed-block"
                data-live={live === cue.id}
                data-dragging={drag?.id === cue.id}
                style={{
                  insetInlineStart: `${pct(shown.startMs)}%`,
                  width: `${Math.max(0.5, pct(shown.endMs - shown.startMs))}%`,
                }}
                title={cue.text}
                onPointerDown={(e) => grab(e, cue, 'move', floor, ceiling)}
              >
                <i
                  className="ed-edge"
                  data-side="in"
                  onPointerDown={(e) => grab(e, cue, 'in', floor, ceiling)}
                />
                <em>{cue.text}</em>
                <i
                  className="ed-edge"
                  data-side="out"
                  onPointerDown={(e) => grab(e, cue, 'out', floor, ceiling)}
                />
              </div>
            )
          })}

        <span
          className="ed-playhead"
          style={{ insetInlineStart: `${pct(Math.min(at, duration))}%` }}
        >
          <i />
        </span>
      </div>
    </div>

  </div>
)
}

/**
 * How far the timeline can be stretched.
 *
 * Eight screens is about 35 pixels a second on a desktop, where a pixel is 29ms — fine enough
 * that a caption edge lands where it was dropped. Past that the cost is scrolling, and there
 * is no gain: nobody is trimming subtitles to the frame.
 */
const ZOOMS = [1, 2, 4, 8] as const

/**
 * Pixels a cue number needs before the next one may be drawn.
 *
 * Two digits of 10px mono plus the gap that keeps them from reading as one number.
 */
const LABEL_PX = 20

/**
 * Words that must survive translation exactly as written.
 *
 * The thing a bilingual subtitle gets wrong most often, and the reason a line ends up in two
 * scripts at once: "Computer" in a Burmese sentence stays "Computer", because that is how the
 * word is actually said — the dictionary equivalent reads as stilted or simply wrong. Product
 * names, brands, acronyms and most technical vocabulary behave the same way.
 *
 * Terms are added by selecting them in a line, which is where a creator notices the problem,
 * or by typing. Kept on the identity kit, so a channel's vocabulary is built once rather than
 * re-entered for every video.
 */
function Glossary({ terms, onChange }: { terms: string[]; onChange: (terms: string[]) => void }) {
const [open, setOpen] = useState(false)
const [draft, setDraft] = useState('')

const add = (raw: string) => {
  // Comma or newline separated, so pasting a list from somewhere else works.
  const next = raw
    .split(/[,\n]/)
    .map((t) => t.trim())
    .filter(Boolean)
  if (next.length) onChange([...terms, ...next])
  setDraft('')
}

  return (
    <span className="ed-gloss">
      <button
        className="ed-gloss-open"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        title="Words to leave untranslated"
      >
        Keep as-is{terms.length ? ` · ${terms.length}` : ''}
      </button>

      {open ? (
        <div className="ed-gloss-panel" role="dialog" aria-label="Words to leave untranslated">
          <p>
            Left exactly as written when this is translated. Useful for technical words a
            translation would ruin — <b>Computer</b>, <b>API</b>, a product name.
          </p>

          <div className="ed-gloss-terms">
            {terms.map((t) => (
              <span key={t}>
                {t}
                <button
                  onClick={() => onChange(terms.filter((x) => x !== t))}
                  aria-label={`Stop keeping ${t}`}
                >
                  <IconClose size={13} />
                </button>
              </span>
            ))}
            {terms.length === 0 ? <em>Nothing yet.</em> : null}
          </div>

          <div className="ed-gloss-add">
            <input
              value={draft}
              placeholder="Add a word…"
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') add(draft)
                if (e.key === 'Escape') setOpen(false)
              }}
              aria-label="Add a word to keep untranslated"
            />
            <button onClick={() => add(draft)} disabled={!draft.trim()}>
              Add
            </button>
          </div>
        </div>
      ) : null}
    </span>
  )
}

/** This cue's line in one language. The primary is the scene's own text, not a translation. */
function lineIn(cue: Cue, code: string, spoken: string | null): string {
  /*
   * Keyed off what was *spoken*, not off whichever track happens to be first.
   *
   * A scene's own text is the source language — the server's `_track` has always said so —
   * and every other language lives in `translations`. This used to compare against the
   * primary track instead, which was the same thing only while the primary track *was* the
   * source. The moment a project was a translation, the Burmese track asked for "the primary"
   * and got handed the English transcript, so the editor showed the original and no Burmese
   * appeared anywhere on the screen.
   */
  return code === spoken ? cue.text : (cue.translations[code] ?? cue.text)
}

/**
 * The caption block on the video, where it will burn in — and draggable.
 *
 * Height was a constant: 16% up from the bottom, which is right for a talking head and wrong
 * the moment the subject is standing in the lower third or the footage has its own titles
 * there. Whether a caption is in the way is a fact about *this* video, so it is answered by
 * dragging it on this video rather than by a preset.
 *
 * Pointer events rather than mouse: this has to work on the phone the brief says people are
 * editing on. Capture keeps the drag alive when the pointer leaves the small target, and the
 * position is only written on release — one save per drag rather than one per frame.
 */
/**
 * The blur regions on the preview, laid over the picture exactly where the video is drawn.
 *
 * In picture coordinates, because that is where the renderer blurs: a region moves with the
 * picture when it is zoomed or panned, as the blur in the export does.
 */
function BlurArea({
  box,
  regions,
  chosen,
  onPick,
  onChange,
}: {
  box: { w: number; h: number; left: number; top: number }
  regions: BlurIn[]
  chosen: string | null
  onPick: (id: string) => void
  onChange: (id: string, patch: Partial<BlurIn>) => void
}) {
  const area = useRef<HTMLDivElement>(null)
  const [px, setPx] = useState({ w: 0, h: 0 })
  useEffect(() => {
    const el = area.current
    if (!el) return
    const measure = () => setPx({ w: el.clientWidth, h: el.clientHeight })
    measure()
    const watch = new ResizeObserver(measure)
    watch.observe(el)
    return () => watch.disconnect()
  }, [])

  return (
    <div
      ref={area}
      className="ed-blurs"
      style={{
        width: `${box.w * 100}%`,
        height: `${box.h * 100}%`,
        left: `${box.left * 100}%`,
        top: `${box.top * 100}%`,
      }}
    >
      {regions.map((r) => (
        <BlurBox
          key={r.id}
          region={r}
          px={px}
          chosen={chosen === r.id}
          onPick={() => onPick(r.id)}
          onChange={(patch) => onChange(r.id, patch)}
        />
      ))}
    </div>
  )
}

type Edge = 'move' | 'nw' | 'ne' | 'sw' | 'se'

/**
 * One blur region: drag it to move, drag a corner to resize. Its blur and its corner radius
 * are in pixels of the picture as drawn, from the same rules as the renderer's — a share of
 * the picture's short side — so the strength looks the same here as in the export.
 */
function BlurBox({
  region,
  px,
  chosen,
  onPick,
  onChange,
}: {
  region: BlurIn
  px: { w: number; h: number }
  chosen: boolean
  onPick: () => void
  onChange: (patch: Partial<BlurIn>) => void
}) {
  const [live, setLive] = useState<Pick<BlurIn, 'x' | 'y' | 'w' | 'h'> | null>(null)
  const r = live ?? region
  const MIN = 0.02

  const grab = (edge: Edge) => (e: React.PointerEvent<HTMLElement>) => {
    if (e.button !== 0 || !px.w || !px.h) return
    e.stopPropagation()
    onPick()
    const el = e.currentTarget
    el.setPointerCapture(e.pointerId)
    const from = { cx: e.clientX, cy: e.clientY, x: region.x, y: region.y, w: region.w, h: region.h }
    let last = { x: from.x, y: from.y, w: from.w, h: from.h }
    el.onpointermove = (m) => {
      const dx = (m.clientX - from.cx) / px.w
      const dy = (m.clientY - from.cy) / px.h
      let { x, y, w, h } = from
      if (edge === 'move') {
        x = clamp(from.x + dx, 0, 1 - w)
        y = clamp(from.y + dy, 0, 1 - h)
      } else {
        if (edge === 'nw' || edge === 'sw') {
          x = clamp(from.x + dx, 0, from.x + from.w - MIN)
          w = from.x + from.w - x
        } else {
          w = clamp(from.w + dx, MIN, 1 - from.x)
        }
        if (edge === 'nw' || edge === 'ne') {
          y = clamp(from.y + dy, 0, from.y + from.h - MIN)
          h = from.y + from.h - y
        } else {
          h = clamp(from.h + dy, MIN, 1 - from.y)
        }
      }
      last = { x, y, w, h }
      setLive(last)
    }
    const done = () => {
      el.onpointermove = null
      el.onpointerup = null
      el.onpointercancel = null
      setLive(null)
      if (last.x !== from.x || last.y !== from.y || last.w !== from.w || last.h !== from.h) {
        onChange(last)
      }
    }
    el.onpointerup = done
    el.onpointercancel = done
  }

  const short = Math.min(px.w, px.h)
  //: `ffmpeg.BLUR_REACH` — the renderer scales its own blur to look like this one.
  const blur = ((region.strength ?? 40) / 100) * 0.06 * short
  const boxW = r.w * px.w
  const boxH = r.h * px.h
  const radius =
    region.shape === 'ellipse' ? '50%' : region.shape === 'rounded' ? `${Math.min(boxW, boxH) * 0.25}px` : '0'

  return (
    <div
      className="ed-blur-box"
      data-chosen={chosen}
      style={{
        left: `${r.x * 100}%`,
        top: `${r.y * 100}%`,
        width: `${r.w * 100}%`,
        height: `${r.h * 100}%`,
        borderRadius: radius,
        backdropFilter: `blur(${blur.toFixed(1)}px)`,
        WebkitBackdropFilter: `blur(${blur.toFixed(1)}px)`,
      }}
      onPointerDown={grab('move')}
    >
      {chosen
        ? (['nw', 'ne', 'sw', 'se'] as const).map((c) => (
            <i key={c} className="ed-blur-h" data-corner={c} onPointerDown={grab(c)} />
          ))
        : null}
    </div>
  )
}

/** The blur regions, listed like the text layers: shape, strength, and time on screen. */
function BlurPanel({
  regions,
  chosen,
  at,
  duration,
  available,
  onChoose,
  onAdd,
  onPatch,
  onRemove,
}: {
  regions: BlurIn[]
  chosen: string | null
  at: number
  duration: number
  available: boolean
  onChoose: (id: string) => void
  onAdd: () => void
  onPatch: (id: string, patch: Partial<BlurIn>) => void
  onRemove: (id: string) => void
}) {
  return (
    <section className="ed-layers" aria-label="Blur parts of the video">
      <header>
        <b>Blur</b>
        <small>
          {available
            ? regions.length
              ? `${regions.length} on the video`
              : 'Hide old subtitles, logos, names'
            : 'Needs your own footage'}
        </small>
        <button type="button" onClick={onAdd} disabled={!available}>
          + Add blur
        </button>
      </header>
      {regions.map((b, i) => (
        <div
          key={b.id}
          className="ed-layer"
          data-chosen={chosen === b.id}
          onFocusCapture={() => onChoose(b.id)}
          onPointerDown={() => onChoose(b.id)}
        >
          <div className="ed-layer-tools">
            <b className="ed-blur-n">Blur {i + 1}</b>
            <span className="ed-seg" aria-label="Shape">
              {(
                [
                  ['rect', 'Box'],
                  ['rounded', 'Rounded'],
                  ['ellipse', 'Oval'],
                ] as const
              ).map(([id, name]) => (
                <button
                  key={id}
                  type="button"
                  aria-pressed={(b.shape ?? 'rect') === id}
                  onClick={() => onPatch(b.id, { shape: id })}
                >
                  {name}
                </button>
              ))}
            </span>
            <label title="How strong the blur is">
              <small>Strength</small>
              <input
                type="range"
                min={5}
                max={100}
                step={1}
                value={b.strength ?? 40}
                onChange={(e) => onPatch(b.id, { strength: Number(e.target.value) })}
              />
            </label>
            <button type="button" className="ed-layer-del" title="Remove" onClick={() => onRemove(b.id)}>
              ×
            </button>
          </div>
          <div className="ed-layer-time">
            <span>
              {clock(b.start_ms ?? 0, true)} → {b.end_ms == null ? 'end' : clock(b.end_ms, true)}
            </span>
            <button
              type="button"
              disabled={b.end_ms != null && at >= b.end_ms}
              onClick={() => onPatch(b.id, { start_ms: Math.round(at) })}
            >
              Start here
            </button>
            <button
              type="button"
              disabled={at <= (b.start_ms ?? 0)}
              onClick={() => onPatch(b.id, { end_ms: Math.round(Math.min(at, duration)) })}
            >
              End here
            </button>
            <button
              type="button"
              disabled={(b.start_ms ?? 0) === 0 && b.end_ms == null}
              onClick={() => onPatch(b.id, { start_ms: 0, end_ms: null })}
            >
              Whole video
            </button>
          </div>
        </div>
      ))}
    </section>
  )
}

/**
 * The clips the video is made of — trim, split, reorder, delete, and join more videos.
 *
 * Laid out on the finished video's clock, so a clip's width is how long it plays. Every change
 * is the whole clip list written at once (`PUT /sequence`); nothing in the uploads is
 * touched, so an undo is just the list before.
 */
function ClipStrip({
  sequence,
  placed,
  at,
  playing,
  joining,
  onSeek,
  onChange,
  onAdd,
}: {
  sequence: SequenceOut
  placed: Placed[]
  at: number
  playing: number
  joining: boolean
  onSeek: (ms: number) => void
  onChange: (clips: ClipIn[]) => void
  onAdd: (video: File, transcript?: File | null) => Promise<void>
}) {
  const track = useRef<HTMLDivElement>(null)
  const [chosen, setChosen] = useState<string | null>(null)
  const [draft, setDraft] = useState<ClipIn[] | null>(null)
  const [history, setHistory] = useState<ClipIn[][]>([])
  const [problem, setProblem] = useState<string | null>(null)
  const clips: ClipIn[] = draft ?? sequence.clips
  const shown = placedOf(clips)
  const total = shown.reduce((n, c) => n + c.out_ms - c.in_ms, 0) || 1
  const lengthOf = (asset: string) =>
    sequence.videos.find((v) => v.asset_id === asset)?.duration_ms ?? Number.MAX_SAFE_INTEGER
  const pick = chosen && clips.some((c) => c.id === chosen) ? chosen : (placed[playing]?.id ?? null)
  const index = clips.findIndex((c) => c.id === pick)

  const commit = (next: ClipIn[], show?: number) => {
    setHistory((h) => [...h.slice(-30), sequence.clips])
    onChange(next)
    //: After the new list has rendered, so the seek lands in the edit as it now is.
    if (show !== undefined) window.setTimeout(() => onSeek(show), 60)
  }

  const trim = (id: string, side: 'in' | 'out') => (e: React.PointerEvent<HTMLElement>) => {
    const bar = track.current
    if (!bar || e.button !== 0) return
    e.stopPropagation()
    setChosen(id)
    const el = e.currentTarget
    el.setPointerCapture(e.pointerId)
    const msPerPx = total / bar.getBoundingClientRect().width
    const from = e.clientX
    const start = clips.map((c) => ({ ...c }))
    const i = start.findIndex((c) => c.id === id)
    const c0 = start[i]!
    let next = start
    el.onpointermove = (m) => {
      const by = (m.clientX - from) * msPerPx
      const c =
        side === 'in'
          ? { ...c0, in_ms: Math.round(clamp(c0.in_ms + by, 0, c0.out_ms - 100)) }
          : {
              ...c0,
              out_ms: Math.round(clamp(c0.out_ms + by, c0.in_ms + 100, lengthOf(c0.asset_id))),
            }
      next = start.map((x, k) => (k === i ? c : x))
      setDraft(next)
    }
    el.onpointerup = () => {
      el.onpointermove = null
      el.onpointerup = null
      setDraft(null)
      const changed = next[i]!.in_ms !== c0.in_ms || next[i]!.out_ms !== c0.out_ms
      if (!changed) return
      //: Show the new cut: the first frame kept, or the last.
      const p = placedOf(next)[i]!
      commit(next, side === 'in' ? p.at : p.at + (p.out_ms - p.in_ms) - 120)
    }
  }

  //: Split the clip under the playhead in two — the first half of cutting out a stretch.
  const hit = clipAt(placed, Math.min(at, Math.max(0, total - 1)))
  const target = hit ? placed[hit.index] : null
  const canSplit =
    target && hit ? hit.src - target.in_ms >= 100 && target.out_ms - hit.src >= 100 : false
  const split = () => {
    if (!hit || !target || !canSplit) return
    const second = { ...target, id: Math.random().toString(36).slice(2, 10), in_ms: hit.src }
    const next = clips.flatMap((c) =>
      c.id === target.id
        ? [
            { id: c.id, asset_id: c.asset_id, in_ms: c.in_ms, out_ms: hit.src },
            {
              id: second.id,
              asset_id: second.asset_id,
              in_ms: second.in_ms,
              out_ms: second.out_ms,
            },
          ]
        : [c],
    )
    setChosen(second.id)
    commit(next, at)
  }
  const move = (by: -1 | 1) => {
    const j = index + by
    if (index < 0 || j < 0 || j >= clips.length) return
    const next = [...clips]
    ;[next[index], next[j]] = [next[j]!, next[index]!]
    commit(next, placedOf(next)[j]!.at)
  }
  const remove = () => {
    if (index < 0 || clips.length < 2) return
    const next = clips.filter((_, k) => k !== index)
    setChosen(null)
    commit(next, placedOf(next)[Math.min(index, next.length - 1)]!.at)
  }
  const undo = () => {
    const last = history.at(-1)
    if (!last) return
    setHistory((h) => h.slice(0, -1))
    onChange(last)
  }
  const add = async (files: FileList | null) => {
    if (!files?.length) return
    const all = [...files]
    const video = all.find((f) => f.type.startsWith('video/'))
    const transcript = all.find((f) => /\.(srt|vtt)$/i.test(f.name)) ?? null
    if (!video) {
      setProblem('Pick a video file (and, if you have one, its .srt or .vtt).')
      return
    }
    setProblem(null)
    try {
      setHistory((h) => [...h.slice(-30), sequence.clips])
      await onAdd(video, transcript)
    } catch (e) {
      setProblem(e instanceof Error ? e.message : 'That video could not be added.')
    }
  }

  return (
    <section className="ed-clips" aria-label="Clips">
      <div className="ed-clips-bar">
        <b>Clips</b>
        <small>
          {clips.length} · {clock(total)}
        </small>
        <button type="button" onClick={split} disabled={!canSplit} title="Cut the clip in two at the playhead">
          Split at playhead
        </button>
        <button type="button" onClick={() => move(-1)} disabled={index <= 0} aria-label="Move clip earlier">
          ←
        </button>
        <button
          type="button"
          onClick={() => move(1)}
          disabled={index < 0 || index >= clips.length - 1}
          aria-label="Move clip later"
        >
          →
        </button>
        <button type="button" onClick={remove} disabled={index < 0 || clips.length < 2}>
          Delete clip
        </button>
        <button type="button" onClick={undo} disabled={!history.length}>
          Undo
        </button>
        <label className="ed-clips-add" data-busy={joining || undefined}>
          {joining ? 'Adding…' : '+ Add video'}
          <input
            type="file"
            accept="video/*,.srt,.vtt"
            multiple
            hidden
            disabled={joining}
            onChange={(e) => {
              void add(e.target.files)
              e.target.value = ''
            }}
          />
        </label>
      </div>
      {problem ? <p className="ed-clips-problem">{problem}</p> : null}
      <div className="ed-clips-track" ref={track}>
        {shown.map((c, i) => (
          <div
            key={c.id}
            className="ed-clip"
            data-chosen={c.id === pick}
            data-upload={sequence.videos.findIndex((v) => v.asset_id === c.asset_id) % 4}
            style={{
              left: `${(c.at / total) * 100}%`,
              width: `${((c.out_ms - c.in_ms) / total) * 100}%`,
            }}
            onPointerDown={() => {
              setChosen(c.id)
              onSeek(inside(c.at, c.at + c.out_ms - c.in_ms))
            }}
            title={`Clip ${i + 1}: ${clock(c.in_ms, true)} – ${clock(c.out_ms, true)} of its video`}
          >
            <i className="ed-clip-edge" data-side="in" onPointerDown={trim(c.id, 'in')} />
            <span>
              {i + 1} · {clock(c.out_ms - c.in_ms, true)}
            </span>
            <i className="ed-clip-edge" data-side="out" onPointerDown={trim(c.id, 'out')} />
          </div>
        ))}
        <span className="ed-clips-head" style={{ left: `${(Math.min(at, total) / total) * 100}%` }} />
      </div>
    </section>
  )
}

/** Export sizes, for before the caption layout has arrived. Mirrors `ffmpeg.ASPECTS`. */
const EXPORT: Record<string, [number, number]> = {
  '9:16': [1080, 1920],
  '1:1': [1080, 1080],
  '16:9': [1920, 1080],
}

/**
 * A layer exactly the size of the export, scaled down to the preview.
 *
 * Text laid out at preview size breaks lines differently from the same text at 1080px —
 * glyph widths round differently, and a balanced wrap tips the other way. Drawing at export
 * size and scaling the result is what makes the preview the export, not an approximation.
 */
function ExportFrame({
  width,
  height,
  children,
}: {
  width: number
  height: number
  children: (short: number) => React.ReactNode
}) {
  const box = useRef<HTMLDivElement>(null)
  const [k, setK] = useState(0)
  useEffect(() => {
    const frame = box.current?.parentElement
    if (!frame) return
    const measure = () => setK(frame.clientWidth / width)
    measure()
    const watch = new ResizeObserver(measure)
    watch.observe(frame)
    return () => watch.disconnect()
  }, [width])
  return (
    <div
      ref={box}
      className="ed-export"
      //: No language, as on the renderer's page: the app's `lang="en"` otherwise picks the
      //: line-breaking rules for every script drawn here.
      lang=""
      style={{ width: `${width}px`, height: `${height}px`, transform: `scale(${k})` }}
    >
      {k ? children(Math.min(width, height)) : null}
    </div>
  )
}

/**
 * The caption, drawn by the renderer's own rules (`captions.caption_page`) and split the
 * renderer's way, lighting the unit the caption stage lights at this moment. Dragged up and
 * down to move it, as before.
 */
function CaptionPage({
  layout,
  cue,
  at,
  karaoke,
  bottom,
  onMove,
  hint,
}: {
  layout: CaptionLayoutOut
  cue: Cue | null
  at: number
  karaoke: boolean
  bottom: number
  onMove: (v: number) => void
  hint: boolean
}) {
  const [dragging, setDragging] = useState<number | null>(null)
  const shown = dragging ?? bottom
  const line = cue ? layout.lines[cue.sceneId] : undefined
  const units = line && line.units.length ? line.units : cue ? [cue.text] : []
  //: The unit lit now: the last one whose start has passed, as a share of the line.
  const share = cue ? (at - cue.startMs) / Math.max(1, cue.endMs - cue.startMs) : 0
  const lit = karaoke && line?.at.length ? line.at.filter((a) => a <= share + 1e-6).length - 1 : -1

  const start = (e: React.PointerEvent<HTMLDivElement>) => {
    const page = e.currentTarget.closest('.ed-export')
    if (!page || e.button !== 0) return
    e.stopPropagation()
    e.currentTarget.setPointerCapture(e.pointerId)
    const rect = page.getBoundingClientRect()
    const from = { y: e.clientY, b: bottom }
    let last = bottom
    const el = e.currentTarget
    el.onpointermove = (m) => {
      last = clamp(from.b + (from.y - m.clientY) / rect.height, 0.02, 0.85)
      setDragging(last)
    }
    el.onpointerup = () => {
      el.onpointermove = null
      el.onpointerup = null
      setDragging(null)
      if (Math.abs(last - bottom) > 0.001) onMove(last)
    }
  }

  return (
    <>
      <style>{layout.css}</style>
      <div
        className="cappage"
        style={{ paddingBottom: `${Math.round(layout.height * shown)}px` }}
      >
        <div
          className={`stack ed-cap-grab${lit < 0 ? ' still' : ''}`}
          data-dragging={dragging !== null || undefined}
          onPointerDown={start}
          role="slider"
          aria-label="Caption position"
          aria-valuemin={2}
          aria-valuemax={85}
          aria-valuenow={Math.round(shown * 100)}
          tabIndex={0}
          onKeyDown={(e) => {
            if (e.key === 'ArrowUp') onMove(Math.min(0.85, bottom + 0.01))
            else if (e.key === 'ArrowDown') onMove(Math.max(0.02, bottom - 0.01))
            else return
            e.preventDefault()
          }}
        >
          {cue ? (
            <>
              <div className="cap">
                {units.map((u, j) => (
                  <span key={j} style={{ display: 'contents' }}>
                    {line?.breaks[j]
                      ? Array.from({ length: line.breaks[j]! }, (_, n) => <br key={n} />)
                      : j
                        ? layout.joiner
                        : ''}
                    <span className={j === lit ? 'w on' : 'w'}>{u}</span>
                  </span>
                ))}
              </div>
              {line?.also
                .filter((a) => a.text.trim())
                .map((a) => (
                  <div
                    key={a.code}
                    className="cap sub"
                    style={{ fontFamily: a.family, lineHeight: a.line_height }}
                  >
                    {a.text.trim().split('\n').map((part, n) => (
                      <span key={n}>
                        {n ? <br /> : null}
                        {part}
                      </span>
                    ))}
                  </div>
                ))}
            </>
          ) : hint ? (
            <div className="ed-cap-ghost">Drag to move the captions</div>
          ) : null}
        </div>
      </div>
    </>
  )
}

/** A style's CSS declarations as a React style object. */
function cssObject(css: string): Record<string, string> {
  const out: Record<string, string> = {}
  for (const rule of css.split(';')) {
    const at = rule.indexOf(':')
    if (at < 0) continue
    const key = rule.slice(0, at).trim()
    const value = rule.slice(at + 1).trim()
    if (key && value) out[key.replace(/-([a-z])/g, (_, c: string) => c.toUpperCase())] = value
  }
  return out
}

/**
 * A text layer on the preview, drawn with the renderer's own CSS and dragged anywhere.
 *
 * Sized in `cqmin` — 5% of the frame's short side times the layer's size — which is exactly
 * how the renderer sizes it, so the preview is the export at any preview size.
 */
function LayerBox({
  layer,
  spot,
  css,
  family,
  leading,
  chosen,
  onPick,
  onMove,
  short,
}: {
  layer: TextLayerIn
  spot: { x: number; y: number }
  /** The export frame's short edge, in its pixels — what the renderer sizes text from. */
  short: number
  css: string
  family: string | undefined
  leading: number | undefined
  chosen: boolean
  onPick: () => void
  onMove: (spot: { x: number; y: number }) => void
}) {
  const [dragging, setDragging] = useState<{ x: number; y: number } | null>(null)
  const shown = dragging ?? spot

  const start = (e: React.PointerEvent<HTMLDivElement>) => {
    const frame = e.currentTarget.parentElement
    if (!frame || e.button !== 0) return
    e.stopPropagation()
    onPick()
    e.currentTarget.setPointerCapture(e.pointerId)
    const box = frame.getBoundingClientRect()
    //: Grabbed where the hand is, not snapped to the centre — the offset is kept.
    const dx = e.clientX - (box.left + spot.x * box.width)
    const dy = e.clientY - (box.top + spot.y * box.height)
    const at = (m: { clientX: number; clientY: number }) => ({
      x: clamp((m.clientX - dx - box.left) / box.width, 0.02, 0.98),
      y: clamp((m.clientY - dy - box.top) / box.height, 0.02, 0.98),
    })
    e.currentTarget.onpointermove = (m) => setDragging(at(m))
  }
  const end = (e: React.PointerEvent<HTMLDivElement>) => {
    e.currentTarget.onpointermove = null
    if (dragging) onMove(dragging)
    setDragging(null)
  }

  return (
    <div
      className="ed-layer-box"
      data-chosen={chosen}
      data-dragging={dragging !== null}
      style={{
        ...cssObject(css),
        left: `${shown.x * 100}%`,
        top: `${shown.y * 100}%`,
        //: `captions.LAYER_SIZE`, rounded as the renderer rounds it.
        fontSize: `${Math.round(short * 0.05 * (layer.size ?? 1))}px`,
        ...(family ? { fontFamily: family } : {}),
        ...(leading ? { lineHeight: String(leading) } : {}),
        ...(layer.color ? { color: layer.color } : {}),
        ...(layer.bold ? { fontWeight: '900' } : {}),
      }}
      onPointerDown={start}
      onPointerUp={end}
      onPointerCancel={end}
    >
      {layer.text}
    </div>
  )
}

/**
 * The text layers, listed like the cues below them: add as many as you want, and give each
 * its own words, look, typeface, size, colour and time on screen.
 */
function TextLayers({
  layers,
  styles,
  typefaces,
  chosen,
  at,
  duration,
  onChoose,
  onAdd,
  onPatch,
  onRemove,
}: {
  layers: TextLayerIn[]
  styles: TextStyleOut[]
  typefaces: TypefaceOut[]
  chosen: string | null
  at: number
  duration: number
  onChoose: (id: string) => void
  onAdd: () => void
  onPatch: (id: string, patch: Partial<TextLayerIn>) => void
  onRemove: (id: string) => void
}) {
  return (
    <section className="ed-layers" aria-label="Text on the video">
      <header>
        <b>Text</b>
        <small>{layers.length ? `${layers.length} on the video` : 'Titles, labels, part numbers'}</small>
        <button type="button" onClick={onAdd}>
          + Add text
        </button>
      </header>
      {layers.map((l) => (
        <div
          key={l.id}
          className="ed-layer"
          data-chosen={chosen === l.id}
          onFocusCapture={() => onChoose(l.id)}
          onPointerDown={() => onChoose(l.id)}
        >
          <textarea
            rows={1}
            value={l.text ?? ''}
            maxLength={300}
            placeholder="Text"
            onChange={(e) => onPatch(l.id, { text: e.target.value })}
          />
          {/*
           * The look, chosen the way a caption's is: each chip drawn in the style it selects —
           * with the renderer's own CSS for it, so the chip is the look that burns in.
           */}
          <span className="ed-styles ed-layer-styles" role="group" aria-label="Style">
            {styles.map((x) => (
              <button
                key={x.id}
                type="button"
                aria-pressed={(l.style ?? 'title') === x.id}
                onClick={() => onPatch(l.id, { style: x.id as TextLayerIn['style'] })}
                title={x.name}
              >
                <em style={{ ...cssObject(x.css), fontSize: '13px', lineHeight: 1 }}>Aa</em>
              </button>
            ))}
          </span>
          <div className="ed-layer-tools">
            {/* Size as the caption's is set: smaller and bigger, a tenth at a time. */}
            <span className="ed-size" role="group" aria-label="Text size">
              <button
                type="button"
                onClick={() =>
                  onPatch(l.id, { size: Math.max(0.4, Math.round(((l.size ?? 1) - 0.1) * 100) / 100) })
                }
                disabled={(l.size ?? 1) <= 0.4}
                aria-label="Smaller text"
              >
                A
              </button>
              <button
                type="button"
                onClick={() =>
                  onPatch(l.id, { size: Math.min(3, Math.round(((l.size ?? 1) + 0.1) * 100) / 100) })
                }
                disabled={(l.size ?? 1) >= 3}
                aria-label="Bigger text"
              >
                A
              </button>
              <small className="ed-layer-size">{(l.size ?? 1).toFixed(1)}×</small>
            </span>
            <select
              className="ed-layer-font"
              aria-label="Font"
              value={l.typeface ?? 'sans'}
              onChange={(e) => onPatch(l.id, { typeface: e.target.value })}
            >
              {(typefaces.length ? typefaces : [{ id: 'sans', name: 'Sans' }]).map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
            <input
              type="color"
              aria-label="Colour"
              value={l.color ?? '#ffc36b'}
              onChange={(e) => onPatch(l.id, { color: e.target.value })}
            />
            {l.color ? (
              <button
                type="button"
                title="The style's own colour"
                onClick={() => onPatch(l.id, { color: null })}
              >
                ↺
              </button>
            ) : null}
            <button
              type="button"
              aria-pressed={Boolean(l.bold)}
              title="Bold"
              onClick={() => onPatch(l.id, { bold: !l.bold })}
            >
              <b>B</b>
            </button>
            <button
              type="button"
              className="ed-layer-del"
              title="Remove"
              onClick={() => onRemove(l.id)}
            >
              ×
            </button>
          </div>
          <div className="ed-layer-time">
            <span>
              {clock(l.start_ms ?? 0, true)} → {l.end_ms == null ? 'end' : clock(l.end_ms, true)}
            </span>
            <button
              type="button"
              disabled={l.end_ms != null && at >= l.end_ms}
              onClick={() => onPatch(l.id, { start_ms: Math.round(at) })}
            >
              Start here
            </button>
            <button
              type="button"
              disabled={at <= (l.start_ms ?? 0)}
              onClick={() => onPatch(l.id, { end_ms: Math.round(Math.min(at, duration)) })}
            >
              End here
            </button>
            <button
              type="button"
              disabled={(l.start_ms ?? 0) === 0 && l.end_ms == null}
              onClick={() => onPatch(l.id, { start_ms: 0, end_ms: null })}
            >
              Whole video
            </button>
          </div>
        </div>
      ))}
    </section>
  )
}

/**
 * A timecode you set the way you set a clock.
 *
 * Editable — but not a text box. A free text field asks for a whole formatted string, accepts
 * anything, and validates afterwards; `0:12.8` is three separate quantities and typing it
 * means retyping the two you did not want to change. This is what a native time input and
 * every editing suite's timecode field do instead: minutes, seconds and tenths as their own
 * segments, each one a spinner.
 *
 *   - **arrows** step the focused segment, which is the common edit — a caption is usually a
 *     tenth early, not at the wrong minute;
 *   - **digits** type into it and move on when it is full;
 *   - **left/right** walk between segments, so a whole timecode is enterable from the keyboard
 *     without ever selecting text.
 *
 * Every route clamps against the neighbouring cues, because burnt-in captions cannot overlap.
 */
/**
 * A timecode with a − and a + above it, for the adjustment that is nearly always a
 * tenth or two: a caption a beat early or late. Shift steps a whole second. Clamped exactly as
 * the timecode is, so a line can never be pushed into its neighbour.
 */
function Nudge({
  ms,
  min,
  max,
  label,
  onChange,
}: {
  ms: number
  min: number
  max: number
  label: string
  onChange: (ms: number) => void
}) {
  const step = (dir: 1 | -1) => (e: React.MouseEvent) => {
    const next = Math.min(Math.max(ms + dir * (e.shiftKey ? 1000 : 100), min), max)
    if (next !== ms) onChange(Math.round(next))
  }
  return (
    <span className="ed-nudge">
      {/* Above the field rather than beside it, so the row keeps its width for the words. */}
      <span className="ed-nudge-steps">
        <button
          type="button"
          onClick={step(-1)}
          disabled={ms <= min}
          aria-label={`${label}: 0.1 seconds earlier`}
          title="0.1s earlier · Shift: 1s"
        >
          −
        </button>
        <button
          type="button"
          onClick={step(1)}
          disabled={ms >= max}
          aria-label={`${label}: 0.1 seconds later`}
          title="0.1s later · Shift: 1s"
        >
          +
        </button>
      </span>
      <Timecode ms={ms} min={min} max={max} label={label} onChange={onChange} />
    </span>
  )
}

function Timecode({
  ms,
  min,
  max,
  label,
  onChange,
}: {
  ms: number
  min: number
  max: number
  label: string
  onChange: (ms: number) => void
}) {
  const [typing, setTyping] = useState<{ part: number; digits: string } | null>(null)
  const field = useRef<HTMLSpanElement>(null)

  const total = Math.max(0, ms) / 1000
  const parts = [
    Math.floor(total / 60),
    Math.floor(total % 60),
    Math.floor((total * 10) % 10),
  ]
  //: What each segment is worth, and how far it counts before wrapping.
  const SEGMENTS = [
    { ms: 60_000, cap: 100, pad: 1, name: 'minutes' },
    { ms: 1_000, cap: 60, pad: 2, name: 'seconds' },
    { ms: 100, cap: 10, pad: 1, name: 'tenths' },
  ]

  const clamp = (v: number) => Math.min(Math.max(v, min), max)

  const bump = (part: number, by: number) => {
    const next = clamp(ms + by * SEGMENTS[part]!.ms)
    if (Math.round(next) !== ms) onChange(next)
  }

  const set = (part: number, value: number) => {
    const rest = ms - parts[part]! * SEGMENTS[part]!.ms
    const next = clamp(rest + value * SEGMENTS[part]!.ms)
    if (Math.round(next) !== ms) onChange(next)
  }

  const focusPart = (el: HTMLElement | null, part: number) => {
    const box = el?.closest('.ed-clockfield')
    const seg = box?.querySelectorAll<HTMLElement>('[data-part]')[part]
    seg?.focus()
  }

  const onKey = (e: React.KeyboardEvent<HTMLSpanElement>, part: number) => {
    const seg = SEGMENTS[part]!
    if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
      e.preventDefault()
      setTyping(null)
      bump(part, e.key === 'ArrowUp' ? 1 : -1)
    } else if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
      e.preventDefault()
      setTyping(null)
      focusPart(e.currentTarget, Math.min(2, Math.max(0, part + (e.key === 'ArrowRight' ? 1 : -1))))
    } else if (/^[0-9]$/.test(e.key)) {
      e.preventDefault()
      // Digits accumulate within the segment, then hand over — 1, 2 in the seconds segment
      // means twelve seconds, not one then two.
      const digits = ((typing?.part === part ? typing.digits : '') + e.key).slice(-seg.pad)
      const value = Number(digits)
      setTyping({ part, digits })
      set(part, Math.min(value, seg.cap - 1))
      if (digits.length >= seg.pad) {
        setTyping(null)
        if (part < 2) focusPart(e.currentTarget, part + 1)
      }
    } else if (e.key === 'Backspace' || e.key === 'Delete') {
      e.preventDefault()
      setTyping(null)
      set(part, 0)
    }
  }

  /*
   * Wheel over the focused segment steps it, like every other spinner.
   *
   * Registered by hand rather than with `onWheel`, because React attaches wheel listeners
   * passively: `preventDefault` there does nothing but log a warning, and the list scrolls
   * away underneath while the value changes. Focus is required first, or scrolling past the
   * list would silently retime whatever cue happened to be under the pointer.
   */
  useEffect(() => {
    const el = field.current
    if (!el) return
    const onWheel = (e: WheelEvent) => {
      const seg = (e.target as HTMLElement | null)?.closest<HTMLElement>('[data-part]')
      if (!seg || document.activeElement !== seg) return
      e.preventDefault()
      bump(Number(seg.dataset.part), e.deltaY < 0 ? 1 : -1)
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  })

  return (
    <span className="ed-clockfield" ref={field} role="group" aria-label={label}>
      {SEGMENTS.map((seg, part) => (
        <span key={seg.name} style={{ display: 'contents' }}>
          {part > 0 ? <i aria-hidden="true">{part === 1 ? ':' : '.'}</i> : null}
          <span
            data-part={part}
            className="ed-seg"
            role="spinbutton"
            tabIndex={0}
            aria-label={`${label} ${seg.name}`}
            aria-valuenow={parts[part]}
            aria-valuemin={0}
            aria-valuemax={seg.cap - 1}
            onKeyDown={(e) => onKey(e, part)}
            onBlur={() => setTyping(null)}
          >
            {String(parts[part]).padStart(seg.pad, '0')}
            {/* Says it is a spinner, on the segment the arrows are actually moving. */}
            <u aria-hidden="true" />
          </span>
        </span>
      ))}
    </span>
  )
}

const Pause = () => (
  <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <rect x="6" y="5" width="4" height="14" rx="1" />
    <rect x="14" y="5" width="4" height="14" rx="1" />
  </svg>
)

/** `m:ss`, or `m:ss.s` where tenths matter — cue timings do, a playhead does not. */
function clock(ms: number, tenths = false): string {
  const total = Math.max(0, ms) / 1000
  const m = Math.floor(total / 60)
  const s = total - m * 60
  return tenths
    ? `${m}:${s.toFixed(1).padStart(4, '0')}`
    : `${m}:${String(Math.floor(s)).padStart(2, '0')}`
}

/**
 * A caption style as inline CSS, with the font *size* taken out.
 *
 * The styles are authored as `font: 700 15px/1 var(--display)` — a shorthand carrying a fixed
 * 15px, which was right for the chip these were first drawn in and wrong everywhere since. As
 * an inline style it beat the stylesheet, so the preview caption stayed 15px whatever frame it
 * sat in, and the one thing this screen exists to show — how big the caption will actually be
 * in the export — was the one thing it could not show.
 *
 * Weight, family and line-height are the style. Size belongs to the frame.
 */
function styleOf(id: string, keepSize = false): Record<string, string> {
  const css = CAPTION_STYLES.find((c) => c.id === id)?.css ?? ''
  const out: Record<string, string> = {}

  for (const rule of css.split(';')) {
    const [rawKey, ...rest] = rule.split(':')
    const key = rawKey?.trim()
    const value = rest.join(':').trim()
    if (!key || !value) continue

    if (key === 'font' && !keepSize) {
      // `<weight> <size>/<line-height> <family>` — every style here is written this way.
      //
      // Size *and* line-height are both dropped. They were authored for a one-line chip, so
      // the line-height is 1.0 — which on a caption that wraps draws the second line on top
      // of the first. Both belong to the frame and the language, not to the style: the
      // rasterizer takes its line-height from the language pack (1.4 for English, 1.75 for
      // Burmese, whose marks stack above and below), and so does the preview.
      const parts = /^(\d+)\s+[\d.]+px\/[\d.]+\s+(.+)$/.exec(value)
      if (parts) {
        out.fontWeight = parts[1]!
        out.fontFamily = parts[2]!
        continue
      }
    }
    if (key === 'line-height' && !keepSize) continue
    if ((key === 'font-size' || key === 'font') && !keepSize) continue

    out[key.replace(/-([a-z])/g, (_, c: string) => c.toUpperCase())] = value
  }
  return out
}

const DUB_WHY =
  'Your video comes back whole, in the voice you picked. The original speech is replaced.'
const NARRATE_WHY =
  'Your pictures, cut to the script and read aloud. One picture per line, in the order you added them.'
const SUBTITLE_WHY =
  'Your video comes back whole, at its full length. Only the captions are drawn on.'

type DubTrack = {
  /** Loading the first time, or after the voice changed. */
  working: boolean
  /** Seconds spent preparing, so a long wait can say how long it has been. */
  elapsed: number
  /** The speech itself, so a lane with no video can use it as the clock. */
  ref: React.RefObject<HTMLAudioElement | null>
  /** True once there is audio loaded and playable. */
  ready: boolean
  /** Why there is nothing to play, in words a creator can act on. */
  problem: string | null
}

/**
 * The dub, played against the picture instead of the original audio.
 *
 * The video element stays the clock — it is what the timeline, the captions and the cue list
 * are all already following — and the speech is a second element chased to it. The other way
 * round (audio as clock, video seeking to match) is what produces the stutter people
 * associate with dubbed playback: video seeks are expensive and land on keyframes.
 *
 * "Chased" rather than "synced once", because they drift: two media elements decoding
 * separately do not stay together over minutes. Correcting only past a threshold matters as
 * much as correcting at all — assigning `currentTime` every frame re-buffers the audio and
 * produces a click each time, so a tenth of a second of drift is left alone and anything
 * larger is snapped.
 */
function useDubTrack(
  video: React.RefObject<HTMLVideoElement | null>,
  speech: React.RefObject<HTMLAudioElement | null>,
  {
    on,
    projectId,
    voice,
    upload = null,
  }: {
    on: boolean
    projectId: string | null
    voice: string | null
    /** Which upload is playing — each has its own track, in its own time. */
    upload?: string | null
  },
): DubTrack {
  const [working, setWorking] = useState(false)
  const [elapsed, setElapsed] = useState(0)
  const [problem, setProblem] = useState<string | null>(null)
  const [ready, setReady] = useState(false)
  /*
   * The speech is an element on the page, not a `new Audio()`.
   *
   * A detached element plays perfectly well and is invisible to everything else: it cannot be
   * inspected, it is not torn down with the tree, and nothing outside this hook can tell
   * whether the narration is actually running. Rendering it makes the preview's state
   * observable — including to the person debugging it.
   */
  const audio = speech

  useEffect(() => {
    const el = video.current

    if (!on || !projectId || !voice) {
      //: Give the original audio back on the way out. A screen that leaves the video muted
      //: after the toggle is off looks like it broke the video.
      if (el) el.muted = false
      audio.current?.pause()
      setProblem(null)
      setReady(false)
      return
    }

    const track = audio.current
    if (!track) return

    let dropped = false
    let objectUrl: string | null = null
    if (el) el.muted = true
    setWorking(true)
    setProblem(null)
    setReady(false)

    //: Synthesis takes a while the first time each voice is heard — it is the whole video,
    //: one request per line — so the picture keeps playing and the speech joins when it is
    //: ready rather than freezing the screen behind a spinner. The toggle reports `working`
    //: so the wait is explained rather than mysterious.
    void fetchDubPreview(projectId, voice, upload)
      .then((url) => {
        if (dropped) {
          URL.revokeObjectURL(url)
          return
        }
        objectUrl = url
        track.src = url
        if (el) track.currentTime = el.currentTime
        setWorking(false)
        setReady(true)
        if (el && !el.paused) void track.play().catch(() => {})
      })
      .catch((why: unknown) => {
        if (dropped) return
        setWorking(false)
        //: The video is audible again rather than left silent behind a dub that never came.
        if (el) el.muted = false
        setProblem(why instanceof Error ? why.message : 'The voice could not be prepared.')
      })

    /*
     * Two modes, and which one applies is decided by whether there is a picture to follow.
     *
     * With a video the picture is the clock and the speech chases it — video seeks are
     * expensive and land on keyframes, so driving it the other way stutters. A narrated
     * project has no video at all: its pictures are stills swapped at beat boundaries, so
     * there is nothing to chase and the speech *is* the clock. The hook used to require a
     * video element and returned immediately without one, which is why "Hear it" silently
     * did nothing on this lane.
     */
    if (!el) {
      return () => {
        dropped = true
        track.pause()
        if (objectUrl) URL.revokeObjectURL(objectUrl)
      }
    }

    const play = () => {
      track.currentTime = el.currentTime
      void track.play().catch(() => {})
    }
    const pause = () => track.pause()
    const chase = () => {
      if (Math.abs(track.currentTime - el.currentTime) > 0.1) track.currentTime = el.currentTime
    }

    el.addEventListener('play', play)
    el.addEventListener('pause', pause)
    el.addEventListener('seeked', chase)
    el.addEventListener('timeupdate', chase)
    return () => {
      dropped = true
      el.removeEventListener('play', play)
      el.removeEventListener('pause', pause)
      el.removeEventListener('seeked', chase)
      el.removeEventListener('timeupdate', chase)
      track.pause()
      el.muted = false
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [on, projectId, voice, upload, video, audio])

  /*
   * Count the wait out loud.
   *
   * Preparing a narration is one speech request per line against a per-minute quota, so a
   * thirty-line script is minutes, not seconds. A label that never changes is
   * indistinguishable from a hang. A number that moves is proof it is still alive.
   */
  useEffect(() => {
    if (!working) {
      setElapsed(0)
      return
    }
    const started = Date.now()
    const tick = setInterval(() => setElapsed(Math.round((Date.now() - started) / 1000)), 1000)
    return () => clearInterval(tick)
  }, [working])

  return { working, problem, elapsed, ref: audio, ready }
}

/**
 * How long a line needs to be on screen to be read.
 *
 * The same rule the server applies in `execution/timing.py`, so the count in the toolbar, the
 * marks on the rows and what "Fix the pace" actually does are all describing one thing. They
 * disagreed before: the row used a characters-per-second table baked into the client, at a
 * threshold of 75%, so a line the server would widen could show no mark at all.
 */
function readableMs(text: string, cps: number): number {
  return Math.max(700, Math.round((text.trim().length / cps) * 1000))
}

/**
 * `timing.TOLERANCE` on the server. Kept in step deliberately.
 *
 * Without it the two disagree in the worst direction: pressing "Fix the pace" widened
 * everything the server considered tight, and the screen still reported 32 lines too fast —
 * because the client was flagging cues that were a few milliseconds short of perfect. A
 * button that visibly does nothing is worse than no button.
 */
const PACE_TOLERANCE = 1.08

/**
 * The words that will be burnt onto the video, which are the words that have to be readable.
 *
 * `cue.text` is the scene's `script_line` — the transcript, in the language that was *spoken*.
 * On a translated video that is not what anyone sees, and measuring it against the target
 * language's reading rate compares an English sentence to a Burmese reading speed. It made the
 * editor report 32 lines too fast on a video the server had just fixed down to 3.
 */
function burntIn(cue: Cue, language: string | undefined): string {
  if (!language) return cue.text
  return cue.translations?.[language] ?? cue.text
}

function rushedAt(text: string, cps: number, windowMs: number): boolean {
  return windowMs * PACE_TOLERANCE < readableMs(text, cps)
}

/**
 * One editable caption line.
 *
 * Its own component because of the caret.
 *
 * The textarea used to be driven straight from server state: every keystroke fired a mutation,
 * the mutation invalidated the plan, the plan came back, and the `value` prop was replaced
 * mid-word — which makes React re-set the element's value and drop the caret at the end. You
 * type three characters into the middle of a line and the next one lands at the end of it.
 *
 * It is worst in Burmese and Thai, and not because of the fix — because those scripts have no
 * word spaces, so editing *is* placing the caret inside a cluster, every time.
 *
 * So the field owns its text while it has focus, and accepts the server's version only when it
 * does not. The edit still saves on every keystroke; what stops is the round trip reaching back
 * in and moving the cursor.
 */
function CueText({
  code,
  text,
  secondary,
  label,
  onText,
  onSelect,
  onBlur,
}: {
  code: string
  text: string
  secondary: boolean
  label: string
  onText?: (text: string) => void
  onSelect?: (e: React.SyntheticEvent<HTMLTextAreaElement>) => void
  onBlur?: () => void
}) {
  const [draft, setDraft] = useState(text)
  const focused = useRef(false)

  //: Someone else's change — a re-transcription, a translation, the pace fix rewriting a line
  //: — still lands, as long as this field is not the one being typed into.
  useEffect(() => {
    if (!focused.current) setDraft(text)
  }, [text])

  return (
    <textarea
      rows={1}
      lang={code}
      data-sub={secondary}
      value={focused.current ? draft : text}
      readOnly={secondary}
      onFocus={() => {
        focused.current = true
        setDraft(text)
      }}
      onChange={
        onText
          ? (e) => {
              setDraft(e.target.value)
              onText(e.target.value)
            }
          : undefined
      }
      onSelect={onSelect}
      onBlur={() => {
        focused.current = false
        setDraft(text)
        onBlur?.()
      }}
      aria-label={label}
    />
  )
}
