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
 *
 * Put together from a hook per part, each handing back fields under the names the screens
 * read: where the Studio is (`navigation`), the channel's kit (`kit`), the project's own edit
 * (`editing`), the storyboard and script (`board`), the lines (`lines`), the voice (`voice`)
 * and the export (`exports`). What is left here is what ties them together: which lane, the
 * session, and how far the work has got.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { useQueryClient } from '@tanstack/react-query'

import { assetUrl, currentToken, setToken, forgetMediaCookie } from '../api/client'
import { useMediaLink } from '../api/media'
import { isSignedOut } from '../api/errors'
import { shortfallOf, type Shortfall } from '../api/errors'
import { useSessionEnded } from '../api/signals'
import {
  failedOf,
  runningOf,
  useCredits,
  usePlan,
  useProject,
  useProjects,
  useRecipes,
  useRenders,
  useSession,
} from '../api/queries'
import { useBoard } from './board'
import { screenFor, stepsFor } from './data'
import { useEditing } from './editing'
import { useExports } from './exports'
import { useKit } from './kit'
import { useLines } from './lines'
import { useNavigation } from './navigation'
import { DEFAULT_STAGES, progressOf } from './rows'
import { toastError } from './toasts'
import { transition } from './transition'
import { useVoice } from './voice'

/**
 * A start handed to a task form: the video given on Home's start bar, or the words typed — or
 * a video already uploaded (`reused`), an episode cut on the Split screen.
 */
export type Seed = {
  file: File | null
  text: string
  reused?: { assetId: string; title: string; length: string }
}

//: One empty list for every render, so the voice panel is not redrawn for a new `[]`.
const NO_LINES: readonly string[] = []
const NO_NEEDS: Readonly<Record<string, number>> = {}

export function useLiveStudio() {
  const nav = useNavigation()
  const { screen, setScreen, projectId, setProjectId, go, back } = nav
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
  /**
   * What the home's start bar was given — a dropped video, or a script typed into it — for the
   * task form it opens to start from. Read once by that form, like `followOn`.
   */
  const [seed, setSeed] = useState<Seed | null>(null)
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
  nav.recipeRef.current = recipe

  //: The remembered screen is restored before the project has loaded, so it can be a step
  //: from a different lane. Corrected once the lane is known rather than left stranded.
  useEffect(() => {
    setScreen((was) => screenFor(was, recipe))
  }, [recipe, setScreen])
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
  const lanes = useRecipes()
  const kit = useKit(projectId)

  const {
    renameProject,
    framing,
    setFraming,
    textLayers,
    setTextLayers,
    blurRegions,
    setBlurRegions,
    stickerLayers,
    setStickerLayers,
    editable,
    sequenceQuery,
    setSequence,
    chooseMomentsMut,
    chooseMoments,
    uploadMut,
    choosePicture,
    joinMut,
    joinClip,
    editLines,
  } = useEditing(projectId, recipe, projects)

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

  const board = useBoard(projectId, plan.data, refused)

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
    () => progressOf(board.scenes, renders.data, !!projectId && wordsChecked.has(projectId)),
    [board.scenes, renders.data, projectId, wordsChecked],
  )

  /*
   * The voice, a joined clip and a new caption language are made on the server after the
   * request has answered, so "working" lasts as long as their phase runs — and a phase that
   * stopped says why. Read off the project, which is polled while any runs.
   */
  const phased = useProject(projectId).data
  const joinRunning = runningOf(phased, 'join') !== null
  const joinStopped = failedOf(phased, 'join')?.error ?? null

  const voice = useVoice(projectId, recipe, plan.data, phased, setShortfall)
  const lines = useLines(projectId, plan.data, kit.language, phased)
  const exports = useExports(projectId, plan.data, renders.data, kit, go, setShortfall)
  const language = kit.language

  const signIn = useCallback(() => {
    transition(() => setScreen('home'))
  }, [setScreen])

  const signOut = useCallback(() => {
    forgetMediaCookie()
    setToken(null)
    setProjectId(null)
    setScreen('auth')
    // Clearing the cache is what actually signs you out. Dropping the token alone leaves the
    // session query holding its last successful answer, so `signedIn` stays true and the app
    // carries on showing the previous account's projects until something happens to refetch.
    qc.clear()
  }, [qc, setProjectId, setScreen])

  return {
    //: The channel's kit, as `useKit` hands it — the caption look, the watermark, the glossary.
    ...kit,
    channel: kit.channel.data ?? null,
    //: The storyboard and the script, the lines, the voice and the export, each as its hook
    //: hands it back.
    ...board,
    ...lines,
    ...voice,
    ...exports,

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
    //: the channel default, because a project keeps the pair it was created with. Before the
    //: plan exists — while the video is being listened to — the project's own: the default
    //: put "English" on a Chinese video being subtitled into Burmese.
    planLanguage: plan.data?.language ?? phased?.language ?? language,
    //: `null` when the project is not a translation: the scene's own line is already the
    //: language being written, and there is no "original" distinct from it.
    sourceLanguage: plan.data?.source_language ?? phased?.source_language ?? null,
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
    summary: plan.data?.summary ?? '',
    recipe,
    //: Which voice this dub is spoken in, so the preview screen can show what was chosen and
    //: play it. Read from the project rather than held in the screen: a refresh must not
    //: silently un-choose a voice the render is going to use.
    voiceId: projects.data?.find((p) => p.id === projectId)?.voice_id ?? null,
    //: Who says "I" in a first-person recap, so the voice picker can say when a voice does
    //: not match them. Null for every other narration.
    narratorGender: projects.data?.find((p) => p.id === projectId)?.narrator_gender ?? null,
    setRecipe,
    balance: credits.data?.available ?? 0,
    //: Whether `balance` is a real number. Never asked successfully, it is not 0 — it is
    //: unknown, and a pill saying 0 tells a creator their credits have gone.
    balanceKnown: credits.data !== undefined,
    openScene,
    setOpenScene,
    //: How far "Shift all" has moved the track in total; 0 when there is nothing to reset.
    shiftedMs: plan.data?.shifted_ms ?? 0,
    signIn,
    signOut,
    framing,
    setFraming,
    textLayers,
    setTextLayers,
    blurRegions,
    setBlurRegions,
    stickerLayers,
    setStickerLayers,
    voiceState: plan.data?.voice_state ?? null,
    //: Each upload's sound with its voices taken out, by upload id: what a dub keeps under
    //: its voice when the original is set to "background". Made with the voice.
    backgrounds: plan.data?.backgrounds ?? {},
    //: Whether this dub can keep that sound at all: the server has the model.
    separates: plan.data?.separates ?? false,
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
    //: Which they are: the scenes they are on, in order, so the voice panel can name them.
    voiceUnspokenLines: plan.data?.voice_unspoken_lines ?? NO_LINES,
    //: The lines the voice made could not say to the end in their time, to review and fix.
    voiceCutLines: plan.data?.voice_cut_lines ?? NO_LINES,
    //: How long the voice takes to say each of them, in ms, by scene: the time to give it.
    voiceCutNeeds: plan.data?.voice_cut_needs ?? NO_NEEDS,
    //: "Words" opens the script so far — the lines as heard or written, with "Check the words"
    //: below them — for a project that has a plan to show.
    stepLinks:
      projectId && board.scenes.length && stepsFor(recipe).includes('recipe')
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
          state: Object.values(exports.formats).some((f) => f === 'working')
            ? ('now' as const)
            : Object.values(exports.formats).some((f) => f === 'ready' || f === 'stale')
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
    sourceAssetId: plan.data?.source_asset_id ?? null,
    joining: uploadMut.isPending || joinMut.isPending || joinRunning,
    //: Why the last video added could not be — said after the request answered, by its job.
    joinStopped,
    editLines,
    seriesMemory,
    setSeriesMemory,
    followOn,
    setFollowOn,
    seed,
    setSeed,
    renders: renders.data ?? [],
    stages,
    //: The Voice step works while a dub's voice is being generated, and is done once it is.
    progress: voice.generatingVoice ? { ...progress, voice: 'now' as const } : progress,
    // The Credits screen's purchase button. Real payments are the Platform plane's job; until
    // Stripe is wired this refetches rather than pretending the balance changed.
    buy: (_n: number) => credits.refetch(),
  }
}

export type Studio = ReturnType<typeof useLiveStudio>
