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
import { createPortal } from 'react-dom'
import { useIsMutating } from '@tanstack/react-query'
import { messageOf } from '../../api/errors'
import { useMediaLinkState } from '../../api/media'
import { playhead, usePlayheadKey } from '../playhead'
import { formatPosition, formatTimecode } from '../time'
import type { BlurIn, ClipIn, TextLayerIn } from '@lumina/client'
import {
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
import { SHAPES, SIZE_MAX, SIZE_MIN, shapeOf, shapeWord } from '../data'
import type { Studio } from '../live'
import { useFindReplace } from '../FindReplace'
import { Voices } from '../Voices'
import { HeaderAction, useTopbarSlot, View } from '../Shell'
import { comboText, Keys } from '../Keys'
import {
  IconBackground,
  IconBlur,
  IconCaptions,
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
import {
  BlurArea,
  CaptionPage,
  ExportFrame,
  LayerBox,
  type Peek,
  PeekCaption,
  STYLE_DEFAULTS,
  SafeArea,
  cssObject,
  exportPx,
  peekStore,
} from './captions/Preview'
import { CueText, CutLine, Insert, Row, TimeStep } from './captions/Row'
import {
  ClipLane,
  MusicLane,
  type MusicPlacement,
  Now,
  STEP_NAME,
  type Step,
  Timeline,
  placementOf,
} from './captions/Timeline'
import { DUB_FADE_MS, useDubTrack, useMusicTrack, useOriginalLevel } from './captions/audio'
import { useHistory } from './captions/history'
import {
  type Cue,
  type DraggedLine,
  FITTED,
  FRAME_MS,
  type Framing,
  MAX_ZOOM,
  type Token,
  type WordPick,
  burntIn,
  clamp,
  clipAt,
  fillZoom,
  framed,
  inside,
  lineIn,
  onFrame,
  onPicture,
  placeIn,
  placedIn,
  placedOf,
  rushedAt,
} from './captions/model'
import {
  BackgroundPanel,
  BlurPanel,
  CaptionWidth,
  EffectPicker,
  FormatPicker,
  type FramingControls,
  Glossary,
  MAX_TRACKS,
  MusicPanel,
  NameAs,
  PicturePicker,
  ShapePicker,
  SliderField,
  SubtitlesPicker,
  TextLayers,
  VoiceSpeed,
  languageName,
} from './captions/panels'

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
    history.record(step)
    //: Not saved, so nothing to take back.
    placeCue(id, startMs, durationMs, () => {
      history.forget(step)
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
        }, ${formatPosition(duration)}.${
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
  //: Undo and Redo: a cut, with any caption text it changed; a line moved or trimmed; the
  //: music moved or trimmed. Put back by `restore`, below.
  const history = useHistory<Step>()
  const { undos, redos } = history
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

  const remember = (texts: [string, string][] = []) => {
    if (!clips) return
    history.record({ kind: 'cut', clips: clips.map((c) => ({ ...c })), texts })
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
    if (history.undo(restore)) setCutNote(null)
  }
  const redoLast = () => {
    if (history.redo(restore)) setCutNote(null)
  }
  /** Move or trim the music, so Undo can put it back. */
  const placeMusic = (at: MusicPlacement) => {
    const music = s.dubAudio.music
    if (!music) return
    history.record({ kind: 'music', asset: music.asset_id, at: placementOf(music) })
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
      hint: formatPosition(c.startMs),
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
  /*
   * The timing the inspector's In and Out have asked for, ahead of the save.
   *
   * Retiming waits on the plan refetch, so without this each quick press stepped from the
   * saved time, and a step on one edge sent the other edge as last saved — undoing a step on
   * it still in flight. It also holds the inspector on the line: a step earlier moves the
   * preview to a moment the saved line does not cover yet, so the inspector went to the line
   * before, and the next press retimed that one. Held until the saved times arrive at it, the
   * save is refused, or a few seconds if it lands somewhere else.
   */
  const [stepped, setStepped] = useState<{ id: string; startMs: number; endMs: number } | null>(null)
  const steppedCue = stepped ? cues.find((c) => c.id === stepped.id) : undefined
  const steppedLanded =
    !!stepped && (!steppedCue || (steppedCue.startMs === stepped.startMs && steppedCue.endMs === stepped.endMs))
  useEffect(() => {
    if (steppedLanded) setStepped(null)
  }, [steppedLanded])
  useEffect(() => {
    if (!stepped) return
    const t = window.setTimeout(() => setStepped(null), 4000)
    return () => window.clearTimeout(t)
  }, [stepped])
  const focus =
    steppedCue ?? live ?? cues.find((c) => c.id === lastStartedId) ?? cues[0] ?? null
  //: The focused line's edges as the inspector last set them.
  const focusIn = stepped && focus?.id === stepped.id ? stepped.startMs : (focus?.startMs ?? 0)
  const focusOut = stepped && focus?.id === stepped.id ? stepped.endMs : (focus?.endMs ?? 0)
  const stepFocus = (startMs: number, endMs: number) => {
    if (!focus) return
    const asked = { id: focus.id, startMs, endMs }
    setStepped(asked)
    retimeCue(focus.id, startMs, endMs - startMs, () => setStepped((now) => (now === asked ? null : now)))
  }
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
          <Now head={head} show={formatTimecode} />
        </b>{' '}
        / {formatPosition(duration)}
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
                      ? `${formatPosition(fullMs)} → ${formatPosition(duration)}`
                      : formatPosition(duration)}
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
                            aria-label={`${keep ? 'Cut' : 'Keep'} ${m.what} at ${formatPosition(m.ms)}`}
                            title={keep ? 'Kept — tick to cut it with the rest' : 'Untick to keep this one'}
                          />
                          <button type="button" title={`Go to ${m.what}`} onClick={() => seek(m.ms)}>
                            {formatPosition(m.ms)}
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
                              {formatPosition(c.startMs)}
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
                        {formatTimecode(focus.startMs, 1)} – {formatTimecode(focus.endMs, 1)}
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
                            ms={focusIn}
                            min={cues[focusAt - 1]?.endMs ?? 0}
                            max={focusOut - 200}
                            label={`Line ${focusAt + 1} starts`}
                            onChange={(v) => stepFocus(v, focusOut)}
                            onStep={(v) => seek(inside(v, focusOut))}
                          />
                        </div>
                        <div className="ed2-tc" title="Or press ] while it plays to end the line there">
                          <span>Out</span>
                          <TimeStep
                            ms={focusOut}
                            min={focusIn + 200}
                            max={cues[focusAt + 1]?.startMs ?? duration}
                            label={`Line ${focusAt + 1} ends`}
                            onChange={(v) => stepFocus(focusIn, v)}
                            onStep={(v) => seek(Math.max(focusIn, v - 400))}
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
                            {cues.length} lines · {formatPosition(duration)}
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
                <Now head={head} show={formatPosition} />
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

const Pause = () => (
  <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <rect x="6" y="5" width="4" height="14" rx="1" />
    <rect x="14" y="5" width="4" height="14" rx="1" />
  </svg>
)


const DUB_WHY =
  'Your video comes back whole, in the voice you picked. The original speech is replaced.'
const RECAP_WHY =
  'Your video comes back whole, with a recap spoken over it from start to end. Read the lines and correct them before the voice is made.'
const NARRATE_WHY =
  'Your pictures, cut to the script and read aloud. One picture per line, in the order you added them.'
const SUBTITLE_WHY =
  'Your video comes back whole, at its full length. Only the captions are drawn on.'

