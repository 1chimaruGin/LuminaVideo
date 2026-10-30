/**
 * The live view model.
 *
 * Presents the same shape `useStudio` did, so the sixteen screens did not need rewriting —
 * but every field behind it is the real API now. That equivalence is the point: the mock was
 * built against the backend's Plan/Scene model precisely so this swap would be a data change
 * rather than a redesign.
 *
 * Three things this deliberately does not do:
 *
 *   - It does not fall back to mock rows when a request fails. Fake data in the real app is
 *     how you ship a demo that does not work; a failed load says it failed.
 *   - It does not keep its own copy of server state. A job that takes minutes can change a
 *     scene while the user is looking at it, so anything the server owns is read through
 *     TanStack Query and invalidated after a mutation.
 *   - It does not assume a mutation succeeded. Jobs outlive the tab: an action enqueues, and
 *     the next read tells the truth.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { useQueryClient } from '@tanstack/react-query'

import type {
  BlurIn,
  ClipIn,
  DubMusic,
  FramingIn,
  SceneOut,
  TextLayerIn,
} from '@lumina/client'

import { assetUrl, currentToken, setToken, forgetMediaCookie } from '../api/client'
import { useMediaLink } from '../api/media'
import { isSignedOut, messageOf } from '../api/errors'
import { shortfallOf, type Shortfall } from '../api/errors'
import { useSessionEnded } from '../api/signals'
import {
  failedOf,
  runningOf,
  useProject,
  useAddScene,
  useCredits,
  useDeleteScene,
  useDraft,
  useEditScene,
  useSetFraming,
  useSetEditShape,
  useGenerateVoice,
  useSwitchLane,
  useSetDubAudio,
  useRenameProject,
  useSetTexts,
  useSetBlurs,
  useSequence,
  useSetSequence,
  useChoosePicture,
  useChooseMoments,
  useJoinClip,
  useEditLines,
  useShiftCues,
  useResetShift,
  useTracks,
  useSetTracks,
  usePlan,
  useUpload,
  useProjects,
  useRecipes,
  useRegenerate,
  useRenders,
  useSession,
  useStartRender,
  useUpgrade,
} from '../api/queries'
import { screenFor, stepsFor } from './data'
import { useKit } from './kit'
import {
  NEEDS_PROJECT,
  opening,
  parseRoute,
  PROJECT_KEY,
  remembered,
  routeFor,
  SCREEN_KEY,
} from './route'
import { beatsOf, DEFAULT_STAGES, formatsOf, progressOf, toScene } from './rows'
import { toastError } from './toasts'
import { transition } from './transition'
import type { Beat, Scene, Screen } from './data'

/** The tier a "finish this scene" upgrade buys. Never implicit — the user picks the scenes. */
const UPGRADE_TIER = 'mid_video'

export function useLiveStudio() {
  const [screen, setScreen] = useState<Screen>(opening)
  //: How many history entries this session pushed. Zero means the browser has nothing of ours
  //: to go back to — a reload straight onto a deep screen — and `back` must not call
  //: `history.back()`, which would leave the site.
  const pushes = useRef(0)
  const [projectId, setProjectIdRaw] = useState<string | null>(() => remembered(PROJECT_KEY))
  //: Read by `go`, which is stable across renders and would otherwise see the id it closed over.
  const projectRef = useRef<string | null>(projectId)
  projectRef.current = projectId
  const [openScene, setOpenScene] = useState<string | null>(null)
  const [chosen, setRecipe] = useState('explainer')
  const [seriesMemory, setSeriesMemory] = useState(true)
  /**
   * The title the next brief follows on from, set by the Studio home's "Next episode".
   *
   * Read once, when the brief opens, which writes it into the box as the same follow-up line
   * the brief's own "Following on from something?" row writes. Not persisted: it is a hand-off
   * between two screens, not a setting.
   */
  const [followOn, setFollowOn] = useState<string | null>(null)
  const [beats, setBeats] = useState<Beat[]>([])
  /** The plan the beats were seeded from, so an edit is never clobbered by a refetch. */
  const seeded = useRef<string | null>(null)
  /** Which scenes are marked to finish. Local: the server has no opinion about a selection. */
  const [picked, setPicked] = useState<ReadonlySet<string>>(() => new Set())
  /** The last "not enough credits", so a screen can say how far short rather than "failed". */
  const [shortfall, setShortfall] = useState<Shortfall | null>(null)

  const qc = useQueryClient()
  const session = useSession()
  //: The server ended the session; signed out at once, before the cache has caught up.
  const ended = useSessionEnded()
  //: Read by the failure handlers, which are created once and must see the screen as it is.
  const screenRef = useRef(screen)
  screenRef.current = screen
  const projects = useProjects()
  //: Loaded before the lane is worked out, because it is what answers that question.
  const plan = usePlan(projectId)

  /**
   * Which lane this session is in.
   *
   * The *project's* answer whenever there is a project, and only otherwise the one picked on
   * the Start screen. It used to be local state alone, so a page reload reset it to
   * "explainer" while the loaded project was still a subtitle job — and since the funnel is
   * chosen by lane, the creator was sent to the Script screen of a lane they were not in,
   * showing their subtitle lines as beats to rewrite.
   *
   * The *plan* is asked first, and that ordering is the fix for the second version of the
   * same bug. Reading only the project list meant the lane was unknown until a request that
   * has nothing to do with the open project came back — and until it did, `chosen` answered
   * "explainer" for every project on a fresh load. A Dub project therefore rendered as the
   * Subtitle editor, headed "Subtitles", offering to burn in captions, with no voice
   * controls, for as long as a list of every project on the channel took to arrive. The plan
   * is the request this screen is already waiting on, so its answer arrives with the words
   * it describes.
   */
  const recipe = useMemo(
    () =>
      (projectId ? plan.data?.recipe : null) ??
      projects.data?.find((p) => p.id === projectId)?.recipe ??
      chosen,
    [plan.data, projects.data, projectId, chosen],
  )

  //: The remembered screen is restored before the project has loaded, so it can be a step
  //: from a different lane. Corrected once the lane is known rather than left stranded.
  useEffect(() => {
    setScreen((was) => screenFor(was, recipe))
  }, [recipe])
  /*
   * Projects whose words have been checked: the creator went past the Words page (to the
   * editor or the export) on a lane that has one. Read off where they have been, so landing
   * on the editor from the project list counts too.
   */
  const [wordsChecked, setWordsChecked] = useState<ReadonlySet<string>>(() => new Set())
  useEffect(() => {
    if (!projectId || wordsChecked.has(projectId)) return
    const steps = stepsFor(recipe)
    const words = steps.indexOf('recipe')
    if (!steps.includes('captions') || words < 0) return
    if (steps.indexOf(screen) > words) setWordsChecked((had) => new Set(had).add(projectId))
  }, [projectId, recipe, screen, wordsChecked])
  const credits = useCredits()
  const renders = useRenders(projectId)
  //: The upload, from wherever it is stored — near the viewer when that is object storage.
  const sourceLink = useMediaLink(plan.data?.source_asset_id)
  //: An export settles its credits when it finishes — committed if it was made, refunded if
  //: it failed — so the balance is asked again whenever the number still being made drops.
  const unfinished = (renders.data ?? []).filter(
    (r) => r.status !== 'ready' && r.status !== 'failed',
  ).length
  const wasUnfinished = useRef(unfinished)
  useEffect(() => {
    if (unfinished < wasUnfinished.current) void qc.invalidateQueries({ queryKey: ['credits'] })
    wasUnfinished.current = unfinished
  }, [unfinished, qc])
  const lanes = useRecipes()
  const {
    channel,
    language,
    captionStyle,
    watermark,
    logoAssetId,
    voiceReady,
    setLanguage,
    setWatermark,
    setLogo,
    setCaptionStyle,
    glossary,
    names,
    setGlossary,
    setNames,
    rememberName,
    captionBottom,
    captionWidth,
    captionX,
    captionPicX,
    captionPicBottom,
    captionScale,
    captionKaraoke,
    setCaptionKaraoke,
    captionTypeface,
    setCaptionTypeface,
    captionColor,
    captionBold,
    captionItalic,
    captionBackground,
    captionBackgroundOpacity,
    captionShadow,
    captionShadowBlur,
    captionRing,
    captionRingWidth,
    captionHighlight,
    setCaptionColor,
    setCaptionBold,
    captionStroke,
    setCaptionStroke,
    setCaptionFormat,
    captionStrokeWidth,
    setCaptionStrokeWidth,
    setCaptionScale,
    setCaptionBox,
    setCaptionBottom,
    setCaptionSpot,
  } = useKit(projectId)

  const addSceneMutation = useAddScene(projectId)
  const deleteSceneMutation = useDeleteScene(projectId)

  /*
   * Where the picture sits in each export shape — `{x, y, zoom}` keyed by aspect.
   *
   * On the project rather than the channel: it is a fact about *this* footage. Where a face is
   * in one interview says nothing about the next one.
   */
  /** Rename the video. Its name only — nothing is re-planned or re-rendered. */
  const renameMut = useRenameProject(projectId)
  const renameProject = useCallback(
    (title: string) => {
      const next = title.trim()
      if (next) renameMut.mutate(next.slice(0, 80))
    },
    [renameMut],
  )
  const setFramingMut = useSetFraming(projectId)
  const project = projects.data?.find((p) => p.id === projectId)
  const framing = project?.framing ?? {}
  const setFraming = useCallback(
    (aspect: string, f: FramingIn) => {
      if (!projectId) return
      const unit = (v: number | undefined) =>
        v === undefined ? null : Math.min(1, Math.max(0, Number(v.toFixed(4))))
      setFramingMut.mutate({
        aspect,
        framing: {
          x: unit(f.x) ?? 0.5,
          y: unit(f.y) ?? 0.5,
          zoom: Math.min(10, Math.max(1, Number((f.zoom ?? 1).toFixed(3)))),
          background: f.background === 'blur' || f.background === 'color' ? f.background : 'black',
          color: /^#[0-9a-fA-F]{6}$/.test(f.color ?? '') ? f.color : '#000000',
          //: How blurred the backdrop is, 0–100; 40 is the one blur there was before.
          blur: Math.min(100, Math.max(0, Math.round(f.blur ?? 40))),
        },
      })
    },
    [projectId, setFramingMut],
  )

  //: Text layers over the video — as many as the creator adds, like subtitles.
  const setTextsMut = useSetTexts(projectId)
  const textLayers = project?.texts?.layers ?? []
  const setTextLayers = useCallback(
    (layers: TextLayerIn[]) => {
      if (projectId) setTextsMut.mutate(layers)
    },
    [projectId, setTextsMut],
  )

  //: Regions of the footage to blur — old subtitles, logos — on the source picture.
  const setBlursMut = useSetBlurs(projectId)
  const blurRegions = project?.blurs?.regions ?? []
  const setBlurRegions = useCallback(
    (regions: BlurIn[]) => {
      if (projectId) setBlursMut.mutate(regions)
    },
    [projectId, setBlursMut],
  )

  /*
   * The edit: trims, cuts and joined videos. Only the projects made from the creator's own
   * footage have one — the others make their pictures. A clip's starts as its chosen moments
   * (`domain.plan.PLAYS_EDIT`).
   */
  const editable =
    recipe === 'subtitle_only' ||
    recipe === 'dub' ||
    recipe === 'recap' ||
    recipe === 'clip_long_video'
  const sequenceQuery = useSequence(projectId, editable)
  const setSequenceMut = useSetSequence(projectId)
  const setSequence = useCallback(
    (clips: ClipIn[]) => {
      if (projectId) setSequenceMut.mutate(clips)
    },
    [projectId, setSequenceMut],
  )
  //: Which moments a clip is made of — the server rebuilds its edit from them.
  const chooseMomentsMut = useChooseMoments(projectId)
  const chooseMoments = useCallback(
    (starts: number[]) => {
      if (projectId && starts.length) chooseMomentsMut.mutate(starts)
    },
    [projectId, chooseMomentsMut],
  )
  const uploadMut = useUpload()
  //: Narrate: which of the video's pictures shows under a line.
  const choosePictureMut = useChoosePicture(projectId)
  //: Fired and forgotten by the picker, so `mutate`: a failure is the cache's toast rather
  //: than a rejected promise nothing is waiting on.
  const choosePicture = useCallback(
    (sceneId: string, assetId: string) => choosePictureMut.mutate({ sceneId, assetId }),
    [choosePictureMut],
  )
  const joinMut = useJoinClip(projectId)
  /** Upload a video (and its subtitle file, if given) and join it onto the end. */
  const joinClip = useCallback(
    async (video: File, transcript?: File | null) => {
      const up = await uploadMut.mutateAsync(video)
      const srt = transcript ? await uploadMut.mutateAsync(transcript) : null
      await joinMut.mutateAsync({ asset_id: up.asset_id, transcript_asset_id: srt?.asset_id })
    },
    [uploadMut, joinMut],
  )

  //: Many lines at once — find-and-replace and its undo. Resolves once they have landed.
  const editLinesMut = useEditLines(projectId)
  const editLines = useCallback(
    (lines: { scene_id: string; text: string }[]) => editLinesMut.mutateAsync(lines),
    [editLinesMut],
  )

  const editScene = useEditScene(projectId)
  const shift = useShiftCues(projectId)
  const unshift = useResetShift(projectId)
  const tracks = useTracks(projectId)
  const setTracksMut = useSetTracks(projectId)
  const regenerate = useRegenerate(projectId)
  const upgradeScene = useUpgrade(projectId)
  const draft = useDraft(projectId)
  const startRender = useStartRender(projectId)

  /*
   * One `Scene` per server row, made again only when that row changed.
   *
   * A refetch keeps every unchanged row the identical object (TanStack's structural sharing),
   * but mapping them all through `toScene` threw that away: one line saved, and every line on
   * the screen was a new object, so every row in the editor re-rendered with its text boxes.
   */
  const sceneCache = useRef(new WeakMap<SceneOut, Scene>())
  const scenes = useMemo(() => {
    const cache = sceneCache.current
    return (plan.data?.scenes ?? []).map((row) => {
      const selected = picked.has(row.id)
      const was = cache.get(row)
      if (was && was.selected === selected) return was
      const made = toScene(row, selected)
      cache.set(row, made)
      return made
    })
  }, [plan.data, picked])

  /** Which stages this recipe runs, from the server rather than a table that can drift. */
  const stages = useMemo(
    () => lanes.data?.find((l) => l.id === recipe)?.stages ?? DEFAULT_STAGES,
    [lanes.data, recipe],
  )

  /**
   * How far the work has got, per stage.
   *
   * Derived from the scenes and the renders rather than tracked separately: a progress
   * indicator with its own state is a progress indicator that can disagree with the thing it
   * is describing, and this one is read at a glance while jobs are landing.
   */
  const progress = useMemo(
    () => progressOf(scenes, renders.data, !!projectId && wordsChecked.has(projectId)),
    [scenes, renders.data, projectId, wordsChecked],
  )

  /**
   * Start the preview tier as soon as there is a plan to run it on.
   *
   * "Every scene is first generated cheaply — the user sees the whole video in seconds, for
   * almost nothing." That is the product's central mechanic, and it is not something to make
   * the creator ask for: landing on a storyboard of empty cards with a button labelled
   * "generate" puts a decision in front of them that has already been made.
   *
   * Guarded by plan id rather than a boolean, so switching projects drafts the new one and
   * re-rendering never re-enqueues. The enqueue is idempotent server-side too, but relying on
   * that alone would send a request per render.
   */
  /*
   * Why a paid action was refused.
   *
   * A shortfall is kept for the storyboard, whose action bar says how far short and offers
   * the credits screen. Everywhere else — the scene page, the preview, the editor where the
   * draft starts by itself — nothing would show it, so it is also a toast with the same way
   * out. Any other failure is a toast: these used to fail without a word.
   */
  const refused = useCallback((err: unknown) => {
    const short = shortfallOf(err)
    setShortfall(short)
    if (short && screenRef.current === 'board') return
    toastError(err, 'That did not work. Try again.')
  }, [])

  const drafted = useRef<string | null>(null)
  const currentPlan = plan.data
  useEffect(() => {
    if (!currentPlan || drafted.current === currentPlan.id) return
    //: A story waits to be read, with its cast and its exact price, until "Draw it".
    if (currentPlan.await_draw) return
    const untouched = currentPlan.scenes.every(
      (row) => row.state === 'draft' && !row.preview_asset_id,
    )
    if (!untouched) return
    drafted.current = currentPlan.id
    draft.mutate(undefined, { onError: refused })
  }, [currentPlan, draft, refused])

  /**
   * Seed the beats from the plan, once.
   *
   * Once, and not on every refetch: the plan query polls while scenes are landing, and
   * re-deriving the beats each time would wipe whatever the creator was in the middle of
   * typing. They are seeded when the plan first arrives and are theirs from then on.
   */
  useEffect(() => {
    if (!currentPlan || seeded.current === currentPlan.id) return
    seeded.current = currentPlan.id
    setBeats(beatsOf(currentPlan.scenes))
  }, [currentPlan])

  /** Push the edited script back onto the scenes it came from. */
  const saveBeats = useCallback(() => {
    for (const beat of beats) {
      if (!beat.sceneId) continue
      const scene = currentPlan?.scenes.find((row) => row.id === beat.sceneId)
      if (scene && scene.script_line !== beat.text) {
        editScene.mutate({ sceneId: beat.sceneId, patch: { script_line: beat.text } })
      }
    }
  }, [beats, currentPlan, editScene])

  /**
   * Remember which project is open, across reloads.
   *
   * "The app must survive a closed tab" is a hard requirement in `design-brief.md`, and jobs
   * run for minutes — so closing the tab while a draft renders is the *expected* behaviour,
   * not an edge case. The id is kept so the storyboard, the editor and Deliver all resolve to
   * the right project when they are opened; the app no longer navigates into it by itself.
   */
  const setProjectId = useCallback((id: string | null) => {
    setProjectIdRaw(id)
    projectRef.current = id
    try {
      if (id) localStorage.setItem(PROJECT_KEY, id)
      else localStorage.removeItem(PROJECT_KEY)
    } catch {
      /* private windows and blocked site data both throw; the project is simply not kept */
    }
    //: A project made on the screen it was asked for from — a dub's words, read on the form
    //: that took the video — gets its address there and then, not at the next step: `#/recipe`
    //: alone names no project, and a reload or a shared link from it lost the video.
    try {
      const at = /^#\/(?:p\/[0-9a-f-]{36}\/)?([a-z]+)/.exec(window.location.hash)?.[1] as
        Screen | undefined
      if (id && at && NEEDS_PROJECT.has(at) && !window.location.hash.includes(id)) {
        window.history.replaceState(
          { ...(window.history.state ?? {}), screen: at, projectId: id },
          '',
          routeFor(at, id),
        )
      }
    } catch {
      /* a sandboxed frame can refuse; the address simply stays as it was */
    }
  }, [])

  const go = useCallback((next: Screen) => {
    try {
      localStorage.setItem(SCREEN_KEY, next)
    } catch {
      /* nothing is kept; the app still works, it just reopens on Start */
    }
    transition(() => setScreen(next))
    /*
     * One history, the browser's, with an address on every entry.
     *
     * The app used to keep a stack of its own beside the browser's and pop only one of them
     * on the way back, so once the browser's entries ran out the arrow fell through to stale
     * entries and bounced between two screens forever. The browser's stack is the stack; the
     * entry carries the screen and the project so `popstate` can restore both.
     */
    try {
      window.history.pushState(
        { screen: next, projectId: projectRef.current },
        '',
        routeFor(next, projectRef.current),
      )
      pushes.current += 1
    } catch {
      /* a sandboxed frame can refuse; in-app navigation still works */
    }
  }, [])

  const back = useCallback(() => {
    /*
     * Through the browser when this session put something there, so its back button and the
     * app's are one action rather than two stacks that drift apart.
     *
     * Not when it did not: a reload lands straight on a remembered screen with no entries of
     * ours behind it, and `history.back()` would then take the creator off the site. Then the
     * arrow means "up": the previous step of the funnel, or home.
     */
    if (pushes.current > 0) {
      //: Not decremented here — `popstate` does it, and that fires for the browser's own back
      //: button too. Counting in both places would drift the moment a creator used either.
      window.history.back()
      return
    }
    const steps = stepsFor(recipe)
    const at = steps.indexOf(screen)
    const up = at > 0 ? steps[at - 1] : undefined
    go(up ?? 'home')
  }, [recipe, screen, go])

  /*
   * The browser's back and forward, driving the same screen state.
   *
   * The entry pushed by `go` carries the screen it moved to; an entry from before the app
   * loaded carries nothing, and the app's own stack answers instead.
   */
  useEffect(() => {
    const onPop = (e: PopStateEvent) => {
      pushes.current = Math.max(0, pushes.current - 1)
      const state = e.state as { screen?: Screen; projectId?: string | null } | null
      const to = state?.screen
        ? { screen: state.screen, projectId: state.projectId ?? null }
        : parseRoute(window.location.hash)
      const next = to ?? { screen: 'home' as Screen, projectId: null }
      transition(() => {
        if (next.projectId) setProjectId(next.projectId)
        setScreen(next.screen)
      })
      try {
        localStorage.setItem(SCREEN_KEY, next.screen)
      } catch {
        /* nothing is kept */
      }
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [setProjectId])

  //: Label the entry the app opened on, so going forward back into it restores the screen
  //: rather than falling through to the app's own stack.
  useEffect(() => {
    try {
      const first = opening()
      //: An address already naming this screen is kept whole: its query is the screen's
      //: (`#/generate?tool=script`) and the screen reads it after sign-in, not before.
      const kept = parseRoute(window.location.hash)?.screen === first
      window.history.replaceState(
        { screen: first, projectId: remembered(PROJECT_KEY) },
        '',
        kept ? window.location.hash : routeFor(first, remembered(PROJECT_KEY)),
      )
    } catch {
      /* a sandboxed frame can refuse */
    }
  }, [])

  const toggleScene = useCallback(
    (id: string) =>
      setPicked((current) => {
        const next = new Set(current)
        if (next.has(id)) next.delete(id)
        else next.add(id)
        return next
      }),
    [],
  )

  /**
   * Redo one scene.
   *
   * Fires and returns. The scene's own state moves to `previewing` server-side and the plan
   * query polls until it settles, which is what makes progress per-scene rather than one
   * global spinner.
   */
  const regen = useCallback(
    (id: string) => {
      regenerate.mutate({ sceneId: id }, { onError: refused })
    },
    [regenerate, refused],
  )

  /** Promote the marked scenes to real video generation. The upsell, per scene. */
  const upgrade = useCallback(() => {
    for (const id of picked) {
      upgradeScene.mutate({ sceneId: id, tier: UPGRADE_TIER }, { onError: refused })
    }
    setPicked(new Set())
  }, [picked, upgradeScene, refused])

  /**
   * Render one shape, or several.
   *
   * Several go in one request because the endpoint already takes a list. Calling a single
   * `useMutation` three times in a loop fires three requests whose pending and error state
   * all land on the same hook — so two of the three answers are unobservable, and a partial
   * failure looks exactly like a success.
   */
  const render = useCallback(
    (aspect: string | string[]) => {
      startRender.mutate(
        {
          aspects: Array.isArray(aspect) ? aspect : [aspect],
          caption_style: captionStyle,
          caption_bottom: captionBottom,
          caption_scale: captionScale,
          caption_width: captionWidth,
          caption_x: captionX,
          caption_pic_x: captionPicX,
          caption_pic_bottom: captionPicBottom,
          caption_karaoke: captionKaraoke,
          caption_typeface: captionTypeface,
          caption_color: captionColor,
          caption_bold: captionBold,
          caption_italic: captionItalic,
          caption_background: captionBackground,
          caption_background_opacity: captionBackgroundOpacity,
          caption_shadow: captionShadow,
          caption_shadow_blur: captionShadowBlur,
          caption_stroke: captionStroke,
          caption_stroke_width: captionStrokeWidth,
          caption_ring: captionRing,
          caption_ring_width: captionRingWidth,
          caption_highlight: captionHighlight,
        },
        //: An export costs credits now; a refusal for want of them is a number, not a fault.
        { onError: (err) => setShortfall(shortfallOf(err)) },
      )
    },
    [
      startRender,
      captionStyle,
      captionBottom,
      captionScale,
      captionWidth,
      captionX,
      captionPicX,
      captionPicBottom,
      captionKaraoke,
      captionTypeface,
      captionColor,
      captionBold,
      captionItalic,
      captionBackground,
      captionBackgroundOpacity,
      captionShadow,
      captionShadowBlur,
      captionStroke,
      captionStrokeWidth,
      captionRing,
      captionRingWidth,
      captionHighlight,
    ],
  )

  /*
   * Export: the video exactly as it stands in the editor, in the shape being edited — then the
   * delivery page, opened on that shape to show it being made and to download it.
   *
   * Pressing Export always makes one: that is what the button says. A file already made is
   * reached from the Exported tab, not by pressing Export again. One still being made is left
   * to finish rather than started twice.
   */
  const [exportShape, setExportShape] = useState<string | null>(null)

  /*
   * The shape the editor is on, kept with the project.
   *
   * It was the editor's own state, so every visit opened on "original" again — pick 9:16,
   * go to Words and back, and the preview had quietly changed shape under the captions
   * placed for it. "Original" is where a new upload starts; once a shape is picked, the
   * project keeps it, on any device.
   */
  /*
   * A dub's voice, generated when the creator asks — once the subtitles are how they want
   * them — and then on the timeline to play against the picture. `voiceState` says whether
   * it still says what the subtitles say: `stale` after a line, a timing or the voice changed.
   */
  const generateVoiceMut = useGenerateVoice(projectId)
  /*
   * The voice, a joined clip and a new caption language are made on the server after the
   * request has answered, so "working" lasts as long as their phase runs — and a phase that
   * stopped says why. Read off the project, which is polled while any runs.
   */
  const phased = useProject(projectId).data
  const voicing = generateVoiceMut.isPending || runningOf(phased, 'voice') !== null
  const voiceStopped = failedOf(phased, 'voice')?.error ?? null
  const joinRunning = runningOf(phased, 'join') !== null
  const joinStopped = failedOf(phased, 'join')?.error ?? null
  const tracksRunning = runningOf(phased, 'tracks') !== null
  const tracksStopped = failedOf(phased, 'tracks')?.error ?? null
  const generateVoice = useCallback(() => {
    if (projectId)
      generateVoiceMut.mutate(undefined, { onError: (err) => setShortfall(shortfallOf(err)) })
  }, [projectId, generateVoiceMut])

  //: A subtitled video becomes a dub — the voice tools appear — or a dub goes back to being
  //: subtitled. In place: the lines, edit and look are the project's, not the lane's.
  const switchLaneMut = useSwitchLane(projectId)
  const switchLane = useCallback(
    (to: 'dub' | 'subtitle_only') => {
      if (projectId) switchLaneMut.mutate(to)
    },
    [projectId, switchLaneMut],
  )

  /*
   * The voice follows the subtitles' timing by itself.
   *
   * Moving or retiming a line changes where its speech goes, not what is said, and the server
   * says so: out of date with nothing to speak. Generating again is then placement alone — no
   * quota, a moment's work — so it is done without being asked, shortly after the last edit,
   * and the voice moves with the block that was dragged. Reworded lines still wait for
   * "Generate again": that spends quota, which is the creator's to spend.
   *
   * Once per set of timings: if placing ever came back still out of date, asking again with
   * the same timings would only loop.
   */
  const voiceFollowed = useRef<string | null>(null)
  const voiceNeedsPlacing =
    (recipe === 'dub' || recipe === 'recap' || recipe === 'narrate') &&
    plan.data?.voice_state === 'stale' &&
    (plan.data?.voice_unspoken ?? 0) === 0
  //: Everything placing depends on — the timings and the pace — so a new speed is a new
  //: attempt even when no line has moved.
  const timings = voiceNeedsPlacing
    ? [
        `speed:${plan.data?.dub_audio?.speed ?? 1}`,
        `volume:${plan.data?.dub_audio?.voice_volume ?? 1}`,
        ...(plan.data?.scenes ?? []).map((x) => `${x.id}:${x.source_start_ms}:${x.duration_ms}`),
      ].join('|')
    : ''
  useEffect(() => {
    if (!voiceNeedsPlacing || voicing || voiceFollowed.current === timings) return
    const t = setTimeout(() => {
      voiceFollowed.current = timings
      generateVoice()
    }, 600)
    return () => clearTimeout(t)
  }, [voiceNeedsPlacing, timings, voicing, generateVoice])

  //: How the dub sits over the original: kept between lines or muted, faded or switched.
  const dubAudioMut = useSetDubAudio(projectId)
  const dubAudio = {
    original: plan.data?.dub_audio?.original ?? ('under' as const),
    fade: plan.data?.dub_audio?.fade ?? true,
    //: How loud the original is wherever it is heard: 0 silent, 1 as recorded, 2 doubled.
    volume: plan.data?.dub_audio?.volume ?? 1,
    //: How fast the voice speaks, pitch kept. Changing it re-places the speech, for no quota.
    speed: plan.data?.dub_audio?.speed ?? 1,
    //: How loud the voice is, built into its track. Changing it re-places, for no quota.
    voice_volume: plan.data?.dub_audio?.voice_volume ?? 1,
    //: Background music under the voice, if any: the file and how it sits in the mix.
    music: plan.data?.dub_audio?.music ?? null,
  }
  const setDubAudio = useCallback(
    (mix: {
      original: 'under' | 'off'
      fade: boolean
      volume: number
      speed: number
      voice_volume: number
      music: DubMusic | null
    }) => {
      if (projectId) dubAudioMut.mutate(mix)
    },
    [projectId, dubAudioMut],
  )
  /*
   * Background music: the file goes up like any other, then onto the mix at a level that
   * sits under a voice rather than over it. Waits for the upload; the setting is optimistic.
   */
  const [addingMusic, setAddingMusic] = useState(false)
  //: The settings as they are when the upload lands, not as they were when it started.
  const dubAudioNow = useRef(dubAudio)
  dubAudioNow.current = dubAudio
  //: Its own upload, so adding music does not make the clip track say it is joining a video.
  const musicUpload = useUpload()
  const addMusic = useCallback(
    async (file: File) => {
      setAddingMusic(true)
      try {
        const up = await musicUpload.mutateAsync(file)
        setDubAudio({
          ...dubAudioNow.current,
          music: {
            asset_id: up.asset_id,
            name: file.name,
            duration_ms: up.duration_ms,
            volume: 0.3,
            duck: true,
            loop: true,
            fade_out: true,
          },
        })
      } catch (err) {
        //: Never rejects: the panel fires and forgets, so the failure is said here.
        toastError(err, 'That music could not be added. Try again.')
      } finally {
        setAddingMusic(false)
      }
    },
    [musicUpload, setDubAudio],
  )

  const editShapeMut = useSetEditShape(projectId)
  //: A made video (Generate) has no footage to keep the shape of: its own shape is the one.
  const editShape =
    plan.data?.edit_shape ??
    (plan.data?.source_asset_id ? 'original' : (plan.data?.aspect ?? 'original'))
  const setEditShape = useCallback(
    (id: string) => {
      if (projectId && id !== editShape) editShapeMut.mutate(id)
    },
    [projectId, editShape, editShapeMut],
  )
  const formatsNow = useMemo(() => formatsOf(renders.data), [renders.data])
  const exportVideo = useCallback(
    (aspect: string) => {
      if (formatsNow[aspect] !== 'working') render([aspect])
      setExportShape(aspect)
      go('deliver')
    },
    [formatsNow, render, go],
  )

  /** Add an empty card. The user fills it in; demanding a line up front makes this a form. */
  const addScene = useCallback(() => {
    const planId = plan.data?.id
    if (planId) addSceneMutation.mutate({ planId })
  }, [plan.data?.id, addSceneMutation])

  const removeScene = useCallback(
    (id: string) => deleteSceneMutation.mutate({ sceneId: id }),
    [deleteSceneMutation],
  )

  /**
   * Add a caption between two existing ones.
   *
   * The new line takes the *gap* between its neighbours — that is the only span it can have
   * without pushing something else out of sync, and it is what "put a line here" means when
   * every cue is pinned to a moment in the video. Where there is no gap it borrows a second
   * from the end of the line before, which is preferable to refusing: a creator who wants a
   * line there wants a line there, and the edges are draggable afterwards.
   *
   * `after` is the index to insert behind, or -1 for the very start.
   */
  const insertCue = useCallback(
    (after: number) => {
      const planId = plan.data?.id
      if (!planId) return
      const rows = plan.data?.scenes ?? []
      const before = rows[after]
      const next = rows[after + 1]

      const opens = before ? (before.source_start_ms ?? 0) + before.duration_ms : 0
      const closes = next?.source_start_ms ?? opens + 2000
      //: A second borrowed from the previous line when the cues already touch.
      const gap = closes - opens
      const startMs = gap >= 400 ? opens : Math.max(0, closes - 1000)
      const durationMs = Math.max(400, Math.min(gap > 0 ? gap : 1000, 6000))

      addSceneMutation.mutate({
        planId,
        index: after + 1,
        duration_ms: durationMs,
        source_start_ms: startMs,
      })
    },
    [plan.data?.id, plan.data?.scenes, addSceneMutation],
  )

  /**
   * A new line at a moment of one upload — how the editor adds a line once the video has
   * been edited, when "after line four" no longer says which video or when.
   */
  const addLine = useCallback(
    (startMs: number, durationMs: number, assetId: string | null) => {
      const planId = plan.data?.id
      if (!planId) return
      addSceneMutation.mutate({
        planId,
        duration_ms: Math.round(durationMs),
        source_start_ms: Math.max(0, Math.round(startMs)),
        source_asset_id: assetId,
      })
    },
    [plan.data?.id, addSceneMutation],
  )

  const setPrompt = useCallback(
    (id: string, prompt: string) => editScene.mutate({ sceneId: id, patch: { prompt } }),
    [editScene],
  )
  const setLine = useCallback(
    (id: string, line: string) => editScene.mutate({ sceneId: id, patch: { script_line: line } }),
    [editScene],
  )
  /**
   * Correct the caption itself, in whichever language it is written in.
   *
   * One action rather than two, because from the creator's side it is one thing: they are
   * fixing the words that will be burnt into the video. Where those words *live* differs —
   * a translation is a scene's `translations` entry and an untranslated caption is its own
   * `script_line` — and that is a storage detail they should never have to know.
   */
  const setCaptionText = useCallback(
    (id: string, text: string) => {
      const spoken = plan.data?.source_language
      const target = plan.data?.language ?? language
      editScene.mutate({
        sceneId: id,
        patch:
          spoken && spoken !== target
            ? { translations: { [target]: text } }
            : //: Both, because the renderer burns in `caption` when there is one (it is the
              //: on-screen label for the lanes that write their own), and on these lanes it
              //: holds the same words. Writing only `script_line` left the old text in
              //: `caption`: the editor showed the edit and the video kept the original.
              { script_line: text, caption: text },
      })
    },
    [editScene, plan.data?.source_language, plan.data?.language, language],
  )
  /**
   * When a cue appears and how long it stays.
   *
   * Both in one call because they are one edit: dragging a cue's end changes its duration,
   * dragging its start changes both, and sending them separately makes the list flicker
   * through a state the creator never asked for.
   */
  //: `onFail` lets a row that is showing the new timing ahead of the save put the saved
  //: one back when the save is refused, instead of showing a time that never landed.
  const setCueTime = useCallback(
    (id: string, startMs: number, durationMs: number, onFail?: () => void) =>
      editScene.mutate(
        {
          sceneId: id,
          patch: {
            source_start_ms: Math.max(0, Math.round(startMs)),
            duration_ms: Math.max(200, Math.round(durationMs)),
          },
        },
        { onError: () => onFail?.() },
      ),
    [editScene],
  )
  /**
   * Turn a burnt-in caption language on or off.
   *
   * Adding one translates every line into it; removing one keeps the translations, so putting
   * a track back does not pay for the same words twice.
   */
  const setTrack = useCallback(
    (language: string, on: boolean) => {
      if (projectId) tracks.mutate({ projectId, language, on })
    },
    [tracks, projectId],
  )
  /** Every burnt-in language, in order — see `useSetTracks`. */
  const setTracks = useCallback(
    (languages: string[]) => {
      if (projectId) setTracksMut.mutate({ projectId, languages })
    },
    [setTracksMut, projectId],
  )
  /**
   * Translate a language for *reading*, not for burning in.
   *
   * The editor shows one reference line beside each caption so a creator can check the
   * translation. When the video was spoken in a language they do not read — Chinese into
   * Burmese — the reference has to be a third language, and asking for it must not put it
   * on screen. Hence `burn: false`.
   */
  const readIn = useCallback(
    (code: string) => {
      if (projectId) tracks.mutate({ projectId, language: code, on: true, burn: false })
    },
    [tracks, projectId],
  )
  const shiftCues = useCallback(
    (byMs: number) => {
      if (plan.data?.id) shift.mutate({ planId: plan.data.id, byMs })
    },
    [shift, plan.data?.id],
  )
  //: Back to where the lines were before any "Shift all" — exactly, even past a clamp at 0:00.
  const resetShift = useCallback(() => {
    if (plan.data?.id) unshift.mutate({ planId: plan.data.id })
  }, [unshift, plan.data?.id])
  /**
   * Pace is not persisted.
   *
   * There is no column for it and inventing one client-side would be a control that appears
   * to save and does not. It stays a no-op until voice direction has somewhere to live.
   */
  const setPace = useCallback((_id: string, _pace: number) => {}, [])

  const signIn = useCallback(() => {
    transition(() => setScreen('home'))
  }, [])

  const signOut = useCallback(() => {
    forgetMediaCookie()
    setToken(null)
    setProjectId(null)
    setScreen('auth')
    // Clearing the cache is what actually signs you out. Dropping the token alone leaves the
    // session query holding its last successful answer, so `signedIn` stays true and the app
    // carries on showing the previous account's projects until something happens to refetch.
    qc.clear()
  }, [qc])

  const setBeat = useCallback(
    (id: number, text: string) => setBeats((b) => b.map((x) => (x.id === id ? { ...x, text } : x))),
    [],
  )
  const addBeat = useCallback(
    (after: number) =>
      setBeats((b) => {
        const i = b.findIndex((x) => x.id === after)
        const next = [...b]
        next.splice(i + 1, 0, { id: Date.now(), kind: 'turn', text: '' })
        return next
      }),
    [],
  )
  const removeBeat = useCallback((id: number) => setBeats((b) => b.filter((x) => x.id !== id)), [])

  return {
    screen,
    go,
    back,
    //: Home is the root; everywhere else has somewhere to go back to.
    canGoBack: screen !== 'home',
    /*
     * Signed in while there is an answer and the server has not said otherwise.
     *
     * Not `isSuccess`: a refetch that failed — offline, a 502 while the API restarted — turns
     * that false while the last answer still stands, and dropped a creator onto the sign-in
     * form in the middle of their work. Only a 401 saying so ends the session.
     */
    signedIn:
      !ended && session.data !== undefined && !(session.isError && isSignedOut(session.error)),
    //: Still asking whether a saved session is good. The sign-in screen used to show here for
    //: a few hundred milliseconds on every reload, then vanish — so it waits for the answer.
    checking: session.isPending && Boolean(currentToken()),
    //: A saved session that could not be checked at all — the server could not be reached.
    //: Not the sign-in form: the session may be fine, and asking for a password says it is not.
    unreachable:
      !ended &&
      session.data === undefined &&
      session.isError &&
      !isSignedOut(session.error) &&
      Boolean(currentToken()),
    sessionError: session.error,
    retrySession: () => void session.refetch(),

    // Surfaced so screens can be honest about a slow or failed load instead of drawing an
    // empty storyboard that looks like a project with no scenes in it.
    loading: plan.isLoading || projects.isLoading,
    //: The open project's plan, when it could not be loaded and there is none to show — the
    //: shell says so over every step, rather than an editor of "Untitled" with nothing in it.
    error: projectId && plan.isError && !plan.data ? (plan.error as unknown) : null,
    retryLoad: () => void plan.refetch(),

    // Set when the API refused something for want of credits. Its own field rather than an
    // error, because it is not a failure the user should read as one — it is a price they
    // have not met, and the numbers say by how much.
    shortfall,
    clearShortfall: () => setShortfall(null),

    projectId,
    setProjectId,
    renameProject,
    /*
     * What to call this video: the project's name, which the creator can change from the
     * header. A video that was added is named by the day ("1015"), never after
     * its first caption — a Japanese video used to be called 心を燃やせ。 everywhere. The
     * plan reports the same name; it is only the fallback while the list loads.
     */
    project:
      projects.data?.find((p) => p.id === projectId)?.title || plan.data?.title || 'Untitled',
    moments: plan.data?.moments ?? [],
    chooseMoments,
    choosingMoments: chooseMomentsMut.isPending,
    //: How long the clip runs, as its edit stands — the target it is cut to fit.
    clipMs: sequenceQuery.data?.total_ms ?? null,
    //: Narrate: the pictures a line can be shown over, each with its URL to draw or play.
    pictures: (plan.data?.pictures ?? []).map((p) => ({
      id: p.id,
      url: assetUrl(p.id),
      isClip: p.is_clip ?? false,
    })),
    choosePicture,
    /**
     * The file this project was made from, for the lanes that keep the creator's footage.
     * The player shows this until a render exists — without it, someone uploads a video and
     * then cannot watch the video they uploaded.
     */
    sourceVideo: sourceLink?.url ?? null,
    //: The footage was deleted after a long time unused: exports still download, nothing new.
    footageGone: plan.data?.footage_gone ?? false,
    //: One shape of the export, priced by the finished video's length — as the server holds it.
    exportCredits: plan.data?.export_credits ?? 2,
    //: How long the finished video will be, and whether the source comes back whole. Both
    //: from the server: summing the scenes is wrong for subtitling, whose scenes cover only
    //: the captioned moments while its output is the whole video.
    durationMs: plan.data?.duration_ms ?? 0,
    keepsWholeSource: plan.data?.keeps_whole_source ?? false,
    //: Which languages are burnt in, primary first.
    captionLanguages: plan.data?.caption_languages ?? [],
    //: What this project's captions come out as, and what was spoken — from the plan, not
    //: the channel default, because a project keeps the pair it was created with.
    planLanguage: plan.data?.language ?? language,
    //: `null` when the project is not a translation: the scene's own line is already the
    //: language being written, and there is no "original" distinct from it.
    sourceLanguage: plan.data?.source_language ?? null,
    //: Every language there are words in, for the subtitle download: each burnt-in track,
    //: then the one spoken. One file each, as platforms take them.
    subtitleLanguages: [
      ...new Set([
        ...(plan.data?.caption_languages?.length
          ? plan.data.caption_languages
          : [plan.data?.language ?? language]),
        plan.data?.source_language ?? plan.data?.language ?? language,
      ]),
    ],
    //: Whether "Fix the pace" changed lines that "Reset pace" can still put back.
    paceFixed: plan.data?.pace_fixed ?? false,
    readIn,
    translating: tracks.isPending || tracksRunning,
    //: Why the last track change failed, in the server's own words — refused when asked, or
    //: stopped while translating. Surfaced because the common reason — no translation engine
    //: configured — is one the creator can act on, and a button that silently does nothing is
    //: the worst possible way to say so.
    trackError: tracks.isError
      ? messageOf(tracks.error, 'That did not work.')
      : (tracksStopped ?? null),
    summary: plan.data?.summary ?? '',
    recipe,
    //: Which voice this dub is spoken in, so the preview screen can show what was chosen and
    //: play it. Read from the project rather than held in the screen: a refresh must not
    //: silently un-choose a voice the render is going to use.
    voiceId: projects.data?.find((p) => p.id === projectId)?.voice_id ?? null,
    setRecipe,
    scenes,
    balance: credits.data?.available ?? 0,
    //: Whether `balance` is a real number. Never asked successfully, it is not 0 — it is
    //: unknown, and a pill saying 0 tells a creator their credits have gone.
    balanceKnown: credits.data !== undefined,
    beats,
    setBeats,
    saveBeats,
    setBeat,
    addBeat,
    removeBeat,
    openScene,
    setOpenScene,
    setPrompt,
    setLine,
    setCueTime,
    shiftCues,
    resetShift,
    //: How far "Shift all" has moved the track in total; 0 when there is nothing to reset.
    shiftedMs: plan.data?.shifted_ms ?? 0,
    setTrack,
    setTracks,
    settingTracks: setTracksMut.isPending || tracksRunning,
    tracksProblem: setTracksMut.error ? messageOf(setTracksMut.error) : tracksStopped,
    setCaptionText,
    setPace,
    signIn,
    signOut,
    language,
    setLanguage,
    watermark,
    setWatermark,
    logoAssetId,
    setLogo,
    captionStyle,
    captionKaraoke,
    setCaptionKaraoke,
    captionTypeface,
    setCaptionTypeface,
    captionColor,
    setCaptionColor,
    captionBold,
    setCaptionBold,
    captionItalic,
    captionBackground,
    captionBackgroundOpacity,
    captionShadow,
    captionShadowBlur,
    captionStroke,
    setCaptionStroke,
    captionStrokeWidth,
    setCaptionStrokeWidth,
    captionRing,
    captionRingWidth,
    captionHighlight,
    setCaptionFormat,
    captionBottom,
    setCaptionBottom,
    captionWidth,
    captionX,
    setCaptionBox,
    captionPicX,
    captionPicBottom,
    setCaptionSpot,
    captionScale,
    setCaptionScale,
    framing,
    setFraming,
    textLayers,
    setTextLayers,
    blurRegions,
    setBlurRegions,
    exportVideo,
    exportShape,
    editShape,
    setEditShape,
    voiceState: plan.data?.voice_state ?? null,
    //: Which Generate tool made this video, if one did; and a story's state before drawing.
    tool: plan.data?.tool ?? null,
    awaitDraw: plan.data?.await_draw ?? false,
    castPlan: plan.data?.cast_plan ?? [],
    //: Whether this video's subtitles are drawn on it.
    captionsShown: plan.data?.captions_shown !== false,
    //: The blur hiding the footage's own subtitles behind ours.
    captionCover: plan.data?.caption_cover ?? 'off',
    //: Where an explainer's facts were found.
    sources: plan.data?.sources ?? [],
    cast: plan.data?.cast ?? [],
    //: Lines a manual "Generate again" would speak. Zero: only timing moved, and it follows.
    voiceUnspoken: plan.data?.voice_unspoken ?? 0,
    dubAudio,
    setDubAudio,
    addMusic,
    addingMusic,
    generateVoice,
    generatingVoice: voicing,
    switchLane,
    switchingLane: switchLaneMut.isPending,
    voiceProblem: generateVoiceMut.error ? messageOf(generateVoiceMut.error) : voiceStopped,
    //: "Words" opens the script so far — the lines as heard or written, with "Check the words"
    //: below them — for a project that has a plan to show.
    stepLinks:
      projectId && scenes.length && stepsFor(recipe).includes('recipe')
        ? {
            captions: {
              open: () => {
                if (screen !== 'recipe') go('recipe')
              },
              here: screen === 'recipe',
            },
            //: "Find" opens the moments, for the lane that finds them — so a clip's moments
            //: are one click from the editor, to tick another in or take one out.
            ...(stepsFor(recipe).includes('clips')
              ? {
                  analyze: {
                    label: 'Moments',
                    open: () => {
                      if (screen !== 'clips') go('clips')
                    },
                    here: screen === 'clips',
                  },
                }
              : {}),
            //: "Video" becomes "Edit": the editor, where the picture, captions, clips, text
            //: and blur are worked on — for the lanes that have one.
            ...(stepsFor(recipe).includes('captions')
              ? {
                  compose: {
                    label: 'Edit',
                    open: () => {
                      if (screen !== 'captions') go('captions')
                    },
                    here: screen === 'captions',
                  },
                }
              : {}),
          }
        : undefined,
    //: The "Exported" step: done once a video exists, working while one is being made.
    exported: projectId
      ? {
          state: Object.values(formatsNow).some((f) => f === 'working')
            ? ('now' as const)
            : Object.values(formatsNow).some((f) => f === 'ready' || f === 'stale')
              ? ('done' as const)
              : ('todo' as const),
          open: () => {
            if (screen !== 'deliver') go('deliver')
          },
          here: screen === 'deliver',
        }
      : undefined,
    sequence: editable ? (sequenceQuery.data ?? null) : null,
    setSequence,
    joinClip,
    addLine,
    sourceAssetId: plan.data?.source_asset_id ?? null,
    joining: uploadMut.isPending || joinMut.isPending || joinRunning,
    //: Why the last video added could not be — said after the request answered, by its job.
    joinStopped,
    editLines,
    glossary,
    setGlossary,
    names,
    setNames,
    rememberName,
    setCaptionStyle,
    seriesMemory,
    setSeriesMemory,
    followOn,
    setFollowOn,
    voiceReady,
    channel: channel.data ?? null,
    formats: formatsOf(renders.data),
    renders: renders.data ?? [],
    stages,
    //: The Voice step works while a dub's voice is being generated, and is done once it is.
    progress: voicing ? { ...progress, voice: 'now' as const } : progress,
    toggleScene,
    regen,
    addScene,
    insertCue,
    removeScene,
    upgrade,
    render,
    //: Why the last render request was refused, in the server's own words. Surfaced because
    //: the button used to fire and ignore the answer: a refusal left the screen unchanged,
    //: which reads as a broken button rather than as a reason.
    renderError: startRender.isError ? messageOf(startRender.error, 'That did not work.') : null,
    //: Whether that refusal was a price not met, so the screen can offer the way to credits.
    renderShort: shortfallOf(startRender.error) !== null,
    voiceShort: shortfallOf(generateVoiceMut.error) !== null,
    draft,
    startRender,
    // The Credits screen's purchase button. Real payments are the Platform plane's job; until
    // Stripe is wired this refetches rather than pretending the balance changed.
    buy: (_n: number) => credits.refetch(),
  }
}

export type Studio = ReturnType<typeof useLiveStudio>
