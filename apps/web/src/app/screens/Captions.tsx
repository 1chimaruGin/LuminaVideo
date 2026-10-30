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
import {
  createContext,
  Fragment,
  memo,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from 'react'
import { createPortal } from 'react-dom'
import { useIsMutating } from '@tanstack/react-query'

import { API_BASE, assetUrl, fetchDubPreview } from '../../api/client'
import { messageOf } from '../../api/errors'
import { useMediaLinkState } from '../../api/media'
import { usePeaks } from '../peaks'
import { type Playhead, playhead, usePlayhead, usePlayheadKey } from '../playhead'
import type {
  BlurIn,
  CaptionLayoutOut,
  ClipIn,
  DubMusic,
  LanguageOut,
  SequenceOut,
  StyleDefaults,
  TextLayerIn,
  TextStyleOut,
  TypefaceOut,
  VideoOut,
} from '@lumina/client'
import {
  findNameSource,
  useCaptionCover,
  useCaptionLayout,
  useFixTiming,
  useResetTiming,
  useFonts,
  useLanguages,
  useTextStyles,
  useVoices,
} from '../../api/queries'
import { cssFamily, languageOf, registerFonts } from '../fonts'
import {
  clampSize,
  SHAPES,
  SIZE_MAX,
  SIZE_MIN,
  SIZE_STEPS,
  shapeOf,
  shapeWord,
} from '../data'
import type { Name, Studio } from '../live'
import { ColorPick, NONE } from '../ColorPick'
import { useFindReplace } from '../FindReplace'
import { useFit, usePopover } from '../popover'
import { Voices } from '../Voices'
import { HeaderAction, useTopbarSlot, View } from '../Shell'
import { comboText, Keys } from '../Keys'
import {
  IconBackground,
  IconBlur,
  IconCaptions,
  IconCheck,
  IconChevron,
  IconClock,
  IconClose,
  IconEar,
  IconFilmPlus,
  IconInfo,
  IconKeep,
  IconLayers,
  IconLines,
  IconMusic,
  IconPlay,
  IconScissors,
  IconSpark,
  IconSpeak,
  IconTrash,
  IconType,
} from '../icons'
import { MarkInstagram, MarkTikTok, MarkYouTube } from '../brand-icons'
import { CommandBar, type Command } from '../CommandBar'
import {
  kept,
  pauses,
  savedMs,
  spansFor,
  spokenWords,
  UNSPACED,
  without,
  type Span,
  type Spoken,
} from '../cut'


/** Where the picture sits inside an export shape. Mirrors `ffmpeg.Framing` on the server. */
type Framing = {
  x: number
  y: number
  /** Measured from fit: 1 shows the whole picture, larger grows it to fill and then crops. */
  zoom: number
  background: 'black' | 'blur' | 'color'
  /** The fill when `background` is 'color'. */
  color: string
  /** How blurred the backdrop is when `background` is 'blur', 0–100; 40 is the old fixed one. */
  blur: number
}
const FITTED: Framing = {
  x: 0.5,
  y: 0.5,
  zoom: 1,
  background: 'black',
  color: '#000000',
  blur: 40,
}
const MAX_ZOOM = 10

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

type Picture = ReturnType<typeof framed>

/**
 * A caption pinned to the picture, as frame shares for this shape — `captions.on_frame` on
 * the server, so the preview is the export. A spot off the frame is brought back to its edge.
 */
function onFrame(picX: number, picBottom: number, p: Picture) {
  const x = p.left + picX * p.w
  const bottom = 1 - (p.top + (1 - picBottom) * p.h)
  return { x: Math.min(1, Math.max(0, x)), bottom: Math.min(0.85, Math.max(0.02, bottom)) }
}

/** Where a caption placed in the frame is on the picture: `onFrame`, undone. */
function onPicture(x: number, bottom: number, p: Picture) {
  return { picX: (x - p.left) / p.w, picBottom: 1 - (1 - bottom - p.top) / p.h }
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

/** What the inspector shows — the line on screen, or one of the panels opened from it. */
type Pane = 'line' | 'voice' | 'audio' | 'look' | 'text' | 'blur' | 'background' | 'keep'
const PANE_NAMES: Record<Pane, string> = {
  line: 'Line',
  voice: 'Voice',
  audio: 'Original sound and music',
  look: 'Captions',
  text: 'Text on the video',
  blur: 'Blur',
  background: 'Background',
  keep: 'Words to keep',
}
/** Whether the settings panel and the words list are out, remembered in this browser. */
const INSPECT_KEY = 'lumina.editor.inspect'
const WORDS_KEY = 'lumina.editor.words'
/** Whether a translation's lines show what was said above them — "Show original". */
const ORIGINAL_KEY = 'lumina.editor.original'

/** The phone layout's width — `editor.css`'s `max-width: 760px`. Asked when a panel closes:
 *  on a phone that is the sheet going, not the desktop's panel being put away for good. */
const onPhone = () => window.matchMedia('(max-width: 760px)').matches

function panelOut(key: string): boolean {
  try {
    return localStorage.getItem(key) !== 'closed'
  } catch {
    // Private windows and blocked site data both throw: everything starts out.
    return true
  }
}

function rememberPanel(key: string, open: boolean) {
  try {
    if (open) localStorage.removeItem(key)
    else localStorage.setItem(key, 'closed')
  } catch {
    // Not remembered; nothing else depends on it.
  }
}

/**
 * On a phone, what the sheet under the picture holds: the words, the open panel, or nothing —
 * the timeline and the tools showing instead. Ignored on a wider screen, where all are out.
 */
type Sheet = 'words' | 'pane' | null
/** One frame at 30 fps — what the arrow keys step. */
const FRAME_MS = 1000 / 30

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

/**
 * How a press on a word changes the selection, as text selection does everywhere: a click
 * selects that word alone, Shift extends from the last word clicked, Ctrl/⌘ adds or removes
 * one, and dragging selects the run from where the press began. Clicking toggled each word
 * on its own, so two clicks left two loose words selected rather than the stretch between.
 */
type WordPick = 'only' | 'range' | 'toggle' | 'drag'

/** One spoken word as the transcript draws it. */
type Token = {
  id: string
  text: string
  /** Taken out of the edit — drawn struck through. */
  cut: boolean
  /** Selected, ready to cut. */
  picked: boolean
  /** A hesitation still in the video — "um", "uh". */
  filler: boolean
  /** Measured by the engine rather than spread across the line. */
  timed: boolean
}

/** The words of one line, each a target: click to select, drag or Shift-click for a run, and
 *  the preview jumps to where it is said. */
function SaidLine({
  words,
  onWord,
  onHear,
}: {
  words: Token[]
  onWord?: (id: string, how: WordPick) => void
  onHear?: (id: string) => void
}) {
  //: The drag follows the pointer over the whole list, not this line's words: a run can start
  //: in one line and end in the next. Mouse only — on a touch screen a drag scrolls the list.
  const drag = (from: string) => {
    let last = from
    const move = (ev: PointerEvent) => {
      const hit = document.elementFromPoint(ev.clientX, ev.clientY)
      const id = hit instanceof HTMLElement ? hit.closest<HTMLElement>('[data-word]')?.dataset.word : undefined
      if (id && id !== last) {
        last = id
        onWord?.(id, 'drag')
      }
    }
    const up = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      window.removeEventListener('pointercancel', up)
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
    window.addEventListener('pointercancel', up)
  }
  //: A space between words, as the line is written — none in the scripts that use none, where
  //: a space would read as a pause. Without it a line had nowhere to wrap and ran off the edge.
  const gap = words.some((w) => UNSPACED.test(w.text)) ? '' : ' '
  return (
    <p className="ed2-said" data-guessed={words.some((w) => !w.timed) || undefined}>
      {words.map((w, i) => (
        <Fragment key={w.id}>
          {i ? gap : null}
          <span
            className="ed2-w"
            data-cut={w.cut || undefined}
            data-picked={w.picked || undefined}
            data-filler={w.filler || undefined}
            role={w.cut ? undefined : 'button'}
            tabIndex={w.cut ? undefined : -1}
            data-word={w.cut ? undefined : w.id}
            title={w.cut ? 'Cut from the video — Undo puts it back' : w.filler ? 'A filler — select it and press Delete' : undefined}
            onPointerDown={(e) => {
              if (w.cut || !onWord) return
              e.preventDefault()
              e.stopPropagation()
              const how = e.shiftKey ? 'range' : e.ctrlKey || e.metaKey ? 'toggle' : 'only'
              onWord(w.id, how)
              onHear?.(w.id)
              if (how === 'only' && e.pointerType === 'mouse' && e.button === 0) drag(w.id)
            }}
          >
            {w.text}
          </span>
        </Fragment>
      ))}
    </p>
  )
}

/** A line whose every word was cut: kept in its place, struck through, so it can be found. */
function CutLine({ words }: { words: Token[] }) {
  return (
    <div className="ed-cue ed2-cutline">
      <span className="ed-n-col" />
      <div className="ed-cue-lines">
        <SaidLine words={words} />
        <small>Cut from the video</small>
      </div>
    </div>
  )
}

/** Where TikTok draws its buttons, name and caption over a 9:16 video. Things under these
 *  marks are hidden on the phone, so captions and text belong outside them. */
function SafeArea() {
  return (
    <div className="ed2-safe" aria-hidden="true">
      <span className="ed2-safe-side">
        <i>Buttons</i>
      </span>
      <span className="ed2-safe-foot">
        <i>Name and caption</i>
      </span>
    </div>
  )
}

export function Captions({ s }: { s: Studio }) {
  const video = useRef<HTMLVideoElement>(null)
  //: The playhead, outside React state — see `playhead.ts`. This component reads it only
  //: through what follows from it (the line on screen, the layers showing), so playing does
  //: not re-render the whole editor every frame.
  const head = useMemo(playhead, [])
  const setAt = head.set
  const [playing, setPlaying] = useState(false)
  /*
   * Which export shape the preview is showing.
   *
   * Not the source's shape. Captions are sized and placed against the frame they burn into,
   * so previewing a 16:9 upload in a 16:9 box shows a caption that is nothing like the one a
   * TikTok export produces — different crop, different proportion, different wrap. The whole
   * complaint about the export "not matching" starts here.
   */
  //: The footage's own shape until another is picked from the ratio menu — then that one,
  //: on every visit to this project. Kept by the studio; see `editShape`.
  const shape = s.editShape
  const setShape = s.setEditShape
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
  //: Not on a recap or a narration: their lines are written, not translated from what was
  //: said, so the "original" over each was the same line again in the same language.
  const written = s.recipe === 'recap' || s.recipe === 'narrate'
  const showSource = Boolean(!written && s.sourceLanguage && s.sourceLanguage !== s.planLanguage)
  const [reference, setReference] = useState(() => panelOut(ORIGINAL_KEY))
  useEffect(() => rememberPanel(ORIGINAL_KEY, reference), [reference])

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
  /*
   * Each line's last cue, kept while nothing about it changed: the rows redraw by comparing
   * their cue, so a cue made afresh for every line after one line's edit redrew all of them.
   */
  const lastCues = useRef(new Map<string, Cue>())
  const cues: Cue[] = useMemo(() => {
    const was = lastCues.current
    const next = new Map<string, Cue>()
    const keep = (cue: Cue): Cue => {
      const old = was.get(cue.id)
      const same =
        old !== undefined &&
        old.text === cue.text &&
        old.startMs === cue.startMs &&
        old.endMs === cue.endMs &&
        old.clip === cue.clip &&
        old.translations === cue.translations &&
        old.spokenLanguage === cue.spokenLanguage &&
        old.sceneId === cue.sceneId
      const kept = same ? old : cue
      next.set(cue.id, kept)
      return kept
    }
    const made = madeCues()
    lastCues.current = next
    return made.map(keep)

    function madeCues(): Cue[] {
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
    }
  }, [s.scenes, placed, own])

  const duration = placed
    ? (s.sequence?.total_ms ?? 0)
    : s.durationMs || cues.at(-1)?.endMs || 0
  /*
   * A line being dragged on the timeline, where it is now: the line on the picture follows the
   * drag, not the saved times. Stretched past where it used to end, the preview showed the
   * frame and no words until the hand was lifted and the save came back. Held from release
   * until the saved times arrive, as the timeline holds the block.
   */
  const [dragged, setDragged] = useState<{ id: string; startMs: number; endMs: number } | null>(null)
  //: The line on screen, by id: this re-renders when the line changes, not when the time does.
  const liveId = usePlayheadKey(
    head,
    (at) =>
      cues.find((c) => {
        const t = dragged?.id === c.id ? dragged : c
        return at >= t.startMs && at < t.endMs
      })?.id ?? null,
  )
  const live = useMemo(() => cues.find((c) => c.id === liveId) ?? null, [cues, liveId])
  /*
   * The captions as the renderer draws them, for this shape and look — see `ExportFrame`.
   * Keyed on the words of every line, so an edit reaches the preview.
   */
  //: And on the burnt-in languages and their order: reordering or removing one changes no
  //: words, and the preview kept drawing the old stack until something else did.
  const layoutVersion = useMemo(
    () =>
      `${tracks.join(',')}#` +
      s.scenes.map((x) => `${x.id}:${x.line}:${JSON.stringify(x.translations)}`).join('|'),
    [s.scenes, tracks],
  )
  //: The blur hiding the footage's own subtitles, set per video.
  const cover = useCaptionCover(s.projectId)
  const layout = useCaptionLayout(
    s.projectId,
    {
      aspect: shape,
      style: s.captionStyle,
      bottom: s.captionBottom,
      scale: s.captionScale,
      width: s.captionWidth,
      x: s.captionX,
      typeface: s.captionTypeface,
      ...(s.captionColor ? { color: s.captionColor } : {}),
      bold: s.captionBold,
      ...(s.captionItalic ? { italic: true } : {}),
      //: The order on screen, so a reorder draws at once rather than when it is saved.
      tracks: tracks.join(','),
      ...(s.captionBackground ? { background: s.captionBackground } : {}),
      ...(s.captionBackgroundOpacity != null ? { background_opacity: s.captionBackgroundOpacity } : {}),
      ...(s.captionShadow ? { shadow: s.captionShadow } : {}),
      ...(s.captionShadowBlur != null ? { shadow_blur: s.captionShadowBlur } : {}),
      ...(s.captionStroke ? { stroke: s.captionStroke } : {}),
      ...(s.captionStrokeWidth ? { stroke_width: s.captionStrokeWidth } : {}),
      ...(s.captionRing ? { ring: s.captionRing } : {}),
      ...(s.captionRingWidth ? { ring_width: s.captionRingWidth } : {}),
      ...(s.captionHighlight ? { highlight: s.captionHighlight } : {}),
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
  const placeCue = (id: string, startMs: number, durationMs: number, onFail?: () => void) => {
    const cue = cues.find((c) => c.id === id)
    if (!cue) return
    const a = toSource(cue, startMs)
    const b = toSource(cue, startMs + durationMs)
    s.setCueTime(cue.sceneId, a, Math.max(200, b - a), onFail)
  }
  /** Retime a line — dragged, typed, or set to the playhead — so Undo can put it back. */
  const retimeCue = (id: string, startMs: number, durationMs: number, onFail?: () => void) => {
    const cue = cues.find((c) => c.id === id)
    if (!cue) return
    if (Math.round(startMs) === cue.startMs && Math.round(startMs + durationMs) === cue.endMs) return
    const step: Step = { kind: 'time', id, startMs: cue.startMs, endMs: cue.endMs }
    record(step)
    //: Not saved, so nothing to take back.
    placeCue(id, startMs, durationMs, () => {
      setUndos((h) => h.filter((x) => x !== step))
      onFail?.()
    })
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
  //: Lines on screen for less than any caption can be read in: a cut, or the video's end,
  //: trims them. Fixing the pace cannot give them time — only moving the cut can.
  const cutShort = useMemo(
    () => cues.filter((c) => tooFast.has(c.id) && c.endMs - c.startMs < 700).length,
    [cues, tooFast],
  )
  const fixTiming = useFixTiming(s.projectId ?? '')
  const resetTiming = useResetTiming(s.projectId ?? '')
  const pacing = fixTiming.isPending || resetTiming.isPending

  //: A recap is a dub whose words were written rather than heard: the same voice on the same
  //: windows over the same whole video, so it gets every one of the dub's controls.
  const recapping = s.recipe === 'recap'
  const dubbing = s.recipe === 'dub' || recapping
  const narrating = s.recipe === 'narrate'
  //: Narrate: the line whose picture is being chosen, and each line's beat by scene id.
  const [choosing, setChoosing] = useState<string | null>(null)
  const beatOf = useMemo(() => new Map(s.scenes.map((b) => [b.id, b])), [s.scenes])
  //: The lanes whose voice is generated from editable lines, and shown and controlled here.
  const voiced = dubbing || narrating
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
  //: A dub's voice is heard as soon as it is generated — that is what the creator asked for —
  //: and from then on with the voice bar's own switch.
  useEffect(() => {
    if (
      (s.recipe === 'dub' || s.recipe === 'recap' || s.recipe === 'narrate') &&
      s.voiceState === 'ready'
    )
      setHearDub(true)
  }, [s.recipe, s.voiceState])
  const speech = useRef<HTMLAudioElement>(null)
  /*
   * Playing the edit. The video element holds one upload at a time; which one, and from where,
   * comes from the clip at the playhead. At a clip's end it jumps — within the same upload
   * by seeking, to another by switching source — so the preview plays the finished video, not
   * the raw upload with the cut-out parts still in it.
   */
  const [clipIndex, setClipIndex] = useState(0)
  const clipNow = placed ? (placed[Math.min(clipIndex, placed.length - 1)] ?? null) : null
  //: Fetched from where it is stored — object storage near the viewer, or the API — in the
  //: mode that storage needs (see `api/media.ts`).
  //: The light copy where one has been made (`stages.proxy`): the same moments in a fraction of
  //: the bytes, with a keyframe every second, so play starts at once and seeks land where asked.
  //: Exports never use it.
  const playable = (id: string | null) =>
    (id && s.sequence?.videos.find((v) => v.asset_id === id)?.proxy_asset_id) || id
  const playing$ = useMediaLinkState(playable(clipNow ? clipNow.asset_id : s.sourceAssetId))
  const playingLink = playing$.link
  const playingSrc = playingLink?.url ?? null

  /*
   * Whether the video has actually arrived — so a frame that is still empty says so.
   *
   * It used to stay black with nothing on it: the browser held the request back for seconds
   * at a time (and, with other tabs open, for as long as they stayed open), and the captions
   * and text drew over an empty frame as if that were the video. Now the frame says it is
   * loading; a video that has not arrived in a few seconds is asked for again, twice, and
   * after that the creator gets a button rather than a black box.
   */
  const [vidState, setVidState] = useState<'loading' | 'ready' | 'failed'>('loading')
  const tries = useRef(0)
  //: No link to load from at all — the request for it failed, after its own retries. Said
  //: as a failure, not as "Loading the video…" for as long as the tab stays open.
  const linkFailed = !playingSrc && Boolean(playing$.error)
  useEffect(() => {
    if (linkFailed) setVidState('failed')
  }, [linkFailed])
  useEffect(() => {
    setVidState('loading')
    tries.current = 0
    if (!playingSrc) return
    let timer = 0
    const check = () => {
      const el = video.current
      if (!el || el.readyState >= 2) return
      if (tries.current < 2) {
        tries.current += 1
        el.load()
        timer = window.setTimeout(check, 6000)
      } else {
        setVidState('failed')
      }
    }
    timer = window.setTimeout(check, 5000)
    return () => window.clearTimeout(timer)
  }, [playingSrc])
  /*
   * A fresh link, not the same one again.
   *
   * The commonest reason a video stops loading after a while is that its signed link has
   * expired, and reloading the element only asks for the expired address a third time. The
   * link is asked for anew; a new address reloads the element by itself, and the same one is
   * loaded again once it has arrived.
   */
  const reloadVideo = () => {
    tries.current = 0
    setVidState('loading')
    playing$.retry()
    video.current?.load()
  }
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

  //: A drag on the timeline is showing the picture (`peekAt`): the video is where the drag is,
  //: and the screen's clock stays where it was until the drag ends.
  const peeking = useRef(false)
  const peeks = useMemo(peekStore, [])

  /** Keep the playhead in the edit: map the element's time to the finished video's, and step
   *  over every cut. Called on each frame while playing and on every time update. */
  const follow = useCallback((el: HTMLVideoElement) => {
    if (peeking.current) return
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

  //: Why Export is held back, if it is. A dub exports the voice it generated, so it waits for
  //: one that says what the subtitles say now — the server refuses otherwise, and shipping
  //: the original audio under a chosen voice is what used to happen without a word.
  const held =
    (dubbing || narrating) && !s.voiceId
      ? 'Choose a voice first'
      : voiced && s.voiceState === 'none'
        ? 'Generate the voice first'
        : voiced && s.voiceState === 'stale' && !s.voiceUnspoken
          ? 'Moving the voice…'
          : voiced && s.voiceState === 'stale'
            ? 'Generate the voice again'
            : null
  //: The generated voice of the upload playing now — a dub has one track per upload; a
  //: narration has one for the whole video, and it is the preview's clock.
  const voiceTrack = useMemo(() => {
    if (narrating) return s.scenes.find((x) => x.voAssetId)?.voAssetId ?? null
    if (!dubbing) return null
    const playing = clipNow?.asset_id ?? own
    return (
      s.scenes.find((x) => x.voAssetId && (x.sourceAssetId ?? own) === playing)?.voAssetId ?? null
    )
  }, [dubbing, narrating, clipNow?.asset_id, own, s.scenes])
  //: Where the voice speaks in the upload playing now, in that upload's own time — the video
  //: element's clock. Merged where lines nearly touch, as the export merges them (250ms).
  const spokenWindows = useMemo(() => {
    //: Muted throughout: no windows, so the hook mutes the original for the whole video.
    if (!dubbing || s.dubAudio.original === 'off') return null
    const playing = clipNow?.asset_id ?? own
    const spans = s.scenes
      .filter((x) => x.voAssetId && x.sourceStartMs != null && (x.sourceAssetId ?? own) === playing)
      .map((x) => [x.sourceStartMs!, x.sourceStartMs! + x.durationMs] as [number, number])
      .sort((a, b) => a[0] - b[0])
    const out: [number, number][] = []
    for (const [a, b] of spans) {
      const last = out.at(-1)
      if (last && a - last[1] <= 250) last[1] = Math.max(last[1], b)
      else out.push([a, b])
    }
    return out
  }, [dubbing, clipNow?.asset_id, own, s.scenes, s.dubAudio.original])
  //: The video's own sound at the level set — on any lane with one: a narration has none.
  useOriginalLevel(video, narrating ? 1 : s.dubAudio.volume, playingSrc)

  /*
   * The edit's clock, for the music: where the finished video is, and whether it is playing.
   *
   * Footage: read off the video element — the clip playing, and how far into it. A narration
   * has no video element (its pictures are a plate), so its clock is the voice while that
   * plays, and the playhead otherwise. Held in a ref so the music's frame loop reads it fresh.
   */
  const playingNow = useRef(playing)
  playingNow.current = playing
  const musicClock = useRef<{ now: () => number; playing: () => boolean }>({
    now: () => 0,
    playing: () => false,
  })
  musicClock.current = {
    now: () => {
      const el = video.current
      if (el) {
        const ms = el.currentTime * 1000
        return clipNow ? clipNow.at + Math.max(0, ms - clipNow.in_ms) : ms
      }
      const voice = speech.current
      if (voice && voice.src && !voice.paused) return voice.currentTime * 1000
      return head.get()
    },
    playing: () => (video.current ? !video.current.paused : playingNow.current),
  }
  //: Where the voice speaks on the edit's own clock — what the music dips under.
  const voicedWindows = useMemo(() => {
    if (!voiced) return []
    const spoken = new Set(s.scenes.filter((x) => x.voAssetId).map((x) => x.id))
    const out: [number, number][] = []
    for (const c of [...cues].sort((a, b) => a.startMs - b.startMs)) {
      if (!spoken.has(c.sceneId)) continue
      const last = out.at(-1)
      if (last && c.startMs - last[1] <= 250) last[1] = Math.max(last[1], c.endMs)
      else out.push([c.startMs, c.endMs])
    }
    return out
  }, [voiced, cues, s.scenes])
  const musicEl = useRef<HTMLAudioElement>(null)
  const musicProblem = useMusicTrack(musicEl, {
    //: Any lane's: under a voice, or under the video's own sound.
    music: s.dubAudio.music,
    clock: musicClock,
    total: duration,
    windows: voicedWindows,
  })
  const dub = useDubTrack(video, speech, {
    spoken: spokenWindows,
    fadeMs: s.dubAudio.fade ? DUB_FADE_MS : 0,
    upload: clipNow?.asset_id ?? null,
    //: Narrate speaks too — it was left out when the row below was opened up to it, so the
    //: button toggled, the label changed, and nothing was ever fetched or played. A dub plays
    //: the voice it generated, and only once there is one.
    on: voiced && hearDub && Boolean(voiceTrack),
    projectId: s.projectId,
    voice: s.voiceId,
    recorded: voiceTrack,
  })

  /*
   * Framing: where the footage sits in the shape being previewed.
   *
   * The frame is the export, and the picture inside it is moved by dragging
   * it and magnified by scrolling — but always a fill: it can be moved and zoomed, never
   * shrunk to leave bars. Kept per shape, because the crop that puts a face in a 9:16 frame
   * has nothing to say about the 16:9 one.
   *
   * `moving` is the position under the hand. It outlives the release until the saved value
   * catches up, so the picture never jumps back for the length of a round trip.
   */
  const [natural, setNatural] = useState<number | null>(null)
  /*
   * A narrated video's picture changes line by line, and each has its own shape: a still is
   * measured as it loads (and kept, to draw the blurred backdrop from), a clip by its own
   * video element's metadata, below.
   */
  const stillPicture = useRef<HTMLImageElement | null>(null)
  useEffect(() => {
    if (!narrating) return
    const url = beat?.pictureUrl
    stillPicture.current = null
    if (!url) {
      setNatural(null)
      return
    }
    if (beat?.pictureIsClip) return
    let gone = false
    const img = new Image()
    img.onload = () => {
      if (gone) return
      stillPicture.current = img
      setNatural(img.naturalWidth && img.naturalHeight ? img.naturalWidth / img.naturalHeight : null)
    }
    img.src = url
    return () => {
      gone = true
    }
  }, [narrating, beat?.pictureUrl, beat?.pictureIsClip])
  //: The export's ratio. "Original" has none of its own: it is the footage's, which the
  //: server's layout states exactly and the video element measures.
  const ratio =
    shapeOf(shape).ratio ?? (layout ? layout.width / layout.height : (natural ?? 16 / 9))
  const filled = natural ? fillZoom(natural, ratio) : 1
  //: A narration's pictures cover the frame until the creator frames them — what the export
  //: does too, for a shape never framed — so its starting point is fill, not fit.
  const unframed = !s.framing[shape]
  const stored: Framing = {
    ...FITTED,
    ...(narrating && unframed ? { zoom: filled } : {}),
    ...(s.framing[shape] as Partial<Framing> | undefined),
  }
  const storedKey = JSON.stringify([shape, stored])
  const [moving, setMoving] = useState<Framing | null>(null)
  useEffect(() => setMoving(null), [storedKey])
  const frame = moving ?? stored
  const framable =
    natural !== null && (narrating ? Boolean(beat?.pictureUrl) : Boolean(s.sourceVideo))
  const box = framable && natural ? framed(natural, ratio, frame) : null
  /*
   * Where the caption is in this frame. On footage it is pinned to the picture, so changing
   * the shape or the framing keeps it on the same spot of it: 16:9 used to leave it where it had
   * sat in 9:16's band, somewhere else on the picture. The export places it the same way. A
   * narration's pictures are many and the caption is not pinned to any one of them.
   */
  const pinTo = box && !narrating ? box : null
  const capSpot =
    pinTo && s.captionPicX != null && s.captionPicBottom != null
      ? onFrame(s.captionPicX, s.captionPicBottom, pinTo)
      : { x: s.captionX, bottom: s.captionBottom }
  const placeCaption = (v: { bottom?: number; x?: number }) => {
    const x = v.x ?? capSpot.x
    const bottom = v.bottom ?? capSpot.bottom
    if (!pinTo) {
      if (v.bottom != null) s.setCaptionBottom(bottom)
      if (v.x != null) s.setCaptionBox({ x })
      return
    }
    s.setCaptionSpot({ x, bottom, ...onPicture(x, bottom, pinTo) })
  }
  //: The background colour as it renders: a project saved with "black" is the colour black.
  const bandColour = frame.background === 'black' ? '#000000' : frame.color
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

  //: How the picture sits in this shape and what fills around it — the Background panel's
  //: controls. Absent until there is a picture whose own shape is known.
  const framingControls: FramingControls | null = framable
    ? {
        fit: frame.zoom === 1,
        fill: isFill,
        covered: isFill || frame.zoom > filled,
        //: Black was a third choice once; it is the colour black, which it still is.
        background: frame.background === 'blur' ? 'blur' : 'color',
        colour: bandColour,
        blur: frame.blur,
        zoom: frame.zoom,
        onFit: () => nudge({ ...frame, zoom: 1, x: 0.5, y: 0.5 }),
        onFill: () => nudge({ ...frame, zoom: filled, x: 0.5, y: 0.5 }),
        onBackground: (b) =>
          nudge(b === 'blur' ? { ...frame, background: 'blur' } : { ...frame, background: 'color', color: bandColour }),
        onColour: (color) => nudge({ ...frame, background: 'color', color }),
        onBlur: (blur) => nudge({ ...frame, background: 'blur', blur }),
        onZoom: (zoom) => nudge({ ...frame, zoom }),
      }
    : null

  /**
   * Drag the picture. It follows the hand: moving right moves it right — along the room left
   * beside it when it is fitted, and across the part hanging outside when it is filled.
   */
  const grab = (e: React.PointerEvent<HTMLElement>) => {
    if (!box || e.button !== 0 || !framingNow.current) return
    const el = e.currentTarget
    const rect = (el.parentElement ?? el).getBoundingClientRect()
    const from = { x: e.clientX, y: e.clientY, f: frame }
    //: Pixels of travel per unit of x/y. Nothing to move along an axis the picture exactly
    //: spans — a fitted 16:9 picture in a 9:16 frame only travels up and down.
    const spanX = (1 - box.w) * rect.width
    const spanY = (1 - box.h) * rect.height
    el.setPointerCapture(e.pointerId)
    let last = from.f
    //: A press is a click until the hand has gone a few pixels, as on the timeline: a click on
    //: the picture moved it by the pixel the hand shook, and saved that.
    const slop = e.pointerType === 'mouse' ? 3 : 8
    let going = false
    //: Shown once a frame, as the timeline's drags are: a pointer can move 120 times a second
    //: or more, and each move re-rendered the whole editor.
    let shown = 0
    el.onpointermove = (m) => {
      if (!going) {
        if (Math.hypot(m.clientX - from.x, m.clientY - from.y) < slop) return
        going = true
      }
      last = {
        ...from.f,
        x: Math.abs(spanX) > 0.5 ? clamp(from.f.x + (m.clientX - from.x) / spanX, 0, 1) : from.f.x,
        y: Math.abs(spanY) > 0.5 ? clamp(from.f.y + (m.clientY - from.y) / spanY, 0, 1) : from.f.y,
      }
      if (!shown)
        shown = requestAnimationFrame(() => {
          shown = 0
          setMoving(last)
        })
    }
    const done = () => {
      el.onpointermove = null
      el.onpointerup = null
      el.onpointercancel = null
      cancelAnimationFrame(shown)
      if (last !== from.f) {
        setMoving(last)
        save.current(shapeNow.current, last)
      }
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

  /*
   * Whether the picture can be moved and zoomed: only while its Background panel is in view.
   * Any time, a scroll that passed over the video — a trackpad nudge on the way to the panel
   * beside it — zoomed the export, and a click on the picture moved it, saved either way
   * with nothing to show for it: a 16:9 video exported 6% zoomed into a corner of itself.
   */
  const framingNow = useRef(false)

  //: Scroll over the picture adjusts the framing zoom — at 100% view, with the Background
  //: panel in view. Once the view is zoomed in, plain scrolling pans around it instead, and
  //: Ctrl/⌘ + scroll belongs to the view. Bound by hand because React's wheel listener is
  //: passive.
  const stage = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = stage.current
    if (!el || !framable) return
    const onWheel = (e: WheelEvent) => {
      //: Over the picture itself — the footage, or a narration's still or clip.
      if (!(e.target instanceof HTMLElement) || !e.target.closest('[data-framed]')) return
      if (!framingNow.current || e.ctrlKey || e.metaKey || viewNow.current > 1) return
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
  //: The chosen strength, scaled as the export scales its sigma: 40 is the blur there was.
  const backdropBlur = (2 * frame.blur) / 40
  useEffect(() => {
    const canvas = backdrop.current
    //: The footage, or the narration's picture on screen — its clip, or the still as loaded.
    const el: HTMLVideoElement | HTMLImageElement | null = narrating
      ? beat?.pictureIsClip
        ? plate.current
        : stillPicture.current
      : video.current
    if (!blurring || !canvas || !el || !natural) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    canvas.height = 48
    canvas.width = Math.max(2, Math.round(48 * ratio))
    const draw = () => {
      if (!(el instanceof HTMLVideoElement) || el.readyState >= 2) {
        //: Cover, centred — the backdrop is never letterboxed itself.
        const scale = Math.max(canvas.width / natural, canvas.height / 1)
        const w = natural * scale
        const h = scale
        ctx.filter = `blur(${backdropBlur.toFixed(2)}px) brightness(0.88)`
        ctx.drawImage(el, (canvas.width - w) / 2, (canvas.height - h) / 2, w, h)
      }
    }
    //: A still is drawn once, when it has loaded.
    if (!(el instanceof HTMLVideoElement)) {
      draw()
      el.addEventListener('load', draw)
      return () => el.removeEventListener('load', draw)
    }
    //: Footage every frame only while it plays — the blur filter is not cheap, and it used to run
    //: every frame with the video paused, redrawing the same picture. Once more on each seek,
    //: pause and load, so a paused frame is still the one under it.
    let raf = 0
    const run = () => {
      draw()
      raf = requestAnimationFrame(run)
    }
    const start = () => {
      cancelAnimationFrame(raf)
      run()
    }
    const stop = () => {
      cancelAnimationFrame(raf)
      draw()
    }
    const events: [string, () => void][] = [
      ['playing', start],
      ['pause', stop],
      ['ended', stop],
      ['seeked', draw],
      ['loadeddata', draw],
    ]
    for (const [name, on] of events) el.addEventListener(name, on)
    if (el.paused) draw()
    else start()
    return () => {
      cancelAnimationFrame(raf)
      for (const [name, on] of events) el.removeEventListener(name, on)
    }
  }, [blurring, backdropBlur, natural, ratio, narrating, beat?.pictureUrl, beat?.pictureIsClip])

  /*
   * Text layers — as many as the creator wants, like subtitles: each its own words, look, size,
   * colour and time on screen, dragged to where it sits in the shape being previewed.
   *
   * Held here while being edited so a keystroke or a drag shows at once, and written as one
   * list when the editing pauses. The server's copy wins again once nothing is mid-edit.
   */
  const textStyles = useTextStyles()
  const fontData = useFonts()
  const slot = useTopbarSlot()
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
  //: How far the words move to sit in the middle of their plate — `fonts.ink_shift` for this
  //: language and face, as the renderer applies it.
  const shiftOf = (l: TextLayerIn) => {
    const langs = fontData.data?.languages ?? []
    const code = languageOf(l.text ?? '', langs, s.planLanguage)
    return langs.find((x) => x.code === code)?.ink_shifts[l.typeface ?? 'sans'] ?? 0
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
  //: `jump`: put the preview inside the text's window, so choosing it shows it. Not for a press
  //: on its timing row — "End here" read the playhead after the jump, so an edge could only
  //: ever move inward.
  const chooseLayer = (id: string, jump = true) => {
    setChosenLayer(id)
    const l = layers.find((x) => x.id === id)
    if (!l || !jump) return
    const start = l.start_ms ?? 0
    const at = head.get()
    if (at < start || (l.end_ms != null && at >= l.end_ms)) seek(inside(start, l.end_ms))
  }
  const patchLayer = (id: string, patch: Partial<TextLayerIn>) =>
    editLayers(layers.map((l) => (l.id === id ? { ...l, ...patch } : l)))
  const moveLayer = (id: string, spot: { x: number; y: number }) =>
    editLayers(layers.map((l) => (l.id === id ? { ...l, at: { ...l.at, [shape]: spot } } : l)))
  //: The text layers on screen now, by id — re-rendered when one comes or goes, not each frame.
  const showingIds = usePlayheadKey(head, (at) =>
    layers
      .filter(
        (l) =>
          (l.text ?? '').trim() && at >= (l.start_ms ?? 0) && (l.end_ms == null || at < l.end_ms),
      )
      .map((l) => l.id)
      .join(' '),
  )
  const showing = useMemo(() => {
    const on = new Set(showingIds.split(' '))
    return layers.filter((l) => on.has(l.id))
  }, [layers, showingIds])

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
  const blurTime = useCallback(
    (at: number) => (clipNow ? clipNow.in_ms + Math.max(0, at - clipNow.at) : at),
    [clipNow],
  )
  const addBlur = () => {
    //: Across the bottom of the picture, where a burnt-in subtitle nearly always is.
    const id = Math.random().toString(36).slice(2, 10)
    editBlurs([
      ...blurs,
      {
        id,
        shape: 'rounded',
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
  //: `jump` as `chooseLayer`'s: not from the timing row, whose buttons read the playhead.
  const chooseBlur = (id: string, jump = true) => {
    setChosenBlur(id)
    const b = blurs.find((x) => x.id === id)
    if (!b || !jump) return
    const start = b.start_ms ?? 0
    const upload = b.asset_id ?? own
    const blurAt = blurTime(head.get())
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
  //: The regions on screen now, by id, as the text layers above.
  const visibleBlurIds = usePlayheadKey(head, (at) => {
    const blurAt = blurTime(at)
    return blurs
      .filter(
        (b) =>
          (b.asset_id ?? own) === blurAsset &&
          blurAt >= (b.start_ms ?? 0) &&
          (b.end_ms == null || blurAt < b.end_ms),
      )
      .map((b) => b.id)
      .join(' ')
  })
  const visibleBlurs = useMemo(() => {
    const on = new Set(visibleBlurIds.split(' '))
    return blurs.filter((b) => on.has(b.id))
  }, [blurs, visibleBlurIds])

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

  //: Find and replace across every line — see `useFindReplace`. Matched against the words
  //: that will be burnt in (the primary track), once per scene however often it is placed.
  const primaryOf = (cue: Cue) => lineIn(cue, tracks[0]!, s.sourceLanguage)
  const findLines = useMemo(
    () =>
      [...new Map(cues.map((cue) => [cue.sceneId, primaryOf(cue)])).entries()].map(
        ([id, text]) => ({ id, text }),
      ),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [cues, tracks, s.sourceLanguage],
  )
  const finder = useFindReplace(findLines, s.editLines, {
    //: Going to a match plays from its line, and brings its row into view directly — not by
    //: waiting for the row to notice the playhead, which a long list (rows sized as they
    //: scroll in) could leave a screen away.
    onGo: (id) => {
      const cue = cues.find((c) => c.sceneId === id)
      if (cue) seek(inside(cue.startMs, cue.endMs))
      requestAnimationFrame(() =>
        document
          .querySelector(`.ed-cue[data-scene="${id}"]`)
          ?.scrollIntoView({ block: 'center' }),
      )
    },
  })

  durationRef.current = duration
  //: `quiet`: the picture only, the screen's clock left where it is — see `peeking`.
  const seek = useCallback(
    (ms: number, quiet = false) => {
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
        if (!quiet) setAt(ms)
        return
      }
      if (el) el.currentTime = Math.max(0, ms / 1000)
      //: Scrubbing has to move the voice as well, or the picture jumps and the speech
      //: carries on from where it was.
      const speech = dub.ref.current
      if (speech && dub.ready) speech.currentTime = Math.max(0, ms / 1000)
      if (!quiet) setAt(ms)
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

  /*
   * A drag on the timeline showing the picture at `ms`, with the dragged line where it now
   * is; null when the drag ends. The video is moved directly (`seek` quietly). One asked for
   * while the last is still finding its frame waits for it, and only the newest is kept — a
   * fast drag never queues seeks up behind the hand.
   */
  const peekWant = useRef<number | null>(null)
  //: The caption on the picture follows at most every 80ms: drawing it measures it, and once a
  //: frame that was a phone's second of work in every few dragged. The video follows each frame.
  const peekShown = useRef<{ next: Peek; timer: number }>({ next: null, timer: 0 })
  const peekAt = (ms: number | null, line?: DraggedLine) => {
    const shown = peekShown.current
    if (ms == null) {
      peeking.current = false
      peekWant.current = null
      window.clearTimeout(shown.timer)
      shown.timer = 0
      peeks.set(null)
      return
    }
    peeking.current = true
    if (line) {
      shown.next = { at: ms, line }
      if (!shown.timer) {
        if (!peeks.get()) peeks.set(shown.next)
        shown.timer = window.setTimeout(() => {
          shown.timer = 0
          if (peeking.current) peeks.set(shown.next)
        }, 80)
      }
    }
    if (video.current?.seeking) peekWant.current = ms
    else seek(ms, true)
  }
  const peekSeeked = () => {
    const want = peekWant.current
    if (!peeking.current || want == null) return
    peekWant.current = null
    seek(want, true)
  }

  const toggle = useCallback(() => {
    const el = video.current
    if (el) {
      if (el.paused) {
        //: From the start again once the end has been reached.
        if (placedRef.current?.length && head.get() >= durationRef.current - 50) seek(0)
        //: Refused while the source is still arriving, or by autoplay rules: the play button
        //: simply stays a play button, which says as much.
        void el.play().catch(() => {})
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
  }, [dub.ref, dub.ready, head, seek])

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
    //: Started once per play, from wherever the playhead is. It used to depend on the time
    //: itself, so every tick tore the timer down and built a new one.
    const started = Date.now() - head.get()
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
  }, [playing, duration, head, setAt, dub.ref, dub.ready])

  // Space plays and pauses, the arrows step a second — the shortcuts every editor has, and
  // the reason a captioner can work without reaching for the mouse. Ignored while typing, or
  // space would insert a character instead of pausing.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null
      if (el && (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT')) return
      //: The arrows step a frame (Shift: a second); J and L a second, K plays and pauses.
      if (e.metaKey || e.ctrlKey || e.altKey) return
      const at = head.get()
      if (e.code === 'Space' || e.key.toLowerCase() === 'k') {
        e.preventDefault()
        toggle()
      } else if (e.code === 'ArrowRight') seek(Math.min(duration, at + (e.shiftKey ? 1000 : FRAME_MS)))
      else if (e.code === 'ArrowLeft') seek(Math.max(0, at - (e.shiftKey ? 1000 : FRAME_MS)))
      else if (e.key.toLowerCase() === 'l') seek(Math.min(duration, at + 1000))
      else if (e.key.toLowerCase() === 'j') seek(Math.max(0, at - 1000))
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
  }, [toggle, seek, head, duration, cues, live])

  /** What this screen is about to deliver, in the words of the lane it is in. Dub and
   *  Subtitle share this editor because they share the work, not the outcome — telling a
   *  creator dubbing into Burmese that "only the captions are drawn on" describes a
   *  different product from the one they are buying. */
  const why = narrating
    ? NARRATE_WHY
    : edited
      ? `Your video comes back as you cut it — ${placed?.length ?? 0} ${
          placed?.length === 1 ? 'clip' : 'clips'
        }, ${clock(duration)}.${
          recapping
            ? ' A recap is spoken over it.'
            : dubbing
              ? ' The original speech is replaced.'
              : ''
        }`
      : recapping
        ? RECAP_WHY
        : dubbing
          ? DUB_WHY
          : SUBTITLE_WHY


  /*
   * What a line's controls do, as the editor stands now.
   *
   * Read through a ref by the rows, which are memoised: the playhead moves many times a
   * second, and redrawing every line of a long list on each move — every textarea, every
   * timecode — was a sixth of a second per frame, so a click into a line's words or a key
   * typed into it waited behind it. A row redraws when *its* line changes, and calls through
   * here, so a row that was not redrawn never calls an action from a stale render.
   */
  const rowActs = useRef({
    seek,
    flip,
    text: s.setCaptionText,
    retime: retimeCue,
    keep: (term: string) => s.setGlossary([...s.glossary, term]),
    name: s.rememberName,
    remove: s.removeScene,
    insert: insertAfter,
  })
  rowActs.current = {
    seek,
    flip,
    text: s.setCaptionText,
    retime: retimeCue,
    keep: (term: string) => s.setGlossary([...s.glossary, term]),
    name: s.rememberName,
    remove: s.removeScene,
    insert: insertAfter,
  }

  /*
   * Editing by the transcript.
   *
   * The words of every line, measured or estimated (see `cut.ts`), and which of them the edit
   * still plays. Selecting words and pressing Delete takes them out of the clips; the voice,
   * captions and timeline follow by themselves because they all place themselves from the
   * clips. Only on the lanes whose footage can be cut — a narration has no clips to cut.
   */
  const clips = s.sequence?.clips ?? null
  const canCut = Boolean(clips && clips.length && !narrating)
  //: Another video after this one: Subtitle and Dub, which caption and voice what is said in
  //: each. A Clip is the best moments and a Recap a story told over it, and a joined video's
  //: lines are neither — the server refuses it for them too.
  const canJoin = canCut && (s.recipe === 'subtitle_only' || s.recipe === 'dub')
  const spoken = useMemo(
    () => (canCut ? spokenWords(s.scenes, own, s.sourceLanguage ?? s.planLanguage) : []),
    [canCut, s.scenes, own, s.sourceLanguage, s.planLanguage],
  )
  const cutIds = useMemo(
    () => new Set(clips ? spoken.filter((w) => !kept(w, clips)).map((w) => w.id) : []),
    [spoken, clips],
  )
  const [picked, setPickedWords] = useState<ReadonlySet<string>>(() => new Set())
  //: The phone's "Translate as…" was tapped: the selection panel opens with the spelling box
  //: open, one tap to typing. Over once the selection changes or goes.
  const [naming, setNaming] = useState(false)
  useEffect(() => setNaming(false), [picked])
  const wordAnchor = useRef<string | null>(null)
  //: How things were before each edit, newest last — Undo puts the last one back: a cut, with
  //: any caption text it changed; a line moved or trimmed; the music moved or trimmed.
  const [undos, setUndos] = useState<Step[]>([])
  //: The edits undone, newest last — Redo puts the last one back.
  const [redos, setRedos] = useState<Step[]>([])
  const [cutNote, setCutNote] = useState<string | null>(null)
  useEffect(() => {
    if (!cutNote) return
    const t = window.setTimeout(() => setCutNote(null), 5000)
    return () => window.clearTimeout(t)
  }, [cutNote])

  /** Each line's words as tokens, kept stable while nothing about them changes so the
   *  memoised rows do not redraw on every tick of the playhead. */
  const tokens = useMemo(() => {
    const out = new Map<string, Token[]>()
    for (const w of spoken) {
      const list = out.get(w.sceneId) ?? []
      list.push({
        id: w.id,
        text: w.text,
        cut: cutIds.has(w.id),
        picked: picked.has(w.id),
        filler: w.filler && !cutIds.has(w.id),
        timed: w.timed,
      })
      out.set(w.sceneId, list)
    }
    return out
  }, [spoken, cutIds, picked])

  /** Where a word plays in the finished video — for jumping the preview to it. */
  const wordAt = (w: Spoken) =>
    placed ? (placeIn(placed, w.asset, w.startMs, w.endMs)[0]?.span[0] ?? null) : w.startMs

  const pickWord = useCallback(
    (id: string, how: WordPick) => {
      if (cutIds.has(id)) return
      setPickedWords((was) => {
        //: A run, from the word the press or the last click started on: it replaces what was
        //: selected, as dragging over text does.
        if ((how === 'range' || how === 'drag') && wordAnchor.current) {
          const a = spoken.findIndex((w) => w.id === wordAnchor.current)
          const b = spoken.findIndex((w) => w.id === id)
          if (a >= 0 && b >= 0) {
            const next = new Set<string>()
            for (let i = Math.min(a, b); i <= Math.max(a, b); i++) {
              const w = spoken[i]!
              if (!cutIds.has(w.id)) next.add(w.id)
            }
            return next
          }
        }
        wordAnchor.current = id
        if (how === 'toggle') {
          const next = new Set(was)
          if (next.has(id)) next.delete(id)
          else next.add(id)
          return next
        }
        //: A click on the one word already selected lets it go.
        return was.size === 1 && was.has(id) ? new Set<string>() : new Set([id])
      })
    },
    [spoken, cutIds],
  )
  const wordActs = useRef({ pick: pickWord, seekWord: (_id: string) => {} })
  wordActs.current = {
    pick: pickWord,
    seekWord: (id: string) => {
      const w = spoken.find((x) => x.id === id)
      const ms = w ? wordAt(w) : null
      if (ms != null) seek(ms + 20)
    },
  }

  const record = (step: Step) => {
    setUndos((h) => [...h.slice(-49), step])
    //: A new edit ends the run of undos that Redo could walk back through.
    setRedos([])
  }
  const remember = (texts: [string, string][] = []) => {
    if (!clips) return
    record({ kind: 'cut', clips: clips.map((c) => ({ ...c })), texts })
  }
  /** What each listed line says now — saved with an undo or redo so the other can restore it. */
  const textsNow = (texts: [string, string][]): [string, string][] =>
    texts.map(([id]) => [id, s.scenes.find((x) => x.id === id)?.line ?? ''])
  /*
   * A caption that says exactly what was said loses the words cut from the video, as it would
   * in any editor that edits by the transcript. Only then: a caption in another language, or
   * one the creator has reworded, is theirs, and is left as they wrote it.
   */
  const sameLanguage = !(s.sourceLanguage && s.sourceLanguage !== s.planLanguage)
  const flat = (t: string) => t.replace(/\s+/g, ' ').trim()
  const captionsAfter = (next: ClipIn[]): { edits: [string, string][]; undo: [string, string][] } => {
    const edits: [string, string][] = []
    const undo: [string, string][] = []
    if (!sameLanguage || !clips) return { edits, undo }
    for (const scene of s.scenes) {
      const ws = spoken.filter((w) => w.sceneId === scene.id)
      //: Only words the engine timed. Estimated words are spread across the line's own text, so
      //: rewriting that text would move every estimate and the next cut would land elsewhere.
      if (!ws.length || ws.some((w) => !w.timed)) continue
      const before = ws.filter((w) => kept(w, clips))
      const after = ws.filter((w) => kept(w, next))
      if (after.length === before.length || !after.length) continue
      const join = /\s/.test(scene.line) ? ' ' : ''
      if (flat(scene.line) !== flat(before.map((w) => w.text).join(join))) continue
      edits.push([scene.id, after.map((w) => w.text).join(join)])
      undo.push([scene.id, scene.line])
    }
    return { edits, undo }
  }
  /** Take stretches out of the edit, remembering how it was so Undo can put it back. */
  const takeOut = (spans: Span[], note: string) => {
    if (!clips || !spans.length) return
    const next = without(clips, spans)
    if (!next.length) {
      setCutNote('That would cut the whole video — keep at least one moment.')
      return
    }
    const words = captionsAfter(next)
    remember(words.undo)
    s.setSequence(next)
    for (const [id, text] of words.edits) s.setCaptionText(id, text)
    setPickedWords(new Set())
    setCutNote(note)
  }
  const pickedWords = spoken.filter((w) => picked.has(w.id))
  /** Edits from the clip strip go through here, so ⌘Z undoes them as it undoes a cut. */
  const editClips = (next: ClipIn[]) => {
    remember()
    s.setSequence(next)
  }
  const pickedMs = clips ? savedMs(clips, spansFor(spoken, picked)) : 0
  const cutPicked = () => {
    if (!pickedWords.length) return
    takeOut(spansFor(spoken, picked), `Cut ${(pickedMs / 1000).toFixed(1)} s`)
  }
  //: What "Remove" in the clean-up offer takes out: every hesitation still playing, and the
  //: long silences between words, trimmed to a breath. None on a recap: the film's own
  //: dialogue is replaced by the recap's voice, and the "pauses" between its lines are the
  //: picture — removing them cut minutes of the film.
  const foundFillers = recapping ? [] : spoken.filter((w) => w.filler && !cutIds.has(w.id))
  const foundQuiet = useMemo(
    () =>
      clips && !recapping
        ? pauses(spoken.filter((w) => !cutIds.has(w.id))).filter((p) =>
            clips.some((c) => c.asset_id === p.asset && p.startMs < c.out_ms && p.endMs > c.in_ms),
          )
        : [],
    [spoken, cutIds, clips, recapping],
  )
  /*
   * The ones the creator chose to keep, by the chip's tick: Remove leaves them in. A filler
   * by its word, a pause by where it begins — both stay put while the words do.
   */
  const pauseKey = (p: Span) => `${p.asset}:${p.startMs}`
  const [keepClean, setKeepClean] = useState<ReadonlySet<string>>(() => new Set())
  const fillers = foundFillers.filter((w) => !keepClean.has(w.id))
  const quiet = foundQuiet.filter((p) => !keepClean.has(pauseKey(p)))
  const cleanupFound = foundFillers.length + foundQuiet.length
  const cleanupSpans = [...spansFor(spoken, new Set(fillers.map((w) => w.id))), ...quiet]
  /*
   * Each filler and long pause the clean-up found, where it plays in the finished video, in
   * order — listed as times to jump to, as the pace lists its lines, each with a tick to keep
   * it. A count alone said how much would go and not what: an "um" worth keeping could not be
   * found before Remove, nor left out of it.
   */
  const cleanupMarks = () => {
    const at = (asset: string, startMs: number, endMs: number) =>
      placed ? (placeIn(placed, asset, startMs, endMs)[0]?.span[0] ?? null) : startMs
    const out: { key: string; ms: number; what: string }[] = []
    for (const w of foundFillers) {
      const ms = at(w.asset, w.startMs, w.endMs)
      if (ms != null) out.push({ key: w.id, ms, what: `“${w.text}”` })
    }
    for (const p of foundQuiet) {
      const ms = at(p.asset, p.startMs, p.endMs)
      if (ms != null) out.push({ key: pauseKey(p), ms, what: `pause ${((p.endMs - p.startMs) / 1000).toFixed(1)} s` })
    }
    return out.sort((a, b) => a.ms - b.ms)
  }
  const toggleKeep = (key: string) =>
    setKeepClean((was) => {
      const next = new Set(was)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  const cleanupMs = clips && cleanupSpans.length ? savedMs(clips, cleanupSpans) : 0
  const cleanup = () => {
    const parts = [
      fillers.length ? `${fillers.length} ${fillers.length === 1 ? 'filler' : 'fillers'}` : '',
      quiet.length ? `${quiet.length} long ${quiet.length === 1 ? 'pause' : 'pauses'}` : '',
    ].filter(Boolean)
    takeOut(cleanupSpans, `Removed ${parts.join(' and ')} · ${(cleanupMs / 1000).toFixed(1)} s`)
  }
  /** Put a step back, returning how things are now — what the other of Undo and Redo restores. */
  const restore = (step: Step): Step | null => {
    if (step.kind === 'cut') {
      if (!clips) return null
      const now: Step = { kind: 'cut', clips: clips.map((c) => ({ ...c })), texts: textsNow(step.texts) }
      s.setSequence(step.clips)
      for (const [id, text] of step.texts) s.setCaptionText(id, text)
      return now
    }
    if (step.kind === 'time') {
      const cue = cues.find((c) => c.id === step.id)
      if (!cue) return null
      placeCue(step.id, step.startMs, step.endMs - step.startMs)
      //: To the line, as a drag goes there: what was undone is what should be seen.
      seek(inside(step.startMs, step.endMs))
      return { kind: 'time', id: step.id, startMs: cue.startMs, endMs: cue.endMs }
    }
    //: The music it was placed on, still: one added since keeps its own place.
    const music = s.dubAudio.music
    if (!music || music.asset_id !== step.asset) return null
    s.setDubAudio({ ...s.dubAudio, music: { ...music, ...step.at } })
    return { kind: 'music', asset: music.asset_id, at: placementOf(music) }
  }
  const undoLast = () => {
    const last = undos.at(-1)
    if (!last) return
    setUndos((h) => h.slice(0, -1))
    const now = restore(last)
    if (now) setRedos((f) => [...f, now])
    setCutNote(null)
  }
  const redoLast = () => {
    const next = redos.at(-1)
    if (!next) return
    setRedos((f) => f.slice(0, -1))
    const now = restore(next)
    if (now) setUndos((h) => [...h, now])
    setCutNote(null)
  }
  /** Move or trim the music, so Undo can put it back. */
  const placeMusic = (at: MusicPlacement) => {
    const music = s.dubAudio.music
    if (!music) return
    record({ kind: 'music', asset: music.asset_id, at: placementOf(music) })
    s.setDubAudio({ ...s.dubAudio, music: { ...music, ...at } })
  }
  /*
   * The clip the timeline's buttons act on: the one last pressed, or else the one playing.
   * Held here rather than in the clip lane, because the buttons that act on it — Cut,
   * Duplicate, move — sit in the timeline's toolbar, above every lane.
   */
  const [chosenClip, setChosenClip] = useState<string | null>(null)
  const clipIndexNow = clips
    ? clips.findIndex((c) => c.id === (chosenClip && clips.some((x) => x.id === chosenClip) ? chosenClip : clipNow?.id))
    : -1
  /** The clip in play again, straight after itself — the same stretch shown twice. */
  const duplicateClip = () => {
    if (!clips || clipIndexNow < 0) return
    const copy = { ...clips[clipIndexNow]!, id: Math.random().toString(36).slice(2, 10) }
    const next = [...clips.slice(0, clipIndexNow + 1), copy, ...clips.slice(clipIndexNow + 1)]
    remember()
    s.setSequence(next)
    setChosenClip(copy.id)
    setCutNote(`Duplicated clip ${clipIndexNow + 1}`)
  }
  const deleteClip = () => {
    if (!clips || clipIndexNow < 0 || clips.length < 2) return
    remember()
    s.setSequence(clips.filter((_, k) => k !== clipIndexNow))
    setChosenClip(null)
    setCutNote(`Deleted clip ${clipIndexNow + 1}`)
  }
  const moveClip = (by: -1 | 1) => {
    const j = clipIndexNow + by
    if (!clips || clipIndexNow < 0 || j < 0 || j >= clips.length) return
    const next = [...clips]
    ;[next[clipIndexNow], next[j]] = [next[j]!, next[clipIndexNow]!]
    remember()
    s.setSequence(next)
    window.setTimeout(() => seek(placedOf(next)[j]!.at), 60)
  }
  /** The timeline's Cut: the words picked in the transcript, or else the chosen clip. */
  const cutSelection = () => (picked.size ? cutPicked() : deleteClip())
  /** Split the clip under the playhead, as the clip strip's own button does. */
  const splitHere = () => {
    if (!clips || !placed) return
    const hit = clipAt(placed, head.get())
    if (!hit) return
    const c = placed[hit.index]!
    if (hit.src - c.in_ms < 100 || c.out_ms - hit.src < 100) return
    remember()
    s.setSequence(
      placed.flatMap((x, i) =>
        i === hit.index
          ? [
              { id: x.id, asset_id: x.asset_id, in_ms: x.in_ms, out_ms: hit.src },
              { id: Math.random().toString(36).slice(2, 10), asset_id: x.asset_id, in_ms: hit.src, out_ms: x.out_ms },
            ]
          : [{ id: x.id, asset_id: x.asset_id, in_ms: x.in_ms, out_ms: x.out_ms }],
      ),
    )
    setCutNote('Split at the playhead')
  }
  const fullMs = useMemo(
    () => (s.sequence?.videos ?? []).reduce((n, v) => n + (v.asset_id === own ? v.duration_ms : 0), 0),
    [s.sequence, own],
  )

  /*
   * What the inspector shows. The line on screen by default — its words, its voice, its timing
   * and its look — because that is what is being checked; the rest opens from there, from the
   * timeline's toolbar or from ⌘K, and goes back to the line. A recap or a narration is all
   * about its voice, so it opens on that.
   */
  const [pane, setPane] = useState<Pane>(recapping || narrating ? 'voice' : 'line')
  //: On a phone the words and the inspector share one sheet under the picture, behind tabs.
  const [sheet, setSheet] = useState<Sheet>(null)
  //: The settings panel and the words list can each be put away for a bigger picture, and stay
  //: put away in this browser until brought back.
  const [inspectOpen, setInspectOpen] = useState(() => panelOut(INSPECT_KEY))
  const [wordsOpen, setWordsOpen] = useState(() => panelOut(WORDS_KEY))
  //: Brings the settings panel back too: ⌘K and the timeline's row labels open panels by this,
  //: and with the panel put away they changed a pane nobody could see.
  const openPane = (p: Pane) => {
    setInspectOpen(true)
    setPane(p)
    setSheet('pane')
  }
  //: A panel in view: on a phone, its sheet up; elsewhere, the settings panel out. A phone's
  //: sheet put away leaves `inspectOpen` as it was.
  const paneShown = (p: Pane) => pane === p && (onPhone() ? sheet === 'pane' : inspectOpen)
  //: The picture is moved and zoomed only while its Background panel is in view — see
  //: `framingNow`.
  const framingOn = framable && paneShown('background')
  framingNow.current = framingOn
  useEffect(() => rememberPanel(INSPECT_KEY, inspectOpen), [inspectOpen])
  useEffect(() => rememberPanel(WORDS_KEY, wordsOpen), [wordsOpen])
  //: A word selection's actions live in the settings panel, so selecting words brings it back.
  useEffect(() => {
    if (picked.size) setInspectOpen(true)
  }, [picked.size])
  //: Opens a panel from anywhere, bringing the settings panel back if it was put away. A word
  //: selection is cleared, because it hides every panel; the panel is only switched when it is
  //: not already open, so dragging a box on the picture does not redraw the inspector each time.
  const goTo = (p: Pane) => {
    setInspectOpen(true)
    setSheet('pane')
    if (picked.size) setPickedWords(new Set())
    if (pane !== p) openPane(p)
  }
  const closeInspect = (
    <button
      type="button"
      className="ed2-icon sm ed2-close"
      aria-label="Close the panel"
      title="Close the panel"
      //: Put away on a wider screen; on a phone, the sheet goes and the timeline comes back.
      onClick={() => {
        setSheet(null)
        if (!onPhone()) setInspectOpen(false)
      }}
    >
      <IconClose size={14} />
    </button>
  )
  //: The panels down the right edge, each where it applies: Voice where a voice is or can be
  //: added, Audio where there is a voice to mix it under.
  const rail: { id: Pane; label: string; icon: React.ReactNode }[] = [
    { id: 'line', label: 'Line', icon: <IconLines size={19} /> },
    { id: 'look', label: 'Captions', icon: <IconCaptions size={19} /> },
    { id: 'keep', label: 'Keep', icon: <IconKeep size={19} /> },
    { id: 'text', label: 'Text', icon: <IconType size={19} /> },
    { id: 'blur', label: 'Blur', icon: <IconBlur size={19} /> },
    { id: 'background', label: 'Background', icon: <IconBackground size={19} /> },
    ...(voiced || s.recipe === 'subtitle_only'
      ? [{ id: 'voice' as const, label: 'Voice', icon: <IconSpeak size={19} /> }]
      : []),
    //: Every video has sound to set and can have music under it.
    { id: 'audio', label: 'Audio', icon: <IconMusic size={19} /> },
  ]
  //: Clicking something on the picture opens its settings, as clicking it in a list would.
  //: The caption chosen on the picture — its outline and corners out — as `chosenLayer` and
  //: `chosenBlur` are a text's and a blur's. One thing is chosen at a time.
  const [capChosen, setCapChosen] = useState(false)
  //: Its settings put away or swapped for another panel's, the caption is no longer chosen.
  useEffect(() => {
    if (pane !== 'look' || !inspectOpen) setCapChosen(false)
  }, [pane, inspectOpen])
  //: A press on the picture's empty space — not on a text, a blur or the caption, which keep
  //: their presses to themselves — chooses nothing: no outline, no handles.
  const clearPicks = () => {
    setChosenLayer(null)
    setChosenBlur(null)
    setCapChosen(false)
  }
  //: On a phone a tap on the picture plays and pauses it, as a phone's player does. A tap,
  //: not a drag: dragging a zoomed picture moves it, and must not set it playing as well.
  const tapToPlay = (e: React.PointerEvent) => {
    if (!onPhone() || e.button !== 0) return
    const from = { x: e.clientX, y: e.clientY, t: e.timeStamp }
    const up = (u: PointerEvent) => {
      window.removeEventListener('pointerup', up)
      const still = Math.hypot(u.clientX - from.x, u.clientY - from.y) < 8
      if (still && u.timeStamp - from.t < 400) toggle()
    }
    window.addEventListener('pointerup', up)
  }
  const pickOnPicture = (p: 'text' | 'blur' | 'look') => {
    if (p !== 'text') setChosenLayer(null)
    if (p !== 'blur') setChosenBlur(null)
    setCapChosen(p === 'look')
    goTo(p)
    requestAnimationFrame(() =>
      document
        .querySelector('.ed2-inspect .ed-layer[data-chosen="true"]')
        ?.scrollIntoView({ block: 'nearest' }),
    )
  }
  //: Where TikTok's own buttons and caption cover the picture — only meaningful for 9:16.
  const [safe, setSafe] = useState(true)
  const [palette, setPalette] = useState(false)
  const [finding, setFinding] = useState(false)
  //: The clean-up offer, closed to one quiet line until asked for: on a drama the "pauses" are
  //: the silences between characters, and a gold button over the list read as the next step.
  const [cleanOpen, setCleanOpen] = useState(false)
  //: The pace card over the words, folded the same way.
  const [paceOpen, setPaceOpen] = useState(false)
  //: Everything found, kept or not: with all of them ticked off, the card has to stay so they
  //: can be ticked back.
  const hasClean = Boolean(canCut && cleanupFound)
  const hasPace = Boolean(tooFast.size || s.paceFixed)
  //: The timeline's magnification: how many screens wide the lanes are drawn.
  const [tlZoom, setTlZoom] = useState(1)
  //: On a phone, in as far as about fifteen seconds across the screen at any length — a line
  //: two seconds long is then a finger's width. The toolbar's 8× left a five-minute video at
  //: a few pixels a line on a phone.
  const phoneZoomMax = Math.max(8, Math.ceil(duration / 15_000))
  //: A phone opens in close, about thirty seconds across, so a line can be taken hold of
  //: straight away; the whole of a long video at a phone's width is a row of dots. Once, when
  //: the length is first known — after that the zoom is the creator's.
  const zoomedIn = useRef(false)
  useEffect(() => {
    if (zoomedIn.current || !duration) return
    zoomedIn.current = true
    if (onPhone()) setTlZoom(Math.min(phoneZoomMax, Math.max(1, Math.round((duration / 30_000) * 2) / 2)))
  }, [duration, phoneZoomMax])
  //: Whether anything is still on its way to the server — what "Saved" in the header says.
  const saving = useIsMutating() > 0
  //: The voice's name and quality, for the line's voice in the inspector.
  const voiceList = useVoices(voiced ? s.planLanguage : null)
  //: Why a video could not be added after this one, said under the timeline's toolbar.
  const [joinProblem, setJoinProblem] = useState<string | null>(null)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null
      const typing = el && (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT' || el.isContentEditable)
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setPalette((v) => !v)
        return
      }
      if (typing) return
      if ((e.key === 'Backspace' || e.key === 'Delete') && picked.size) {
        e.preventDefault()
        cutPicked()
      } else if ((e.metaKey || e.ctrlKey) && !e.shiftKey && e.key.toLowerCase() === 'z' && undos.length) {
        e.preventDefault()
        undoLast()
      } else if ((e.metaKey || e.ctrlKey) && e.shiftKey && e.key.toLowerCase() === 'z' && redos.length) {
        e.preventDefault()
        redoLast()
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'd' && canCut) {
        e.preventDefault()
        duplicateClip()
      } else if (e.key === 'Escape' && picked.size) {
        setPickedWords(new Set())
      } else if (e.key.toLowerCase() === 's' && !e.metaKey && !e.ctrlKey && canCut) {
        e.preventDefault()
        splitHere()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  //: Lines in playback order, each once — a line whose middle was cut plays in two pieces but
  //: is one line to read — with any line cut out entirely kept in place, struck through.
  const transcript = useMemo(() => {
    const out: { sceneId: string; cue: Cue | null; index: number }[] = []
    const seen = new Set<string>()
    cues.forEach((cue, i) => {
      if (seen.has(cue.sceneId)) return
      seen.add(cue.sceneId)
      out.push({ sceneId: cue.sceneId, cue, index: i })
    })
    if (canCut) {
      s.scenes.forEach((scene, k) => {
        if (seen.has(scene.id) || !tokens.has(scene.id)) return
        const before = s.scenes.slice(0, k).reverse().find((x) => seen.has(x.id))
        const at = before ? out.findIndex((x) => x.sceneId === before.id) + 1 : 0
        out.splice(at, 0, { sceneId: scene.id, cue: null, index: -1 })
        seen.add(scene.id)
      })
    }
    return out
  }, [cues, canCut, s.scenes, tokens])

  const commands: Command[] = [
    { id: 'play', group: 'Play', label: playing ? 'Pause' : 'Play', keys: 'Space', run: toggle },
    ...(tlZoom > 1 ? [{ id: 'fit', group: 'Play', label: 'Show the whole video on the timeline', run: () => setTlZoom(1) }] : []),
    ...(canCut
      ? [
          { id: 'split', group: 'Edit', label: 'Split at the playhead', keys: 'S', run: splitHere },
          ...(picked.size
            ? [{ id: 'cut', group: 'Edit', label: `Cut the ${picked.size} selected ${picked.size === 1 ? 'word' : 'words'}`, keys: '⌫', run: cutPicked }]
            : []),
          ...(cleanupSpans.length
            ? [{ id: 'clean', group: 'Edit', label: 'Remove fillers and long pauses', hint: `${(cleanupMs / 1000).toFixed(1)} s`, run: cleanup }]
            : []),
          { id: 'dup', group: 'Edit', label: 'Duplicate the clip', keys: 'mod+D', run: duplicateClip },
          ...(clips && clips.length > 1
            ? [
                { id: 'clip-del', group: 'Edit', label: 'Delete the clip', run: deleteClip },
                { id: 'clip-back', group: 'Edit', label: 'Move the clip earlier', run: () => moveClip(-1) },
                { id: 'clip-on', group: 'Edit', label: 'Move the clip later', run: () => moveClip(1) },
              ]
            : []),
        ]
      : []),
    //: On every lane: a line or the music moved is undone as a cut is.
    ...(undos.length ? [{ id: 'undo', group: 'Edit', label: `Undo ${STEP_NAME[undos.at(-1)!.kind]}`, keys: 'mod+Z', run: undoLast }] : []),
    ...(redos.length ? [{ id: 'redo', group: 'Edit', label: 'Redo', keys: 'shift+mod+Z', run: redoLast }] : []),
    ...(tooFast.size ? [{ id: 'pace', group: 'Edit', label: 'Fix the pace', hint: `${tooFast.size} too fast`, run: () => fixTiming.mutate(true) }] : []),
    { id: 'find', group: 'Edit', label: 'Find and replace', run: () => (setWordsOpen(true), setFinding(true), openPane('line')) },
    { id: 'look', group: 'Panels', label: 'Caption style and languages', run: () => openPane('look') },
    { id: 'keep', group: 'Panels', label: 'Words to keep untranslated', run: () => openPane('keep') },
    { id: 'voice', group: 'Panels', label: voiced ? 'Voice' : 'Add a voice', run: () => openPane('voice') },
    { id: 'audio', group: 'Panels', label: 'Original sound and music', run: () => openPane('audio') },
    { id: 'text', group: 'Panels', label: 'Add text on the video', run: () => openPane('text') },
    { id: 'blur', group: 'Panels', label: 'Blur a face, plate or logo', run: () => openPane('blur') },
    ...[-500, -100, 100, 500].map((by) => ({
      id: `shift${by}`,
      group: 'Timing',
      label: `Move every line ${by > 0 ? 'later' : 'earlier'} by ${Math.abs(by) / 1000} s`,
      run: () => s.shiftCues(by),
    })),
    ...SHAPES.map((x) => ({ id: `shape-${x.id}`, group: 'Shape', label: `Shape: ${x.name} · ${x.where}`, run: () => setShape(x.id) })),
    ...(shape === '9:16' ? [{ id: 'safe', group: 'Shape', label: safe ? 'Hide the TikTok safe area' : 'Show the TikTok safe area', run: () => setSafe((v) => !v) }] : []),
    ...cues.map((c, i) => ({
      id: `go-${c.id}`,
      group: 'Go to',
      label: `Line ${String(i + 1).padStart(2, '0')} — ${c.text.slice(0, 48)}`,
      hint: clock(c.startMs),
      run: () => seek(inside(c.startMs, c.endMs)),
    })),
    { id: 'export', group: 'Finish', label: `Export the ${shapeWord(shape)} video`, run: () => s.exportVideo(shape) },
  ]

  //: The line the inspector is about: the one on screen, or in a gap the one just before it.
  //: By id, as the line on screen: it changes when the playhead crosses a line, not each frame.
  const lastStartedId = usePlayheadKey(head, (at) => {
    for (let i = cues.length - 1; i >= 0; i--) if (cues[i]!.startMs <= at) return cues[i]!.id
    return null
  })
  const focus =
    live ?? cues.find((c) => c.id === lastStartedId) ?? cues[0] ?? null
  const focusAt = focus ? cues.indexOf(focus) : -1
  const focusText = focus ? burntIn(focus, tracks[0]) : ''
  const focusSecs = focus ? Math.max(0.001, (focus.endMs - focus.startMs) / 1000) : 1
  const focusRate = Math.round(focusText.trim().length / focusSecs)
  const focusRushed = Boolean(focus && focusText.trim() && rushedAt(focusText, cps, focus.endMs - focus.startMs))
  //: The language the words are translated into, if any — where a name's spelling is kept.
  const intoCode = tracks.find((code) => code !== (s.sourceLanguage ?? s.planLanguage)) ?? null
  //: Joined as the line is written: "沈艺", not "沈 艺" — this is what Keep and the names save.
  //: Words from different lines keep a space between them.
  const pickedText = pickedWords
    .map((w, i) => {
      const before = pickedWords[i - 1]
      const joined = before && before.sceneId === w.sceneId && UNSPACED.test(w.text)
      return (i && !joined ? ' ' : '') + w.text
    })
    .join('')
    //: "沈艺", not "沈艺，": the comma rides on the word before it, and is no part of a name.
    //: Not "." "!" "?": they belong to "U.S." and "Yahoo!" as often as they end a sentence.
    .replace(/^[\s,;:，、。；：！？…—–"'“”‘’()（）「」『』《》【】]+|[\s,;:，、。；：！？…—–"'“”‘’()（）「」『』《》【】]+$/gu, '')
  const voiceNow = voiceList.data?.find((v) => v.id === s.voiceId) ?? null
  //: Every caption look, as a grid of "Aa"s drawn in each: all of them a press away, not the
  //: first four with the rest behind a link.
  const looks = textStyles.data ?? []
  /** Play one line from its start, in the voice when there is one. */
  const hearLine = (c: Cue) => {
    seek(inside(c.startMs, c.endMs))
    if (voiced) setHearDub(true)
    if (!playing) window.setTimeout(toggle, 60)
  }
  const addVideo = async (files: FileList | null) => {
    if (!files?.length) return
    const all = [...files]
    const file = all.find((f) => f.type.startsWith('video/'))
    const transcript = all.find((f) => /\.(srt|vtt)$/i.test(f.name)) ?? null
    if (!file) {
      setJoinProblem('Pick a video file (and, if you have one, its .srt or .vtt).')
      return
    }
    setJoinProblem(null)
    try {
      remember()
      await s.joinClip(file, transcript)
    } catch (e) {
      setJoinProblem(messageOf(e, 'That video could not be added.'))
    }
  }
  const voiceMade = voiced && (s.voiceState === 'ready' || s.voiceState === 'stale')
  //: The phone's tools, in a row under the timeline: the words, then every panel the rail has.
  //: A panel opens in the sheet; pressing the open one puts it away. The edits are the play
  //: bar's, beside play (`phoneEdits`).
  const phoneTools: {
    id: string
    label: string
    icon: React.ReactNode
    on?: boolean
    disabled?: boolean
    run: () => void
  }[] = [
    {
      id: 'words',
      label: narrating ? 'Lines' : recapping ? 'Recap' : 'Words',
      icon: <IconEar size={20} />,
      on: sheet === 'words',
      run: () => setSheet(sheet === 'words' ? null : 'words'),
    },
    ...rail.map((r) => ({
      id: r.id,
      label: r.label,
      icon: r.icon,
      on: sheet === 'pane' && !picked.size && pane === r.id,
      run: () => (sheet === 'pane' && !picked.size && pane === r.id ? setSheet(null) : goTo(r.id)),
    })),
  ]

  //: Words left as written when translated, and names spelled one way across a series — the
  //: Words to keep panel, and on a phone the foot of the Captions tab.
  const keepCard = (
    <section className="ed2-card" aria-label="Words to keep">
      <header>
        <b>Words to keep</b>
        <small>For the whole series</small>
      </header>
      <Glossary inline terms={s.glossary} onChange={s.setGlossary} names={s.names} onNames={s.setNames} />
    </section>
  )

  //: Back a second, play, forward a second, and where the playhead is. In the middle of the
  //: timeline's toolbar, so the picture has the room it used to take under it; on a phone,
  //: which has no toolbar, the play button sits on the picture instead.
  const transport = (
    <div className="ed2-transport">
      <button
        type="button"
        className="ed2-icon"
        onClick={() => seek(Math.max(0, head.get() - 1000))}
        aria-label="Back one second"
        title="J"
      >
        <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
          <path d="M7 3L2 7l5 4zM12 3L7 7l5 4z" fill="currentColor" />
        </svg>
      </button>
      <button
        type="button"
        className="btn primary ed2-play"
        onClick={toggle}
        aria-label={playing ? 'Pause' : 'Play'}
        title="Space"
      >
        {playing ? <Pause /> : <IconPlay size={16} />}
      </button>
      <button
        type="button"
        className="ed2-icon"
        onClick={() => seek(Math.min(duration, head.get() + 1000))}
        aria-label="Forward one second"
        title="L"
      >
        <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
          <path d="M7 3l5 4-5 4zM2 3l5 4-5 4z" fill="currentColor" />
        </svg>
      </button>
      <span className="ed2-clock">
        <b>
          <Now head={head} show={stamp} />
        </b>{' '}
        / {clock(duration)}
      </span>
    </div>
  )

  return (
    <View full>
        <div
          className="ed ed2"
          data-lane={recapping ? 'recap' : narrating ? 'narrate' : 'edit'}
          data-sheet={sheet}
          data-inspect={inspectOpen ? undefined : 'closed'}
          data-words={wordsOpen ? undefined : 'closed'}
          data-playing={playing || undefined}
        >
          {/*
           * The editor's part of the app's header: whether everything is saved, the project's
           * steps in the middle — as on every other screen of it, so Words, Voice and Export
           * are one press away — then ⌘K, undo and redo, with the one white button, Export, in
           * the header's own place for a screen's primary action.
           */}
          {slot
            ? createPortal(
                <div className="ed2-top">
                  <span className="ed2-saved" data-busy={saving || undefined} role="status">
                    <i aria-hidden="true" />
                    {saving ? 'Saving…' : 'Saved'}
                  </span>
                  {/* The steps are the header's own, centred over this: room kept for them. */}
                  <span className="ed2-top-mid" />
                  {/* "Do anything": the ⌘K palette, as an icon now the steps have the middle. */}
                  <button
                    type="button"
                    className="ed2-icon ed2-cmd-icon"
                    onClick={() => setPalette(true)}
                    aria-label="Do anything"
                    title={`Do anything — split, cut pauses…  ${comboText('mod+K')}`}
                  >
                    <svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                      <circle cx="7" cy="7" r="5" stroke="currentColor" strokeWidth="1.5" />
                      <path d="M11 11l3.5 3.5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
                    </svg>
                  </button>
                  <button
                    type="button"
                    className="ed2-icon ed2-undo"
                    onClick={undoLast}
                    disabled={!undos.length}
                    aria-label="Undo"
                    title={`Undo${undos.length ? ` ${STEP_NAME[undos.at(-1)!.kind]}` : ''}  ${comboText('mod+Z')}`}
                  >
                    <svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                      <path d="M5 6h6a3 3 0 010 6H8M5 6l2.5-2.5M5 6l2.5 2.5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
                    </svg>
                  </button>
                  <button
                    type="button"
                    className="ed2-icon ed2-redo"
                    onClick={redoLast}
                    disabled={!redos.length}
                    aria-label="Redo"
                    title={`Redo  ${comboText('shift+mod+Z')}`}
                  >
                    <svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                      <path d="M11 6H5a3 3 0 000 6h3M11 6L8.5 3.5M11 6L8.5 8.5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
                    </svg>
                  </button>
                </div>,
                slot,
              )
            : null}
          {/* The sentence that says what this lane delivers is the button's tooltip. */}
          <HeaderAction>
            <button
              type="button"
              className="btn primary sm ed2-export"
              title={held ?? why}
              onClick={() => s.exportVideo(shape)}
              disabled={Boolean(held)}
            >
              {held ?? (
                <>
                  Export · <span className="ed2-num">{s.exportCredits}</span>
                </>
              )}
            </button>
          </HeaderAction>

          {s.trackError ? (
            <p className="ed-error" role="alert">
              {s.trackError}
            </p>
          ) : null}

          <div className="ed2-grid">
            <aside className="ed2-words" aria-label={narrating ? 'Lines' : recapping ? 'The recap' : 'What was said'}>
              {/*
               * Put away, the list is a tab down the edge, named as the list is, to bring it
               * back. Both are always drawn and the stylesheet shows one: a phone has no edge,
               * and always shows the list in its sheet.
               */}
              <button
                type="button"
                className="ed2-words-tab"
                title="Show the words"
                onClick={() => setWordsOpen(true)}
              >
                {narrating ? 'Lines' : recapping ? 'The recap' : 'What was said'}
              </button>
              <header className="ed2-head">
                {recapping || narrating ? (
                  <div className="ed2-head-big">
                    <h2>{recapping ? 'Check the recap' : 'A picture for every line'}</h2>
                    <p>
                      {recapping
                        ? 'Read it once. Every word you fix here is free; the voice is made after.'
                        : 'Your photos and clips, matched to the words. Swap any of them.'}
                    </p>
                  </div>
                ) : (
                  <b>What was said</b>
                )}
                {/* The same tools on every lane: the length, find and replace, put away. */}
                <span className="ed2-head-end">
                  <small>
                    {fullMs && Math.abs(fullMs - duration) > 400
                      ? `${clock(fullMs)} → ${clock(duration)}`
                      : clock(duration)}
                  </small>
                  <button
                    type="button"
                    className="ed2-icon sm"
                    aria-pressed={finding}
                    onClick={() => setFinding((v) => !v)}
                    title="Find and replace"
                    aria-label="Find and replace"
                  >
                    <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                      <circle cx="7" cy="7" r="5" stroke="currentColor" strokeWidth="1.5" />
                      <path d="M11 11l3.5 3.5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
                    </svg>
                  </button>
                  <button
                    type="button"
                    className="ed2-icon sm ed2-close"
                    aria-label="Hide the words"
                    title="Hide the words"
                    onClick={() => (onPhone() ? setSheet(null) : setWordsOpen(false))}
                  >
                    <IconClose size={14} />
                  </button>
                </span>
              </header>
              {/*
               * The clean-up and the pace, folded to one row of toggles over the lines; each opens
               * its card under the row. Lines too fast to read are a fault in the words, and in
               * the inspector's caption settings they were a tab away from them. The pace is in
               * every lane — a recap's captions have to be read as much as any — the clean-up
               * only where the footage's own speech stays.
               */}
              {hasClean || hasPace ? (
                <div className="ed2-peeks">
                  {hasClean ? (
                    <button
                      type="button"
                      className="ed2-clean-peek"
                      aria-expanded={cleanOpen}
                      onClick={() => setCleanOpen((v) => !v)}
                    >
                      <IconSpark size={13} />
                      Clean up · {fillers.length + quiet.length}
                      {keepClean.size ? ` of ${cleanupFound}` : ''} · {(cleanupMs / 1000).toFixed(1)} s
                      <IconChevron size={12} />
                    </button>
                  ) : null}
                  {hasPace ? (
                    <button
                      type="button"
                      className="ed2-clean-peek"
                      aria-expanded={paceOpen}
                      onClick={() => setPaceOpen((v) => !v)}
                    >
                      <IconClock size={13} />
                      {tooFast.size ? `Pace · ${tooFast.size} too fast` : 'Pace fixed'}
                      <IconChevron size={12} />
                    </button>
                  ) : null}
                </div>
              ) : null}
              {hasClean && cleanOpen ? (
                <div className="ed2-clean">
                  <IconSpark size={15} />
                  <span>
                    {!fillers.length && !quiet.length
                      ? 'All kept'
                      : fillers.length && quiet.length
                        ? `${fillers.length + quiet.length} fillers and pauses`
                        : fillers.length
                          ? `${fillers.length} ${fillers.length === 1 ? 'filler' : 'fillers'}`
                          : `${quiet.length} long ${quiet.length === 1 ? 'pause' : 'pauses'}`}
                    {fillers.length || quiet.length ? ` · ${(cleanupMs / 1000).toFixed(1)} s` : ''}
                    {keepClean.size ? ` · ${keepClean.size} kept` : ''}
                    <small>Cuts “um”s and silences over a second from the video. Untick one to keep it.</small>
                  </span>
                  <button type="button" className="btn sm ai" onClick={cleanup} disabled={!cleanupSpans.length}>
                    Remove
                  </button>
                  {/*
                   * Which ones, as times to jump to — as the pace card lists its lines — each with
                   * a tick: ticked is cut by Remove, unticked is kept.
                   */}
                  <div className="ed2-pace-lines ed2-clean-lines" role="list" aria-label="Fillers and pauses">
                    {cleanupMarks().map((m) => {
                      const keep = keepClean.has(m.key)
                      return (
                        <span key={m.key} role="listitem" className="chip ed2-pace-chip ed2-clean-chip" data-kept={keep || undefined}>
                          <input
                            type="checkbox"
                            checked={!keep}
                            onChange={() => toggleKeep(m.key)}
                            aria-label={`${keep ? 'Cut' : 'Keep'} ${m.what} at ${clock(m.ms)}`}
                            title={keep ? 'Kept — tick to cut it with the rest' : 'Untick to keep this one'}
                          />
                          <button type="button" title={`Go to ${m.what}`} onClick={() => seek(m.ms)}>
                            {clock(m.ms)}
                            <small>{m.what}</small>
                          </button>
                        </span>
                      )
                    })}
                  </div>
                </div>
              ) : null}
              {hasPace && paceOpen ? (
                  <section className="ed2-card ed2-pace" aria-label="Pace">
                    <header>
                      <b>Pace</b>
                      {tooFast.size ? (
                        <span className="ed2-badge">{tooFast.size} too fast</span>
                      ) : (
                        <small>Pace fixed</small>
                      )}
                    </header>
                    {tooFast.size ? (
                      <p className="ed2-card-p">
                        {tooFast.size} {tooFast.size === 1 ? 'line goes' : 'lines go'} by faster than people can
                        read {tooFast.size === 1 ? 'it' : 'them'} in{' '}
                        {/* The English name alone: a native script mid-sentence, at this size,
                            drew over the words beside it. */}
                        {langs.data?.find((l) => l.code === s.planLanguage)?.english ?? s.planLanguage}.
                      </p>
                    ) : null}
                    {/*
                     * Which lines, as times to jump to — a count alone gave nothing to act on,
                     * and after a fix it read as the button having done nothing.
                     */}
                    {tooFast.size ? (
                      <div className="ed2-pace-lines" role="list" aria-label="Lines too fast">
                        {cues
                          .filter((c) => tooFast.has(c.id))
                          .map((c) => (
                            <button
                              key={c.id}
                              type="button"
                              role="listitem"
                              className="chip ed2-pace-chip"
                              title={burntIn(c, tracks[0])}
                              onClick={() => seek(c.startMs)}
                            >
                              {clock(c.startMs)}
                              {/* On screen for less than any caption can be read: the cut or
                                  the end of the video is what makes it short, not the words. */}
                              {c.endMs - c.startMs < 700 ? <small>cut short</small> : null}
                            </button>
                          ))}
                      </div>
                    ) : null}
                    {tooFast.size && cutShort < tooFast.size && fixTiming.isSuccess && !pacing ? (
                      <small className="ed2-card-note">
                        Fixed what could be. {tooFast.size === 1 ? 'This line has' : 'These have'} no
                        pause around {tooFast.size === 1 ? 'it' : 'them'} to borrow and{' '}
                        {tooFast.size === 1 ? 'is' : 'are'} as short as the words allow — shorten the
                        words by hand, or move the cut next to {tooFast.size === 1 ? 'it' : 'them'}.
                      </small>
                    ) : null}
                    {tooFast.size && cutShort === tooFast.size ? (
                      <small className="ed2-card-note">
                        {tooFast.size === 1 ? 'It is' : 'They are'} on screen for under a second
                        because a cut, or the end of the video, trims{' '}
                        {tooFast.size === 1 ? 'it' : 'them'}. Move the cut, or delete the line.
                      </small>
                    ) : null}
                    {tooFast.size && cutShort < tooFast.size ? (
                      <>
                        <button
                          type="button"
                          className="btn sm ai"
                          disabled={pacing}
                          title="Widen each caption into the silence around it, and shorten the ones still too long"
                          onClick={() => fixTiming.mutate(true)}
                        >
                          {fixTiming.isPending && fixTiming.variables ? 'Fixing…' : 'Fix the pace'}
                        </button>
                        {/*
                         * The same widening without the rewrite, for a creator who would rather
                         * keep their wording and accept the pace.
                         */}
                        <button
                          type="button"
                          className="btn sm"
                          disabled={pacing}
                          title="Widen each caption into the silence around it, without changing any words"
                          onClick={() => fixTiming.mutate(false)}
                        >
                          {fixTiming.isPending && !fixTiming.variables ? 'Fixing…' : 'Timing only — keep my words'}
                        </button>
                      </>
                    ) : null}
                    {s.paceFixed ? (
                      <button
                        type="button"
                        className="btn sm quiet"
                        disabled={pacing}
                        title="Put back the timings and words as they were before the pace was fixed. Lines you changed by hand since stay as they are."
                        onClick={() => resetTiming.mutate()}
                      >
                        {resetTiming.isPending ? 'Resetting…' : 'Reset pace'}
                      </button>
                    ) : null}
                    <small className="ed2-card-note">
                      Fixing shortens wording and moves lines apart. Reset pace puts them back.
                    </small>
                  </section>
              ) : null}
              {finding ? <div className="ed2-find">{finder.ui}</div> : null}
              <div className="ed-rows">
                <Insert onAdd={() => insertAfter(-1)} />
                {transcript.map(({ sceneId, cue, index: i }, n) =>
                  cue ? (
                  <Row
                    key={cue.id}
                    cue={cue}
                    index={n}
                    spoken={s.sourceLanguage}
                    tracks={tracks}
                    reference={reference && !written}
                    inEnglish={inEnglish.has(cue.id)}
                    cps={cps}
                    burnt={burntIn(cue, tracks[0])}
                    onFlip={() => rowActs.current.flip(cue.id)}
                    live={live?.id === cue.id}
                    // A cue may not run past the one after it: burnt-in captions cannot overlap,
                    // so the second would be drawn on top of the first.
                    ceiling={cues[i + 1]?.startMs ?? duration}
                    floor={cues[i - 1]?.endMs ?? 0}
                    onSeek={() => rowActs.current.seek(inside(cue.startMs, cue.endMs))}
                    onPeek={(ms) => rowActs.current.seek(ms)}
                    glossary={s.glossary}
                    names={s.names}
                    onText={(text) => rowActs.current.text(cue.sceneId, text)}
                    onTime={(startMs, endMs, onFail) =>
                      rowActs.current.retime(cue.id, startMs, endMs - startMs, onFail)
                    }
                    onKeep={(term) => rowActs.current.keep(term)}
                    onName={(term, code, spelled) => rowActs.current.name(term, code, spelled)}
                    match={finder.current === cue.sceneId ? 'current' : finder.matches.has(cue.sceneId)}
                    onRemove={() => rowActs.current.remove(cue.sceneId)}
                    onInsert={() => rowActs.current.insert(i)}
                    {...(narrating
                      ? {
                          picture: beatOf.get(cue.sceneId)?.pictureUrl ?? null,
                          pictureIsClip: beatOf.get(cue.sceneId)?.pictureIsClip ?? false,
                          onPicture: () => setChoosing(cue.sceneId),
                        }
                      : {})}
                    said={tokens.get(cue.sceneId)}
                    //: "Show original" off, on a translation: the words as said are hidden and
                    //: the line is its subtitles alone. Only hidden — nothing else changes.
                    saidHidden={written || (showSource && !reference)}
                    onWord={(id, how) => wordActs.current.pick(id, how)}
                    onHear={(id) => wordActs.current.seekWord(id)}
                  />
                  ) : (
                    <CutLine key={sceneId} words={tokens.get(sceneId) ?? []} />
                  ),
                )}
                {choosing && narrating
                  ? createPortal(
                      <PicturePicker
                        line={cues.findIndex((c) => c.sceneId === choosing) + 1}
                        current={beatOf.get(choosing)?.pictureUrl ?? null}
                        pictures={s.pictures}
                        onPick={(id) => {
                          s.choosePicture(choosing, id)
                          setChoosing(null)
                        }}
                        onClose={() => setChoosing(null)}
                      />,
                      document.body,
                    )
                  : null}
              </div>
              {/* Only while there are words to select: not with them hidden. */}
              {canCut && !written && !(showSource && !reference) ? (
                <p className="ed2-hint">
                  Select words and press <kbd>⌫</kbd> to cut them from the video. Nothing re-renders.
                </p>
              ) : null}
            </aside>

            <section className="ed2-center" aria-label="Preview">
              <div className="ed2-tools">
                <ShapePicker
                  value={shape}
                  onChange={setShape}
                />
                <span className="ed2-tools-end">
                  {shape === '9:16' ? (
                    <button
                      type="button"
                      className="ed2-tool"
                      aria-pressed={safe}
                      title="Where TikTok's buttons and caption cover the picture"
                      onClick={() => setSafe((v) => !v)}
                    >
                      <svg width="14" height="14" viewBox="0 0 14 14" fill="none" aria-hidden="true">
                        <rect x="3" y="1" width="8" height="12" rx="2" stroke="currentColor" strokeWidth="1.3" />
                        <path d="M9 4v4" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" />
                      </svg>
                      {/* Named in full where there is room beside the picture; the icon alone where not. */}
                      <span className="ed2-tool-name">TikTok safe area</span>
                    </button>
                  ) : null}
                </span>
              </div>
              <div className="ed-stage ed2-view">
                <div className="ed-viewzoom" role="group" aria-label="Zoom the preview">
                <button
                  type="button"
                  onClick={() => zoomView(view - 0.25)}
                  disabled={view <= 1}
                  aria-label="Zoom out"
                  title={`Zoom out · ${comboText('mod')} + scroll`}
                >
                  −
                </button>
                <span>{Math.round(view * 100)}%</span>
                <button
                  type="button"
                  onClick={() => zoomView(view + 0.25)}
                  disabled={view >= 4}
                  aria-label="Zoom in"
                  title={`Zoom in · ${comboText('mod')} + scroll`}
                >
                  +
                </button>
                <button type="button" onClick={() => zoomView(1)} disabled={view === 1}>
                  Fit
                </button>
              </div>
              <div
                className="ed-fit"
                ref={fit}
                style={{ ['--view' as string]: view }}
                //: Reached only by presses the layers on the picture did not take: empty space.
                onPointerDown={(e) => {
                  clearPicks()
                  tapToPlay(e)
                }}
              >
                <div
                  ref={stage}
                  className="ed-video"
                  data-shape={shape}
                  // `cqmin` is 1% of the frame's smaller side, which is exactly what the
                  // rasterizer sizes from — so the caption here is the caption that burns in,
                  // at any preview size, with no measuring in JavaScript.
                  style={{
                    ['--arn' as string]: ratio,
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
                  {/* The background music, played under the dub — see `useMusicTrack`. */}
                  {/* Its fetch mode is set with its source, in `useMusicTrack`. */}
                  <audio ref={musicEl} hidden preload="auto" />

                  {narrating ? (
                    <div
                      className="ed-plate"
                      data-framed={box ? true : undefined}
                      style={
                        box
                          ? { background: frame.background === 'color' ? frame.color : '#000000' }
                          : undefined
                      }
                    >
                      {blurring ? <canvas ref={backdrop} className="ed-backdrop" aria-hidden /> : null}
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
                          onLoadedMetadata={(e) => {
                            const { videoWidth: w, videoHeight: h } = e.currentTarget
                            setNatural(w && h ? w / h : null)
                          }}
                          data-framed={box ? true : undefined}
                          data-moving={moving ? true : undefined}
                          title={box && framingOn ? 'Drag to move · scroll to zoom' : undefined}
                          data-framing={(box && framingOn) || undefined}
                          onPointerDown={grab}
                          style={placedIn(box)}
                        />
                      ) : beat?.pictureUrl ? (
                        <span
                          className="ed-plate-still"
                          data-framed={box ? true : undefined}
                          data-moving={moving ? true : undefined}
                          title={box && framingOn ? 'Drag to move · scroll to zoom' : undefined}
                          data-framing={(box && framingOn) || undefined}
                          onPointerDown={grab}
                          style={{ backgroundImage: `url("${beat.pictureUrl}")`, ...placedIn(box) }}
                        />
                      ) : (
                        <span className="ed-novideo">
                          <IconInfo size={20} />
                          <span>No picture on this line yet.</span>
                        </span>
                      )}
                      {/* Regions on whatever picture is showing, timed on the narration. */}
                      {box && blurs.length ? (
                        <BlurArea
                          box={box}
                          regions={visibleBlurs}
                          chosen={chosenBlur}
                          onPick={(id) => {
                            setChosenBlur(id)
                            pickOnPicture('blur')
                          }}
                          onChange={(id, patch) => patchBlur(id, patch)}
                        />
                      ) : null}
                    </div>
                  ) : s.sourceVideo || s.sourceAssetId ? (
                    //: On the upload, not on its link: a link that failed to arrive said "The
                    //: video is still uploading", which it was not.
                    <>
                    {blurring ? <canvas ref={backdrop} className="ed-backdrop" aria-hidden /> : null}
                    <video
                      ref={video}
                      src={playingSrc ?? undefined}
                      //: So its sound can go through a gain node — how the original is made
                      //: louder than the element allows (see `useOriginalLevel`). With the
                      //: session from the API; anonymously from object storage's signed link.
                      crossOrigin={playingLink?.cors ?? 'use-credentials'}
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
                      title={box && framingOn ? 'Drag to move · scroll to zoom' : undefined}
                          data-framing={(box && framingOn) || undefined}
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
                      onLoadedData={() => setVidState('ready')}
                      onSeeked={peekSeeked}
                      onError={() => {
                        //: Once more by itself; after that the button below.
                        if (tries.current < 2) {
                          tries.current += 1
                          window.setTimeout(() => video.current?.load(), 800)
                        } else setVidState('failed')
                      }}
                    />
                    {vidState !== 'ready' ? (
                      <div className="ed-vid-wait" data-failed={vidState === 'failed' || undefined}>
                        {vidState === 'failed' ? (
                          <>
                            <span>The video did not load.</span>
                            <button type="button" onClick={reloadVideo}>
                              Reload video
                            </button>
                          </>
                        ) : (
                          <>
                            <span className="spinner" aria-hidden="true" />
                            <span>Loading the video…</span>
                          </>
                        )}
                      </div>
                    ) : null}
                    {box && blurs.length ? (
                      <BlurArea
                        box={box}
                        regions={visibleBlurs}
                        chosen={chosenBlur}
                        onPick={(id) => {
                          setChosenBlur(id)
                          pickOnPicture('blur')
                        }}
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
                   * What the creator edits on top of the picture, drawn at export size and
                   * scaled to the preview — text layers and the caption — so lines break and
                   * sit exactly where the renderer puts them. The watermark is left out: it is
                   * not something to edit, and it only goes on when the video is exported.
                   */}
                  <ExportFrame width={layout?.width ?? exportPx(shape)[0]} height={layout?.height ?? exportPx(shape)[1]}>
                    {(short) => (
                      <>
                        {showing.map((l) => (
                          <LayerBox
                            key={l.id}
                            layer={l}
                            spot={spotOf(l)}
                            short={short}
                            css={textStyles.data?.find((x) => x.id === l.style)?.css ?? ''}
                            defaults={textStyles.data?.find((x) => x.id === l.style)?.defaults}
                            family={familyOf(l)}
                            leading={leadingOf(l)}
                            shift={shiftOf(l)}
                            chosen={chosenLayer === l.id}
                            onPick={() => {
                              setChosenLayer(l.id)
                              pickOnPicture('text')
                            }}
                            onMove={(spot) => moveLayer(l.id, spot)}
                            onSize={(size) => patchLayer(l.id, { size })}
                          />
                        ))}
                        {layout ? (
                          <PeekCaption
                            store={peeks}
                            cues={cues}
                            live={live}
                            head={head}
                            draw={(cue, when) => (
                              <CaptionPage
                                layout={layout}
                                cue={cue}
                                at={when}
                                karaoke={s.captionKaraoke}
                                bottom={capSpot.bottom}
                                onPlace={placeCaption}
                                box={{ width: s.captionWidth, x: capSpot.x }}
                                scale={s.captionScale}
                                onScale={s.setCaptionScale}
                                //: The stand-in to drag between lines, only while the captions are
                                //: being placed — chosen, or their panel open. Shown in every gap,
                                //: it covered the footage where the subtitles go, playing or not.
                                hint={cues.length > 0 && (capChosen || paneShown('look'))}
                                //: Chosen when pressed, as a text or a blur is; empty space un-chooses it.
                                chosen={capChosen}
                                onPick={() => pickOnPicture('look')}
                              />
                            )}
                          />
                        ) : null}
                      </>
                    )}
                  </ExportFrame>
                  {safe && shape === '9:16' ? <SafeArea /> : null}
                </div>
              </div>
              </div>
              {transport}
            </section>

            {/* A phone's tools, as a phone editor lays them out: a row that scrolls sideways. */}
            <nav className="ed2-phone-tools" aria-label="Tools">
              {phoneTools.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  aria-pressed={t.on ?? undefined}
                  disabled={t.disabled}
                  onClick={t.run}
                >
                  {t.icon}
                  <span>{t.label}</span>
                </button>
              ))}
            </nav>

            <aside className="ed2-inspect" aria-label="Inspector" data-pane={pane}>
              {picked.size ? (
                <div className="ed2-sel">
                  {/* Closed as the other panels are, from the × at the top right: it lets the
                      words go, and the panel that was here comes back. */}
                  <header className="ed2-line-head">
                    <span className="ed2-eyebrow">
                      {picked.size} {picked.size === 1 ? 'word' : 'words'} selected · {(pickedMs / 1000).toFixed(1)} s
                    </span>
                    <button
                      type="button"
                      className="ed2-icon sm ed2-close"
                      aria-label="Clear the selection"
                      title="Clear the selection (Esc)"
                      onClick={() => setPickedWords(new Set())}
                    >
                      <IconClose size={14} />
                    </button>
                  </header>
                  <p>“{pickedText}”</p>
                  {/*
                   * On a translated video, how the words are translated first and cutting them
                   * last, as the phone's bar orders them: picking words there is far more often
                   * to fix a name than to cut. Not for a stop or a dash on its own: nothing
                   * would be left to keep.
                   */}
                  {intoCode && pickedText ? (
                    <>
                      <NameAs
                        //: Remounted open when the phone's "Translate as…" brought it here.
                        key={`${pickedText}:${naming}`}
                        open={naming}
                        language={languageName(langs.data?.find((l) => l.code === intoCode), intoCode)}
                        onSave={(spelled) => {
                          s.rememberName(pickedText, intoCode, spelled)
                          setPickedWords(new Set())
                        }}
                      />
                      <button
                        type="button"
                        className="btn sm"
                        disabled={s.glossary.some((g) => g.toLowerCase() === pickedText.toLowerCase())}
                        onClick={() => {
                          s.setGlossary([...s.glossary, pickedText])
                          setPickedWords(new Set())
                        }}
                      >
                        Keep {picked.size === 1 ? 'this word' : 'these words'} untranslated
                      </button>
                    </>
                  ) : null}
                  <button
                    type="button"
                    className={`btn sm${intoCode && pickedText ? ' quiet' : ' primary'}`}
                    onClick={cutPicked}
                  >
                    Cut from the video <kbd>⌫</kbd>
                  </button>
                  <small>Cutting is instant and free. The voice and captions close the gap on their own.</small>
                </div>
              ) : pane === 'line' ? (
                focus ? (
                  <div className="ed2-line">
                    <header className="ed2-line-head">
                      <span className="ed2-eyebrow">Line {String(focusAt + 1).padStart(2, '0')}</span>
                      <span className="ed2-num">
                        {stamp(focus.startMs, 1)} – {stamp(focus.endMs, 1)}
                      </span>
                      {closeInspect}
                    </header>
                    <label className="ed2-field">
                      <span>On screen and spoken</span>
                      <CueText
                        key={focus.id}
                        code={tracks[0]!}
                        secondary={false}
                        text={lineIn(focus, tracks[0]!, s.sourceLanguage)}
                        label={`Line ${focusAt + 1}`}
                        onText={(text) => s.setCaptionText(focus.sceneId, text)}
                      />
                    </label>
                    {tracks.slice(1).map((code) => (
                      <p key={code} className="ed2-also-line" lang={code}>
                        {lineIn(focus, code, s.sourceLanguage)}
                      </p>
                    ))}
                    {voiced ? (
                      <div className="ed2-voice">
                        <div className="ed2-row">
                          <span>
                            {voiceNow
                              ? `Voice · ${voiceNow.name || voiceNow.character}${
                                  voiceNow.quality ? `, ${voiceNow.quality[0]!.toUpperCase()}${voiceNow.quality.slice(1)}` : ''
                                }`
                              : 'No voice chosen yet'}
                          </span>
                          <button
                            type="button"
                            className="ed2-icon ed2-ring"
                            onClick={() => hearLine(focus)}
                            aria-label="Hear this line"
                            title="Hear this line"
                          >
                            <svg width="10" height="10" viewBox="0 0 12 12" aria-hidden="true">
                              <path d="M3 2l7 4-7 4z" fill="currentColor" />
                            </svg>
                          </button>
                        </div>
                        <small>
                          {s.voiceState === 'ready'
                            ? 'Edit a line and only that line is voiced again.'
                            : s.voiceState === 'stale'
                              ? 'Some lines changed since the voice was made.'
                              : 'The voice is made from these lines once they read right.'}
                        </small>
                        <button type="button" className="ed2-link" onClick={() => openPane('voice')}>
                          {s.voiceState === 'ready' ? 'Voice, speed and sound' : 'Choose and make the voice'}
                        </button>
                      </div>
                    ) : null}
                    <hr className="ed2-rule" />
                    <div className="ed2-group">
                      <span className="ed2-lab">Timing</span>
                      <div className="ed2-inout">
                        {/*
                         * Each edge typed, or stepped with − and +: a tenth of a second a press,
                         * a second with Shift. After a step the preview goes to the edge that
                         * moved. [ and ] set them from the playhead while it plays.
                         */}
                        <div className="ed2-tc" title="Or press [ while it plays to start the line there">
                          <span>In</span>
                          <TimeStep
                            ms={focus.startMs}
                            min={cues[focusAt - 1]?.endMs ?? 0}
                            max={focus.endMs - 200}
                            label={`Line ${focusAt + 1} starts`}
                            onChange={(v) => retimeCue(focus.id, v, focus.endMs - v)}
                            onStep={(v) => seek(inside(v, focus.endMs))}
                          />
                        </div>
                        <div className="ed2-tc" title="Or press ] while it plays to end the line there">
                          <span>Out</span>
                          <TimeStep
                            ms={focus.endMs}
                            min={focus.startMs + 200}
                            max={cues[focusAt + 1]?.startMs ?? duration}
                            label={`Line ${focusAt + 1} ends`}
                            onChange={(v) => retimeCue(focus.id, focus.startMs, v - focus.startMs)}
                            onStep={(v) => seek(Math.max(focus.startMs, v - 400))}
                          />
                        </div>
                      </div>
                      <span className="ed2-read" data-warn={focusRushed || undefined}>
                        <i aria-hidden="true" />
                        {focusRushed ? 'Too fast to read' : 'Easy to read'} · {focusRate}{' '}
                        {focusRate === 1 ? 'character' : 'characters'} a second
                      </span>
                    </div>
                    <hr className="ed2-rule" />
                    <div className="ed2-group">
                      <span className="ed2-lab">Caption look</span>
                      <div className="ed2-looks" role="radiogroup" aria-label="Caption look">
                        {looks.map((x) => (
                          <button
                            key={x.id}
                            type="button"
                            role="radio"
                            aria-checked={x.id === s.captionStyle}
                            title={x.name}
                            onClick={() => s.setCaptionFormat({ style: x.id, ...STYLE_DEFAULTS })}
                          >
                            <em style={{ ...cssObject(x.css), fontSize: '13px', lineHeight: 1 }}>Aa</em>
                          </button>
                        ))}
                      </div>
                      <button type="button" className="ed2-link" onClick={() => openPane('look')}>
                        Fonts, colours and more
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="ed2-line">
                    <span className="ed2-eyebrow">No lines yet</span>
                    <button type="button" className="btn sm" onClick={() => insertAfter(-1)}>
                      Add a line
                    </button>
                  </div>
                )
              ) : (
                <div className="ed2-pane">
                  {/* Named, with no way back: the rail's Line is the way back. */}
                  <header className="ed2-pane-head">
                    <b>{PANE_NAMES[pane]}</b>
                    {closeInspect}
                  </header>
                  {pane === 'look' ? (
                    <>
                      {/*
                       * Every line moved together, earlier or later — at the top, where it is
                       * found first: captions out of step with the speech is the commonest fix.
                       */}
                      <div className="ed2-shift">
                        <span className="ed-shift" role="group" aria-label="Move every line">
                          <small>Shift all</small>
                          {[-500, -100, 100, 500].map((by) => (
                            <button key={by} onClick={() => s.shiftCues(by)}>
                              {by > 0 ? '+' : '−'}
                              {Math.abs(by) / 1000}s
                            </button>
                          ))}
                          <button
                            type="button"
                            className="ed-shift-reset"
                            disabled={!s.shiftedMs}
                            title={s.shiftedMs ? 'Put every line back where it was before shifting' : 'Nothing shifted'}
                            onClick={s.resetShift}
                          >
                            Reset
                            {s.shiftedMs ? (
                              <i>
                                {' '}
                                {s.shiftedMs > 0 ? '+' : '−'}
                                {Math.abs(s.shiftedMs) / 1000}s
                              </i>
                            ) : null}
                          </button>
                        </span>
                      </div>
                      {/*
                       * The captions' settings as the design's editor tools lay them out: one card
                       * each for the style, the languages burnt in, and the words that stay as
                       * written. The pace is over the words, in the list on the left.
                       */}
                      <section className="ed2-card" aria-label="Caption style">
                        <header>
                          <b>Caption style</b>
                          <small>
                            {cues.length} lines · {clock(duration)}
                          </small>
                        </header>
                        {/*
                         * How the caption moves. Word by word is the short-form convention; still
                         * is what anything read rather than skimmed wants, and the cheaper render.
                         * A list rather than two buttons: more effects are coming.
                         */}
                        <div className="ed2-style-row ed-layer-tools">
                          <span className="ed2-size-label">Effect</span>
                          <EffectPicker
                            value={s.captionKaraoke ? 'karaoke' : 'still'}
                            onChange={(id) => s.setCaptionKaraoke(id === 'karaoke')}
                          />
                        </div>
                        {/*
                         * The footage's own subtitles, hidden: the picture behind the caption box
                         * blurred, for the whole video. Move the captions onto the old ones and the
                         * blur follows.
                         */}
                        <div className="ed2-style-row ed-layer-tools ed2-cover">
                          <span className="ed2-size-label">Cover old subtitles</span>
                          <button
                            type="button"
                            role="switch"
                            className="subs-switch"
                            aria-checked={s.captionCover !== 'off'}
                            aria-label="Cover the subtitles already in the video"
                            onClick={() => cover.mutate(s.captionCover === 'off' ? 'soft' : 'off')}
                          >
                            <i />
                          </button>
                          {s.captionCover !== 'off' ? (
                            <div className="ed2-seg" role="radiogroup" aria-label="How hard to blur">
                              {(['soft', 'medium', 'hard'] as const).map((level) => (
                                <button
                                  key={level}
                                  type="button"
                                  role="radio"
                                  aria-checked={s.captionCover === level}
                                  onClick={() => cover.mutate(level)}
                                >
                                  {level === 'soft' ? 'Soft' : level === 'medium' ? 'Medium' : 'Hard'}
                                </button>
                              ))}
                            </div>
                          ) : null}
                        </div>
                        <div className="ed2-style-row ed-layer-tools">
                          {/* Size as a text layer's is set: smaller and bigger, a tenth at a time. */}
                          <span className="ed2-size-label">Size</span>
                          <span className="ed-size" role="group" aria-label="Caption size">
                            <button
                              type="button"
                              onClick={() => s.setCaptionScale(Math.round((s.captionScale - 0.1) * 10) / 10)}
                              disabled={s.captionScale <= SIZE_MIN}
                              aria-label="Smaller captions"
                            >
                              A−
                            </button>
                            <button
                              type="button"
                              onClick={() => s.setCaptionScale(Math.round((s.captionScale + 0.1) * 10) / 10)}
                              disabled={s.captionScale >= SIZE_MAX}
                              aria-label="Bigger captions"
                            >
                              A+
                            </button>
                            <small className="ed-layer-size">{s.captionScale.toFixed(1)}×</small>
                          </span>
                          {/*
                           * How wide the lines may run before they wrap, as a share of the frame —
                           * set here rather than by handles on an invisible box over the picture.
                           */}
                          <span className="ed2-size-label">Width</span>
                          <CaptionWidth value={s.captionWidth} onCommit={(width) => s.setCaptionBox({ width })} />
                          {/* Preset, font, fill, outline, plate and shadow — behind one button. */}
                          <FormatPicker
                            inline
                            label="Caption format"
                            typefaces={fontData.data?.typefaces ?? []}
                            //: The renderer's own list and CSS — the one text layers use — so every
                            //: preset is offered to both, drawn as it burns in.
                            looks={(textStyles.data ?? []).map((c) => ({
                              id: c.id,
                              name: c.name,
                              style: { ...cssObject(c.css), fontSize: '13px', lineHeight: 1 },
                              defaults: c.defaults,
                            }))}
                            sizes={[SIZE_MIN, SIZE_MAX]}
                            value={{
                              style: s.captionStyle,
                              size: s.captionScale,
                              typeface: s.captionTypeface,
                              bold: s.captionBold,
                              italic: s.captionItalic,
                              color: s.captionColor,
                              background: s.captionBackground,
                              backgroundOpacity: s.captionBackgroundOpacity,
                              shadow: s.captionShadow,
                              shadowBlur: s.captionShadowBlur,
                              stroke: s.captionStroke,
                              strokeWidth: s.captionStrokeWidth,
                              ring: s.captionRing,
                              ringWidth: s.captionRingWidth,
                              highlight: s.captionHighlight,
                            }}
                            onChange={s.setCaptionFormat}
                          />
                        </div>
                      </section>
                      {/*
                       * Which languages are burnt onto the video, in order. With the captions, not
                       * the voice: it decides what is *read*, never what is heard.
                       */}
                      <section className="ed2-card" aria-label="Subtitles on the video">
                        <header>
                          <b>Subtitles on the video</b>
                          <small>Up to {MAX_TRACKS}</small>
                        </header>
                        <SubtitlesPicker
                          inline
                          tracks={tracks}
                          languages={(langs.data ?? []).filter((l) => l.can_render)}
                          busy={s.settingTracks}
                          problem={s.tracksProblem}
                          onChange={s.setTracks}
                          original={
                            showSource && s.sourceLanguage
                              ? {
                                  code: s.sourceLanguage,
                                  on: reference,
                                  onToggle: () => setReference((v) => !v),
                                }
                              : null
                          }
                        />
                      </section>
                    </>
                  ) : null}
                  {/*
                   * Words left as written when translated, and names spelled one way across a
                   * series: their own panel, being the channel's rather than this video's look.
                   */}
                  {pane === 'keep' ? keepCard : null}
                  {pane === 'voice' ? (
                    <>
                    {s.recipe === 'subtitle_only' ? (
                //: Laid out as the Text section is: what it is, and "+ Add" at the end.
                <section className="ed-layers" aria-label="Voice">
                  <header>
                    <b>Voice</b>
                    <small>Speak these subtitles in a new voice</small>
                    <button
                      type="button"
                      disabled={s.switchingLane}
                      title="Makes this video a dub. Your captions, edits and look stay as they are."
                      onClick={() => s.switchLane('dub')}
                    >
                      {s.switchingLane ? 'Adding…' : '+ Add voice'}
                    </button>
                  </header>
                </section>
              ) : null}
              {dubbing || narrating ? (
                <section className="ed-layers ed-dub" aria-label="Voice">
                  <header>
                    <b>Voice</b>
                    <small>
                      {narrating
                        ? 'Who reads your script'
                        : recapping
                          ? 'Who tells the recap'
                          : 'Who says it in the new language'}
                    </small>
                    {/* Back to a subtitled video: the original sound, the captions kept. */}
                    {dubbing ? (
                      <button
                        type="button"
                        className="linky ed-remove-voice"
                        disabled={s.switchingLane}
                        title="Go back to subtitles only, with the video's own sound. The voice is kept in case you add it again."
                        onClick={() => s.switchLane('subtitle_only')}
                      >
                        Remove voice
                      </button>
                    ) : null}
                  </header>
                  {/*
                   * `planLanguage`, not `language`. The second is the *channel's* language — what
                   * this creator usually works in — and passing it here asked for voices for the
                   * wrong language and previewed them reading the wrong one: a creator dubbing
                   * into Burmese pressed play on a voice and heard an English sentence.
                   */}
                  {/*
                   * The voice and the button that speaks the subtitles in it, on one row: picking
                   * a voice and generating it are one decision made in that order. The status
                   * line stays under the row, where there is room for it.
                   */}
                  <Voices
                    projectId={s.projectId ?? ''}
                    language={s.planLanguage}
                    picked={s.voiceId}
                    priceKey={`${cues.length}:${cues.at(-1)?.endMs ?? 0}:${s.voiceState}`}
                  >
                    {voiced ? (
                      <button
                        type="button"
                        className={`ed-gen ${s.voiceState === 'ready' ? 'chip' : 'chip primary'}`}
                        disabled={!s.voiceId || s.generatingVoice || s.voiceState === 'ready'}
                        title={
                          !s.voiceId
                            ? 'Pick a voice first'
                            : 'Speak the subtitles as they are now, in the voice you picked'
                        }
                        onClick={s.generateVoice}
                      >
                        {s.generatingVoice ? (
                          <>
                            <span className="spinner" aria-hidden="true" />
                            {s.voiceState === 'stale' && !s.voiceUnspoken ? 'Moving' : 'Generating'}
                          </>
                        ) : s.voiceState === 'ready' ? (
                          'Voice up to date'
                        ) : s.voiceState === 'stale' && s.voiceUnspoken ? (
                          `Generate again · ${s.voiceUnspoken} ${s.voiceUnspoken === 1 ? 'line' : 'lines'}`
                        ) : s.voiceState === 'stale' ? (
                          'Generate again'
                        ) : (
                          'Generate voice'
                        )}
                      </button>
                    ) : null}
                  </Voices>
                  {voiced ? (
                    <span className="ed2-voice-links">
                      <button type="button" className="linky" onClick={() => s.go('voices')}>
                        Browse every voice
                      </button>
                      <button type="button" className="linky" onClick={() => s.go('voice')}>
                        Use your own voice
                      </button>
                    </span>
                  ) : null}
                  {voiced ? (
                    <small className="ed-hear-note">
                      {s.voiceProblem
                        ? s.voiceProblem
                        : s.generatingVoice
                          ? s.voiceState === 'stale' && !s.voiceUnspoken
                            ? 'Moving the voice to your new timing…'
                            : `Speaking ${s.voiceUnspoken || cues.length} ${(s.voiceUnspoken || cues.length) === 1 ? 'line' : 'lines'}…`
                          : !s.voiceId
                            ? 'Pick a voice, then generate it from your subtitles.'
                            : s.voiceState === 'ready'
                              ? 'On the timeline under the clips. Press play to hear it.'
                              : s.voiceState === 'stale' && s.voiceUnspoken
                                ? 'Some lines were reworded since. Generate again to speak just those — the rest are kept.'
                                : s.voiceState === 'stale'
                                  ? 'Following your timing changes…'
                                : narrating
                                    ? 'Check your script first — the voice reads it as it is, and its timing follows.'
                                    : 'Check the subtitles first — the voice says them as they are.'}
                      {/* A price not met has one way forward, so it is offered beside it. */}
                      {s.voiceProblem && s.voiceShort ? (
                        <>
                          {' '}
                          <button type="button" className="linky" onClick={() => s.go('credits')}>
                            Get credits
                          </button>
                        </>
                      ) : null}
                    </small>
                  ) : null}
                  {voiced ? (
                    /*
                     * The voice's own sound: its pace, pitch kept, and its loudness. Both are
                     * applied to the speech already made, so a change re-places it on the
                     * timeline by itself and speaks nothing again. Here, under the voice, so
                     * they cannot be read as settings of the original audio beside them —
                     * which is how they read when the two shared a row.
                     */
                    <div className="ed-dubmix">
                      <div className="ed-dubmix-row">
                        <VoiceSpeed
                          value={s.dubAudio.speed}
                          onChange={(speed) => s.setDubAudio({ ...s.dubAudio, speed })}
                        />
                        <SliderField
                          label="Volume"
                          name="Voice volume"
                          unit="%"
                          value={Math.round(s.dubAudio.voice_volume * 100)}
                          min={0}
                          max={200}
                          barMin={0}
                          barMax={200}
                          step={5}
                          ticks={[0, 50, 100, 150, 200]}
                          onChange={(pct) => s.setDubAudio({ ...s.dubAudio, voice_volume: pct / 100 })}
                        />
                      </div>
                    </div>
                  ) : null}
                </section>
              ) : null}

                      {/* The original sound and the music are the Audio panel's, not repeated here. */}
                    </>
                  ) : null}
                  {pane === 'audio' ? (
                      <>
              {/*
               * The video's own sound, as a track of its own beside Voice and Music — each
               * with its heading, its settings, and its volume in the same place. Every lane
               * but a narration, which has no sound of its own.
               *
               * Under a dub it is kept between lines by default — the music and the room are
               * part of the video — or muted throughout, for footage whose only sound is the
               * speech being replaced. With no voice there is only its level. Its volume is the
               * same setting as the slider on the clips' timeline row.
               */}
              {!narrating ? (
                <section className="ed-layers ed-original" aria-label="Original audio">
                  <header>
                    <b>Original audio</b>
                    <small>{dubbing ? 'The video’s own sound, under the voice' : 'The video’s own sound'}</small>
                  </header>
                  <div className="ed-dubmix">
                    <div className="ed-dubmix-row">
                      {dubbing ? (
                      <div className="ed-dubmix-voice">
                        <label className="lang">
                          <span>When the voice speaks</span>
                          <select
                            value={s.dubAudio.original}
                            onChange={(e) =>
                              s.setDubAudio({
                                ...s.dubAudio,
                                original: e.target.value === 'off' ? 'off' : 'under',
                              })
                            }
                          >
                            <option value="under">Muted under the voice</option>
                            <option value="off">Muted throughout</option>
                          </select>
                        </label>
                        <label
                          className="ed-dubmix-fade"
                          data-off={s.dubAudio.original === 'off' || undefined}
                        >
                          <input
                            type="checkbox"
                            checked={s.dubAudio.fade}
                            disabled={s.dubAudio.original === 'off'}
                            onChange={(e) => s.setDubAudio({ ...s.dubAudio, fade: e.target.checked })}
                          />
                          Fade around each line
                        </label>
                      </div>
                      ) : null}
                      {/* Nothing to set while it is muted throughout: shown, but out of play. */}
                      <div
                        className="ed-original-level"
                        data-off={(dubbing && s.dubAudio.original === 'off') || undefined}
                        aria-disabled={(dubbing && s.dubAudio.original === 'off') || undefined}
                        title={
                          dubbing && s.dubAudio.original === 'off'
                            ? 'Muted throughout — choose “Muted under the voice” to hear it'
                            : undefined
                        }
                      >
                        <SliderField
                          label="Volume"
                          name="Original volume"
                          unit="%"
                          value={Math.round(s.dubAudio.volume * 100)}
                          min={0}
                          max={200}
                          barMin={0}
                          barMax={200}
                          step={5}
                          ticks={[0, 50, 100, 150, 200]}
                          onChange={(pct) => s.setDubAudio({ ...s.dubAudio, volume: pct / 100 })}
                        />
                      </div>
                    </div>
                  </div>
                </section>
              ) : null}

              {/* Music on any lane: under a voice, or under the video's own sound. */}
              <MusicPanel
                music={s.dubAudio.music}
                problem={musicProblem}
                adding={s.addingMusic}
                voiced={voiced}
                //: Never rejects: a failed upload is said in a toast by `addMusic` itself.
                onAdd={(file) => void s.addMusic(file)}
                onChange={(music) => s.setDubAudio({ ...s.dubAudio, music })}
                onPlace={placeMusic}
              />
                      </>
                  ) : null}
                  {pane === 'text' ? (
                    <TextLayers
                      layers={layers}
                      styles={textStyles.data ?? []}
                      typefaces={fontData.data?.typefaces ?? []}
                      chosen={chosenLayer}
                      head={head}
                      duration={duration}
                      onChoose={chooseLayer}
                      onAdd={addLayer}
                      onPatch={patchLayer}
                      onRemove={(id) => editLayers(layers.filter((l) => l.id !== id))}
                    />
                  ) : null}
                  {pane === 'blur' ? (
                    <BlurPanel
                      regions={blurs}
                      chosen={chosenBlur}
                      head={head}
                      toUpload={blurTime}
                      duration={duration}
                      available={framable}
                      onChoose={chooseBlur}
                      onAdd={addBlur}
                      onPatch={patchBlur}
                      onRemove={(id) => editBlurs(blurs.filter((b) => b.id !== id))}
                    />
                  ) : null}
                  {pane === 'background' ? (
                    <BackgroundPanel
                      shape={shape}
                      framing={framingControls}
                      exact={Math.abs(filled - 1) < 0.01}
                    />
                  ) : null}
                </div>
              )}
            </aside>

            {/*
             * Every panel, down the right edge: one press to any of them, and the one open is
             * lit; pressing it again puts the panel away. While words are selected their panel
             * is showing, so none is.
             */}
            <nav className="ed2-rail" aria-label="Panels">
              {rail.map((r) => {
                const lit = inspectOpen && !picked.size && pane === r.id
                return (
                <button
                  key={r.id}
                  type="button"
                  aria-pressed={lit}
                  title={lit ? `Close ${PANE_NAMES[r.id]}` : PANE_NAMES[r.id]}
                  //: The lit one again puts the panel away, as a tab bar does.
                  onClick={() => (lit ? setInspectOpen(false) : goTo(r.id))}
                >
                  {r.icon}
                  <span>{r.label}</span>
                </button>
                )
              })}
            </nav>

            <section className="ed2-time" aria-label="Timeline">
              <div className="ed2-time-bar">
                <div className="ed2-bar-side">
                {canCut ? (
                  <>
                    <button type="button" className="ed2-tl" onClick={splitHere} title="Split the clip at the playhead (S)">
                      Split <kbd>S</kbd>
                    </button>
                    <button
                      type="button"
                      className="ed2-tl"
                      onClick={cutSelection}
                      disabled={!picked.size && !(clips && clips.length > 1)}
                      title={`${picked.size ? 'Cut the selected words' : 'Cut the chosen clip'} (⌫)`}
                    >
                      Cut <kbd>⌫</kbd>
                    </button>
                    <button
                      type="button"
                      className="ed2-tl"
                      onClick={duplicateClip}
                      title={`Play the chosen clip twice (${comboText('mod+D')})`}
                    >
                      Duplicate <Keys combo="mod+D" />
                    </button>
                    <i className="ed2-sep" aria-hidden="true" />
                  </>
                ) : null}
                {canJoin ? (
                  <label className="ed2-tl" data-busy={s.joining || undefined} title="Another video after this one">
                    {s.joining ? 'Adding…' : 'Add Video'}
                    <input
                      type="file"
                      accept="video/*,.srt,.vtt"
                      multiple
                      hidden
                      disabled={s.joining}
                      onChange={(e) => {
                        void addVideo(e.target.files)
                        e.target.value = ''
                      }}
                    />
                  </label>
                ) : null}
                </div>
                {/* A phone's edits: icons, on the play bar's left, where the toolbar is not. */}
                {canCut ? (
                  <span className="ed2-phone-edits">
                    <button type="button" aria-label="Split" title="Split the clip at the playhead" onClick={splitHere}>
                      <IconScissors size={18} />
                    </button>
                    <button
                      type="button"
                      aria-label="Delete"
                      title={picked.size ? 'Cut the selected words' : 'Delete the chosen clip'}
                      disabled={!picked.size && !(clips && clips.length > 1)}
                      onClick={cutSelection}
                    >
                      <IconTrash size={18} />
                    </button>
                    <button type="button" aria-label="Duplicate" title="Play the chosen clip twice" onClick={duplicateClip}>
                      <IconLayers size={18} />
                    </button>
                    {/* Another video after this one, as the toolbar's "Add Video". */}
                    {canJoin ? (
                      <label
                        aria-label="Add a video"
                        title="Another video after this one"
                        data-busy={s.joining || undefined}
                      >
                        <IconFilmPlus size={18} />
                        <input
                          type="file"
                          accept="video/*,.srt,.vtt"
                          multiple
                          hidden
                          disabled={s.joining}
                          onChange={(e) => {
                            void addVideo(e.target.files)
                            e.target.value = ''
                          }}
                        />
                      </label>
                    ) : null}
                  </span>
                ) : null}
                {transport}
                {/*
                 * A phone's undo and redo, at the play bar's right, within a thumb's reach of
                 * the edits they take back. The header's undo was the length of the screen
                 * away, and redo was not there at all. On every lane: a line or the music
                 * dragged out of place is taken back here too, not only a cut.
                 */}
                {canCut || undos.length || redos.length ? (
                  <span className="ed2-phone-edits ed2-phone-history">
                    <button
                      type="button"
                      aria-label="Undo"
                      disabled={!undos.length}
                      onClick={undoLast}
                    >
                      <svg width="18" height="18" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                        <path d="M5 6h6a3 3 0 010 6H8M5 6l2.5-2.5M5 6l2.5 2.5" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
                      </svg>
                    </button>
                    <button
                      type="button"
                      aria-label="Redo"
                      disabled={!redos.length}
                      onClick={redoLast}
                    >
                      <svg width="18" height="18" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                        <path d="M11 6H5a3 3 0 000 6h3M11 6L8.5 3.5M11 6L8.5 8.5" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
                      </svg>
                    </button>
                  </span>
                ) : null}
                <div className="ed2-bar-side ed2-bar-end">
                <span className="ed2-keys">
                  <span>
                    <kbd>J</kbd> <kbd>K</kbd> <kbd>L</kbd> shuttle
                  </span>
                  <span>
                    <kbd>←</kbd> <kbd>→</kbd> one frame
                  </span>
                </span>
                <button type="button" className="ed2-tl" onClick={() => setTlZoom(1)} title="The whole video at once">
                  Fit
                </button>
                <input
                  className="ed2-zoom"
                  type="range"
                  min={1}
                  max={8}
                  step={0.5}
                  value={tlZoom}
                  onChange={(e) => setTlZoom(Number(e.target.value))}
                  aria-label="Zoom the timeline"
                />
                </div>
              </div>
              {joinProblem || s.joinStopped ? (
                <p className="ed2-problem">{joinProblem ?? s.joinStopped}</p>
              ) : null}
              <Timeline
                cues={cues}
                head={head}
                duration={duration}
                live={live?.id ?? null}
                zoom={tlZoom}
                zoomMax={phoneZoomMax}
                onZoom={setTlZoom}
                textOf={(c) => burntIn(c, tracks[0])}
                onSeek={seek}
                onTime={(id, startMs, endMs) => retimeCue(id, startMs, endMs - startMs)}
                onPause={() => {
                  if (playing) toggle()
                }}
                onDraft={setDragged}
                onPeek={peekAt}
                rows={[
                  {
                    id: 'voice',
                    label: 'Voice',
                    on: voiced && hearDub && voiceMade,
                    //: Quiet until there is a voice, but never inert: the name opens where one
                    //: is added or made. Greyed and unpressable, it read as broken.
                    off: !voiceMade,
                    title: voiceMade
                      ? hearDub
                        ? 'Playing the voice — press to hear the original instead'
                        : 'Playing the original — press to hear the voice'
                      : voiced
                        ? 'Make the voice'
                        : 'Add a voice: speak these subtitles in a new voice',
                    onLabel: voiceMade ? () => setHearDub((was) => !was) : () => openPane('voice'),
                    node: voiceMade ? (
                      <div className="ed2-voice-lane" data-off={!hearDub || undefined} data-working={dub.working || undefined}>
                        {cues.map((c) => {
                          //: A dropped line's voice stays where it was dropped until the save
                          //: lands; while dragged, the timeline moves it (`data-cue`).
                          const t = dragged?.id === c.id ? dragged : c
                          return (
                            <span
                              key={c.id}
                              data-cue={c.id}
                              className="ed-voice-line"
                              data-stale={s.voiceState === 'stale' || undefined}
                              style={{
                                left: `${(t.startMs / Math.max(duration, 1)) * 100}%`,
                                width: `${((t.endMs - t.startMs) / Math.max(duration, 1)) * 100}%`,
                              }}
                              title={c.text}
                            />
                          )
                        })}
                      </div>
                    ) : (
                      <button
                        type="button"
                        className="ed2-lane-ask"
                        onPointerDown={(e) => e.stopPropagation()}
                        onClick={() => openPane('voice')}
                      >
                        {voiced ? 'Make the voice to hear it here' : '+ Add a voice'}
                      </button>
                    ),
                  },
                  ...(s.sequence && placed && !narrating
                    ? [
                        {
                          id: 'video',
                          label: 'Video',
                          node: (
                            <ClipLane
                              sequence={s.sequence}
                              chosen={chosenClip}
                              onChoose={setChosenClip}
                              onSeek={seek}
                              onChange={editClips}
                            />
                          ),
                        },
                      ]
                    : []),
                  {
                    id: 'music',
                    label: 'Music',
                    off: !s.dubAudio.music,
                    title: voiced ? 'Music under the voice' : 'Music under the video’s own sound',
                    onLabel: () => openPane('audio'),
                    node: s.dubAudio.music ? (
                      <MusicLane
                        music={s.dubAudio.music}
                        total={duration}
                        voiced={voiced}
                        onSeek={seek}
                        onPlace={placeMusic}
                      />
                    ) : (
                      <button
                        type="button"
                        className="ed2-lane-ask"
                        onPointerDown={(e) => e.stopPropagation()}
                        onClick={() => goTo('audio')}
                      >
                        + Add music
                      </button>
                    ),
                  },
                ]}
              />
              <span className="ed2-mini-clock">
                <Now head={head} show={clock} />
              </span>
            </section>
          </div>

          {/*
           * The selection on a phone, where the inspector is a sheet behind a tab. On a
           * translated video the words are picked to keep them as written or to fix how they
           * are translated far more often than to cut them, so those come first; "Translate
           * as…" opens the sheet, where the spelling is typed (`NameAs`). Cut was all this bar
           * offered, and the other two were a tab away. Not over that sheet: it shows the
           * same actions, and the bar covered them.
           */}
          {picked.size && sheet !== 'pane' ? (
            <div className="ed2-selbar" role="status">
              <span>
                {picked.size} {picked.size === 1 ? 'word' : 'words'}
              </span>
              {intoCode && pickedText ? (
                <>
                  <button
                    type="button"
                    className="btn sm"
                    disabled={s.glossary.some((g) => g.toLowerCase() === pickedText.toLowerCase())}
                    onClick={() => {
                      s.setGlossary([...s.glossary, pickedText])
                      setPickedWords(new Set())
                    }}
                  >
                    Keep
                  </button>
                  <button
                    type="button"
                    className="btn primary sm"
                    onClick={() => {
                      setNaming(true)
                      setSheet('pane')
                    }}
                  >
                    Translate as…
                  </button>
                </>
              ) : null}
              <button
                type="button"
                className={`btn sm${intoCode && pickedText ? ' quiet' : ' primary'}`}
                onClick={cutPicked}
              >
                Cut
              </button>
              <button
                type="button"
                className="ed2-icon sm ed2-close"
                aria-label="Clear the selection"
                onClick={() => setPickedWords(new Set())}
              >
                <IconClose size={14} />
              </button>
            </div>
          ) : null}
          {palette ? <CommandBar commands={commands} onClose={() => setPalette(false)} /> : null}
          {cutNote ? (
            <div className="ed2-toast" role="status">
              <span>{cutNote}</span>
              {undos.at(-1)?.kind === 'cut' && !cutNote.startsWith('That would') ? (
                <button type="button" className="btn sm" onClick={undoLast}>
                  Undo
                </button>
              ) : null}
            </div>
          ) : null}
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

/**
 * A row redraws only when what it shows changes — its line, its neighbours' bounds, whether it
 * is the line playing, a search hit. Its actions are not compared: they call through the
 * editor's `rowActs` ref, so the ones it already holds are never stale.
 */
const Row = memo(RowView, (a, b) => {
  for (const key of Object.keys(b) as (keyof typeof b)[]) {
    if (typeof b[key] === 'function') continue
    if (key === 'tracks') {
      if (a.tracks.join('|') !== b.tracks.join('|')) return false
      continue
    }
    if (a[key] !== b[key]) return false
  }
  return true
})

function RowView({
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
  names,
  onSeek,
  onPeek,
  onText,
  onTime,
  onKeep,
  onName,
  onRemove,
  onInsert,
  picture = null,
  pictureIsClip = false,
  onPicture,
  match = false,
  said,
  saidHidden = false,
  onWord,
  onHear,
}: {
  /** Whether find-and-replace has a hit in this line. */
  /** Whether the search matches this line — and whether it is the match being looked at. */
  match?: boolean | 'current'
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
  /** Names with a saved spelling, so one already saved is not offered again. */
  names: Name[]
  onSeek: () => void
  /** Put the preview at a moment, to show what a timing change did. */
  onPeek: (ms: number) => void
  onText: (text: string) => void
  /** `onFail` runs if the save is refused, so the row can drop the time it was showing. */
  onTime: (startMs: number, endMs: number, onFail: () => void) => void
  onKeep: (term: string) => void
  /** Always translate `term` into `code` as `spelled` — in this video and every later one. */
  onName: (term: string, code: string, spelled: string) => void
  /** Throw this line away. */
  onRemove: () => void
  /** Add a line in the gap after this one. */
  onInsert: () => void
  /** Narrate: the picture under this line, and how to choose another. Absent elsewhere. */
  picture?: string | null
  pictureIsClip?: boolean
  onPicture?: () => void
  /** What was said, word by word, where the video can be cut by it. Absent on a narration. */
  said?: Token[]
  /** "Show original" is off: `said` is not drawn, though the row is laid out as with it. */
  saidHidden?: boolean
  /** Select a word to cut — see `WordPick` for how a press changes the selection. */
  onWord?: (id: string, how: WordPick) => void
  /** Put the preview where this word is said. */
  onHear?: (id: string) => void
}) {
  const row = useRef<HTMLDivElement>(null)
  //: The words a creator sees on screen, when they are exactly what was said: one line, not
  //: the same sentence three times. The text box opens on a double-click or the pencil.
  const [editing, setEditing] = useState(false)
  const plain = (t: string) => t.replace(/\s+/g, ' ').trim()
  const sameAsSaid =
    !!said?.length &&
    tracks.length === 1 &&
    plain(lineIn(cue, tracks[0]!, spoken)) ===
      plain(said.filter((w) => !w.cut).map((w) => w.text).join(' '))
  const quiet = sameAsSaid && !editing
  const seekQueued = useRef(false)
  const seekSoon = () => {
    if (seekQueued.current) return
    seekQueued.current = true
    //: After the next paint, not merely after this task: the caret is drawn first.
    requestAnimationFrame(() =>
      window.setTimeout(() => {
        seekQueued.current = false
        onSeek()
      }, 0),
    )
  }
  /*
   * Whatever is selected inside this row's primary line.
   *
   * Selecting the word is how a creator notices the problem in the first place — they are
   * reading the line, they hit "Computer", and they think "not that one". Offering it right
   * there beats making them retype it into a panel.
   */
  const [picked, setPicked] = useState<{ text: string; code: string } | null>(null)
  /** The language this line was written in; every other track is a translation of it. */
  const original = spoken ?? tracks[0]
  /*
   * A translated name being saved: its spelling here, and the name as it is in the original.
   *
   * Selecting in a *translated* line means something different from selecting in the
   * original. There the creator has spotted a name — usually right after correcting how it
   * is spelled — and wants the next episode to spell it the same way. The translation alone
   * is not enough to save: it is matched against the original's text. So the name in the
   * original is looked up for them — they may not read the original at all — and can be
   * corrected by typing or by selecting it in the original line.
   */
  const [naming, setNaming] = useState<{
    code: string
    spelled: string
    term: string
    finding: boolean
  } | null>(null)
  const startNaming = (code: string, spelled: string) => {
    setNaming({ code, spelled, term: '', finding: true })
    void findNameSource(cue.sceneId, lineIn(cue, code, spoken), spelled).then((term) =>
      setNaming((n) =>
        n && n.spelled === spelled && n.code === code
          ? { ...n, term: n.term || term || '', finding: false }
          : n,
      ),
    )
  }
  /*
   * Only a name the original actually contains can be saved.
   *
   * Translation applies a name by finding it in the source line, so anything else would never
   * match — and the way that happened was the translation itself typed back in, saving
   * "ကျော်ကျော်" as the translation of "ကျော်ကျော်".
   */
  const nameUsable =
    !!naming &&
    !!naming.term.trim() &&
    naming.term.trim() !== naming.spelled &&
    cue.text.toLowerCase().includes(naming.term.trim().toLowerCase())
  const catchSelection = (code: string) => (e: React.SyntheticEvent<HTMLTextAreaElement>) => {
    const el = e.currentTarget
    const term = el.value.slice(el.selectionStart, el.selectionEnd).trim()
    const usable = term.length > 1 && term.length < 60
    if (naming && code === original) {
      if (usable) setNaming({ ...naming, term })
      return
    }
    setPicked(usable ? { text: term, code } : null)
  }
  const saveName = () => {
    if (!naming || !nameUsable) return
    onName(naming.term, naming.code, naming.spelled)
    setNaming(null)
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
    const asked = { start, end }
    setPending(asked)
    //: Refused: back to the saved timing — the toast says why — rather than showing, for
    //: good, a time the server never took. Only this attempt's, so a later one stands.
    onTime(start, end, () => setPending((now) => (now === asked ? null : now)))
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
        data-scene={cue.sceneId}
        data-live={live}
        data-rushed={rushed}
        data-match={match === 'current' ? 'current' : match || undefined}
        ref={row}
        //: After the click has put the caret down, and once for pointer and focus together: the
        //: preview catching up is not worth the field taking a moment to accept a key.
        onPointerDownCapture={() => {
          if (!live) seekSoon()
        }}
        onFocusCapture={() => {
          if (!live) seekSoon()
        }}
      >
        <div className="ed-n-col">
          {/* When it is said; a narration's lines are counted, since its pictures are. */}
          <button className="ed-n" onClick={onSeek} title="Jump the video here">
            {onPicture ? String(index + 1).padStart(2, '0') : clock(cue.startMs)}
          </button>
          {/* The pace card's "too fast", on the line it means: the words panel hides the
              timing column, where only the length's colour said so. "Cut short" when it is on
              screen for less than any caption can be read: a cut or the video's end trims
              it, and fixing the pace cannot give it time. */}
          {rushed ? (
            <span
              className="ed-fast"
              title={
                shown < 700
                  ? 'Under a second on screen: a cut or the end of the video trims it. Move the cut, or delete the line.'
                  : 'Too fast to read comfortably in this language'
              }
            >
              {shown < 700 ? 'cut short' : 'too fast'}
            </span>
          ) : null}
          {onPicture ? (
            <button
              className="ed-pic"
              onClick={onPicture}
              title="Choose the picture under this line"
              aria-label={`Picture for line ${index + 1}`}
            >
              {picture ? (
                pictureIsClip ? (
                  <video src={picture} muted preload="metadata" playsInline />
                ) : (
                  <img src={picture} alt="" loading="lazy" />
                )
              ) : null}
            </button>
          ) : null}
        </div>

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
          {/* A bin, not a cross: beside the pencil, a cross read as "stop editing". */}
          <IconTrash size={14} />
        </button>

        <div className="ed-cue-lines">
          {said?.length ? (
            <div
              className="ed2-said-row"
              data-hidden={saidHidden || undefined}
              onDoubleClick={() => setEditing(true)}
            >
              {saidHidden ? null : <SaidLine words={said} onWord={onWord} onHear={onHear} />}
              {!editing ? (
                <button
                  type="button"
                  className="ed2-edit"
                  title="Change the words shown on screen"
                  aria-label={`Edit line ${index + 1}`}
                  onClick={() => setEditing(true)}
                >
                  <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                    <path d="M3 11.5V13h1.5l7-7-1.5-1.5-7 7zM11.5 3.5l1 1" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                </button>
              ) : null}
            </div>
          ) : null}
          {/*
           * Under what was said, the words that burn in — read here, edited in the inspector
           * or by a double-click on them, which opens them in place.
           */}
          {quiet ? null : said?.length && !editing ? (
            tracks.map((code) => (
              <p key={code} className="ed2-tr" lang={code} onDoubleClick={() => setEditing(true)}>
                {lineIn(cue, code, spoken)}
              </p>
            ))
          ) : tracks.map((code, t) => (
            <CueText
              key={code}
              code={code}
              secondary={t > 0}
              text={lineIn(cue, code, spoken)}
              // Only the primary is editable: the others are translations of it, and letting
              // them drift apart silently is how a bilingual track stops being bilingual.
              onText={t === 0 ? onText : undefined}
              onSelect={catchSelection(code)}
              onBlur={() => setPicked(null)}
              label={`Line ${index + 1}${t > 0 ? ` in ${code}` : ''}`}
            />
          ))}
          {/*
           * What the caption is being checked against.
           *
           * Not a track — it is never burnt in — so it is a paragraph rather than another
           * textarea, and visibly not editable. Hidden when it would only repeat the caption.
           */}
          {reference && !said?.length ? (
            <p
              className="ed-cue-ref"
              lang={inEnglish ? 'en' : (cue.spokenLanguage ?? undefined)}
              // The original line, when the primary is a translation: where the name being
              // saved is selected from. Not while it is showing English instead.
              onMouseUp={() => {
                if (!naming || inEnglish) return
                const term = window.getSelection()?.toString().trim() ?? ''
                if (term.length > 1 && term.length < 60) setNaming({ ...naming, term })
              }}
            >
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
          {picked &&
          picked.code === original &&
          !glossary.some((g) => g.toLowerCase() === picked.text.toLowerCase()) ? (
            <button
              className="ed-keep"
              // `onMouseDown`, not `onClick`: clicking blurs the textarea first, which clears
              // the selection and unmounts this button before the click ever lands.
              onMouseDown={(e) => {
                e.preventDefault()
                onKeep(picked.text)
                setPicked(null)
              }}
            >
              Keep &ldquo;{picked.text}&rdquo; untranslated
            </button>
          ) : null}
          {picked &&
          picked.code !== original &&
          !names.some((n) => n.as[picked.code] === picked.text) ? (
            <button
              className="ed-keep"
              onMouseDown={(e) => {
                e.preventDefault()
                startNaming(picked.code, picked.text)
                setPicked(null)
              }}
            >
              Always translate it as &ldquo;{picked.text}&rdquo;
            </button>
          ) : null}
          {naming ? (
            <div className="ed-name">
              <span>
                &ldquo;{naming.spelled}&rdquo; <small>{naming.code.toUpperCase()}</small> is the
                translation of
              </span>
              <input
                autoFocus
                value={naming.term}
                placeholder={
                  naming.finding ? 'Finding it in the original…' : 'Select it in the original line'
                }
                onChange={(e) => setNaming({ ...naming, term: e.target.value })}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') saveName()
                  if (e.key === 'Escape') setNaming(null)
                }}
                aria-label="The name in the original line"
              />
              <button onClick={saveName} disabled={!nameUsable}>
                Save for every episode
              </button>
              <button onClick={() => setNaming(null)}>Cancel</button>
              {naming.term.trim() && !nameUsable ? (
                <em>Not in the original line — select the name there.</em>
              ) : null}
            </div>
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
/** What a drag on the lanes is told, and tells back. See `follow` in `Timeline`. */
type Follow = {
  /** The hand has moved far enough to be a drag, not a tap. */
  start?: () => void
  /** How far it has moved, in the video's time — scrolling under it included. */
  move: (byMs: number) => void
  /**
   * Let go: `moved` false is a tap, at `atMs` on the clock. After a drag, `putBack` returns
   * the playhead to where it was before the drag moved it — for a drag that changed nothing.
   */
  done: (moved: boolean, atMs: number, putBack?: () => void) => void
  /** Taken back — a second finger made it a pinch. */
  cancel: () => void
}
/**
 * The timeline's drag, for the lanes drawn by others — the music bar. Captions use it inside.
 * `snap` pulls a time onto the playhead, or one of `to`, within a few pixels of it.
 */
const LaneDrag = createContext<{
  follow: (e: React.PointerEvent<HTMLElement>, on: Follow) => void
  snap: (ms: number, to?: number[], from?: number) => number | null
  /** The time over a dragged edge, at `ms` on the clock; lit when it snapped. */
  tell: (ms: number, text: string, snapped?: boolean) => void
} | null>(null)

/** A line being dragged on the timeline, where it is now. */
type DraggedLine = { id: string; startMs: number; endMs: number }

/*
 * Where a drag on the timeline is showing the picture — the moment, and the line where it
 * now is — held outside React's state. Set as the screen's clock, it redrew the whole editor
 * twenty times a second: on a 300-line video, a phone dropped to 45 frames a second while a
 * line was dragged. Only the caption on the picture listens (`PeekCaption`); the video is
 * moved directly, and the playhead and the voice lane by the timeline itself.
 */
type Peek = { at: number; line: DraggedLine } | null
function peekStore() {
  let now: Peek = null
  const listeners = new Set<() => void>()
  return {
    get: () => now,
    set: (next: Peek) => {
      now = next
      for (const l of listeners) l()
    },
    subscribe: (l: () => void) => {
      listeners.add(l)
      return () => {
        listeners.delete(l)
      }
    },
  }
}

/** The caption on the picture: the screen's own, or during a drag the one at the dragged moment. */
function PeekCaption({
  store,
  cues,
  live,
  head,
  draw,
}: {
  store: ReturnType<typeof peekStore>
  cues: Cue[]
  live: Cue | null
  head: Playhead
  draw: (cue: Cue | null, at: number) => React.ReactNode
}) {
  const peek = useSyncExternalStore(store.subscribe, store.get)
  //: The one thing on the picture that moves with every frame (a karaoke caption fills as the
  //: line is said), so it follows the playhead itself rather than the whole editor doing so.
  const at = usePlayhead(head)
  if (!peek) return draw(live, at)
  const cue =
    cues.find((c) => {
      const t = c.id === peek.line.id ? peek.line : c
      return peek.at >= t.startMs && peek.at < t.endMs
    }) ?? null
  return draw(cue, peek.at)
}

/**
 * The timeline's playhead line, the one part of it that moves while playing. `line` is the
 * element a drag also writes to directly (see `Timeline`).
 */
function TimelinePlayhead({
  head,
  duration,
  pct,
  line,
}: {
  head: Playhead
  duration: number
  pct: (ms: number) => number
  line: React.RefObject<HTMLSpanElement | null>
}) {
  const at = usePlayhead(head)
  return (
    <span
      ref={line}
      className="ed2-playhead"
      style={{ insetInlineStart: `${pct(Math.min(at, duration))}%` }}
      aria-hidden="true"
    >
      {/* Kept inside the lanes at either end, where half of it would be cut off. */}
      <b
        style={{
          transform: `translateX(${
            pct(at) < 4 ? '-6px' : pct(at) > 96 ? 'calc(-100% + 6px)' : '-50%'
          })`,
        }}
      >
        {stamp(Math.min(at, duration))}
      </b>
    </span>
  )
}

/** The playhead as a timecode: the only part of the transport that moves while playing. */
function Now({ head, show }: { head: Playhead; show: (ms: number) => string }) {
  return <>{show(usePlayhead(head))}</>
}

/** How far a drag has moved something, as the bubble over it says it: "+0.4 s". */
const shift = (ms: number) => `${ms < 0 ? '−' : '+'}${(Math.abs(ms) / 1000).toFixed(1)} s`

/** A lane under the captions: its name in the left column, its blocks on the shared clock. */
type Lane = {
  id: string
  label: string
  node: React.ReactNode
  /** Lit — the voice being heard. */
  on?: boolean
  /** Nothing on this lane in this kind of video. */
  off?: boolean
  title?: string | undefined
  /** Pressing the name does something — the voice's name switches it on and off. */
  onLabel?: (() => void) | undefined
}

function Timeline({
  cues,
  head,
  duration,
  live,
  zoom,
  zoomMax,
  onZoom,
  rows,
  textOf,
  onSeek,
  onTime,
  onPause,
  onDraft,
  onPeek,
}: {
  cues: Cue[]
  /** The playhead. Read where it is drawn and when it is needed — never as a prop that would
   *  re-render every block on every frame. */
  head: Playhead
  duration: number
  live: string | null
  /** How many screens wide the lanes are drawn — set from the toolbar above, or pinched. */
  zoom: number
  /** As far in as a pinch or the phone's + goes. */
  zoomMax: number
  onZoom: (zoom: number) => void
  /** The lanes under the captions — voice, video, music — all on this one clock. */
  rows: Lane[]
  /** The words a caption block shows: what burns in. */
  textOf: (cue: Cue) => string
  onSeek: (ms: number) => void
  onTime: (id: string, startMs: number, endMs: number) => void
  /** Stop playing, if it is — as a drag on the lanes begins. */
  onPause: () => void
  /** A dropped line where it was dropped, until its save lands; then null. */
  onDraft: (line: DraggedLine | null) => void
  /** Show the picture at `ms` with the dragged line there, without moving the screen's clock;
   *  null when the drag ends. */
  onPeek: (ms: number | null, line?: DraggedLine) => void
}) {
  const track = useRef<HTMLDivElement>(null)
  const scroller = useRef<HTMLDivElement>(null)

  /*
   * Pinching, as every phone editor zooms its timeline. Two fingers anywhere on the lanes —
   * seen on the way down (capture), before a block or the track takes the press for itself;
   * one finger still scrubs and drags lines. While two are down, the drag or scrub the first
   * one started is let go (`pinching`), and the moment between the fingers stays under them.
   */
  const fingers = useRef(new Map<number, number>())
  const pinching = useRef<{ gap: number; zoom: number; ms: number; x: number } | null>(null)
  //: Where to hold a moment once the lanes have been drawn at their new width.
  const hold = useRef<{ ms: number; x: number } | null>(null)
  /*
   * Where the video is drawn inside the scroller: the scroll offset 0:00 sits at, and how
   * wide the whole video is. Not `scrollWidth` — that counts the padding and, on a phone,
   * the run-out past the end that keeps the last lines clear of the zoom buttons.
   */
  const drawn = (box: HTMLDivElement) => {
    const t = track.current
    if (!t) return { from: 0, width: box.scrollWidth }
    const from = t.getBoundingClientRect().left - box.getBoundingClientRect().left + box.scrollLeft
    return { from, width: t.offsetWidth || box.scrollWidth }
  }
  //: The moment `x` pixels into the view.
  const msAt = (box: HTMLDivElement, x: number) => {
    const d = drawn(box)
    return ((box.scrollLeft + x - d.from) / d.width) * duration
  }
  const zoomTo = (next: number, around?: { ms: number; x: number }) => {
    const to = Math.min(zoomMax, Math.max(1, Math.round(next * 100) / 100))
    if (to === zoom) return
    const box = scroller.current
    hold.current =
      around ?? (box ? { ms: msAt(box, box.clientWidth / 2), x: box.clientWidth / 2 } : null)
    onZoom(to)
  }
  useLayoutEffect(() => {
    const box = scroller.current
    const h = hold.current
    if (!box || !h || !duration) return
    hold.current = null
    const d = drawn(box)
    box.scrollLeft = d.from + (h.ms / duration) * d.width - h.x
  }, [zoom, duration])
  const gapOf = () => {
    const [a, b] = [...fingers.current.values()]
    return Math.abs((a ?? 0) - (b ?? 0))
  }
  const fingerDown = (e: React.PointerEvent) => {
    if (e.pointerType !== 'touch') return
    fingers.current.set(e.pointerId, e.clientX)
    const box = scroller.current
    if (fingers.current.size !== 2 || !box || !duration) return
    const [a, b] = [...fingers.current.values()]
    const mid = ((a ?? 0) + (b ?? 0)) / 2 - box.getBoundingClientRect().left
    pinching.current = {
      gap: Math.max(1, gapOf()),
      zoom,
      ms: msAt(box, mid),
      x: mid,
    }
  }
  const fingerMove = (e: React.PointerEvent) => {
    if (!fingers.current.has(e.pointerId)) return
    fingers.current.set(e.pointerId, e.clientX)
    const p = pinching.current
    if (p) zoomTo((p.zoom * gapOf()) / p.gap, { ms: p.ms, x: p.x })
  }
  const fingerUp = (e: React.PointerEvent) => {
    fingers.current.delete(e.pointerId)
    if (fingers.current.size < 2) pinching.current = null
  }
  //: − and + step by half again; a long press on − is Fit, the whole video at once.
  const fitTimer = useRef(0)
  /**
   * The cue being dragged, and after release the times it was dropped at.
   *
   * Retiming is not optimistic — it waits on the plan refetch — so without holding the drop
   * the block snaps back to its old place for a round trip and then jumps to the new one.
   * Held until the cue's times change from `from` (the save landed), or a few seconds if
   * the save never lands.
   */
  const [drag, setDrag] = useState<{
    id: string
    startMs: number
    endMs: number
    from: { startMs: number; endMs: number }
    held: boolean
  } | null>(null)
  const dragged = drag ? cues.find((c) => c.id === drag.id) : undefined
  const landed =
    !!drag?.held &&
    (!dragged || dragged.startMs !== drag.from.startMs || dragged.endMs !== drag.from.endMs)
  useEffect(() => {
    if (landed) setDrag(null)
  }, [landed])
  useEffect(() => {
    if (!drag?.held) return
    const t = window.setTimeout(() => setDrag(null), 5000)
    return () => window.clearTimeout(t)
  }, [drag])
  /**
   * How many screens wide the track is drawn.
   *
   * Not decoration. A 3:21 video in an 870px strip is 4.3 pixels a second, and the drag
   * handler converts pixels to time — so one pixel is 231ms and a cue edge cannot be placed
   * finer than a quarter of a second, which is visible as a caption landing late. Zooming
   * raises the resolution of the *edit*, not just of the picture.
   */

  const pct = (ms: number) => (duration ? (ms / duration) * 100 : 0)
  //: A block's place on the track — used by the render and by the drag, so both write the
  //: exact same values.
  //: As wide as the line is long. At least 0.5% of the track, as it was, is 3.8 seconds of a
  //: 12-minute video: every shorter line was drawn running into the next, though none did in
  //: the video. A couple of pixels, so the shortest can still be seen and taken hold of.
  const placeOf = (startMs: number, endMs: number) => ({
    insetInlineStart: `${pct(startMs)}%`,
    width: `max(2px, ${pct(endMs - startMs)}%)`,
  })


  //: Keep the playhead in view while it moves, but never fight a scroll the creator is
  //: making themselves — only nudge when it has actually left the window.
  //: Nor while something is being dragged: the lanes scroll then only under the hand.
  const dragging = useRef(false)
  //: Subscribed rather than re-run on a time prop: following the playhead re-rendered the whole
  //: timeline every frame to do what is a scroll check.
  useEffect(() => {
    if (zoom === 1 || !duration) return
    const keep = () => {
      const box = scroller.current
      if (!box || pinching.current || dragging.current) return
      const d = drawn(box)
      const x = d.from + (head.get() / duration) * d.width
      const edge = box.clientWidth * 0.15
      if (x < box.scrollLeft + edge || x > box.scrollLeft + box.clientWidth - edge) {
        box.scrollTo({ left: x - box.clientWidth / 2, behavior: 'smooth' })
      }
    }
    keep()
    return head.subscribe(keep)
  }, [head, zoom, duration])

  /*
   * One drag on the lanes — a caption's or the music's.
   *
   * Seamless means three things the plain pointer arithmetic did not give. A press is a tap
   * until the hand has gone a few pixels, so tapping a line to go to it no longer nudged it a
   * few milliseconds and saved that. Zoomed in, holding a block near either side of the view
   * scrolls the lanes along under it, and the distance counts that scroll — a line could only
   * be moved as far as the screen showed. And the move is applied once a frame, measured
   * against the track as it is then.
   */
  /*
   * The time over what is being dragged. On a phone the ruler is not drawn at all, and a line
   * was moved to "about there"; the bubble says where its edge is, to a tenth of a second,
   * and turns gold when it has snapped to the playhead. Written straight to the element, once
   * a frame, like the block itself.
   */
  const lanesRoot = useRef<HTMLDivElement>(null)
  const bubble = useRef<HTMLSpanElement>(null)
  /*
   * Where the playhead was when the drag began — what an edge snaps to, marked with a line
   * for as long as the drag lasts. The playhead itself goes with the edge (`peek`), so
   * without the mark there was nothing to show what the edge would snap to, or that it had.
   */
  const anchor = useRef<number | null>(null)
  const snapMark = useRef<HTMLSpanElement>(null)
  const wasSnapped = useRef(false)
  /*
   * The track and the lanes measured once a frame, at its start (`follow`), before anything
   * is written. Measured after a write — the bubble read its own width just after its text
   * changed — the browser laid the whole timeline out again mid-frame: on a 300-line video
   * that was most of a phone's time while a line was dragged.
   */
  const rects = useRef<{ track: DOMRect; root: DOMRect } | null>(null)
  const measure = () => {
    const t = track.current
    const root = lanesRoot.current
    rects.current = t && root ? { track: t.getBoundingClientRect(), root: root.getBoundingClientRect() } : null
    return rects.current
  }
  const tell = (ms: number | null, text = '', snapped = false) => {
    const el = bubble.current
    if (!el || !duration) return
    if (ms == null) {
      el.hidden = true
      wasSnapped.current = false
      return
    }
    const box = rects.current ?? measure()
    if (!box) return
    if (el.textContent !== text) el.textContent = text
    el.hidden = false
    if (snapped !== wasSnapped.current) {
      el.toggleAttribute('data-snapped', snapped)
      snapMark.current?.toggleAttribute('data-snapped', snapped)
      //: A tick under the finger as it lands — on the phones that can; elsewhere, the gold.
      if (snapped) navigator.vibrate?.(8)
      wasSnapped.current = snapped
    }
    //: Kept inside the lanes, as the playhead's own time is. Its width from its text, not
    //: read back: the face is monospaced, 0.6em a letter at 11.5px, and 18px of padding.
    const half = (text.length * 6.9 + 18) / 2
    const x = box.track.left + (ms / duration) * box.track.width - box.root.left
    el.style.left = `${Math.min(Math.max(x, half + 4), box.root.width - half - 4)}px`
  }
  /*
   * The frame at a dragged edge, in the preview as it is dragged: where the speaker starts
   * is seen while the line is being put there, not after letting go and playing it back.
   * Once a frame, and cheaply (`onPeek`): the picture and its caption move, and the playhead
   * here, written straight to the element — nothing else on the screen is drawn again.
   */
  const peekTo = useRef<number | null>(null)
  //: The dragged line with it, so the picture draws its words where it now is.
  const peekLine = useRef<DraggedLine | null>(null)
  const playhead = useRef<HTMLSpanElement>(null)
  //: Called from the drag's own frame (`follow`'s `apply`), after its measurements: writes only.
  const peek = (ms: number, line: DraggedLine) => {
    peekTo.current = ms
    peekLine.current = line
    onPeek(ms, line)
    const p = playhead.current
    if (p) {
      p.style.insetInlineStart = `${pct(Math.min(ms, duration))}%`
      if (!p.hasAttribute('data-peek')) p.setAttribute('data-peek', '')
    }
  }
  //: The drag over: the playhead back in React's hands, where the screen's clock says.
  const unpeek = () => {
    rects.current = null
    onPeek(null)
    const p = playhead.current
    if (p) {
      p.style.insetInlineStart = `${pct(Math.min(head.get(), duration))}%`
      p.removeAttribute('data-peek')
    }
  }
  //: Released, the line is held where it was dropped until the save lands; then the saved
  //: times are the picture's again. Taken back or not moved: at once.
  useEffect(() => {
    if (!drag) onDraft(null)
    else if (drag.held) onDraft({ id: drag.id, startMs: drag.startMs, endMs: drag.endMs })
  }, [drag]) // eslint-disable-line react-hooks/exhaustive-deps
  const follow = (e: React.PointerEvent<HTMLElement>, on: Follow) => {
    const box = scroller.current
    if (!box || !track.current || !duration) return
    e.stopPropagation()
    const el = e.currentTarget
    el.setPointerCapture(e.pointerId)
    const from = e.clientX
    const scrolledFrom = box.scrollLeft
    const slop = e.pointerType === 'mouse' ? 3 : 8
    let x = from
    let going = false
    let raf = 0
    let edgeRaf = 0
    const apply = () => {
      raf = 0
      //: Every measurement first, then only writes — see `rects`.
      const scrolled = box.scrollLeft - scrolledFrom
      const width = measure()?.track.width || 1
      on.move(((x - from + scrolled) / width) * duration)
    }
    const later = () => {
      if (!raf) raf = requestAnimationFrame(apply)
    }
    //: Within a band at either side of the view, the lanes scroll — faster the deeper in. The
    //: view measured once, at the press: it does not move while the hand does, and read each
    //: frame — just after the drag had written — it laid the timeline out again (`rects`).
    const view = box.getBoundingClientRect()
    const nudge = () => {
      edgeRaf = 0
      const r = view
      const band = Math.min(48, r.width / 6)
      const by = x < r.left + band ? x - (r.left + band) : x > r.right - band ? x - (r.right - band) : 0
      if (!by) return
      const was = box.scrollLeft
      box.scrollLeft += Math.max(-24, Math.min(24, by / 2))
      if (box.scrollLeft !== was) later()
      edgeRaf = requestAnimationFrame(nudge)
    }
    const end = () => {
      el.onpointermove = null
      el.onpointerup = el.onpointercancel = null
      cancelAnimationFrame(raf)
      cancelAnimationFrame(edgeRaf)
      unpeek()
      dragging.current = false
      tell(null)
      if (snapMark.current) snapMark.current.hidden = true
    }
    //: Taken back: the playhead goes back to where it was, if the drag had moved it.
    const restore = () => {
      if (peekTo.current != null && anchor.current != null) onSeek(anchor.current)
    }
    el.onpointermove = (m) => {
      //: A second finger came down: this is a pinch, not a drag. Put it back.
      if (pinching.current) {
        el.onpointercancel?.(m)
        return
      }
      x = m.clientX
      if (!going) {
        if (Math.abs(x - from) < slop) return
        going = true
        dragging.current = true
        //: Stopped, as every editor stops: the preview is about to show the edge instead.
        onPause()
        anchor.current = head.get()
        peekTo.current = null
        const m = snapMark.current
        if (m) {
          m.style.insetInlineStart = `${(anchor.current / duration) * 100}%`
          m.removeAttribute('data-snapped')
          m.hidden = false
        }
        on.start?.()
      }
      later()
      if (!edgeRaf) edgeRaf = requestAnimationFrame(nudge)
    }
    el.onpointercancel = () => {
      end()
      restore()
      on.cancel()
    }
    el.onpointerup = (u) => {
      //: The last position first, then the drag's end — which takes the bubble away.
      if (going) apply()
      end()
      const r = track.current?.getBoundingClientRect()
      const atMs = r ? Math.max(0, Math.min(1, (u.clientX - r.left) / r.width)) * duration : 0
      //: Dragged and put back where it was: nothing changed, so neither does the playhead.
      if (going) on.done(true, atMs, restore)
      else on.done(false, atMs)
    }
  }
  //: Within six pixels of the playhead — or of a time given — a dragged edge lands on it.
  //: Not onto one beside where the edge began: tapping a line puts the playhead at its
  //: start, and the first pixels of every drag after that stuck to it. The playhead as it
  //: was when the drag began (`anchor`): it follows the edge from there on.
  const snap = (ms: number, to: number[] = [], from?: number) => {
    const near = (6 / ((rects.current ?? measure())?.track.width || 1)) * duration
    let best: number | null = null
    for (const t of [anchor.current ?? head.get(), ...to]) {
      if (from != null && Math.abs(t - from) <= near) continue
      if (Math.abs(ms - t) <= near && (best == null || Math.abs(ms - t) < Math.abs(ms - best))) best = t
    }
    return best
  }

  const grab = (
    e: React.PointerEvent<HTMLElement>,
    cue: Cue,
    edge: 'in' | 'out' | 'move',
    floor: number,
    ceiling: number,
  ) => {
    const block = e.currentTarget.closest<HTMLElement>('.ed-block')
    //: Its voice on the lane below goes with it, written the same way.
    const voice = track.current?.querySelector<HTMLElement>(`.ed-voice-line[data-cue="${CSS.escape(cue.id)}"]`)
    const span = cue.endMs - cue.startMs
    const was = { startMs: cue.startMs, endMs: cue.endMs }
    let next = { id: cue.id, startMs: cue.startMs, endMs: cue.endMs }
    const place = (p: { startMs: number; endMs: number }) => {
      if (block) Object.assign(block.style, placeOf(p.startMs, p.endMs))
      if (voice) {
        voice.style.left = `${pct(p.startMs)}%`
        voice.style.width = `${pct(p.endMs - p.startMs)}%`
      }
    }

    //: The block is moved directly, once a frame. Setting state on every pointer event
    //: re-rendered every cue on the track, which on a long video is hundreds of them.
    follow(e, {
      start: () => setDrag({ ...next, from: was, held: false }),
      move: (by) => {
        if (edge === 'move') {
          // Keeps its length, and stops at the neighbours rather than pushing through them.
          let startMs = cue.startMs + by
          const pull = snap(startMs, [], cue.startMs)
          const push = pull == null ? snap(startMs + span, [], cue.endMs) : null
          if (pull != null) startMs = pull
          else if (push != null) startMs = push - span
          startMs = Math.min(Math.max(startMs, floor), ceiling - span)
          next = { id: cue.id, startMs, endMs: startMs + span }
          const stuck = pull === startMs || (push != null && push === startMs + span)
          tell(startMs, `${stamp(startMs, 1)} – ${stamp(startMs + span, 1)} · ${shift(startMs - cue.startMs)}`, stuck)
        } else if (edge === 'in') {
          const pull = snap(cue.startMs + by, [], cue.startMs)
          const startMs = Math.min(Math.max(pull ?? cue.startMs + by, floor), cue.endMs - 200)
          next = { id: cue.id, startMs, endMs: cue.endMs }
          tell(startMs, `In ${stamp(startMs, 1)} · ${((cue.endMs - startMs) / 1000).toFixed(1)} s long`, pull === startMs)
        } else {
          const pull = snap(cue.endMs + by, [], cue.endMs)
          const endMs = Math.max(Math.min(pull ?? cue.endMs + by, ceiling), cue.startMs + 200)
          next = { id: cue.id, startMs: cue.startMs, endMs }
          tell(endMs, `Out ${stamp(endMs, 1)} · ${((endMs - cue.startMs) / 1000).toFixed(1)} s long`, pull === endMs)
        }
        place(next)
        //: The out edge shows its last frame with the line still up; the rest, the first.
        peek(edge === 'out' ? Math.max(next.startMs, next.endMs - 40) : inside(next.startMs, next.endMs), next)
      },
      cancel: () => {
        place(was)
        setDrag(null)
      },
      done: (going, _at, putBack) => {
        const moved =
          going && (Math.round(next.startMs) !== cue.startMs || Math.round(next.endMs) !== cue.endMs)
        if (going && !moved) putBack?.()
        const end = moved
          ? { startMs: Math.round(next.startMs), endMs: Math.round(next.endMs) }
          : was
        //: The DOM was written behind React's back; put it where the next render says it is.
        place(end)
        setDrag(moved ? { id: cue.id, ...end, from: was, held: true } : null)
        if (moved) onTime(cue.id, end.startMs, end.endMs)
        //: A press that did not move is a click: go to that line, the same as selecting its
        //: row. After a drag, go there too — the point of moving a caption is seeing where it
        //: now lands. Not when it is already the line on screen and nothing changed: the
        //: playhead should stay where the creator left it.
        if (moved || (!going && live !== cue.id)) onSeek(inside(end.startMs, end.endMs))
      },
    })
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
    <div className="ed2-lanes" ref={lanesRoot}>
      {/* The time over a dragged edge — see `tell`. Outside the scroll, so it can stand above it. */}
      <span className="ed2-drag-time" ref={bubble} hidden aria-hidden="true" />
      {/* The lanes' names, outside the scroll so they stay put while the lanes move. */}
      <div className="ed2-lane-names">
        <span />
        <span>Captions</span>
        {rows.map((r) =>
          r.onLabel ? (
            <button
              key={r.id}
              type="button"
              data-on={r.on || undefined}
              data-off={r.off || undefined}
              //: A switch only where there is something to switch: the made voice.
              aria-pressed={r.off ? undefined : Boolean(r.on)}
              title={r.title}
              onClick={r.onLabel}
            >
              {r.label}
            </button>
          ) : (
            <span key={r.id} data-on={r.on || undefined} data-off={r.off || undefined} title={r.title}>
              {r.label}
            </span>
          ),
        )}
      </div>
      {/* A phone's zoom, in the lanes' corner: − and +, and a long press on − for Fit. */}
      <span className="ed2-tl-zoom" role="group" aria-label="Zoom the timeline">
        <button
          type="button"
          aria-label="Zoom out — hold for the whole video"
          disabled={zoom <= 1}
          onPointerDown={() => {
            fitTimer.current = window.setTimeout(() => {
              fitTimer.current = 0
              zoomTo(1)
            }, 500)
          }}
          onPointerUp={() => {
            if (!fitTimer.current) return
            window.clearTimeout(fitTimer.current)
            fitTimer.current = 0
            zoomTo(zoom / 1.5)
          }}
          onPointerLeave={() => {
            window.clearTimeout(fitTimer.current)
            fitTimer.current = 0
          }}
          onContextMenu={(e) => e.preventDefault()}
          //: From a keyboard, which presses with no pointer at all (`detail` 0): one step out.
          onClick={(e) => {
            if (e.detail === 0) zoomTo(zoom / 1.5)
          }}
        >
          −
        </button>
        <button
          type="button"
          aria-label="Zoom in"
          disabled={zoom >= zoomMax}
          onClick={() => zoomTo(zoom * 1.5)}
        >
          +
        </button>
      </span>
      <div
        className="ed-scroll ed2-scroll"
        ref={scroller}
        onPointerDownCapture={fingerDown}
        onPointerMoveCapture={fingerMove}
        onPointerUpCapture={fingerUp}
        onPointerCancelCapture={fingerUp}
      >
        <div
          className="ed2-track"
          ref={track}
          //: Less the run-out on a phone (`--tl-runout`), drawn after it by the scroller.
          style={{ width: `calc(${zoom * 100}% - var(--tl-runout, 0px))`, ['--lanes' as string]: rows.length }}
          /*
           * Scrubbing, not just seeking.
           *
           * Holding and dragging follows the pointer, including past the ends of the track,
           * because a scrub that stops when your finger leaves the strip is a scrub that fights
           * you. A press on a caption never reaches here — those stop propagation so a block can
           * be dragged — and neither does one on a clip's edge, which trims it.
           */
          onPointerDown={(e) => {
            if (!track.current || !duration) return
            const el = e.currentTarget
            el.setPointerCapture(e.pointerId)

            //: Measured on every move, not once at the press: zoomed in, the view follows the
            //: playhead, and a scrub toward the edge scrolls the track under the finger.
            const to = (x: number) => {
              const box = track.current?.getBoundingClientRect()
              if (box) onSeek(Math.max(0, Math.min(1, (x - box.left) / box.width)) * duration)
            }
            to(e.clientX)

            //: Not while two fingers are down: that is a pinch, and the scrub stops where it was.
            el.onpointermove = (m) => {
              if (!pinching.current) to(m.clientX)
            }
            el.onpointerup = el.onpointercancel = () => {
              el.onpointermove = null
              el.onpointerup = el.onpointercancel = null
            }
          }}
        >
          {/* A readable scale: six to nine labels at any length. */}
          <span className="ed2-ruler" aria-hidden="true">
            {marks.map((at) => (
              <i key={at} style={{ insetInlineStart: `${pct(at)}%` }}>
                {clock(at)}
              </i>
            ))}
          </span>

          <div className="ed2-lane" data-lane="captions">
            {cues.map((cue, i) => {
              const shown = drag?.id === cue.id ? drag : cue
              const floor = cues[i - 1]?.endMs ?? 0
              const ceiling = cues[i + 1]?.startMs ?? duration
              return (
                <div
                  key={cue.id}
                  className="ed-block"
                  data-live={live === cue.id}
                  data-dragging={(drag?.id === cue.id && !drag.held) || undefined}
                  style={placeOf(shown.startMs, shown.endMs)}
                  title={cue.text}
                  onPointerDown={(e) => grab(e, cue, 'move', floor, ceiling)}
                >
                  <i
                    className="ed-edge"
                    data-side="in"
                    onPointerDown={(e) => grab(e, cue, 'in', floor, ceiling)}
                  />
                  <em>{textOf(cue)}</em>
                  <i
                    className="ed-edge"
                    data-side="out"
                    onPointerDown={(e) => grab(e, cue, 'out', floor, ceiling)}
                  />
                </div>
              )
            })}
          </div>
          <LaneDrag.Provider value={{ follow, snap, tell }}>
            {rows.map((r) => (
              <div key={r.id} className="ed2-lane" data-lane={r.id}>
                {r.node}
              </div>
            ))}
          </LaneDrag.Provider>

          {/* Where the playhead was when a drag began: what its edges snap to. See `anchor`. */}
          <span className="ed2-snap-mark" ref={snapMark} hidden aria-hidden="true" />
          <TimelinePlayhead head={head} duration={duration} pct={pct} line={playhead} />
        </div>
      </div>
    </div>
  )
}

/** The outlined styles' own thickness, in em of the text's size — `captions.STROKE_WIDTH`. */
const STROKE_WIDTH = 0.055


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
function Glossary({
  inline = false,
  terms,
  onChange,
  names,
  onNames,
}: {
  /** Drawn in place, as a card's contents, rather than behind a button. */
  inline?: boolean
  terms: string[]
  onChange: (terms: string[]) => void
  /** Names with a fixed translation — saved from a line, listed and removed here. */
  names: Name[]
  onNames: (names: Name[]) => void
}) {
//: Opens like the ratio and style menus: over the page, closed by a click outside or Escape.
const { open, setOpen, root } = usePopover()
//: Hangs from the button's right edge, at the end of the row; opens rightward when it can't.
const fit = useFit(open, 'right')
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
    <div className={inline ? 'ed-gloss ed2-gloss' : 'ed-gloss'} ref={root}>
      {inline ? null : (
        <button
          className="ed-gloss-open"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
          title="Words to leave untranslated"
        >
          Keep as-is{terms.length + names.length ? ` · ${terms.length + names.length}` : ''}
        </button>
      )}

      {open || inline ? (
        <div
          ref={inline ? undefined : fit.menu}
          data-side={inline ? undefined : fit.side}
          className={inline ? undefined : 'ed-gloss-panel'}
          role={inline ? 'group' : 'dialog'}
          aria-label="Words to leave untranslated"
        >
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

          {/*
           * Names, translated the same way in every episode.
           *
           * Added from a line rather than here — selecting the name in a translated line is
           * where its spelling is known — so this only lists and removes them.
           */}
          <p>
            Names translated the same way in every episode. Select a name in a translated line
            to add one.
          </p>
          <div className="ed-gloss-terms ed-gloss-names">
            {names.map((n) =>
              Object.entries(n.as).map(([code, spelled]) => (
                <span key={`${n.term}|${code}`}>
                  {n.term} → {spelled} <small>{code.toUpperCase()}</small>
                  <button
                    onClick={() => {
                      const { [code]: _, ...rest } = n.as
                      onNames(
                        Object.keys(rest).length
                          ? names.map((x) => (x === n ? { ...n, as: rest } : x))
                          : names.filter((x) => x !== n),
                      )
                    }}
                    aria-label={`Stop fixing how ${n.term} is translated into ${code}`}
                  >
                    <IconClose size={13} />
                  </button>
                </span>
              )),
            )}
            {names.length === 0 ? <em>None yet.</em> : null}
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
    </div>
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
    //: The observer's own size, not `clientWidth`: reading layout forces it, and on a long
    //: project every forced layout is the whole editor's.
    setPx({ w: el.clientWidth, h: el.clientHeight })
    const watch = new ResizeObserver(([entry]) => {
      if (entry) setPx({ w: entry.contentRect.width, h: entry.contentRect.height })
    })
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
  const [moving, setMoving] = useState(false)
  const self = useRef<HTMLDivElement>(null)
  const r = live ?? region
  const MIN = 0.02
  //: A move is a transform until release; once `left`/`top` hold the new spot, drop it in
  //: the same frame so the box does not move twice.
  useLayoutEffect(() => {
    if (!moving && self.current) self.current.style.transform = ''
  }, [region.x, region.y, moving])

  const grab = (edge: Edge) => (e: React.PointerEvent<HTMLElement>) => {
    if (e.button !== 0 || !px.w || !px.h) return
    e.stopPropagation()
    onPick()
    const el = e.currentTarget
    const box = self.current
    el.setPointerCapture(e.pointerId)
    const from = { cx: e.clientX, cy: e.clientY, x: region.x, y: region.y, w: region.w, h: region.h }
    let last = { x: from.x, y: from.y, w: from.w, h: from.h }
    let raf = 0
    if (edge === 'move') setMoving(true)
    //: Written once a frame, not once per pointer event. A move is a transform — no layout,
    //: no re-render. A resize has to change the size (scaling would scale the blur and the
    //: corners with it), but an empty box is cheap to lay out.
    const paint = () => {
      raf = 0
      if (edge === 'move' && box) {
        box.style.transform = `translate(${(last.x - from.x) * px.w}px, ${(last.y - from.y) * px.h}px)`
      } else {
        setLive(last)
      }
    }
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
      if (!raf) raf = requestAnimationFrame(paint)
    }
    const done = () => {
      el.onpointermove = null
      el.onpointerup = null
      el.onpointercancel = null
      cancelAnimationFrame(raf)
      if (last.x !== from.x || last.y !== from.y || last.w !== from.w || last.h !== from.h) {
        onChange(last)
      }
      setLive(null)
      setMoving(false)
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
      ref={self}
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
/**
 * Whether a press or focus landed on a card's timing row. Choosing a text or a blur puts the
 * preview inside its window; from this row it must not, because "Start here" and "End here"
 * read the playhead the jump had just moved.
 */
const onTiming = (e: React.SyntheticEvent) =>
  e.target instanceof Element && e.target.closest('.ed-layer-time') !== null

function BlurPanel({
  regions,
  chosen,
  head,
  toUpload,
  duration,
  available,
  onChoose,
  onAdd,
  onPatch,
  onRemove,
}: {
  regions: BlurIn[]
  chosen: string | null
  head: Playhead
  /** The playhead in the time of the upload on screen — a blur is timed on its upload. */
  toUpload: (ms: number) => number
  duration: number
  available: boolean
  onChoose: (id: string, jump?: boolean) => void
  onAdd: () => void
  onPatch: (id: string, patch: Partial<BlurIn>) => void
  onRemove: (id: string) => void
}) {
  //: Its "Start here" and "End here" follow the playhead, so this re-renders as it moves — only
  //: while the panel is open, and it is small.
  const at = toUpload(usePlayhead(head))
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
          onFocusCapture={(e) => onChoose(b.id, !onTiming(e))}
          onPointerDown={(e) => onChoose(b.id, !onTiming(e))}
        >
          <div className="ed-layer-tools ed-blur-tools">
            <b className="ed-blur-n">Blur {i + 1}</b>
            <BlurShapePicker value={b.shape ?? 'rect'} onChange={(shape) => onPatch(b.id, { shape })} />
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
          <div className="ed-layer-time ed-time-tight">
            {/* The arrow is held to the end, so a range that breaks reads start, then "→ end". */}
            <span>
              {clock(b.start_ms ?? 0, true)} →{' '}
              {b.end_ms == null ? 'end' : clock(b.end_ms, true)}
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
 * The edit's clips, as the timeline's video lane: one block per clip, at its place in the
 * finished video. Press one to choose it — the toolbar's Cut, Duplicate and moves act on it —
 * and drag either edge to trim it. Split, cut, duplicate and add live in the toolbar above.
 */
function ClipLane({
  sequence,
  chosen,
  onChoose,
  onSeek,
  onChange,
}: {
  sequence: SequenceOut
  /** The clip the toolbar acts on. */
  chosen: string | null
  onChoose: (id: string) => void
  onSeek: (ms: number) => void
  onChange: (clips: ClipIn[]) => void
}) {
  const track = useRef<HTMLDivElement>(null)
  const [draft, setDraft] = useState<ClipIn[] | null>(null)
  //: A trim stays drawn as dropped until the saved list arrives; any new list replaces it.
  useEffect(() => setDraft(null), [sequence.clips])
  //: The lane's size, for how many frames fit along each clip and how tall they are.
  const [lane, setLane] = useState({ w: 0, h: 0 })
  useEffect(() => {
    const el = track.current
    if (!el) return
    const seen = new ResizeObserver(([entry]) => {
      const r = entry!.contentRect
      setLane((was) => (was.w === r.width && was.h === r.height ? was : { w: r.width, h: r.height }))
    })
    seen.observe(el)
    return () => seen.disconnect()
  }, [])
  const clips: ClipIn[] = draft ?? sequence.clips
  const shown = placedOf(clips)
  const total = shown.reduce((n, c) => n + c.out_ms - c.in_ms, 0) || 1
  const lengthOf = (asset: string) =>
    sequence.videos.find((v) => v.asset_id === asset)?.duration_ms ?? Number.MAX_SAFE_INTEGER

  const trim = (id: string, side: 'in' | 'out') => (e: React.PointerEvent<HTMLElement>) => {
    const bar = track.current
    if (!bar || e.button !== 0) return
    e.stopPropagation()
    onChoose(id)
    const el = e.currentTarget
    el.setPointerCapture(e.pointerId)
    const msPerPx = total / bar.getBoundingClientRect().width
    const from = e.clientX
    const start = clips.map((c) => ({ ...c }))
    const i = start.findIndex((c) => c.id === id)
    const c0 = start[i]!
    let next = start
    let raf = 0
    //: Redrawn once a frame rather than once per pointer event. Not a transform like the
    //: other drags: the lane is scaled to the total length, so a trim resizes every clip.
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
      if (raf) return
      raf = requestAnimationFrame(() => {
        raf = 0
        setDraft(next)
      })
    }
    el.onpointerup = el.onpointercancel = () => {
      el.onpointermove = null
      el.onpointerup = el.onpointercancel = null
      cancelAnimationFrame(raf)
      const changed = next[i]!.in_ms !== c0.in_ms || next[i]!.out_ms !== c0.out_ms
      //: Kept on screen until the saved list replaces it, so the clip does not snap back.
      setDraft(changed ? next : null)
      if (!changed) return
      onChange(next)
      //: Show the new cut: the first frame kept, or the last — once the new list has drawn.
      const p = placedOf(next)[i]!
      window.setTimeout(() => onSeek(side === 'in' ? p.at : p.at + (p.out_ms - p.in_ms) - 120), 60)
    }
  }

  return (
    <div className="ed2-clips" ref={track}>
      {shown.map((c, i) => (
        <div
          key={c.id}
          className="ed2-clip"
          data-chosen={c.id === chosen || undefined}
          data-upload={sequence.videos.findIndex((v) => v.asset_id === c.asset_id) % 4}
          style={{
            left: `${(c.at / total) * 100}%`,
            width: `${((c.out_ms - c.in_ms) / total) * 100}%`,
          }}
          onPointerDown={() => onChoose(c.id)}
          title={`Clip ${i + 1}: ${clock(c.in_ms, true)} – ${clock(c.out_ms, true)} of its video`}
        >
          <Filmstrip
            video={sequence.videos.find((v) => v.asset_id === c.asset_id)}
            inMs={c.in_ms}
            outMs={c.out_ms}
            width={((c.out_ms - c.in_ms) / total) * lane.w}
            height={lane.h}
          />
          <i className="ed-clip-edge" data-side="in" onPointerDown={trim(c.id, 'in')} />
          <i className="ed-clip-edge" data-side="out" onPointerDown={trim(c.id, 'out')} />
        </div>
      ))}
    </div>
  )
}

/**
 * A clip's own frames, tiled along it: each tile is the frame from the moment under it, taken
 * from the video's filmstrip (`GET /assets/{id}/strip`) — one small image per video, so the
 * lane shows the footage and a trimmed clip shows the frames it kept.
 */
function Filmstrip({
  video,
  inMs,
  outMs,
  width,
  height,
}: {
  video: VideoOut | undefined
  inMs: number
  outMs: number
  /** The clip's width on screen, in pixels. */
  width: number
  height: number
}) {
  if (!video || width < 2 || height < 2) return null
  //: About a frame every two seconds of the video, within the strip's limits.
  const frames = Math.min(120, Math.max(8, Math.round(video.duration_ms / 2000)))
  const aspect = video.width && video.height ? video.width / video.height : 16 / 9
  const tileW = Math.max(8, height * aspect)
  const count = Math.min(200, Math.ceil(width / tileW))
  const span = Math.max(1, outMs - inMs)
  const url = `${API_BASE}/assets/${video.asset_id}/strip?frames=${frames}`
  return (
    <span className="ed2-film" aria-hidden="true">
      {Array.from({ length: count }, (_, k) => {
        //: The moment under the middle of this tile, and the strip's frame nearest it.
        const t = inMs + (((k + 0.5) * tileW) / width) * span
        const frame = Math.min(frames - 1, Math.max(0, Math.floor((t / video.duration_ms) * frames)))
        return (
          <span
            key={k}
            style={{
              left: k * tileW,
              width: tileW,
              backgroundImage: `url(${url})`,
              backgroundSize: `${frames * tileW}px ${height}px`,
              backgroundPosition: `${-frame * tileW}px 0`,
            }}
          />
        )
      })}
    </span>
  )
}

/**
 * How the captions move on screen — their effect. Each is shown as a tiny caption doing it:
 * the spoken word lit among dimmed ones, or the whole line steady.
 */
const EFFECTS = [
  { id: 'karaoke', name: 'Word by word', hint: 'Each word lights up as it is spoken' },
  { id: 'still', name: 'Still', hint: 'The whole line stays still' },
]

const BLUR_SHAPES = [
  { id: 'rect', name: 'Box' },
  { id: 'rounded', name: 'Rounded' },
  { id: 'ellipse', name: 'Oval' },
] as const

type BlurShape = (typeof BLUR_SHAPES)[number]['id']

/**
 * A blur region's shape, as one control the way a look or a ratio is chosen: the current
 * shape drawn, opening the list of shapes with their names. Three buttons across the row said
 * the same thing and took most of it; the name beside the shape pushed the remove button onto
 * a row of its own.
 */
function BlurShapePicker({
  value,
  onChange,
}: {
  value: BlurShape
  onChange: (shape: BlurShape) => void
}) {
  const { open, setOpen, root } = usePopover()
  const fit = useFit(open)
  const now = BLUR_SHAPES.find((x) => x.id === value) ?? BLUR_SHAPES[0]
  return (
    <div className="look" ref={root}>
      <button
        type="button"
        className="look-now"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Shape: ${now.name}`}
        title={`Shape: ${now.name}`}
        onClick={() => setOpen((o) => !o)}
      >
        <em>
          <i className="blur-shape" data-shape={now.id} />
        </em>
      </button>
      {open ? (
        <div ref={fit.menu} data-side={fit.side} className="look-menu" role="menu" aria-label="Shape">
          {BLUR_SHAPES.map((x) => (
            <button
              key={x.id}
              type="button"
              role="menuitemradio"
              aria-checked={x.id === value}
              onClick={() => {
                onChange(x.id)
                setOpen(false)
              }}
            >
              <em>
                <i className="blur-shape" data-shape={x.id} />
              </em>
              <span>{x.name}</span>
              {x.id === value ? <IconCheck size={15} /> : null}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  )
}

/**
 * The captions' effect, as one control: the effect now, drawn doing it with its name, opening
 * every effect with what each does. Picking one closes the list. A list rather than a row of
 * buttons so another effect is a line in `EFFECTS`, not a redesign.
 */
function EffectPicker({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  const { open, setOpen, root } = usePopover()
  const fit = useFit(open)
  const now = EFFECTS.find((x) => x.id === value) ?? EFFECTS[0]!
  return (
    <div className="look ed2-effect" ref={root}>
      <button
        type="button"
        className="look-now"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Effect: ${now.name}`}
        title={now.hint}
        onClick={() => setOpen((o) => !o)}
      >
        <EffectDemo id={now.id} />
        <span>{now.name}</span>
      </button>
      {open ? (
        <div ref={fit.menu} data-side={fit.side} className="look-menu" role="menu" aria-label="Effect">
          {EFFECTS.map((x) => (
            <button
              key={x.id}
              type="button"
              role="menuitemradio"
              aria-checked={x.id === value}
              onClick={() => {
                onChange(x.id)
                setOpen(false)
              }}
            >
              <EffectDemo id={x.id} />
              <span>
                {x.name}
                <small>{x.hint}</small>
              </span>
              {x.id === value ? <IconCheck size={15} /> : null}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  )
}

/**
 * "+ Add language": a menu drawn like the editor's other pickers. A native select opened the
 * browser's own list, light grey on white, in the middle of a dark panel.
 */
function LanguageAdd({
  label,
  disabled,
  languages,
  onAdd,
}: {
  label: string
  disabled: boolean
  languages: LanguageOut[]
  onAdd: (code: string) => void
}) {
  const { open, setOpen, root } = usePopover()
  const fit = useFit(open)
  //: The list sits in the panel's flow, often below its fold: brought up to be seen.
  useEffect(() => {
    if (open) fit.menu.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [open, fit.menu])
  return (
    <div className="look subs-add" ref={root}>
      <button
        type="button"
        className="look-now"
        aria-haspopup="menu"
        aria-expanded={open}
        disabled={disabled}
        onClick={() => setOpen((o) => !o)}
      >
        <span>{label}</span>
      </button>
      {open && !disabled ? (
        <div ref={fit.menu} data-side={fit.side} className="look-menu" role="menu" aria-label="Add a language">
          {languages.map((l) => (
            <button
              key={l.code}
              type="button"
              role="menuitem"
              onClick={() => {
                onAdd(l.code)
                setOpen(false)
              }}
            >
              <span>{languageName(l, l.code)}</span>
            </button>
          ))}
        </div>
      ) : null}
    </div>
  )
}

function EffectDemo({ id }: { id: string }) {
  return (
    <em className="effect-demo" data-effect={id} aria-hidden="true">
      <i>Aa</i> <i>Bb</i>
    </em>
  )
}

/** A look for text on the video: its id, its name, and the CSS that draws it. */
type Look = {
  id: string
  name: string
  style: Record<string, string | number>
  /** The preset's own fill, outline, plate and shadow — what the Format rows show. */
  defaults?: StyleDefaults
}

/** A multiplier as a size number: 1× is 12, 1.5× is 18. One decimal where it falls between. */
function sizeStep(size: number): number {
  return Math.round(size * SIZE_STEPS * 10) / 10
}

/** Every whole size within the range, and the current one if it falls between them. */
function sizeOptions([min, max]: [number, number], size: number): number[] {
  const out: number[] = []
  for (let n = Math.ceil(min * SIZE_STEPS); n <= Math.floor(max * SIZE_STEPS); n++) out.push(n)
  const now = sizeStep(size)
  if (!out.includes(now)) out.push(now)
  return out.sort((a, b) => a - b)
}

/** `captions.PLATE_OPACITY` and `captions.SHADOW_BLUR`: what a colour alone starts from. */
const PLATE_OPACITY = 0.8
const SHADOW_BLUR = 0.25

/** Everything a preset or ↺ puts back to the style's own. */
const STYLE_DEFAULTS = {
  color: null,
  stroke: null,
  strokeWidth: null,
  background: null,
  backgroundOpacity: null,
  shadow: null,
  shadowBlur: null,
  ring: null,
  ringWidth: null,
  highlight: null,
} as const

/** `captions.RING_WIDTH`: a second outline's reach past the first when only its colour is set. */
const RING_WIDTH = 0.08

/**
 * `captions._ring_css`, as a React style: the custom properties the second outline's rule
 * reads. Its reach is counted from outside the first outline — the creator's, else the
 * preset's own — so the band the creator sets is the band they see.
 */
function ringStyle(
  ring: string | null,
  width: number | null,
  stroke: string | null,
  strokeWidth: number | null,
  own: StyleDefaults = {},
): Record<string, string> {
  if (!ring || !/^#[0-9a-fA-F]{6}$/.test(ring)) return {}
  const first =
    stroke === NONE
      ? 0
      : strokeWidth
        ? Math.min(0.4, Math.max(0.02, strokeWidth))
        : (own.stroke_width ?? (stroke ? STROKE_WIDTH : 0))
  const w = width ? Math.min(0.3, Math.max(0.02, width)) : RING_WIDTH
  return { '--ring-d': 'block', '--ring-c': ring, '--ring-w': `${(first + 2 * w).toFixed(3)}em` }
}

/**
 * `captions._plate_css`, as a React style. `base` is the preset's own style and `own` its
 * defaults: where the preset has a plate, only its colour changes and its shape stays — Red
 * tag's brush is redrawn in the colour, the same way the server redraws it.
 */
function plateStyle(
  hex: string | null,
  opacity: number | null,
  base: Record<string, string | number> = {},
  own: StyleDefaults = {},
): Record<string, string> {
  if (hex === NONE) return { background: 'none', border: '0' }
  if (!hex || !/^#[0-9a-fA-F]{6}$/.test(hex)) return {}
  const a = (opacity ?? own.background_opacity ?? PLATE_OPACITY).toFixed(2)
  const drawn = /url\([^)]*\)/.exec(String(base.background ?? ''))?.[0]
  if (drawn) {
    //: `captions._brush` writes its colour as this exact `fill`/`fill-opacity` pair.
    const fill = `fill%3D%22%23${hex.slice(1).toLowerCase()}%22%20fill-opacity%3D%22${a}%22`
    return {
      backgroundImage: drawn.replace(/fill%3D%22%23[0-9a-f]{6}%22%20fill-opacity%3D%22[\d.]+%22/, fill),
    }
  }
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16))
  const rgba = `rgba(${r},${g},${b},${a})`
  if (own.background) return { backgroundColor: rgba }
  return { background: rgba, padding: '.22em .45em', borderRadius: '.18em' }
}

/** `captions._stroke_css`, as a React style. `scale` shrinks it for the small "Aa" swatch. */
function strokeStyle(hex: string | null, width: number | null, scale = 1): Record<string, string> {
  if (hex === NONE) return { WebkitTextStroke: '0' }
  if (hex) {
    return {
      WebkitTextStroke: `${(width ?? STROKE_WIDTH) * scale}em ${hex}`,
      paintOrder: 'stroke fill',
    }
  }
  return width ? { WebkitTextStrokeWidth: `${width * scale}em` } : {}
}

/** `captions._shadow_css`, as a React style. */
function shadowStyle(
  hex: string | null,
  blur: number | null,
  base: Record<string, string | number> = {},
): Record<string, string> {
  if (hex === NONE) return { textShadow: 'none' }
  if (!hex) return {}
  /*
   * `captions._shadow_css`: where the preset has its own shadow or glow, it is recoloured and
   * reblurred in place — offsets, strength and any shadow after it stay — so a glow stays a
   * glow. Only a preset with none gets a drop shadow.
   */
  const own = String(base.textShadow ?? '')
  const m =
    /^\s*(-?[\d.]+(?:em|px)?)\s+(-?[\d.]+(?:em|px)?)\s+([\d.]+)(?:em|px)?\s+(#[0-9a-fA-F]{3,6}\b|rgba?\([^)]*\))/.exec(
      own,
    )
  if (m && /^#[0-9a-fA-F]{6}$/.test(hex)) {
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16))
    const alpha = m[4]!.startsWith('#') ? 1 : Number(m[4]!.match(/[\d.]+/g)?.[3] ?? 1)
    const width = (blur ?? Number(m[3])).toFixed(2)
    const rest = own.slice(m[0].length)
    return { textShadow: `${m[1]} ${m[2]} ${width}em rgba(${r},${g},${b},${alpha.toFixed(2)})${rest}` }
  }
  return { textShadow: `0 .06em ${(blur ?? SHADOW_BLUR).toFixed(2)}em ${hex}` }
}

/**
 * A slider that is sent a moment after the drag rests, as a colour is: a drag is dozens of
 * values and only the last is meant — and for captions each one redraws the preview from the
 * server's caption layout.
 */
function DraftRange({
  label,
  min,
  max,
  step,
  value,
  shown,
  onCommit,
}: {
  label: string
  min: number
  max: number
  step: number
  value: number
  shown: (v: number) => string
  onCommit: (v: number) => void
}) {
  const [draft, setDraft] = useState(value)
  useEffect(() => setDraft(value), [value])
  const timer = useRef<number | undefined>(undefined)
  useEffect(() => () => window.clearTimeout(timer.current), [])
  return (
    <>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={draft}
        aria-label={label}
        onChange={(e) => {
          const v = Number(e.target.value)
          setDraft(v)
          window.clearTimeout(timer.current)
          timer.current = window.setTimeout(() => onCommit(v), 150)
        }}
      />
      <small>{shown(draft)}</small>
    </>
  )
}

/** How a caption or text layer's words are drawn over its style. Null: the style's own. */
type Format = {
  /** The preset: one of the caption or text layer looks. */
  style: string
  /** A multiplier on the base size — the same setting as A− and A+. */
  size: number
  typeface: string
  bold: boolean
  italic: boolean
  color: string | null
  background: string | null
  backgroundOpacity: number | null
  shadow: string | null
  shadowBlur: number | null
  stroke: string | null
  strokeWidth: number | null
  /** A second outline outside the first, and how far past it; null for none. */
  ring: string | null
  ringWidth: number | null
  /** The spoken word's colour in karaoke — captions only; null keeps the style's. */
  highlight?: string | null
}

/**
 * The look, font, weight, fill and outline behind one button: presets, then the basic
 * settings, in one menu.
 *
 * Presets first, because picking one is what most people do and all most people do. Picking
 * one clears any fill or outline set over the last, so it looks the way its tile shows —
 * otherwise a custom colour left from before silently repaints every preset tried after it.
 *
 * They were six controls across the row, three of them ↺ buttons, which is a lot of row for
 * settings changed once per channel. The button shows the result instead: "Aa" in the style
 * with the creator's fill and outline on it, and a dot when anything is not the style's own.
 * Captions and text layers share it so the two are styled the same way, and the rows after
 * Stroke — background, shadow — have one place to go.
 */
function FormatPicker({
  label,
  value,
  looks,
  typefaces,
  effect,
  sizes,
  onChange,
  inline = false,
}: {
  label: string
  value: Format
  /** Every preset, each drawn as it burns in. */
  looks: Look[]
  typefaces: TypefaceOut[]
  /** How the words move — captions only; a text layer is drawn whole. */
  effect?: { value: string; onChange: (id: string) => void }
  /** The smallest and largest multiplier this kind of text allows. */
  sizes: [number, number]
  onChange: (patch: Partial<Format>) => void
  /**
   * Open in place, at the card's full width, pushing what is below down — for the narrow
   * inspector, where a floating menu sized for a wide row ran past its edge and over the next
   * card.
   */
  inline?: boolean
}) {
  const { open, setOpen, root } = usePopover()
  const fit = useFit(open)

  const preset = looks.find((x) => x.id === value.style) ?? looks[0]
  const sample = preset?.style ?? {}
  const own = Boolean(
    value.color ||
      value.stroke ||
      value.strokeWidth ||
      value.background ||
      value.backgroundOpacity != null ||
      value.shadow ||
      value.shadowBlur != null ||
      value.ring ||
      value.ringWidth ||
      value.highlight,
  )
  /*
   * What each row shows: the creator's own setting, else the preset's — so switching preset
   * moves every row, not only Fill and Stroke. The rows used to fall back to a fixed white
   * outline, black plate and black shadow whatever the preset drew, and starting a plate's
   * opacity or a glow's blur from those turned the preset's own colour black.
   */
  const base: StyleDefaults = preset?.defaults ?? {}
  const fill = value.color ?? base.color ?? '#ffffff'
  const stroke = value.stroke ?? base.stroke ?? NONE
  const background = value.background ?? base.background ?? NONE
  const shadow = value.shadow ?? base.shadow ?? NONE
  const look: Record<string, string | number> = {
    ...sample,
    ...(value.color ? { color: value.color } : {}),
    ...(value.bold ? { fontWeight: '900' } : {}),
    ...(value.italic ? { fontStyle: 'italic' } : {}),
    ...strokeStyle(value.stroke, value.strokeWidth, 0.6),
    ...plateStyle(value.background, value.backgroundOpacity, sample, base),
    ...shadowStyle(value.shadow, value.shadowBlur, sample),
    ...ringStyle(value.ring, value.ringWidth, value.stroke, value.strokeWidth, base),
  }

  return (
    <div className={inline ? 'look fmt fmt-inline' : 'look fmt'} ref={root}>
      <button
        type="button"
        className="look-now"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={label}
        title={label}
        onClick={() => setOpen((o) => !o)}
      >
        {/* `data-t`: the copy a second outline is drawn from, as on the video. */}
        <em style={look} data-t="Aa">
          Aa
        </em>
        <span>{preset?.name ?? 'Format'}</span>
        {inline ? <small>{open ? 'Done' : 'Change'}</small> : null}
        {own || value.bold || value.italic ? <i className="fmt-dot" aria-hidden /> : null}
      </button>
      {open ? (
        <div
          ref={inline ? undefined : fit.menu}
          data-side={fit.side}
          className="look-menu fmt-menu"
          role="dialog"
          aria-label={label}
        >
          <b className="fmt-title">Presets</b>
          <div className="fmt-presets" role="radiogroup" aria-label="Presets">
            {looks.map((x) => (
              <button
                key={x.id}
                type="button"
                role="radio"
                aria-checked={x.id === value.style}
                title={x.name}
                onClick={() =>
                  onChange({ style: x.id, ...STYLE_DEFAULTS })
                }
              >
                <em style={x.style}>Aa</em>
                <span>{x.name}</span>
              </button>
            ))}
          </div>

          {effect ? (
            <>
              <b className="fmt-title fmt-rule">Effect</b>
              <div className="fmt-presets fmt-effects" role="radiogroup" aria-label="Effect">
                {EFFECTS.map((x) => (
                  <button
                    key={x.id}
                    type="button"
                    role="radio"
                    aria-checked={x.id === effect.value}
                    title={x.hint}
                    onClick={() => effect.onChange(x.id)}
                  >
                    <EffectDemo id={x.id} />
                    <span>{x.name}</span>
                  </button>
                ))}
              </div>
            </>
          ) : null}

          <b className="fmt-title fmt-rule">Basic</b>
          <label className="fmt-row">
            <span>Font</span>
            <select
              className="ed-layer-font"
              value={value.typeface}
              onChange={(e) => onChange({ typeface: e.target.value })}
            >
              {(typefaces.length ? typefaces : [{ id: 'sans', name: 'Sans' }]).map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          </label>
          <div className="fmt-row">
            <span>Format</span>
            {/*
             * Size as a number: 12 is the base size (1×), each step a twelfth. The
             * same setting as A− and A+ on the row, so the two always agree; a size those left
             * between steps is listed as it is rather than snapped.
             */}
            <select
              className="ed-layer-font fmt-size"
              aria-label="Size"
              title="Size"
              value={sizeStep(value.size)}
              onChange={(e) => onChange({ size: Number(e.target.value) / SIZE_STEPS })}
            >
              {sizeOptions(sizes, value.size).map((n) => (
                <option key={n} value={n}>
                  {n % 1 ? n.toFixed(1) : n}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="fmt-bold"
              aria-pressed={value.bold}
              title="Bold"
              onClick={() => onChange({ bold: !value.bold })}
            >
              <b>B</b>
            </button>
            {/*
             * Slanted by the browser where the face has no italic of its own — which is every
             * Burmese and Thai face here. Drawn the same way in the export, which is Chromium.
             */}
            <button
              type="button"
              className="fmt-bold"
              aria-pressed={value.italic}
              title="Italic"
              onClick={() => onChange({ italic: !value.italic })}
            >
              <i>I</i>
            </button>
          </div>

          <div className="fmt-head">
            <b>Style</b>
            <button
              type="button"
              title="The style's own fill, outlines, background, shadow and spoken word"
              aria-label="Reset to the style's own fill, outlines, background, shadow and spoken word"
              disabled={!own}
              onClick={() => onChange(STYLE_DEFAULTS)}
            >
              ↺
            </button>
          </div>
          <div className="fmt-row">
            <span>Fill</span>
            <ColorPick label="Fill colour" align="left" value={fill} onChange={(color) => onChange({ color })} />
          </div>
          <div className="fmt-row">
            <span>Stroke</span>
            <ColorPick
              label="Outline colour"
              align="left"
              none
              value={stroke}
              onChange={(stroke) => onChange({ stroke })}
            />
            <DraftRange
              label="Outline thickness"
              min={0.02}
              max={0.4}
              step={0.005}
              //: Starts where the preset's own outline is — Violet halo's is .3 — so the first
              //: touch adjusts it rather than snapping it down to the usual .055.
              value={value.strokeWidth ?? base.stroke_width ?? STROKE_WIDTH}
              shown={(w) => w.toFixed(3)}
              //: A thickness alone does nothing where there is no outline: start one in white.
              onCommit={(strokeWidth) =>
                onChange({ strokeWidth, ...(stroke === NONE ? { stroke: '#ffffff' } : {}) })
              }
            />
          </div>
          {/*
           * A second outline outside the first — the fansub look of a thin colour inside a
           * thick white. "None" removes it; its thickness alone starts one in white.
           */}
          <div className="fmt-row">
            <span>Outline 2</span>
            <ColorPick
              label="Second outline colour"
              align="left"
              none
              value={value.ring ?? NONE}
              onChange={(ring) => onChange({ ring: ring === NONE ? null : ring })}
            />
            <DraftRange
              label="Second outline thickness"
              min={0.02}
              max={0.3}
              step={0.005}
              value={value.ringWidth ?? RING_WIDTH}
              shown={(w) => w.toFixed(3)}
              onCommit={(ringWidth) =>
                onChange({ ringWidth, ...(value.ring ? {} : { ring: '#ffffff' }) })
              }
            />
          </div>
          {/* The word being said, in karaoke — captions only, and only while words light up. */}
          {effect?.value === 'karaoke' ? (
            <div className="fmt-row">
              <span>Spoken word</span>
              <ColorPick
                label="Spoken word colour"
                align="left"
                value={value.highlight ?? base.highlight ?? fill}
                onChange={(highlight) => onChange({ highlight })}
              />
            </div>
          ) : null}
          {/* A plate behind the words, see-through by the slider. */}
          <div className="fmt-row">
            <span>Background</span>
            <ColorPick
              label="Background colour"
              align="left"
              none
              value={background}
              onChange={(background) => onChange({ background })}
            />
            <DraftRange
              label="Background opacity"
              min={0}
              max={1}
              step={0.05}
              value={value.backgroundOpacity ?? base.background_opacity ?? PLATE_OPACITY}
              shown={(a) => `${Math.round(a * 100)}%`}
              onCommit={(backgroundOpacity) =>
                onChange({
                  backgroundOpacity,
                  // Opacity needs a colour to apply to: the preset's plate, else black.
                  background: background === NONE ? '#000000' : background,
                })
              }
            />
          </div>
          <div className="fmt-row">
            <span>Shadow</span>
            <ColorPick
              label="Shadow colour"
              align="left"
              none
              value={shadow}
              onChange={(shadow) => onChange({ shadow })}
            />
            <DraftRange
              label="Shadow blur"
              min={0}
              max={1}
              step={0.05}
              value={value.shadowBlur ?? base.shadow_blur ?? SHADOW_BLUR}
              shown={(b) => b.toFixed(2)}
              onCommit={(shadowBlur) =>
                onChange({
                  shadowBlur,
                  // Blur needs a colour: the preset's glow or shadow, else black.
                  shadow: shadow === NONE ? '#000000' : shadow,
                })
              }
            />
          </div>
        </div>
      ) : null}
    </div>
  )
}

/** Burnt-in languages, at most: past three the stack covers more picture than it explains. */
const MAX_TRACKS = 3

/** A language as a person reads it: its own name, and the English one where they differ. */
function languageName(l: LanguageOut | undefined, code: string): string {
  if (!l) return code.toUpperCase()
  //: The name, and the English one only where it says something new — not "English · English".
  return l.name === l.english ? l.name : `${l.name} · ${l.english}`
}

/**
 * Every language burnt onto the video, in order, as one menu.
 *
 * The first is the main caption, drawn large; the others stack under it, smaller. ↑ and ↓
 * change which is main. The main one cannot be removed, only moved — put another language
 * first, and the old main is an ordinary track that can go. The server holds the same rule.
 *
 * Each change sends the whole list (`PUT /projects/{id}/tracks`): the remove-then-add this
 * replaced raced, and switching languages twice left three on the video.
 */
function SubtitlesPicker({
  inline = false,
  tracks,
  languages,
  busy,
  problem,
  onChange,
  original,
}: {
  /** Drawn in place, as a card's contents, rather than behind a button. */
  inline?: boolean
  tracks: string[]
  languages: LanguageOut[]
  busy: boolean
  problem: string | null
  onChange: (languages: string[]) => void
  /**
   * The language the video was spoken in, shown under each line for checking — on a
   * translation only. Off by default would halve the lines that fit on screen; it earns its
   * place when checking a translation you cannot read back. A whole-file switch: *which*
   * language each line shows in is decided on the line itself (the tag in `Row`).
   */
  original: { code: string; on: boolean; onToggle: () => void } | null
}) {
  const { open, setOpen, root } = usePopover()
  const fit = useFit(open)
  const byCode = (code: string) => languages.find((l) => l.code === code)
  const move = (i: number, by: -1 | 1) => {
    const next = [...tracks]
    const [it] = next.splice(i, 1)
    next.splice(i + by, 0, it!)
    onChange(next)
  }
  const addable = languages.filter((l) => !tracks.includes(l.code))

  return (
    <div className={inline ? 'subs ed2-subs' : 'look subs'} ref={root}>
      {inline ? null : (
        <button
          type="button"
          className="look-now"
          aria-haspopup="dialog"
          aria-expanded={open}
          title="Subtitles on the video"
          onClick={() => setOpen((o) => !o)}
        >
          <span>{busy ? 'Translating…' : tracks.map((c) => c.toUpperCase()).join(' + ')}</span>
        </button>
      )}
      {open || inline ? (
        <div
          ref={inline ? undefined : fit.menu}
          data-side={inline ? undefined : fit.side}
          className={inline ? 'subs-menu' : 'look-menu subs-menu'}
          role={inline ? 'group' : 'dialog'}
          aria-label="Subtitles on the video"
        >
          {inline ? null : <b className="fmt-title">Subtitles on the video</b>}
          <ol className="subs-list">
            {tracks.map((code, i) => (
              <li key={code} data-main={i === 0}>
                <span className="subs-n">{i + 1}</span>
                <span className="subs-name" lang={code}>
                  {languageName(byCode(code), code)}
                </span>
                {i === 0 ? <small>main</small> : null}
                <span className="subs-acts">
                  <button
                    type="button"
                    disabled={busy || i === 0}
                    aria-label={`Move ${code} up`}
                    title={i === 1 ? 'Make this the main caption' : 'Move up'}
                    onClick={() => move(i, -1)}
                  >
                    ↑
                  </button>
                  <button
                    type="button"
                    disabled={busy || i === tracks.length - 1}
                    aria-label={`Move ${code} down`}
                    title="Move down"
                    onClick={() => move(i, 1)}
                  >
                    ↓
                  </button>
                  <button
                    type="button"
                    disabled={busy || i === 0}
                    aria-label={`Remove ${code}`}
                    title={
                      i === 0
                        ? "The main caption can't be removed — move another language first"
                        : 'Remove'
                    }
                    onClick={() => onChange(tracks.filter((c) => c !== code))}
                  >
                    ×
                  </button>
                </span>
              </li>
            ))}
          </ol>
          <LanguageAdd
            label={tracks.length >= MAX_TRACKS ? `${MAX_TRACKS} languages at most` : '+ Add language'}
            disabled={busy || tracks.length >= MAX_TRACKS || addable.length === 0}
            languages={addable}
            onAdd={(code) => onChange([...tracks, code])}
          />
          {busy ? <small className="subs-note">Translating the captions…</small> : null}
          {problem ? <small className="subs-note subs-problem">{problem}</small> : null}
          {original ? (
            <div className="subs-original">
              <span>
                Show original
                <small>
                  {languageName(byCode(original.code), original.code)} under each line, for
                  checking. Never burnt in.
                </small>
              </span>
              <button
                type="button"
                role="switch"
                className="subs-switch"
                aria-checked={original.on}
                aria-label="Show original under each line"
                onClick={original.onToggle}
              >
                <i />
              </button>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}

/**
 * The Background panel's controls, as the editor had them before its redesign: two choices that
 * do not touch each other — Fit or Fill sets the zoom; Blur or Colour sets what fills around a
 * fitted picture — then the colour and the zoom itself.
 */
type FramingControls = {
  /** The whole picture shows (zoom 1). */
  fit: boolean
  /** The picture just covers the frame. Between fit and fill, neither is lit. */
  fill: boolean
  /** Nothing shows around the picture — filled or zoomed past it — so the background is moot. */
  covered: boolean
  background: 'blur' | 'color'
  colour: string
  /** How blurred the backdrop is, 0–100. */
  blur: number
  zoom: number
  onFit: () => void
  onFill: () => void
  onBackground: (background: 'blur' | 'color') => void
  onColour: (colour: string) => void
  onBlur: (blur: number) => void
  onZoom: (zoom: number) => void
}

/** The small glyph under a ratio, for the shapes known by where they are posted. */
const SHAPE_MARK: Record<string, (p: { size?: number }) => React.ReactNode> = {
  '9:16': MarkTikTok,
  '1:1': MarkInstagram,
  '16:9': MarkYouTube,
}

/**
 * The export's shape, as CapCut draws its ratio button: a small tile with the shape outlined,
 * the ratio under it — "Original" over a dashed outline while it is the footage's own — and, for a
 * shape known by where it is posted, that platform's glyph. Small, so it fits the corner beside
 * the picture it floats over; it opens every shape with where each is posted. How the picture
 * sits in the shape, and what fills around it, is the Background panel's.
 */
function ShapePicker({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  const { open, setOpen, root } = usePopover()
  const fit = useFit(open)
  const now = shapeOf(value)
  const original = now.ratio === null
  const Mark = SHAPE_MARK[value]
  return (
    <div className="ed2-shape" ref={root}>
      <button
        type="button"
        className="ed2-ratio"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Shape: ${original ? 'original' : value}`}
        title={original ? 'Shape: as it was filmed' : `Shape: ${value} — ${now.where}`}
        onClick={() => setOpen((o) => !o)}
      >
        {/* The outline sized from the shape's own drawing, so it is the same in every tile. */}
        <i
          className="ratio-icon"
          data-original={original || undefined}
          style={original ? { width: 14, height: 14 } : { width: now.w * 0.55, height: now.h * 0.55 }}
        />
        <span>{original ? 'Original' : value}</span>
        {Mark ? <Mark size={11} /> : null}
      </button>
      {open ? (
        <div ref={fit.menu} data-side={fit.side} className="ed2-shape-menu" role="menu" aria-label="Shape">
          {SHAPES.map((x) => (
            <button
              key={x.id}
              type="button"
              role="menuitemradio"
              aria-checked={x.id === value}
              onClick={() => {
                onChange(x.id)
                setOpen(false)
              }}
            >
              <i className="ratio-icon" data-original={x.ratio === null || undefined} style={{ width: x.w * 0.6, height: x.h * 0.6 }} />
              <b>{x.ratio === null ? 'Original' : x.name}</b>
              <small>{x.where}</small>
            </button>
          ))}
        </div>
      ) : null}
    </div>
  )
}

/**
 * What surrounds the picture in the shape being exported, and how the picture sits in it:
 * covering the frame, or the whole picture over blurred footage or a colour. Saved per shape,
 * so it says which shape it is for. In the original shape — or any shape the picture already
 * is — the picture is its own frame, so there is nothing around it to set.
 */
function BackgroundPanel({
  shape,
  framing,
  exact,
}: {
  shape: string
  framing: FramingControls | null
  /** The picture is already this shape. */
  exact: boolean
}) {
  const own = shapeOf(shape)
  if (!framing) {
    return (
      <section className="ed2-shape-fit" aria-label="Background">
        <small className="ed2-shape-note">The background goes around the picture, so it needs a picture first.</small>
      </section>
    )
  }
  //: In its original shape — or one it already is — the picture fills the frame at zoom 1:
  //: nothing shows around it, but it can still be zoomed in, moved and cropped.
  const ownFrame = own.ratio === null || exact
  return (
    <section className="ed2-shape-fit" aria-label="Background">
      <small className="ed2-shape-note">
        For <b>{own.ratio === null ? 'Original' : own.name}</b> · {own.ratio === null ? 'as it was filmed' : own.where}
      </small>
      {/*
       * Zoom, with its two marks: Fit shows the whole picture with a background around it,
       * Fill covers the frame. Between them, neither is lit.
       */}
      <div className="ed2-bg-part">
        <b className="ed2-bg-head">Zoom</b>
        <div className="ed2-seg" role="radiogroup" aria-label="How the picture sits">
          <button
            type="button"
            role="radio"
            aria-checked={framing.fit}
            title="The whole picture, with a background around it"
            onClick={framing.onFit}
          >
            Fit
          </button>
          <button
            type="button"
            role="radio"
            aria-checked={framing.fill}
            title="Cover the frame — the edges are cropped"
            onClick={framing.onFill}
          >
            Fill
          </button>
        </div>
        <div className="ed2-shape-row">
          <input
            type="range"
            min={1}
            max={MAX_ZOOM}
            step={0.05}
            value={framing.zoom}
            aria-label="Zoom the picture"
            onChange={(e) => framing.onZoom(Number(e.target.value))}
          />
          <small className="ed2-bg-num">{framing.zoom.toFixed(1)}×</small>
        </div>
        <small className="ed2-shape-note">Drag the picture to move it; scroll over it to zoom.</small>
      </div>
      {/*
       * What fills around a fitted picture, as two tabs: blurred footage, as blurred as chosen,
       * or a colour — black unless another is picked. The tab open is the background used, and
       * choosing one leaves the zoom alone. Nothing to choose while the picture covers the
       * frame.
       */}
      <div className="ed2-bg-part" data-off={framing.covered || undefined}>
        <b className="ed2-bg-head">Background</b>
        <div className="ed2-seg ed2-bg-tabs" role="tablist" aria-label="Background">
          {(
            [
              ['blur', 'Blur'],
              ['color', 'Colour'],
            ] as const
          ).map(([id, name]) => (
            <button
              key={id}
              type="button"
              role="tab"
              id={`bg-tab-${id}`}
              aria-selected={framing.background === id}
              aria-controls="bg-tab-panel"
              disabled={framing.covered}
              onClick={() => framing.onBackground(id)}
            >
              {name}
            </button>
          ))}
        </div>
        <div
          className="ed2-shape-row"
          role="tabpanel"
          id="bg-tab-panel"
          aria-labelledby={`bg-tab-${framing.background}`}
        >
          {framing.background === 'blur' ? (
            <>
              <small>Amount</small>
              <input
                type="range"
                min={0}
                max={100}
                step={1}
                value={framing.blur}
                disabled={framing.covered}
                aria-label="How blurred the background is"
                onChange={(e) => framing.onBlur(Number(e.target.value))}
              />
              <small className="ed2-bg-num">{Math.round(framing.blur)}</small>
            </>
          ) : (
            <>
              <small>Colour</small>
              <ColorPick
                label="Background colour"
                align="left"
                disabled={framing.covered}
                value={framing.colour}
                onChange={framing.onColour}
              />
              <small className="ed2-bg-num">{framing.colour.toUpperCase()}</small>
            </>
          )}
        </div>
        {framing.covered ? (
          <small className="ed2-shape-note">
            {ownFrame
              ? 'The video is this shape already, so nothing shows around it. A background shows in a shape it is not — TikTok, Instagram or YouTube.'
              : 'The picture covers the frame, so nothing shows around it.'}
          </small>
        ) : null}
      </div>
    </section>
  )
}

/**
 * "Always translate it as…": the selected words' spelling in the language they are translated
 * into, kept for this video and every later one. A button until it is asked for.
 */
function NameAs({
  language,
  onSave,
  open = false,
}: {
  language: string
  onSave: (spelled: string) => void
  /** Start with the box open and focused — when "Translate as…" was the tap that got here. */
  open?: boolean
}) {
  const [draft, setDraft] = useState<string | null>(open ? '' : null)
  if (draft === null) {
    return (
      <button type="button" className="btn sm" onClick={() => setDraft('')}>
        Always translate it as…
      </button>
    )
  }
  return (
    <form
      className="ed2-name"
      onSubmit={(e) => {
        e.preventDefault()
        if (draft.trim()) onSave(draft.trim())
      }}
    >
      <input
        autoFocus
        value={draft}
        placeholder={`In ${language}`}
        aria-label={`The spelling in ${language}`}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Escape') setDraft(null)
        }}
      />
      <button type="submit" className="btn sm" disabled={!draft.trim()}>
        Save
      </button>
    </form>
  )
}

/**
 * Export size in pixels, for before the caption layout has arrived. Mirrors
 * `ffmpeg.size_for`: 1080 on the short side. "Original" waits for the layout, which knows
 * the footage's size; until then it is drawn wide.
 */
function exportPx(id: string): [number, number] {
  const r = shapeOf(id).ratio ?? 16 / 9
  return r >= 1 ? [Math.round(1080 * r), 1080] : [1080, Math.round(1080 / r)]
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
    //: The observer's own size, not `clientWidth` — see `BlurArea`.
    setK(frame.clientWidth / width)
    const watch = new ResizeObserver(([entry]) => {
      if (entry) setK(entry.contentRect.width / width)
    })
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
 * How wide the caption's lines may run, as a slider: moved freely and saved once let go — the
 * channel saves each change, and a save per pixel of a drag would queue dozens.
 */
function CaptionWidth({ value, onCommit }: { value: number; onCommit: (width: number) => void }) {
  const [draft, setDraft] = useState<number | null>(null)
  useEffect(() => setDraft(null), [value])
  const shown = draft ?? value
  const commit = () => {
    if (draft != null && Math.abs(draft - value) > 0.004) onCommit(draft)
  }
  return (
    <span className="ed-size ed-cap-width">
      <input
        type="range"
        min={BOX_MIN}
        max={BOX_MAX}
        step={0.01}
        value={shown}
        aria-label="How wide the caption may run before it wraps"
        onChange={(e) => setDraft(Number(e.target.value))}
        onPointerUp={commit}
        onKeyUp={commit}
        onBlur={commit}
      />
      <small className="ed-layer-size">{Math.round(shown * 100)}%</small>
    </span>
  )
}

/** The narrowest and widest a caption box may be, as shares of the frame's width. */
const BOX_MIN = 0.3
const BOX_MAX = 0.96

/**
 * A caption box's left and right padding on a page `width` wide — `captions._sides` on the
 * server, so the preview's box is the export's: moved back inside the frame where it would
 * cross an edge.
 */
function boxSides(width: number, box: number, x: number): [number, number] {
  const w = Math.min(BOX_MAX, Math.max(BOX_MIN, box))
  const cx = Math.min(1, Math.max(0, x))
  const left = Math.min(1 - w, Math.max(0, cx - w / 2))
  return [Math.round(width * left), Math.round(width * (1 - w - left))]
}

/**
 * A line's units in the boxes the renderer puts them in (`captions.caption_html`): a script
 * written in runs has its units grouped between the writer's spaces and the line's breaks,
 * so a line breaks at a space; a script with a joiner has every unit on its own.
 */
function phrases(
  count: number,
  joiner: string,
  line: { breaks: Record<number, number>; spaces?: number[] } | undefined,
): number[][] {
  const out: number[][] = []
  for (let j = 0; j < count; j++) {
    const starts = j === 0 || joiner || line?.breaks[j] || line?.spaces?.includes(j)
    if (starts) out.push([j])
    else out[out.length - 1]!.push(j)
  }
  return out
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
  onPlace,
  box,
  scale,
  onScale,
  hint,
  chosen,
  onPick,
}: {
  layout: CaptionLayoutOut
  cue: Cue | null
  at: number
  karaoke: boolean
  bottom: number
  /** Moved: up and sideways together, as one save — each is saved with the other's spot. */
  onPlace: (v: { bottom?: number; x?: number }) => void
  /** How wide the caption runs before it wraps, and where its middle sits: frame shares. */
  box: { width: number; x: number }
  scale: number
  onScale: (v: number) => void
  hint: boolean
  /** Chosen, as a blur or a text box is: its outline and handles stay out, not only on hover. */
  chosen?: boolean
  /** Pressed anywhere on it, handles included: choose it and open its settings. */
  onPick?: () => void
}) {
  /*
   * Where the box is while a handle is held — drawn by React from state, a frame at a time.
   *
   * It used to be written to the page's style directly, but the editor re-renders this every
   * frame while the video plays (and once as a drag starts), and each render put the saved
   * padding back: the box flickered between where the hand was and where it had been. Now
   * every frame of a drag is the render, so there is only ever one place it can be.
   */
  type Box = { b: number; w: number; x: number; f: number }
  const [live, setLive] = useState<(Box & { snapped?: boolean; moving?: boolean }) | null>(null)
  //: Where it was let go, shown until the saved value arrives — otherwise it jumps back to the
  //: old place for the length of the save.
  const [held, setHeld] = useState<number | null>(null)
  const [heldBox, setHeldBox] = useState<{ width: number; x: number } | null>(null)
  //: A size set by a corner, drawn as a stretch until the layout at that size arrives.
  const [stretch, setStretch] = useState<number | null>(null)
  useEffect(() => setHeld(null), [bottom])
  useEffect(() => setHeldBox(null), [box.width, box.x])
  useEffect(() => setStretch(null), [layout.css])
  const rest: Box = {
    b: held ?? bottom,
    w: (heldBox ?? box).width,
    x: (heldBox ?? box).x,
    f: stretch ?? 1,
  }
  //: A move is drawn as a shift from where it rests — cheap, the text is not laid out again —
  //: and a resize as new padding, because the lines have to rewrap as the side moves.
  const sized = live && !live.moving ? live : rest
  const [padLeft, padRight] = boxSides(layout.width, sized.w, sized.x)
  const [restLeft] = boxSides(layout.width, rest.w, rest.x)
  const [liveLeft] = live?.moving ? boxSides(layout.width, live.w, live.x) : [restLeft]
  const shift = live?.moving
    ? `translate(${liveLeft - restLeft}px, ${Math.round((rest.b - live.b) * layout.height)}px)`
    : undefined
  const dragging = live != null
  const line = cue ? layout.lines[cue.sceneId] : undefined
  const units = line && line.units.length ? line.units : cue ? [cue.text] : []
  //: The unit lit now: the last one whose start has passed, as a share of the line.
  const share = cue ? (at - cue.startMs) / Math.max(1, cue.endMs - cue.startMs) : 0
  const lit = karaoke && line?.at.length ? line.at.filter((a) => a <= share + 1e-6).length - 1 : -1

  /**
   * Follow the pointer until it lets go. `step` turns the distance moved — as shares of the
   * frame, since the page is drawn at export size and shown scaled down — into where the box
   * is, drawn once a frame; `done` gets where it ended.
   */
  const follow = (
    e: React.PointerEvent<HTMLElement>,
    step: (dx: number, dy: number) => Box & { snapped?: boolean; moving?: boolean },
    done: (end: Box) => void,
  ) => {
    const page = e.currentTarget.closest('.ed-export')
    if (!page || e.button !== 0) return
    e.stopPropagation()
    e.preventDefault()
    const el = e.currentTarget
    el.setPointerCapture(e.pointerId)
    const rect = page.getBoundingClientRect()
    const from = { x: e.clientX, y: e.clientY }
    let frame = 0
    let last = { dx: 0, dy: 0 }
    setLive(step(0, 0))
    el.onpointermove = (m) => {
      last = { dx: (m.clientX - from.x) / rect.width, dy: (m.clientY - from.y) / rect.height }
      if (frame) return
      frame = requestAnimationFrame(() => {
        frame = 0
        setLive(step(last.dx, last.dy))
      })
    }
    el.onpointerup = el.onpointercancel = () => {
      el.onpointermove = null
      el.onpointerup = el.onpointercancel = null
      cancelAnimationFrame(frame)
      //: Let go and settled in one render: the held place replaces the live one in the same
      //: frame, so nothing jumps between them.
      done(step(last.dx, last.dy))
      setLive(null)
    }
  }

  //: The box itself: up and down sets the height, sideways where its middle sits — snapping
  //: to the centre, where most captions belong.
  const move = (e: React.PointerEvent<HTMLDivElement>) => {
    const w = rest.w
    const x0 = Math.min(1 - w / 2, Math.max(w / 2, rest.x))
    follow(
      e,
      (dx, dy) => {
        let x = Math.min(1 - w / 2, Math.max(w / 2, x0 + dx))
        const snapped = Math.abs(x - 0.5) < 0.012
        if (snapped) x = 0.5
        return { ...rest, b: clamp(rest.b - dy, 0.02, 0.85), x, moving: true, snapped }
      },
      (end) => {
        const up = Math.abs(end.b - rest.b) > 0.001
        const across = Math.abs(end.x - x0) > 0.001
        if (up) setHeld(end.b)
        if (across) setHeldBox({ width: w, x: end.x })
        if (up || across) onPlace({ ...(up ? { bottom: end.b } : {}), ...(across ? { x: end.x } : {}) })
      },
    )
  }

  //: The words themselves — what the outline and the corners sit on, as a text box's do.
  const capRef = useRef<HTMLDivElement>(null)
  //: How tall the caption on screen is drawn, at export size: a cover behind it reaches over
  //: it, as the export's does over its tallest caption (`captions.cover_box`).
  const [capTall, setCapTall] = useState(0)
  useLayoutEffect(() => {
    setCapTall(capRef.current?.parentElement?.offsetHeight ?? 0)
  })

  //: A corner: the words grow or shrink with it, as a text box's corner does — measured from
  //: the words' own width, so the corner stays under the hand.
  const grow = (outward: 1 | -1) => (e: React.PointerEvent<HTMLSpanElement>) => {
    const page = e.currentTarget.closest('.ed-export')
    const words = capRef.current
    const wide =
      page && words
        ? words.getBoundingClientRect().width / page.getBoundingClientRect().width / (rest.f || 1)
        : rest.w
    follow(
      e,
      (dx) => {
        const want = scale * ((wide + 2 * outward * dx) / wide)
        const next = Math.round(clamp(want, SIZE_MIN, SIZE_MAX) * 20) / 20
        return { ...rest, f: next / scale }
      },
      (end) => {
        const next = Math.round(scale * end.f * 20) / 20
        if (Math.abs(next - scale) > 0.01) {
          setStretch(end.f)
          onScale(next)
        }
      },
    )
  }

  return (
    <>
      <style>{layout.css}</style>
      <div
        className="cappage"
        style={
          {
            paddingBottom: `${Math.round(layout.height * rest.b)}px`,
            paddingLeft: `${padLeft}px`,
            paddingRight: `${padRight}px`,
            //: Handle and guide sizes, as a share of the frame: drawn at export size.
            '--cap-h': `${Math.round(layout.width * 0.045)}px`,
          } as React.CSSProperties
        }
      >
        {/* The frame's middle, shown while a moved caption is snapped to it. */}
        {live?.snapped ? <i className="ed-cap-guide" aria-hidden="true" /> : null}
        {/*
         * The blur hiding the footage's own subtitles, where the export puts it
         * (`captions.cover_box`): the caption box's width, a line tall or the caption's
         * height if more, moved with it.
         */}
        {layout.cover && cue ? (
          <i
            className="ed-cap-cover"
            aria-hidden="true"
            style={{
              left: `${padLeft}px`,
              right: `${padRight}px`,
              bottom: `${Math.round(layout.height * rest.b - layout.cover.below)}px`,
              height: `${Math.round(Math.max(layout.cover.height, capTall + 2 * layout.cover.below))}px`,
              //: A "rounded" blur region's corner (`ffmpeg.blur_chain`): a quarter of its short
              //: side, which here is always the height.
              borderRadius: `${Math.round(Math.max(layout.cover.height, capTall + 2 * layout.cover.below) * 0.25)}px`,
              backdropFilter: `blur(${layout.cover.blur.toFixed(1)}px)`,
              WebkitBackdropFilter: `blur(${layout.cover.blur.toFixed(1)}px)`,
              ...(shift ? { transform: shift } : {}),
            }}
          />
        ) : null}
        <div
          className={`stack ed-cap-grab${lit < 0 ? ' still' : ''}`}
          data-dragging={dragging || undefined}
          data-chosen={chosen || undefined}
          //: In the capture phase, so a press on a handle chooses it too before the handle
          //: takes the drag.
          onPointerDownCapture={(e) => {
            if (e.button === 0) onPick?.()
          }}
          style={
            {
              ...((live ?? rest).f !== 1 ? { '--cap-stretch': (live ?? rest).f } : {}),
              ...(shift ? { transform: shift } : {}),
            } as React.CSSProperties
          }
          onPointerDown={move}
          role="slider"
          aria-label="Caption position"
          aria-valuemin={2}
          aria-valuemax={85}
          aria-valuenow={Math.round(rest.b * 100)}
          tabIndex={0}
          onKeyDown={(e) => {
            if (e.key === 'ArrowUp') onPlace({ bottom: Math.min(0.85, bottom + 0.01) })
            else if (e.key === 'ArrowDown') onPlace({ bottom: Math.max(0.02, bottom - 0.01) })
            else if (e.key === 'ArrowLeft') onPlace({ x: Math.max(0, box.x - 0.01) })
            else if (e.key === 'ArrowRight') onPlace({ x: Math.min(1, box.x + 0.01) })
            else return
            e.preventDefault()
          }}
        >
          {cue ? (
            <>
              <div className="cap" ref={capRef}>
                {/*
                 * Its corners, as a text box's: on the words themselves, a corner drag sizes
                 * them. How wide the lines may run is the Captions panel's Width. Drawn at
                 * export size, so sized from the frame to stay grabbable.
                 */}
                {(['tl', 'tr', 'bl', 'br'] as const).map((h) => (
                  <span
                    key={h}
                    className="ed-cap-h"
                    data-h={h}
                    aria-hidden="true"
                    onPointerDown={grow(h.endsWith('r') ? 1 : -1)}
                  />
                ))}
                {/*
                 * The line three times, as `captions.caption_html` writes it: a copy that draws
                 * the second outline when there is one, a copy that draws the style's own
                 * outline, and the words' fill on top.
                 */}
                {['ln ring', 'ln edge', 'ln'].map((cls) => (
                  <div key={cls} className={cls} aria-hidden={cls !== 'ln' || undefined}>
                    {/*
                     * Fragments, not wrappers: the space between two units has to be a plain
                     * text node between their boxes, as the renderer writes it. Inside a
                     * `display: contents` wrapper, against the box that follows, Chromium laid
                     * it out at no width — so every space in a caption was there and invisible.
                     */}
                    {phrases(units.length, layout.joiner, line).map((run) => (
                      <Fragment key={run[0]}>
                        {line?.breaks[run[0]!]
                          ? Array.from({ length: line.breaks[run[0]!]! }, (_, n) => <br key={n} />)
                          : run[0]
                            ? //: As the renderer joins them: the script's own joiner, or the
                              //: space the writer put between two phrases of a running script.
                              layout.joiner || (line?.spaces?.includes(run[0]!) ? ' ' : '')
                            : ''}
                        {/*
                         * A phrase of a running script in one box, as `caption_html` writes
                         * it: a line breaks at the writer's space, never inside a word.
                         */}
                        {!layout.joiner && units.length > 1 ? (
                          <span className="run">
                            {run.map((j) => (
                              <span key={j} className={j === lit ? 'w on' : 'w'}>
                                {units[j]}
                              </span>
                            ))}
                          </span>
                        ) : (
                          <span className={run[0] === lit ? 'w on' : 'w'}>{units[run[0]!]}</span>
                        )}
                      </Fragment>
                    ))}
                  </div>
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
export function cssObject(css: string): Record<string, string> {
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
  shift,
  defaults,
  chosen,
  onPick,
  onMove,
  onSize,
  short,
}: {
  layer: TextLayerIn
  spot: { x: number; y: number }
  /** The export frame's short edge, in its pixels — what the renderer sizes text from. */
  short: number
  css: string
  family: string | undefined
  leading: number | undefined
  /** Em the words move down to sit in the middle of the plate — the pack's `ink_shift`. */
  shift: number
  /** The preset's own plate, so a new background colour keeps its shape. */
  defaults: StyleDefaults | undefined
  chosen: boolean
  onPick: () => void
  onMove: (spot: { x: number; y: number }) => void
  /** A corner let go: the text's new size, the multiplier A− and A+ step. */
  onSize: (size: number) => void
}) {
  const [dragging, setDragging] = useState(false)
  const self = useRef<HTMLDivElement>(null)
  //: The size while a corner is held, and after it is let go until the saved one arrives.
  const [sizing, setSizing] = useState<number | null>(null)
  useEffect(() => setSizing(null), [layer.size])
  const size = sizing ?? layer.size ?? 1

  /**
   * A corner, as a blur's are: drag it out to grow the text, in to shrink it. The text is
   * placed by its middle, so both sides move — the width changes by twice the hand's travel —
   * and the words scale rather than re-wrap, which is what a size is in the export.
   */
  const grow = (corner: 'nw' | 'ne' | 'sw' | 'se') => (e: React.PointerEvent<HTMLElement>) => {
    const el = self.current
    if (!el || e.button !== 0) return
    e.stopPropagation()
    onPick()
    const handle = e.currentTarget
    handle.setPointerCapture(e.pointerId)
    const from = { x: e.clientX, w: el.getBoundingClientRect().width, size: layer.size ?? 1 }
    const outward = corner === 'ne' || corner === 'se' ? 1 : -1
    let last = from.size
    let raf = 0
    setDragging(true)
    handle.onpointermove = (m) => {
      const f = (from.w + 2 * outward * (m.clientX - from.x)) / from.w
      last = clampSize(Math.round(from.size * Math.max(0.05, f) * 20) / 20)
      if (raf) return
      raf = requestAnimationFrame(() => {
        raf = 0
        setSizing(last)
      })
    }
    handle.onpointerup = handle.onpointercancel = () => {
      handle.onpointermove = null
      handle.onpointerup = handle.onpointercancel = null
      cancelAnimationFrame(raf)
      setDragging(false)
      if (last !== from.size) {
        setSizing(last)
        onSize(last)
      } else setSizing(null)
    }
  }
  //: The drag is a transform until release; once `left`/`top` hold the new spot, drop it in
  //: the same frame so the layer does not move twice.
  useLayoutEffect(() => {
    if (!dragging && self.current) self.current.style.transform = ''
  }, [spot.x, spot.y, dragging])

  const start = (e: React.PointerEvent<HTMLDivElement>) => {
    const frame = e.currentTarget.parentElement
    if (!frame || e.button !== 0) return
    e.stopPropagation()
    onPick()
    const el = e.currentTarget
    el.setPointerCapture(e.pointerId)
    const box = frame.getBoundingClientRect()
    //: The frame is laid out at export size and scaled down; the transform is in its pixels.
    const w = frame.clientWidth
    const h = frame.clientHeight
    //: Grabbed where the hand is, not snapped to the centre — the offset is kept.
    const dx = e.clientX - (box.left + spot.x * box.width)
    const dy = e.clientY - (box.top + spot.y * box.height)
    const at = (m: { clientX: number; clientY: number }) => ({
      x: clamp((m.clientX - dx - box.left) / box.width, 0.02, 0.98),
      y: clamp((m.clientY - dy - box.top) / box.height, 0.02, 0.98),
    })
    let last: { x: number; y: number } | null = null
    let raf = 0
    setDragging(true)
    //: Moved with a transform, written once a frame: `left`/`top` re-lay out and re-balance
    //: the text on every pointer event, which is what stuttered.
    el.onpointermove = (m) => {
      last = at(m)
      if (raf) return
      raf = requestAnimationFrame(() => {
        raf = 0
        if (!last) return
        const tx = (last.x - spot.x) * w
        const ty = (last.y - spot.y) * h
        el.style.transform = `translate(calc(-50% + ${tx}px), calc(-50% + ${ty}px))`
      })
    }
    el.onpointerup = el.onpointercancel = () => {
      el.onpointermove = null
      el.onpointerup = el.onpointercancel = null
      cancelAnimationFrame(raf)
      if (last && (last.x !== spot.x || last.y !== spot.y)) onMove(last)
      setDragging(false)
    }
  }

  return (
    <div
      ref={self}
      className="ed-layer-box"
      data-chosen={chosen}
      data-dragging={dragging}
      style={{
        ...cssObject(css),
        left: `${spot.x * 100}%`,
        top: `${spot.y * 100}%`,
        //: `captions.LAYER_SIZE`, rounded as the renderer rounds it.
        fontSize: `${Math.round(short * 0.05 * size)}px`,
        //: The handles' size, as a share of the frame: it is drawn at export size.
        ['--lh' as string]: `${Math.round(short * 0.04)}px`,
        ...(family ? { fontFamily: family } : {}),
        ...(leading ? { lineHeight: String(leading) } : {}),
        ...(layer.color ? { color: layer.color } : {}),
        ...(layer.bold ? { fontWeight: '900' } : {}),
        ...(layer.italic ? { fontStyle: 'italic' } : {}),
        //: `captions._plate_css` and `_shadow_css`, so they preview as they render.
        ...plateStyle(
          layer.background ?? null,
          layer.background_opacity ?? null,
          cssObject(css),
          defaults,
        ),
        ...shadowStyle(layer.shadow ?? null, layer.shadow_blur ?? null, cssObject(css)),
        ...ringStyle(
          layer.ring ?? null,
          layer.ring_width ?? null,
          layer.stroke ?? null,
          layer.stroke_width ?? null,
          defaults,
        ),
        //: `captions._stroke_css`, so the outline previews as it renders.
        ...strokeStyle(layer.stroke ?? null, layer.stroke_width ?? null),
      }}
      onPointerDown={start}
    >
      {/* On the words, not the box: the plate stays put and the ink moves inside it, as in
          `captions._layer_html`. */}
      {/* `data-t`: the copy a second outline is drawn from — `captions._layer_html`. */}
      <span style={{ top: `${shift}em` }} data-t={layer.text}>
        {layer.text}
      </span>
      {chosen
        ? (['nw', 'ne', 'sw', 'se'] as const).map((c) => (
            <i key={c} className="ed-layer-h" data-corner={c} onPointerDown={grow(c)} />
          ))
        : null}
    </div>
  )
}

/**
 * The text layers, listed like the cues below them: add as many as you want, and give each
 * its own words, look, typeface, size, colour and time on screen.
 */
/**
 * A text layer's words, typed into a box that keeps its own draft.
 *
 * The box was the editor's state: every key rewrote the layer list and redrew the whole
 * editor before the letter could appear. Now the letter appears at once, and the words reach
 * the preview — and the save — when the typing pauses for a moment, or the box is left.
 */
function LayerText({ text, onText }: { text: string; onText: (text: string) => void }) {
  const [draft, setDraft] = useState(text)
  const focused = useRef(false)
  const pending = useRef<string | null>(null)
  const timer = useRef<number | undefined>(undefined)
  const send = useRef(onText)
  send.current = onText
  const flush = () => {
    window.clearTimeout(timer.current)
    if (pending.current !== null) {
      send.current(pending.current)
      pending.current = null
    }
  }
  useEffect(() => () => flush(), [])
  //: Someone else's change — an undo, a reload — lands while the box is not being typed in.
  useEffect(() => {
    if (!focused.current) setDraft(text)
  }, [text])
  return (
    <textarea
      rows={1}
      value={draft}
      maxLength={300}
      placeholder="Text"
      onFocus={() => {
        focused.current = true
      }}
      onChange={(e) => {
        setDraft(e.target.value)
        pending.current = e.target.value
        window.clearTimeout(timer.current)
        //: Short — the words on the preview should keep up with the hands, near enough.
        timer.current = window.setTimeout(flush, 150)
      }}
      onBlur={() => {
        flush()
        focused.current = false
      }}
    />
  )
}

function TextLayers({
  layers,
  styles,
  typefaces,
  chosen,
  head,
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
  head: Playhead
  duration: number
  onChoose: (id: string, jump?: boolean) => void
  onAdd: () => void
  onPatch: (id: string, patch: Partial<TextLayerIn>) => void
  onRemove: (id: string) => void
}) {
  //: As `BlurPanel`'s: its timing buttons follow the playhead while the panel is open.
  const at = usePlayhead(head)
  //: After the next paint, once for pointer and focus together — see the card below. No jump
  //: if either came from the timing row.
  const choosing = useRef(false)
  const jumping = useRef(true)
  const chooseSoon = (id: string, jump: boolean) => {
    jumping.current &&= jump
    if (choosing.current) return
    choosing.current = true
    requestAnimationFrame(() =>
      window.setTimeout(() => {
        choosing.current = false
        onChoose(id, jumping.current)
        jumping.current = true
      }, 0),
    )
  }

  return (
    <section className="ed-layers" aria-label="Text on the video">
      <header>
        <b>Text</b>
        <small>{layers.length ? `${layers.length} on the video` : 'Titles, labels, part numbers'}</small>
        <button type="button" onClick={onAdd}>
          + Add text
        </button>
      </header>
      {layers.map((l, i) => (
        <div
          key={l.id}
          className="ed-layer"
          data-chosen={chosen === l.id}
          //: Chosen once the caret is down, not before it: choosing can move the preview,
          //: which redraws the editor, and the box waited for that to accept a key.
          onFocusCapture={(e) => chooseSoon(l.id, !onTiming(e))}
          onPointerDown={(e) => chooseSoon(l.id, !onTiming(e))}
        >
          {/*
           * As a blur card: its name with remove at the top right, then what it says, when it
           * shows, its size, and its look.
           */}
          <div className="ed-layer-tools">
            <b className="ed-blur-n">Text {i + 1}</b>
            <button
              type="button"
              className="ed-layer-del"
              title="Remove"
              onClick={() => onRemove(l.id)}
            >
              ×
            </button>
          </div>
          <LayerText
            text={l.text ?? ''}
            onText={(text) => onPatch(l.id, { text })}
          />
          <div className="ed-layer-time ed-time-tight">
            {/* The arrow is held to the end, so a range that breaks reads start, then "→ end". */}
            <span>
              {clock(l.start_ms ?? 0, true)} →{' '}
              {l.end_ms == null ? 'end' : clock(l.end_ms, true)}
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
          <div className="ed-layer-tools">
            {/* Size as the caption's is set: smaller and bigger, a tenth at a time. */}
            <small className="ed-layer-label">Size</small>
            <span className="ed-size" role="group" aria-label="Text size">
              <button
                type="button"
                onClick={() =>
                  onPatch(l.id, { size: clampSize((l.size ?? 1) - 0.1) })
                }
                disabled={(l.size ?? 1) <= SIZE_MIN}
                aria-label="Smaller text"
              >
                A−
              </button>
              <button
                type="button"
                onClick={() =>
                  onPatch(l.id, { size: clampSize((l.size ?? 1) + 0.1) })
                }
                disabled={(l.size ?? 1) >= SIZE_MAX}
                aria-label="Bigger text"
              >
                A+
              </button>
              <small className="ed-layer-size">{(l.size ?? 1).toFixed(1)}×</small>
            </span>
          </div>
          <div className="ed-layer-tools">
            {/*
             * The look, chosen the way a caption's is: drawn in the style it selects — with
             * the renderer's own CSS for it, so what is shown is the look that burns in.
             */}
            <FormatPicker
              inline
              label="Text format"
              typefaces={typefaces}
              looks={styles.map((x) => ({
                id: x.id,
                name: x.name,
                style: { ...cssObject(x.css), fontSize: '13px', lineHeight: 1 },
                defaults: x.defaults,
              }))}
              sizes={[SIZE_MIN, SIZE_MAX]}
              value={{
                style: l.style ?? 'title',
                size: l.size ?? 1,
                typeface: l.typeface ?? 'sans',
                bold: Boolean(l.bold),
                italic: Boolean(l.italic),
                color: l.color ?? null,
                background: l.background ?? null,
                backgroundOpacity: l.background_opacity ?? null,
                shadow: l.shadow ?? null,
                shadowBlur: l.shadow_blur ?? null,
                stroke: l.stroke ?? null,
                strokeWidth: l.stroke_width ?? null,
                ring: l.ring ?? null,
                ringWidth: l.ring_width ?? null,
              }}
              onChange={(p) =>
                onPatch(l.id, {
                  ...(p.style !== undefined ? { style: p.style as TextLayerIn['style'] } : {}),
                  ...(p.size !== undefined
                    ? { size: clampSize(p.size) }
                    : {}),
                  ...(p.typeface !== undefined ? { typeface: p.typeface } : {}),
                  ...(p.bold !== undefined ? { bold: p.bold } : {}),
                  ...(p.italic !== undefined ? { italic: p.italic } : {}),
                  ...(p.background !== undefined ? { background: p.background } : {}),
                  ...(p.backgroundOpacity !== undefined
                    ? { background_opacity: p.backgroundOpacity }
                    : {}),
                  ...(p.shadow !== undefined ? { shadow: p.shadow } : {}),
                  ...(p.shadowBlur !== undefined ? { shadow_blur: p.shadowBlur } : {}),
                  ...(p.color !== undefined ? { color: p.color } : {}),
                  ...(p.stroke !== undefined ? { stroke: p.stroke } : {}),
                  ...(p.strokeWidth !== undefined ? { stroke_width: p.strokeWidth } : {}),
                  ...(p.ring !== undefined ? { ring: p.ring } : {}),
                  ...(p.ringWidth !== undefined ? { ring_width: p.ringWidth } : {}),
                })
              }
            />
          </div>
        </div>
      ))}
    </section>
  )
}

/**
 * A line's start or end, typed, with − and + either side: a tenth of a second a press, a second
 * with Shift, kept between the lines around it. `onStep` is told where a step landed, so the
 * preview can go to the frame that changed.
 */
function TimeStep({
  ms,
  min,
  max,
  label,
  onChange,
  onStep,
}: {
  ms: number
  min: number
  max: number
  label: string
  onChange: (ms: number) => void
  onStep: (ms: number) => void
}) {
  //: Where the presses have got to, ahead of the saved time: a line's time comes back only
  //: once the save has, so three quick presses each stepped from the same place and moved
  //: the line once. Let go when the saved time arrives at it.
  const [ahead, setAhead] = useState<number | null>(null)
  useEffect(() => {
    if (ahead !== null && ms === ahead) setAhead(null)
  }, [ms, ahead])
  //: A save that fails or lands elsewhere must not leave the field stuck on the guess.
  useEffect(() => {
    if (ahead === null) return
    const t = window.setTimeout(() => setAhead(null), 4000)
    return () => window.clearTimeout(t)
  }, [ahead])
  const now = ahead ?? ms
  const step = (dir: 1 | -1) => (e: React.MouseEvent) => {
    const next = Math.round(Math.min(Math.max(now + dir * (e.shiftKey ? 1000 : 100), min), max))
    if (next === now) return
    setAhead(next)
    onChange(next)
    onStep(next)
  }
  return (
    <span className="ed2-tc-step">
      <button
        type="button"
        aria-label={`${label} earlier`}
        title="0.1s earlier — Shift for a second"
        disabled={now <= min}
        onClick={step(-1)}
      >
        −
      </button>
      <Timecode ms={now} min={min} max={max} label={label} onChange={onChange} />
      <button
        type="button"
        aria-label={`${label} later`}
        title="0.1s later — Shift for a second"
        disabled={now >= max}
        onClick={step(1)}
      >
        +
      </button>
    </span>
  )
}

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

/** `m:ss.cc` — the playhead's own reading, to the hundredth (or fewer `digits`). */
function stamp(ms: number, digits = 2): string {
  const total = Math.max(0, ms) / 1000
  const m = Math.floor(total / 60)
  return `${m}:${(total - m * 60).toFixed(digits).padStart(digits + 3, '0')}`
}

/** `m:ss`, or `m:ss.s` where tenths matter — cue timings do, a playhead does not. */
function clock(ms: number, tenths = false): string {
  const total = Math.max(0, ms) / 1000
  const m = Math.floor(total / 60)
  const s = total - m * 60
  return tenths
    ? `${m}:${s.toFixed(1).padStart(4, '0')}`
    : `${m}:${String(Math.floor(s)).padStart(2, '0')}`
}

const DUB_WHY =
  'Your video comes back whole, in the voice you picked. The original speech is replaced.'
const RECAP_WHY =
  'Your video comes back whole, with a recap spoken over it from start to end. Read the lines and correct them before the voice is made.'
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
/**
 * The original's loudness, from silent to twice as loud — the export's `volume` on the same
 * sound. A media element tops out at 100%, so above it the sound goes through a gain node.
 *
 * Built only once the level leaves 100%: a project that never touches the slider plays
 * through the element exactly as before, with no audio graph in between.
 *
 * One graph per element, ever, kept outside React. An element can be connected to a source
 * node exactly once, and React runs effects twice in development — set up, clean up, set up
 * again — so a graph made in the effect and closed in its cleanup was made a second time on
 * the same element, which throws. Uncaught, that blanked the whole app for anyone whose
 * project had a saved volume. Now the graph is found again rather than made again, is
 * suspended rather than closed when the editor goes, and a failure leaves the element's own
 * volume in charge instead of taking the screen down.
 */
type Level = { ctx: AudioContext; gain: GainNode; level: number; duck: number }
const LEVELS = new WeakMap<HTMLMediaElement, Level>()

/** The gain is the creator's level times the ducking around the dub's lines. */
function applyLevel(g: Level) {
  g.gain.gain.value = g.level * g.duck
}

/**
 * Duck the original under the dub: through the gain when there is a graph — an element's
 * `volume` is not reliably applied once its sound is routed into one — else the element.
 */
function duckOriginal(el: HTMLMediaElement, duck: number) {
  const g = LEVELS.get(el)
  if (g) {
    g.duck = duck
    applyLevel(g)
    el.volume = 1
    el.muted = false
  } else {
    el.muted = duck === 0
    el.volume = duck
  }
}

function levelGraph(el: HTMLMediaElement): Level | null {
  const had = LEVELS.get(el)
  if (had) return had
  try {
    const ctx = new AudioContext()
    const gain = ctx.createGain()
    ctx.createMediaElementSource(el).connect(gain).connect(ctx.destination)
    //: A context starts suspended until the page has been interacted with; playing is.
    el.addEventListener('play', () => void ctx.resume())
    const made = { ctx, gain, level: 1, duck: 1 }
    LEVELS.set(el, made)
    return made
  } catch {
    return null
  }
}

function useOriginalLevel(
  video: React.RefObject<HTMLVideoElement | null>,
  level: number,
  /** What the element plays: it can mount after the level is known, and is set again then. */
  src: string | null,
) {
  useEffect(() => {
    const el = video.current
    if (!el || (!LEVELS.has(el) && level === 1)) return
    const graph = levelGraph(el)
    if (!graph) {
      //: No Web Audio: as close as the element itself can get.
      el.volume = Math.min(1, level)
      return
    }
    graph.level = level
    applyLevel(graph)
    void graph.ctx.resume()
  }, [video, level, src])
  //: Suspended, not closed, when the editor goes: the element may come back (React remounts
  //: in development), and its one source node with it.
  useEffect(() => {
    const el = video.current
    return () => {
      if (el) void LEVELS.get(el)?.ctx.suspend()
    }
  }, [video])
}

/** The picture's place in the frame, as the framing puts it — or nothing, to cover it. */
function placedIn(box: { w: number; h: number; left: number; top: number } | null) {
  return box
    ? {
        width: `${box.w * 100}%`,
        height: `${box.h * 100}%`,
        left: `${box.left * 100}%`,
        top: `${box.top * 100}%`,
      }
    : undefined
}

/** `ffmpeg.MUSIC_UNDER_VOICE` and `MUSIC_FADE_OUT_MS`: kept in step, so preview is export. */
const MUSIC_UNDER_VOICE = 0.35
const MUSIC_FADE_OUT_MS = 2000

/**
 * Background music in the preview, as the export mixes it (`ffmpeg.music_bed`).
 *
 * Follows the *edit's* clock, not the video element's: the element plays one upload at a
 * time and jumps between them at clip boundaries, while the music runs straight through the
 * finished video. Chased every frame rather than started once — the two drift, and a jump to
 * the next clip would otherwise leave the music where the last one ended. Dips to
 * `MUSIC_UNDER_VOICE` of its level while the voice speaks, with the export's 100ms ramps, and
 * fades over the last two seconds; played once rather than looped, it falls silent at its end.
 */
function useMusicTrack(
  player: React.RefObject<HTMLAudioElement | null>,
  {
    music,
    clock,
    total,
    windows,
  }: {
    music: DubMusic | null
    /** Where the finished video is, and whether it is playing — see `musicClock`. */
    clock: React.RefObject<{ now: () => number; playing: () => boolean }>
    total: number
    windows: [number, number][]
  },
) {
  const settings = useRef({ music, total, windows })
  settings.current = { music, total, windows }
  const media = useMediaLinkState(music?.asset_id)
  const link = media.link
  const src = link?.url ?? null
  const cors = link?.cors ?? 'use-credentials'
  /*
   * Music that will not play: a fresh link once, by itself — a signed one left open for hours
   * has expired — and after that a sentence in the music panel. It was silence, which is
   * exactly what music that is working but turned down sounds like.
   */
  const retry = useRef(media.retry)
  retry.current = media.retry
  const [failedSrc, setFailedSrc] = useState<string | null>(null)
  const retried = useRef<string | null>(null)

  useEffect(() => {
    const audio = player.current
    if (!audio) return
    if (!src) {
      audio.onerror = null
      audio.pause()
      audio.removeAttribute('src')
      return
    }
    audio.onerror = () => {
      const asset = settings.current.music?.asset_id ?? null
      if (asset && retried.current !== asset) {
        retried.current = asset
        retry.current()
      } else setFailedSrc(src)
    }
    //: Before the source: the mode is read when the fetch starts.
    audio.crossOrigin = cors
    audio.src = src
    let frame = 0
    const tick = () => {
      frame = requestAnimationFrame(tick)
      const { music: m, total: end, windows: spoken } = settings.current
      if (!m) return
      const at = clock.current.now()
      //: Where its bar was placed on the timeline (`musicSpan`), and how far into the file.
      const { start, end: stop, inMs } = musicSpan(m, end)
      const length = (m.duration_ms || audio.duration * 1000 || 0) / 1000
      const loop = m.loop !== false
      const into = (inMs + at - start) / 1000
      const past = !loop && length > 0 && into >= length
      if (!clock.current.playing() || past || at < start || at >= stop) {
        if (!audio.paused) audio.pause()
        return
      }
      const target = loop && length > 0 ? into % length : into
      if (Math.abs(audio.currentTime - target) > 0.25) audio.currentTime = target
      if (audio.paused) void audio.play().catch(() => {})
      let gain = m.volume ?? 0.3
      if (m.duck !== false && spoken.length) {
        const clear = spoken.reduce(
          (g, [a, b]) => g * Math.min(1, Math.max(0, (a - at) / DUB_FADE_MS, (at - b) / DUB_FADE_MS)),
          1,
        )
        gain *= MUSIC_UNDER_VOICE + (1 - MUSIC_UNDER_VOICE) * clear
      }
      if (m.fade_out !== false && stop - start > 2 * MUSIC_FADE_OUT_MS) {
        gain *= Math.min(1, Math.max(0, (stop - at) / MUSIC_FADE_OUT_MS))
      }
      audio.volume = Math.min(1, Math.max(0, gain))
    }
    frame = requestAnimationFrame(tick)
    return () => {
      cancelAnimationFrame(frame)
      audio.onerror = null
      audio.pause()
    }
  }, [player, src, clock])

  //: Why there is no music to hear, for the music panel; null while it plays or there is none.
  return music
    ? (media.error ?? (failedSrc && failedSrc === src ? 'The music did not load.' : null))
    : null
}

/** The shortest the music bar is trimmed to. */
const MUSIC_MIN_MS = 500

/** Where the music sits on the timeline — what dragging its bar changes. */
type MusicPlacement = { start_ms: number; in_ms: number; end_ms: number | null }
const placementOf = (m: DubMusic): MusicPlacement => ({
  start_ms: m.start_ms ?? 0,
  in_ms: m.in_ms ?? 0,
  end_ms: m.end_ms ?? null,
})

/** One edit Undo can take back, as things were before it. */
type Step =
  | { kind: 'cut'; clips: ClipIn[]; texts: [string, string][] }
  | { kind: 'time'; id: string; startMs: number; endMs: number }
  | { kind: 'music'; asset: string; at: MusicPlacement }
/** What Undo takes back, in its tooltip and the command bar. */
const STEP_NAME: Record<Step['kind'], string> = {
  cut: 'the last cut',
  time: 'moving the line',
  music: 'moving the music',
}

/**
 * Where the music plays in a video `total` long, as the export places it (`ffmpeg.MusicBed`):
 * from `start` to `end` of the video, the file from `inMs`. `most` is as far as it can run —
 * the video's end looped, the file's end once.
 */
function musicSpan(music: DubMusic, total: number) {
  const length = music.duration_ms || 0
  const loop = music.loop !== false
  const start = Math.min(Math.max(0, music.start_ms ?? 0), total)
  const inMs = Math.max(0, music.in_ms ?? 0)
  const most = loop || !length ? total : Math.min(total, start + Math.max(0, length - inMs))
  const end = Math.max(start, Math.min(music.end_ms ?? total, most))
  return { start, end, inMs, length, loop, most }
}

/**
 * The background music as the timeline's music lane: one bar, dragged to move it, its edges
 * to trim it — the left edge into the track, the right where it stops. Each loop's seam is
 * marked. Loudness and the rest are the music panel's.
 */
function MusicLane({
  music,
  total,
  voiced,
  onSeek,
  onPlace,
}: {
  music: DubMusic
  total: number
  voiced: boolean
  onSeek: (ms: number) => void
  onPlace: (at: MusicPlacement) => void
}) {
  const lanes = useContext(LaneDrag)
  const span = Math.max(total, 1)
  const placed = musicSpan(music, span)
  /*
   * The bar while it is dragged, and after release until the saved setting comes back — the
   * save is optimistic, but lands a tick later, and the bar flicked back for that tick.
   */
  const [draft, setDraft] = useState<{ start: number; end: number; inMs: number; held: boolean } | null>(
    null,
  )
  useEffect(() => {
    setDraft((d) => (d?.held ? null : d))
  }, [music.start_ms, music.in_ms, music.end_ms])
  useEffect(() => {
    if (!draft?.held) return
    const t = window.setTimeout(() => setDraft(null), 5000)
    return () => window.clearTimeout(t)
  }, [draft])
  const shown = draft ?? placed
  const { length, loop, most } = placed

  /*
   * The track's loudness, so a beat or a drop can be lined up with a moment in the video by
   * eye: a flat green bar said only that there was music. One value every 50ms of the file,
   * between 200 and 4000 of them, decoded once per track (`usePeaks`).
   */
  const link = useMediaLinkState(music.asset_id).link
  const buckets = Math.min(4000, Math.max(200, Math.round(length / 50)))
  const peaks = usePeaks(length > 0 ? (link?.url ?? null) : null, buckets, link?.direct ?? false)
  const wave = useMemo(() => {
    if (!peaks?.length) return null
    //: Mirrored about the middle: the top edge left to right, the bottom back again.
    const top = peaks.map((p, i) => `${i},${(1 - p * 0.92).toFixed(3)}`)
    const bottom = peaks.map((p, i) => `${i},${(1 + p * 0.92).toFixed(3)}`).reverse()
    return { d: `M${top.join('L')}L${bottom.join('L')}Z`, n: peaks.length }
  }, [peaks])

  const grab = (e: React.PointerEvent<HTMLElement>, edge: 'in' | 'out' | 'move') => {
    if (!lanes) return
    const { start, end, inMs } = placed
    const width = end - start
    //: The bar's own ends pull to the video's ends as well as the playhead.
    const ends = [0, span]
    let next = { start, end, inMs }
    lanes.follow(e, {
      start: () => setDraft({ ...next, held: false }),
      move: (by) => {
        if (edge === 'move') {
          let s = start + by
          const pull = lanes.snap(s, ends, start)
          const push = pull == null ? lanes.snap(s + width, ends, end) : null
          if (pull != null) s = pull
          else if (push != null) s = push - width
          //: Past the video's end it is cut there, as the export cuts it: music that runs the
          //: whole video — as it does when added — could not be moved at all.
          s = Math.min(Math.max(0, s), span - MUSIC_MIN_MS)
          next = { start: s, end: Math.min(s + width, span), inMs }
          const stuck = pull === s || (push != null && push === s + width)
          lanes.tell(s, `Comes in at ${stamp(s, 1)} · ${shift(s - start)}`, stuck)
        } else if (edge === 'in') {
          // The left edge trims into the file: the music under the bar stays where it was.
          const pull = lanes.snap(start + by, ends, start)
          const s = Math.min(Math.max(pull ?? start + by, 0, start - inMs), end - MUSIC_MIN_MS)
          const into = inMs + (s - start)
          next = { start: s, end, inMs: loop && length ? into % length : into }
          lanes.tell(s, `Comes in at ${stamp(s, 1)} · ${stamp(next.inMs, 1)} into the track`, pull === s)
        } else {
          const pull = lanes.snap(end + by, ends, end)
          const e2 = Math.max(start + MUSIC_MIN_MS, Math.min(pull ?? end + by, most))
          next = { start, end: e2, inMs }
          lanes.tell(e2, `Stops at ${stamp(e2, 1)}`, pull === e2)
        }
        setDraft({ ...next, held: false })
      },
      cancel: () => setDraft(null),
      done: (moved, atMs) => {
        if (!moved) {
          setDraft(null)
          onSeek(atMs)
          return
        }
        const kept = { start: Math.round(next.start), end: Math.round(next.end), inMs: Math.round(next.inMs) }
        setDraft({ ...kept, held: true })
        onPlace({
          start_ms: kept.start,
          in_ms: kept.inMs,
          //: Run to the end: it follows the video's end if the video's length changes.
          end_ms: kept.end >= span - 1 ? null : kept.end,
        })
      },
    })
  }

  //: Where the file starts over, inside the bar.
  const seams: number[] = []
  if (loop && length > 0) {
    for (let t = shown.start + length - (shown.inMs % length); t < shown.end; t += length) seams.push(t)
  }
  /*
   * The pieces of the file the bar plays, in order: from `inMs` to the file's end, then the
   * whole file again for each loop, the last cut where the bar stops. The waveform is drawn
   * once for the whole file and each piece shows its own stretch of it, so trimming the left
   * edge slides the shape along under the bar — the beat stays where it is in the video.
   */
  const pieces: { at: number; from: number; to: number }[] = []
  if (length > 0) {
    let at = shown.start
    let from = shown.inMs % length
    while (at < shown.end - 1 && pieces.length < 500) {
      const run = Math.min(length - from, shown.end - at)
      pieces.push({ at, from, to: from + run })
      at += run
      from = 0
      if (!loop) break
    }
  }
  const pct = (ms: number) => (ms / span) * 100
  const barMs = Math.max(1, shown.end - shown.start)
  return (
    <div
      className="ed2-music"
      data-dragging={(draft && !draft.held) || undefined}
      style={{ left: `${pct(shown.start)}%`, width: `${pct(shown.end - shown.start)}%` }}
      title={`${music.name || 'Music'} — drag to move, drag an edge to trim`}
      onPointerDown={(e) => grab(e, 'move')}
    >
      {wave
        ? pieces.map((p) => (
            <svg
              key={`${p.at}`}
              className="ed2-music-wave"
              style={{ left: `${((p.at - shown.start) / barMs) * 100}%`, width: `${((p.to - p.from) / barMs) * 100}%` }}
              viewBox={`${(p.from / length) * wave.n} 0 ${Math.max(0.001, ((p.to - p.from) / length) * wave.n)} 2`}
              preserveAspectRatio="none"
              aria-hidden="true"
            >
              <path d={wave.d} />
            </svg>
          ))
        : null}
      <i className="ed-edge" data-side="in" onPointerDown={(e) => grab(e, 'in')} />
      {seams.map((t) => (
        <b key={t} className="ed2-music-seam" style={{ left: `${((t - shown.start) / Math.max(1, shown.end - shown.start)) * 100}%` }} />
      ))}
      <em>
        {music.name}
        {voiced && music.duck !== false ? ' · lowered under the voice' : ''}
      </em>
      <i className="ed-edge" data-side="out" onPointerDown={(e) => grab(e, 'out')} />
    </div>
  )
}

/**
 * Background music under the dub, as its own panel beside Voice and Text: add a track, then
 * how loud it is and how it behaves. The file goes up like any other; once there it also gets
 * a row on the timeline under the voice.
 */
function MusicPanel({
  music,
  problem,
  adding,
  voiced,
  onAdd,
  onChange,
  onPlace,
}: {
  music: DubMusic | null
  /** Why the music is not playing in the preview, when it is not. */
  problem: string | null
  adding: boolean
  /** A voice speaks over this video: only then is there anything for the music to dip under. */
  voiced: boolean
  onAdd: (file: File) => void
  onChange: (music: DubMusic | null) => void
  /** Where it sits on the timeline — through the editor's undo. */
  onPlace: (at: MusicPlacement) => void
}) {
  return (
    <section className="ed-layers ed-music" aria-label="Music">
      <header>
        <b>Music</b>
        {problem ? (
          <small role="alert" data-bad>
            {problem}
          </small>
        ) : (
          <small>{music ? music.name || 'Background music' : 'Plays under the voice'}</small>
        )}
        {music ? (
          <button type="button" onClick={() => onChange(null)}>
            Remove
          </button>
        ) : (
          <label className="ed-music-pick" data-busy={adding || undefined}>
            {adding ? 'Adding…' : '+ Add music'}
            <input
              type="file"
              accept="audio/*"
              hidden
              disabled={adding}
              onChange={(e) => {
                const file = e.target.files?.[0]
                if (file) onAdd(file)
                e.target.value = ''
              }}
            />
          </label>
        )}
      </header>
      {music ? (
        <div className="ed-dubmix-row">
          <SliderField
            label="Volume"
            name="Music volume"
            unit="%"
            value={Math.round((music.volume ?? 0.3) * 100)}
            min={0}
            max={100}
            barMin={0}
            barMax={100}
            step={5}
            ticks={[0, 25, 50, 75, 100]}
            onChange={(pct) => onChange({ ...music, volume: pct / 100 })}
          />
          <div className="ed-dubmix-voice ed-music-checks">
            {(
              [
                ...(voiced ? ([['duck', 'Lower while the voice speaks']] as const) : []),
                ['loop', 'Loop to the end of the video'],
                ['fade_out', 'Fade out at the end'],
              ] as const
            ).map(([key, text]) => (
              <label key={key} className="ed-dubmix-fade">
                <input
                  type="checkbox"
                  checked={music[key] !== false}
                  onChange={(e) => onChange({ ...music, [key]: e.target.checked })}
                />
                {text}
              </label>
            ))}
            {/* Moved or trimmed on the timeline: back to the whole video, from the top. */}
            {music.start_ms || music.in_ms || music.end_ms != null ? (
              <button
                type="button"
                className="ed-music-reset"
                onClick={() => onPlace({ start_ms: 0, in_ms: 0, end_ms: null })}
              >
                Play it from the start
              </button>
            ) : null}
          </div>
        </div>
      ) : null}
    </section>
  )
}

/**
 * A slider to drag and a box to type an exact value — the voice's pace and its volume. The
 * bar covers `barMin`–`barMax`; the box takes anything in `min`–`max`, the server's own
 * range, and past the bar's end the knob waits there. Saved once the hand stops, as the video
 * volume is; the voice then re-places itself, speaking nothing again.
 */
function SliderField({
  label,
  name,
  unit,
  value,
  min,
  max,
  barMin,
  barMax,
  step,
  ticks,
  onChange,
}: {
  label: string
  name: string
  unit: string
  value: number
  min: number
  max: number
  barMin: number
  barMax: number
  step: number
  ticks: number[]
  onChange: (v: number) => void
}) {
  const [draft, setDraft] = useState(value)
  const [typed, setTyped] = useState(String(value))
  useEffect(() => {
    setDraft(value)
    setTyped(String(value))
  }, [value])
  //: Held, not a dependency — the screen re-renders many times a second while playing.
  const save = useRef(onChange)
  save.current = onChange
  useEffect(() => {
    if (draft === value) return
    const t = setTimeout(() => save.current(draft), 400)
    return () => clearTimeout(t)
  }, [draft, value])

  const settle = (v: number) => {
    const clean = Math.round(Math.min(max, Math.max(min, v)) * 100) / 100
    setDraft(clean)
    setTyped(String(clean))
  }
  const ticksId = `ed-ticks-${name.replace(/\W+/g, '-').toLowerCase()}`
  return (
    <div className="ed-speed">
      <span>{label}</span>
      <div className="ed-speed-row">
        <input
          type="range"
          min={barMin}
          max={barMax}
          step={step}
          list={ticksId}
          value={Math.min(barMax, Math.max(barMin, draft))}
          aria-label={name}
          aria-valuetext={`${draft}${unit}`}
          onChange={(e) => settle(Number(e.target.value))}
        />
        <datalist id={ticksId}>
          {ticks.map((t) => (
            <option key={t} value={t} />
          ))}
        </datalist>
        <label className="ed-speed-box">
          <input
            type="number"
            min={min}
            max={max}
            step={step}
            value={typed}
            aria-label={`${name}, exactly`}
            onChange={(e) => setTyped(e.target.value)}
            onBlur={() => settle(typed.trim() === '' ? value : Number(typed))}
            onKeyDown={(e) => {
              if (e.key === 'Enter') settle(typed.trim() === '' ? value : Number(typed))
            }}
          />
          <i>{unit}</i>
        </label>
      </div>
    </div>
  )
}

/** The voice's pace, 0.5×–10× on the bar, 0.1×–10× typed — the server's own range. */
function VoiceSpeed({ value, onChange }: { value: number; onChange: (v: number) => void }) {
  return (
    <SliderField
      label="Speed"
      name="Voice speed"
      unit="x"
      value={value}
      min={0.1}
      max={10}
      barMin={0.5}
      barMax={10}
      step={0.05}
      ticks={[0.5, 1, 2, 4, 6, 8, 10]}
      onChange={onChange}
    />
  )
}

/** `ffmpeg.DUB_FADE_MS`: how long the original takes to fall away around a dubbed line. */
const DUB_FADE_MS = 100

function useDubTrack(
  video: React.RefObject<HTMLVideoElement | null>,
  speech: React.RefObject<HTMLAudioElement | null>,
  {
    on,
    projectId,
    voice,
    upload = null,
    recorded = null,
    spoken = null,
    fadeMs = DUB_FADE_MS,
  }: {
    on: boolean
    projectId: string | null
    voice: string | null
    /** Which upload is playing — each has its own track, in its own time. */
    upload?: string | null
    /**
     * A voice already generated for this upload, played as it is. A dub's voice is made when
     * the creator asks and kept on the lines; only Narrate still builds one to audition.
     */
    recorded?: string | null
    /**
     * Where the voice speaks, in the playing upload's own time. The original is muted only
     * inside these — its music and room sound carry on between lines, as in the export. Null:
     * muted throughout (Narrate's audition, which has no sound of its own worth keeping).
     */
    spoken?: [number, number][] | null
    /** How long the original takes to fall away around a line; 0 switches it. */
    fadeMs?: number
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
  //: Read each frame rather than a dependency: the windows are a new array on every render,
  //: and reloading the voice for that would restart it.
  const spokenNow = useRef(spoken)
  spokenNow.current = spoken
  const fadeNow = useRef(fadeMs)
  fadeNow.current = fadeMs

  useEffect(() => {
    const el = video.current

    if (!on || !projectId || (!voice && !recorded)) {
      //: Give the original audio back on the way out. A screen that leaves the video muted
      //: after the toggle is off looks like it broke the video.
      if (el) duckOriginal(el, 1)
      audio.current?.pause()
      setProblem(null)
      setReady(false)
      return
    }

    const track = audio.current
    if (!track) return

    let dropped = false
    let objectUrl: string | null = null
    //: The original under the voice: muted while a line is spoken, heard between lines. Every
    //: frame rather than on `timeupdate`, which fires a few times a second — late enough to
    //: hear the first syllable of the original under the dub at every line.
    //: Faded over the 100ms either side of a line, as the export fades it (`DUB_FADE_MS`):
    //: down before the voice starts, up after it ends, never under it.
    let frame = 0
    const duck = () => {
      if (!el) return
      const windows = spokenNow.current
      const ms = el.currentTime * 1000
      if (windows) {
        const fade = fadeNow.current
        const gain =
          fade > 0
            ? windows.reduce(
                (g, [a, b]) => g * Math.min(1, Math.max(0, (a - ms) / fade, (ms - b) / fade)),
                1,
              )
            : windows.some(([a, b]) => ms >= a && ms < b)
              ? 0
              : 1
        duckOriginal(el, gain)
      } else {
        duckOriginal(el, 0)
      }
      frame = requestAnimationFrame(duck)
    }
    duck()
    setWorking(true)
    setProblem(null)
    setReady(false)

    //: Synthesis takes a while the first time each voice is heard — it is the whole video,
    //: one request per line — so the picture keeps playing and the speech joins when it is
    //: ready rather than freezing the screen behind a spinner. The toggle reports `working`
    //: so the wait is explained rather than mysterious.
    const load = recorded
      ? Promise.resolve(assetUrl(recorded))
      : fetchDubPreview(projectId, voice ?? '', upload)
    void load
      .then((url) => {
        if (dropped) {
          if (!recorded) URL.revokeObjectURL(url)
          return
        }
        if (!recorded) objectUrl = url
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
        cancelAnimationFrame(frame)
        if (el) duckOriginal(el, 1)
        setProblem(messageOf(why, 'The voice could not be prepared.'))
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
        cancelAnimationFrame(frame)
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
      cancelAnimationFrame(frame)
      track.pause()
      duckOriginal(el, 1)
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [on, projectId, voice, upload, recorded, video, audio])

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
  const [others, latin] = readingUnits(text)
  //: Latin text — letters, digits, spaces, punctuation — is read at Latin speed in any
  //: script: a brand name in a Burmese line reads as fast as in English (`timing.LATIN_CPS`).
  const ms = (others / cps + latin / Math.max(cps, LATIN_CPS)) * 1000
  return Math.max(700, Math.round(ms))
}

/** `timing.LATIN_CPS` on the server: English's own reading rate. */
const LATIN_CPS = 17

/**
 * The marks of canonical combining class 9 (virama) — Burmese ် and ္, the Indic viramas.
 * Listed because JavaScript cannot ask for a combining class; generated from Python's
 * `unicodedata.combining(ch) == 9`, which `timing.reading_units` asks directly.
 */
const VIRAMA =
  /[्্੍્୍்్್഻഼്්ฺ຺྄္်᜔᜕᜴្᩠᭄᮪᮫᯲᯳⵿꠆꠬꣄꥓꧀꫶꯭]/
const MARK = /\p{M}/u
const ASCII = /[\x20-\x7e]/

/**
 * What a reader spends time on: [letters of the line's own script, Latin characters].
 * `timing.reading_units` on the server, step for step — letters without their combining
 * marks, less a letter a virama-class mark closes ("လည်း" is one syllable, not two), a
 * non-Latin script's punctuation ("။"), and a space between two non-Latin letters.
 */
function readingUnits(text: string): [number, number] {
  const shown = [...text.trim()]
  let others = 0
  let latin = 0
  shown.forEach((ch, i) => {
    if (MARK.test(ch)) return
    for (let j = i + 1; j < shown.length && MARK.test(shown[j]!); j++) {
      if (VIRAMA.test(shown[j]!)) return
    }
    if (ASCII.test(ch)) {
      const between = ch === ' ' && i > 0 && i < shown.length - 1 && shown[i - 1]! > '~' && shown[i + 1]! > '~'
      if (!between) latin++
    } else if (!/\p{P}/u.test(ch)) {
      others++
    }
  })
  return [others, latin]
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
  /*
   * Saved when the typing pauses, not on every key.
   *
   * The field shows its own draft while it has focus, so a key appears at once; telling the
   * editor on every one redrew the whole screen per keystroke — a sixth of a second each, and
   * typing a word fell visibly behind the hands. Leaving the field saves what is pending.
   */
  const pending = useRef<string | null>(null)
  const timer = useRef<number | undefined>(undefined)
  const send = useRef(onText)
  send.current = onText
  const flush = () => {
    window.clearTimeout(timer.current)
    if (pending.current !== null) {
      send.current?.(pending.current)
      pending.current = null
    }
  }
  useEffect(() => () => flush(), [])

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
              pending.current = e.target.value
              window.clearTimeout(timer.current)
              timer.current = window.setTimeout(flush, 300)
            }
          : undefined
      }
      onSelect={onSelect}
      onBlur={() => {
        flush()
        focused.current = false
        onBlur?.()
      }}
      aria-label={label}
    />
  )
}

/**
 * The narration's pictures, to put a different one under a line.
 *
 * A sheet rather than a dropdown on the row: the choice is visual, and thumbnails need room
 * to be judged. Closes on a pick, on Escape and on the backdrop.
 */
function PicturePicker({
  line,
  current,
  pictures,
  onPick,
  onClose,
}: {
  line: number
  current: string | null
  pictures: { id: string; url: string; isClip: boolean }[]
  onPick: (id: string) => void
  onClose: () => void
}) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', esc)
    return () => window.removeEventListener('keydown', esc)
  }, [onClose])
  return (
    <div
      className="pic-sheet"
      role="dialog"
      aria-modal="true"
      aria-label={`Picture for line ${line}`}
    >
      <button className="pic-scrim" aria-label="Close" onClick={onClose} />
      <div className="pic-card">
        <div className="pic-head">
          <b>Picture for line {line}</b>
          <button className="btn sm icon" onClick={onClose} aria-label="Close">
            <IconClose size={16} />
          </button>
        </div>
        <div className="pic-grid">
          {pictures.map((p) => (
            <button
              key={p.id}
              className={`pic-opt${p.url === current ? ' on' : ''}`}
              onClick={() => onPick(p.id)}
              aria-pressed={p.url === current}
            >
              {p.isClip ? (
                <video src={p.url} muted preload="metadata" playsInline />
              ) : (
                <img src={p.url} alt="" loading="lazy" />
              )}
              {p.url === current ? (
                <span className="pic-check">
                  <IconCheck size={14} />
                </span>
              ) : null}
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}
