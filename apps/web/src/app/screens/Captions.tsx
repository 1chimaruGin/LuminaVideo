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
import { messageOf } from '../../api/errors'
import { playhead, usePlayheadKey } from '../playhead'
import { formatPosition, formatTimecode } from '../time'
import type { TextLayerIn } from '@lumina/client'
import {
  useCaptionCover,
  useCaptionLayout,
  useFixTiming,
  useResetTiming,
  useFonts,
  useLanguages,
  useProject,
  useQuiet,
  useRecipes,
  useStickerCatalogue,
  useTextStyles,
  useUpload,
  useVoices,
} from '../../api/queries'
import { assetUrl } from '../../api/client'
import { Arriving } from '../../features/make/Arriving'
import { cssFamily, languageOf, registerFonts } from '../fonts'
import { SHAPES, shapeOf, shapeWord } from '../data'
import type { Studio } from '../live'
import { useFindReplace } from '../FindReplace'
import { Bar, videoMeta } from '../../features/make/Bar'
import { comboText } from '../Keys'
import {
  IconBackground,
  IconBlur,
  IconCaptions,
  IconClose,
  IconEar,
  IconInfo,
  IconKeep,
  IconLines,
  IconMusic,
  IconPlay,
  IconSpeak,
  IconSticker,
  IconType,
} from '../icons'
import { CommandBar, type Command } from '../CommandBar'
import { UNSPACED } from '../cut'
import {
  BlurArea,
  CaptionPage,
  ExportFrame,
  LayerBox,
  PeekCaption,
  SafeArea,
  StickerBox,
  exportPx,
} from './captions/Preview'
import { CutLine, Insert, Row } from './captions/Row'
import {
  ClipLane,
  MusicLane,
  VoiceOverLane,
  type MusicPlacement,
  Now,
  STEP_NAME,
  type Step,
  StickerLane,
  Timeline,
  placementOf,
} from './captions/Timeline'
import {
  DUB_FADE_MS,
  useDubTrack,
  useMusicTrack,
  useOriginalLevel,
  useVoiceOvers,
} from './captions/audio'
import { useHistory } from './captions/history'
import { useBackdrop, useCard, useFraming, usePanels } from './captions/framing'
import { ExportMenu } from './captions/ExportMenu'
import { AudioPane, LinePane, LookPane, SelectionPane, VoicePane } from './captions/inspector'
import { useBlurs, useTextLayers } from './captions/layers'
import { useStickers } from './captions/stickers'
import { useClipPlayer, usePlaybackKeys, useTransport } from './captions/playback'
import { TimeBar, VoiceLane } from './captions/timebar'
import { useTranscriptCut } from './captions/transcriptCut'
import { CleanupCard, PaceCard, WordsHead, WordsPeeks } from './captions/words'
import { useLineFocus, useRetime } from './captions/timing'
import { useViewZoom } from './captions/view'
import { useFillBelow, useTimelineFit, useTimelineHeight } from './captions/height'
import {
  type Cue,
  type Framing,
  backgroundPicture,
  bandsOf,
  burntIn,
  clipAt,
  inside,
  lineIn,
  onFrame,
  onPicture,
  placeIn,
  placedIn,
  placedOf,
  lineCeiling,
  mergeWindows,
  PUSHED_LEAST_MS,
  rushedAt,
  voiceOverWindows,
} from './captions/model'
import {
  BackgroundPanel,
  BlurPanel,
  Glossary,
  PicturePicker,
  ShapePicker,
  StickerPanel,
  TextLayers,
  languageName,
  stickerKindName,
  type PictureSlot,
} from './captions/panels'

/** What the inspector shows — the line on screen, or one of the panels opened from it. */
type Pane = 'line' | 'voice' | 'audio' | 'look' | 'text' | 'sticker' | 'blur' | 'background' | 'keep'
const PANE_NAMES: Record<Pane, string> = {
  line: 'Line',
  voice: 'Voice',
  audio: 'Original sound and music',
  look: 'Captions',
  text: 'Text on the video',
  sticker: 'Stickers',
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
  //: Started from its sound, and opened (from Projects, say) before its video was attached:
  //: the lines are here, the picture is not — said above the editor, with the way to bring it.
  const owned = useProject(s.projectId)
  const hearsAhead = Boolean(useRecipes().data?.find((r) => r.id === s.recipe)?.hears_ahead)
  const awaitingVideo = Boolean(owned.data && hearsAhead && !owned.data.source_asset_id)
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
      //: Only when one row: the layout for two is the one every editor already has cached.
      ...(s.captionRows === 1 ? { rows: 1 as const } : {}),
    },
    layoutVersion,
  ).data

  //: Whether the video has been cut at all — then "comes back whole" is no longer true.
  const edited = Boolean(
    placed &&
      !(placed.length === 1 && placed[0]!.in_ms === 0 && placed[0]!.asset_id === own &&
        (s.sequence?.videos.find((v) => v.asset_id === own)?.duration_ms ?? 0) <= placed[0]!.out_ms),
  )

  //: Undo and Redo: a cut, with any caption text it changed; a line moved or trimmed; the
  //: music moved or trimmed. Put back by `restore`, below.
  const history = useHistory<Step>()
  const { undos, redos } = history
  const { placeCue, retimeCue } = useRetime(cues, s.setCueTime, history)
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
  //: A dub's lines its voice is cut off in, marked red in the list to review and fix. One
  //: reworded or retimed since drops off by itself (`dubtrack.cut_lines`); the rest stay.
  const cutLines = useMemo(() => new Set(s.voiceCutLines), [s.voiceCutLines])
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
  //: The upload's sound with its voices taken out, under the dub — see `useDubTrack`.
  const keptEl = useRef<HTMLAudioElement>(null)
  //: The upload the video element holds, stepping over the cuts — see `captions/playback.ts`.
  const player = useClipPlayer({
    video,
    placed,
    own: s.sourceAssetId,
    proxyOf: (id) => s.sequence?.videos.find((v) => v.asset_id === id)?.proxy_asset_id,
    duration,
    setAt,
  })
  const { clipNow, playingLink, playingSrc, vidState, reloadVideo, follow, pendingSeek } = player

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
  //: The playing upload's sound with its voices taken out, when the dub keeps that under the
  //: voice and this upload has one; otherwise its own sound is muted under each line.
  const keptSound =
    dubbing && s.dubAudio.original === 'background'
      ? (s.backgrounds[clipNow?.asset_id ?? own ?? ''] ?? null)
      : null
  //: Where the voice speaks in the upload playing now, in that upload's own time — the video
  //: element's clock. Merged where lines nearly touch, as the export merges them (250ms).
  const spokenWindows = useMemo(() => {
    //: Muted throughout: no windows, so the hook mutes the original for the whole video —
    //: also when its voiceless copy plays in its place.
    if (!dubbing || s.dubAudio.original === 'off' || keptSound) return null
    //: Left as it is: nothing silenced, the voice laid over the original.
    if (s.dubAudio.original === 'kept') return []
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
  }, [dubbing, clipNow?.asset_id, own, s.scenes, s.dubAudio.original, keptSound])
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
  //: The creator's own voice-overs (`useVoiceOvers`), on any video with footage of its own: a
  //: subtitled one, or a dub — whose voice and kept sound go down under them with the video's,
  //: as they do in the export. Not a narration, which is its voice from start to end.
  const voiceOverEl = useRef<HTMLAudioElement>(null)
  const voicesOver = !narrating
  useVoiceOvers(voiceOverEl, video, {
    pieces: s.dubAudio.voiceovers,
    clock: musicClock,
    floor: s.dubAudio.under_voiceover,
    total: duration,
    on: voicesOver,
    also: [speech, keptEl],
  })
  //: The music dips under any voice: the dub's or narration's lines, and the creator's own.
  const underVoice = useMemo(
    () =>
      mergeWindows([
        ...voicedWindows,
        ...(voicesOver ? voiceOverWindows(s.dubAudio.voiceovers, duration) : []),
      ]),
    [voicesOver, voicedWindows, s.dubAudio.voiceovers, duration],
  )
  const musicEl = useRef<HTMLAudioElement>(null)
  const musicProblem = useMusicTrack(musicEl, {
    //: Any lane's: under a voice, or under the video's own sound.
    music: s.dubAudio.music,
    clock: musicClock,
    total: duration,
    windows: underVoice,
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
    under: keptSound,
    underEl: keptEl,
    underLevel: s.dubAudio.volume,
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
  const framable =
    natural !== null && (narrating ? Boolean(beat?.pictureUrl) : Boolean(s.sourceVideo))
  //: The preview's magnifier, and the footage's framing in the shape on screen — see
  //: `captions/view.ts` and `captions/framing.ts`.
  const { view, viewNow, fit, zoomView } = useViewZoom()
  //: The editor's own box: filled to the window's bottom, and what the timeline is a share of.
  const editorBox = useRef<HTMLDivElement>(null)
  useFillBelow(editorBox)
  useTimelineFit(editorBox)
  const timeline = useTimelineHeight(editorBox)
  const framing = useFraming({
    natural,
    ratio,
    shape,
    narrating,
    saved: s.framing[shape] as Partial<Framing> | undefined,
    setFraming: s.setFraming,
    framable,
    viewNow,
  })
  const { frame, moving, box, filled, controls: framingControls, grab, grabPanel, stage } = framing
  //: The blurred backdrop, mirrored with the picture: it is a centred cover, so turning its
  //: canvas is the export's `hflip` before the backdrop is made.
  const mirrored = frame.flip ? { transform: 'scaleX(-1)' } : undefined
  //: With three panels the picture and its backdrop are framed in the middle band.
  const bands = bandsOf(frame)
  const backdropStyle = {
    ...mirrored,
    //: `inset: 0` in the stylesheet: with a height as well, its bottom gives way.
    ...(frame.panels ? { top: `${bands.side * 100}%`, height: `${bands.mid * 100}%` } : {}),
  }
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
  //: The blurred background, from the footage or the narration's picture on screen — its
  //: clip, or the still as loaded.
  const { canvas: backdrop, blurring } = useBackdrop({
    on: Boolean(box),
    frame,
    natural,
    ratio: ratio / bands.mid,
    source: () => (narrating ? (beat?.pictureIsClip ? plate.current : stillPicture.current) : video.current),
    sourceKey: JSON.stringify([narrating, beat?.pictureUrl ?? null, beat?.pictureIsClip ?? false]),
  })
  //: The picture as a card — its glow and border, behind it, as the export draws them.
  const card = useCard({
    frame,
    box,
    ratio,
    source: () => (narrating ? (beat?.pictureIsClip ? plate.current : stillPicture.current) : video.current),
    sourceKey: JSON.stringify([narrating, beat?.pictureUrl ?? null, beat?.pictureIsClip ?? false]),
  })
  //: Three panels: the same moment above and below, laid over what of the picture hangs past
  //: the middle band, as the export crops it there.
  const panels = usePanels({
    frame,
    natural: box ? natural : null,
    ratio,
    source: () => (narrating ? (beat?.pictureIsClip ? plate.current : stillPicture.current) : video.current),
    sourceKey: JSON.stringify([narrating, beat?.pictureUrl ?? null, beat?.pictureIsClip ?? false]),
    urlOf: assetUrl,
  })
  /*
   * A picture for a side panel: uploaded, then put in the panel. Through a ref to the controls
   * as they are once it is up — the framing may have moved while the file was going up, and
   * putting it in with the framing from the click would undo that.
   */
  const panelUpload = useUpload()
  const [panelUp, setPanelUp] = useState<{
    which: PictureSlot | null
    problem: string | null
    at: PictureSlot | null
  }>({ which: null, problem: null, at: null })
  const controlsNow = useRef(framingControls)
  controlsNow.current = framingControls
  const onPanelFile = (which: PictureSlot, file: File) => {
    setPanelUp({ which, problem: null, at: null })
    panelUpload.mutateAsync(file).then(
      (up) => {
        if (which === 'background') controlsNow.current?.onBackgroundImage(up.asset_id)
        else controlsNow.current?.onPanelImage(which, up.asset_id)
        setPanelUp({ which: null, problem: null, at: null })
      },
      () =>
        setPanelUp({ which: null, problem: 'That picture could not be added. Try a PNG or JPEG.', at: which }),
    )
  }
  //: A function, called in the markup: `framingOn` is defined further down.
  const panelsOver = () =>
    panels ? (
    <>
      {(['top', 'bottom'] as const).map((which) => (
        <canvas
          key={which}
          ref={panels[which].canvas}
          className="ed-panel"
          data-panel={which}
          data-framing={framingOn || undefined}
          title={framingOn ? 'Drag to choose what this panel shows · scroll to zoom' : undefined}
          onPointerDown={grabPanel(which, panels[which].ratio)}
          style={panels[which].style}
        />
      ))}
    </>
  ) : null
  //: The background picture, when that is the background: covering the frame — the middle
  //: band with three panels — centred and never mirrored, as the export lays it.
  const behindPicture = box ? backgroundPicture(frame) : null
  const cardBehind = (
    <>
      {behindPicture ? (
        <span
          className="ed-backdrop ed-backdrop-picture"
          aria-hidden
          style={{ ...backdropStyle, transform: undefined, backgroundImage: `url("${assetUrl(behindPicture)}")` }}
        />
      ) : null}
      {card.glow ? (
        <canvas
          ref={card.canvas}
          className="ed-card-glow"
          aria-hidden
          style={{ ...card.glow.style, ...mirrored }}
        />
      ) : null}
      {card.border ? (
        <span
          className="ed-card-border"
          aria-hidden
          style={{ ...card.border.style, background: frame.border_color }}
        />
      ) : null}
    </>
  )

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
  //: How far the words move to sit in the middle of their plate — `fonts.ink_shift` for this
  //: language and face, as the renderer applies it.
  const shiftOf = (l: TextLayerIn) => {
    const langs = fontData.data?.languages ?? []
    const code = languageOf(l.text ?? '', langs, s.planLanguage)
    return langs.find((x) => x.code === code)?.ink_shifts[l.typeface ?? 'sans'] ?? 0
  }
  //: Text on the video and blurs, edited in place and saved once the editing pauses — see
  //: `captions/layers.ts`. `seek` is defined further down; these call it only when a choice
  //: is made.
  const { layers, editLayers, chosenLayer, setChosenLayer, addLayer, placeTitle, chooseLayer, patchLayer, moveLayer, showing, spotOf } =
    useTextLayers({
      saved: s.textLayers,
      save: s.setTextLayers,
      shape,
      top: box ? box.top : null,
      head,
      seek: (ms) => seek(ms),
    })
  const { blurs, editBlurs, chosenBlur, setChosenBlur, blurTime, addBlur, patchBlur, chooseBlur, visibleBlurs } =
    useBlurs({
      saved: s.blurRegions,
      save: s.setBlurRegions,
      clipNow,
      placed,
      own,
      head,
      seek: (ms) => seek(ms),
    })
  //: Stickers — like, subscribe, the bell — timed on the finished video, as text layers are.
  const stickerCatalogue = useStickerCatalogue()
  const stickerOf = useMemo(
    () => new Map((stickerCatalogue.data ?? []).map((x) => [x.key, x])),
    [stickerCatalogue.data],
  )
  const {
    stickers,
    chosenSticker,
    setChosenSticker,
    addSticker,
    chooseSticker,
    patchSticker,
    moveSticker,
    removeSticker,
    showingStickers,
    stickerSpotOf,
  } = useStickers({
    saved: s.stickerLayers,
    save: s.setStickerLayers,
    shape,
    head,
    duration,
    seek: (ms) => seek(ms),
  })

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
    //: The line on screen — chosen in the list, or playing: Replace changes the match in it.
    active: live?.sceneId ?? null,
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

  //: Seek, play and pause, the picture under a timeline drag, and the keys.
  const { seek, toggle, peekAt, peekSeeked, peeks } = useTransport({
    video,
    head,
    playing,
    setPlaying,
    duration,
    player,
    dub,
  })
  usePlaybackKeys({ toggle, seek, head, duration, cues, live, retime })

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
  /*
   * On a dub, a line's end can be taken past the next line's start: the next line is pushed
   * along — its start moved, its end kept — rather than the end stopping there. The voice is
   * placed from the next line's moment (`speak.layout`), so this is how a line cut short is
   * given the time to be said whole; the voice follows by itself, for nothing.
   */
  const retimeLine = (id: string, startMs: number, durationMs: number, onFail?: () => void) => {
    const at = cues.findIndex((c) => c.id === id)
    const next = dubbing && at >= 0 ? cues[at + 1] : undefined
    const end = startMs + durationMs
    if (next && end > next.startMs) retimeCue(next.id, end, Math.max(PUSHED_LEAST_MS, next.endMs - end))
    retimeCue(id, startMs, durationMs, onFail)
  }
  const rowActs = useRef({
    seek,
    flip,
    text: s.setCaptionText,
    retime: retimeLine,
    keep: (term: string) => s.setGlossary([...s.glossary, term]),
    name: s.rememberName,
    remove: s.removeScene,
    insert: insertAfter,
  })
  rowActs.current = {
    seek,
    flip,
    text: s.setCaptionText,
    retime: retimeLine,
    keep: (term: string) => s.setGlossary([...s.glossary, term]),
    name: s.rememberName,
    remove: s.removeScene,
    insert: insertAfter,
  }

  //: A recap's dead air: where its voice is silent inside its lines, measured on the server
  //: once its voice exists — what the clean-up offers to cut there, in place of the film's own
  //: pauses (`cleanupOf`). Empty, not null, while unmeasured: still a recap, with nothing found.
  const recapTrack = recapping ? (s.scenes.find((x) => x.voAssetId)?.voAssetId ?? null) : null
  const quiet = useQuiet(s.projectId, recapTrack)
  const recapSilent = useMemo(
    () =>
      recapping
        ? (quiet.data?.spans ?? []).map((q) => ({ asset: q.asset_id, startMs: q.start_ms, endMs: q.end_ms }))
        : null,
    [recapping, quiet.data],
  )
  //: Editing by the transcript, the clean-up, and the clip edits — see `captions/transcriptCut.ts`.
  const {
    clips,
    canCut,
    picked,
    setPickedWords,
    naming,
    setNaming,
    cutNote,
    setCutNote,
    tokens,
    wordActs,
    pickedWords,
    pickedMs,
    cutPicked,
    editClips,
    remember,
    restoreCut,
    cleanup,
    chosenClip,
    setChosenClip,
    duplicateClip,
    deleteClip,
    moveClip,
    cutSelection,
    splitHere,
  } = useTranscriptCut({ s, own, placed, clipNow, narrating, recapSilent, history, head, seek: (ms) => seek(ms) })
  //: Another video after this one: Subtitle and Dub, which caption and voice what is said in
  //: each. A Clip is the best moments and a Recap a story told over it, and a joined video's
  //: lines are neither — the server refuses it for them too.
  const canJoin = canCut && (s.recipe === 'subtitle_only' || s.recipe === 'dub')
  /** Put a step back, returning how things are now — what the other of Undo and Redo restores. */
  const restore = (step: Step): Step | null => {
    if (step.kind === 'cut') return restoreCut(step)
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
  framing.now.current = framingOn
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
    { id: 'sticker', label: 'Stickers', icon: <IconSticker size={19} /> },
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
    setChosenSticker(null)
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
  const pickOnPicture = (p: 'text' | 'sticker' | 'blur' | 'look') => {
    if (p !== 'text') setChosenLayer(null)
    if (p !== 'sticker') setChosenSticker(null)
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
  const hasClean = Boolean(canCut && cleanup.found)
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
          ...(cleanup.canRemove
            ? [{ id: 'clean', group: 'Edit', label: cleanup.recap ? 'Remove silences in the recap' : 'Remove fillers and long pauses', hint: `${(cleanup.ms / 1000).toFixed(1)} s`, run: cleanup.remove }]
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
    { id: 'sticker', group: 'Panels', label: 'Add a sticker — like, subscribe', run: () => openPane('sticker') },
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

  //: The line the inspector is about, and its In and Out as last set there.
  //: In and Out push the next line along on a dub, as the row's timing does (`retimeLine`).
  const { focus, focusAt, focusIn, focusOut, stepFocus } = useLineFocus(cues, live, head, retimeLine)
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
    <div className="tk ed-page">
      {awaitingVideo && s.projectId ? (
        <div className="ed-arriving">
          <Arriving projectId={s.projectId} />
        </div>
      ) : null}
      {/* The task's bar, as on its first page: back, the video, the steps, Saved, then ⌘K, undo
          and redo, and the one white button, Export. */}
      <Bar
        s={s}
        here="captions"
        title={s.project || 'Untitled'}
        meta={videoMeta(s)}
        tools={
          <span className="ed2-top">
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
          </span>
        }
        next={
          <ExportMenu
            held={held}
            why={why}
            credits={s.exportCredits}
            resolution={s.exportResolution}
            quality={s.exportQuality}
            onResolution={s.setExportResolution}
            onQuality={s.setExportQuality}
            onExport={() => s.exportVideo(shape)}
            offered={s.exportHereOffered}
            where={s.exportWhere}
            onWhere={s.setExportWhere}
            making={s.exportMaking}
            onServer={() => s.exportOnServer(shape)}
            onDone={s.clearExportMaking}
            onStop={s.stopExportMaking}
          />
        }
      />
        <div
          ref={editorBox}
          className="ed ed2"
          style={timeline.height === null ? undefined : { ['--ed2-time-set' as string]: `${timeline.height}px` }}
          data-lane={recapping ? 'recap' : narrating ? 'narrate' : 'edit'}
          data-sheet={sheet}
          data-inspect={inspectOpen ? undefined : 'closed'}
          data-words={wordsOpen ? undefined : 'closed'}
          data-playing={playing || undefined}
        >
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
              <WordsHead
                title={recapping ? 'Check the recap' : narrating ? 'A picture for every line' : 'What was said'}
                intro={
                  recapping
                    ? 'Read it once. Every word you fix here is free; the voice is made after.'
                    : narrating
                      ? 'Your photos and clips, matched to the words. Swap any of them.'
                      : null
                }
                fullMs={fullMs}
                duration={duration}
                finding={finding}
                onFind={() => setFinding((v) => !v)}
                onHide={() => (onPhone() ? setSheet(null) : setWordsOpen(false))}
              />
              {/* The clean-up and the pace, folded to one row of toggles over the lines. */}
              <WordsPeeks
                clean={
                  hasClean
                    ? {
                        count: cleanup.fillers + cleanup.pauses,
                        found: cleanup.found,
                        kept: cleanup.kept.size,
                        ms: cleanup.ms,
                        open: cleanOpen,
                        onToggle: () => setCleanOpen((v) => !v),
                      }
                    : null
                }
                pace={hasPace ? { tooFast: tooFast.size, open: paceOpen, onToggle: () => setPaceOpen((v) => !v) } : null}
              />
              {hasClean && cleanOpen ? (
                <CleanupCard
                  fillers={cleanup.fillers}
                  pauses={cleanup.pauses}
                  ms={cleanup.ms}
                  kept={cleanup.kept}
                  marks={cleanup.marks()}
                  canRemove={cleanup.canRemove}
                  onToggle={cleanup.toggle}
                  onRemove={cleanup.remove}
                  onSeek={(ms) => seek(ms)}
                  recap={cleanup.recap}
                  gap={cleanup.gap}
                  onGap={cleanup.setGap}
                />
              ) : null}
              {hasPace && paceOpen ? (
                <PaceCard
                  tooFast={tooFast}
                  cutShort={cutShort}
                  cues={cues}
                  track={tracks[0]}
                  language={langs.data?.find((l) => l.code === s.planLanguage)?.english ?? s.planLanguage}
                  fixed={fixTiming.isSuccess}
                  fixing={fixTiming.isPending ? (fixTiming.variables ? 'reword' : 'timing') : null}
                  resetting={resetTiming.isPending}
                  canReset={Boolean(s.paceFixed)}
                  onFix={(reword) => fixTiming.mutate(reword)}
                  onReset={() => resetTiming.mutate()}
                  onSeek={(ms) => seek(ms)}
                />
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
                    //: On a dub it may push the next line along, which keeps a little of itself.
                    ceiling={lineCeiling(cues, i, duration, dubbing)}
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
                    unsaid={cutLines.has(cue.sceneId)}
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
                  {/* The upload's sound with its voices taken out, under the dub. */}
                  <audio ref={keptEl} hidden preload="auto" />
                  {/* The creator's own voice-overs — see `useVoiceOvers`. */}
                  <audio ref={voiceOverEl} hidden preload="auto" />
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
                      {blurring ? (
                        <canvas ref={backdrop} className="ed-backdrop" aria-hidden style={backdropStyle} />
                      ) : null}
                      {cardBehind}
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
                          style={placedIn(box, frame.flip)}
                        />
                      ) : beat?.pictureUrl ? (
                        <span
                          className="ed-plate-still"
                          data-framed={box ? true : undefined}
                          data-moving={moving ? true : undefined}
                          title={box && framingOn ? 'Drag to move · scroll to zoom' : undefined}
                          data-framing={(box && framingOn) || undefined}
                          onPointerDown={grab}
                          style={{ backgroundImage: `url("${beat.pictureUrl}")`, ...placedIn(box, frame.flip) }}
                        />
                      ) : (
                        <span className="ed-novideo">
                          <IconInfo size={20} />
                          <span>No picture on this line yet.</span>
                        </span>
                      )}
                      {panelsOver()}
                      {/* Regions on whatever picture is showing, timed on the narration. */}
                      {box && blurs.length ? (
                        <BlurArea
                          box={box}
                          flip={frame.flip}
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
                    {blurring ? (
                      <canvas ref={backdrop} className="ed-backdrop" aria-hidden style={backdropStyle} />
                    ) : null}
                    {cardBehind}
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
                      style={placedIn(box, frame.flip)}
                      onTimeUpdate={(e) => follow(e.currentTarget)}
                      onPlay={() => setPlaying(true)}
                      onPause={() => setPlaying(false)}
                      onLoadedData={player.onLoadedData}
                      onSeeked={peekSeeked}
                      //: Once more by itself; after that the button below.
                      onError={player.onError}
                    />
                    {panelsOver()}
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
                        flip={frame.flip}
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
                        {/* Over the text layers and under the caption, as the export draws them. */}
                        {showingStickers.map((l) => {
                          const st = stickerOf.get(l.sticker)
                          return st ? (
                            <StickerBox
                              key={l.id}
                              layer={l}
                              sticker={st}
                              spot={stickerSpotOf(l)}
                              short={short}
                              head={head}
                              playing={playing}
                              chosen={chosenSticker === l.id}
                              onPick={() => {
                                setChosenSticker(l.id)
                                pickOnPicture('sticker')
                              }}
                              onMove={(spot) => moveSticker(l.id, spot)}
                              onSize={(size) => patchSticker(l.id, { size })}
                            />
                          ) : null
                        })}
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
                <SelectionPane
                  s={s}
                  count={picked.size}
                  ms={pickedMs}
                  text={pickedText}
                  into={
                    intoCode
                      ? { code: intoCode, name: languageName(langs.data?.find((l) => l.code === intoCode), intoCode) }
                      : null
                  }
                  naming={naming}
                  onClear={() => setPickedWords(new Set())}
                  onCut={cutPicked}
                />
              ) : pane === 'line' ? (
                <LinePane
                  s={s}
                  focus={focus}
                  focusAt={focusAt}
                  focusIn={focusIn}
                  focusOut={focusOut}
                  cues={cues}
                  duration={duration}
                  tracks={tracks}
                  voiced={voiced}
                  voiceNow={voiceNow}
                  rushed={focusRushed}
                  rate={focusRate}
                  looks={looks}
                  close={closeInspect}
                  onStep={stepFocus}
                  onSeek={(ms) => seek(ms)}
                  onHear={hearLine}
                  onOpen={openPane}
                  onAddFirst={() => insertAfter(-1)}
                />
              ) : (
                <div className="ed2-pane">
                  {/* Named, with no way back: the rail's Line is the way back. */}
                  <header className="ed2-pane-head">
                    <b>{PANE_NAMES[pane]}</b>
                    {closeInspect}
                  </header>
                  {pane === 'look' ? (
                    <LookPane
                      s={s}
                      lines={cues.length}
                      duration={duration}
                      onCover={(level) => cover.mutate(level)}
                      typefaces={fontData.data?.typefaces ?? []}
                      styles={textStyles.data ?? []}
                      tracks={tracks}
                      languages={(langs.data ?? []).filter((l) => l.can_render)}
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
                  ) : null}
                  {/*
                   * Words left as written when translated, and names spelled one way across a
                   * series: their own panel, being the channel's rather than this video's look.
                   */}
                  {pane === 'keep' ? keepCard : null}
                  {pane === 'voice' ? (
                    <VoicePane
                      s={s}
                      lines={cues.length}
                      lastEndMs={cues.at(-1)?.endMs ?? 0}
                      cues={cues}
                      voiced={voiced}
                      dubbing={dubbing}
                      narrating={narrating}
                      recapping={recapping}
                      onGoToLine={(cue) => {
                        seek(inside(cue.startMs, cue.endMs))
                        openPane('line')
                      }}
                    />
                  ) : null}
                  {pane === 'audio' ? (
                    <AudioPane
                      s={s}
                      narrating={narrating}
                      dubbing={dubbing}
                      voiced={voiced}
                      musicProblem={musicProblem}
                      onPlaceMusic={placeMusic}
                      playhead={() => musicClock.current.now()}
                      onSeek={(ms) => seek(ms)}
                    />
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
                      onRemove={(id) => {
                        //: A voice-over's words go by hiding them on the piece: the server
                        //: keeps its layer while the piece shows them.
                        const of = layers.find((l) => l.id === id)?.voiceover
                        if (of)
                          s.setDubAudio({
                            ...s.dubAudio,
                            voiceovers: s.dubAudio.voiceovers.map((p) =>
                              p.id === of ? { ...p, show_text: false } : p,
                            ),
                          })
                        editLayers(layers.filter((l) => l.id !== id))
                      }}
                      titles={s.titles}
                      onSaveTitle={s.saveTitle}
                      onUseTitle={placeTitle}
                      onForgetTitle={s.forgetTitle}
                    />
                  ) : null}
                  {pane === 'sticker' ? (
                    <StickerPanel
                      catalogue={stickerCatalogue.data ?? []}
                      stickers={stickers}
                      chosen={chosenSticker}
                      head={head}
                      duration={duration}
                      onChoose={chooseSticker}
                      onAdd={addSticker}
                      onPatch={patchSticker}
                      onRemove={removeSticker}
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
                      framing={
                        framingControls && {
                          ...framingControls,
                          onPanelFile,
                          panelUploading: panelUp.which,
                          panelProblem: panelUp.problem,
                          panelProblemAt: panelUp.at,
                        }
                      }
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
              {/* Its top edge: drag it, or arrow keys, for more picture or more lanes. */}
              <div className="ed2-time-grip" {...timeline.grip} />
              <TimeBar
                edits={
                  canCut
                    ? {
                        onSplit: splitHere,
                        onCut: cutSelection,
                        words: picked.size > 0,
                        canCut: picked.size > 0 || Boolean(clips && clips.length > 1),
                        onDuplicate: duplicateClip,
                      }
                    : null
                }
                join={canJoin ? { busy: s.joining, onAdd: (files) => void addVideo(files) } : null}
                transport={transport}
                history={
                  canCut || undos.length || redos.length
                    ? { canUndo: undos.length > 0, canRedo: redos.length > 0, onUndo: undoLast, onRedo: redoLast }
                    : null
                }
                zoom={tlZoom}
                onZoom={setTlZoom}
              />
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
                      <VoiceLane
                        cues={cues}
                        dragged={dragged}
                        duration={duration}
                        hearing={hearDub}
                        working={dub.working}
                        stale={s.voiceState === 'stale'}
                      />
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
                  //: The creator's own voice-overs, on any video with footage of its own.
                  ...(voicesOver
                    ? [
                        {
                          id: 'voiceovers',
                          label: 'Your voice',
                          off: !s.dubAudio.voiceovers.length,
                          title: 'Your voice over the video — drag a piece to move it',
                          onLabel: () => openPane('audio'),
                          node: s.dubAudio.voiceovers.length ? (
                            <VoiceOverLane
                              pieces={s.dubAudio.voiceovers}
                              total={duration}
                              onSeek={seek}
                              onMove={(id, at_ms) =>
                                s.setDubAudio({
                                  ...s.dubAudio,
                                  voiceovers: s.dubAudio.voiceovers.map((p) =>
                                    p.id === id ? { ...p, at_ms } : p,
                                  ),
                                })
                              }
                            />
                          ) : (
                            <button
                              type="button"
                              className="ed2-lane-ask"
                              onPointerDown={(e) => e.stopPropagation()}
                              onClick={() => goTo('audio')}
                            >
                              + Add your voice
                            </button>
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
                  //: Only once there is a sticker: a lane on every video for a thing most never
                  //: use took a row from the captions. The rail's Stickers is how one is added.
                  ...(stickers.length
                    ? [
                        {
                          id: 'stickers',
                          label: 'Stickers',
                          title: 'Stickers on the video',
                          onLabel: () => goTo('sticker'),
                          node: (
                            <StickerLane
                              stickers={stickers}
                              nameOf={(l) => {
                                const st = stickerOf.get(l.sticker)
                                return st ? stickerKindName(st.kind) : 'Sticker'
                              }}
                              total={duration}
                              chosen={chosenSticker}
                              onChoose={(id) => {
                                setChosenSticker(id)
                                pickOnPicture('sticker')
                              }}
                              onSeek={seek}
                              onTime={(id, start_ms, end_ms) => patchSticker(id, { start_ms, end_ms })}
                            />
                          ),
                        },
                      ]
                    : []),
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
    </div>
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

