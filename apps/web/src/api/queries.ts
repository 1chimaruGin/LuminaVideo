/**
 * Server state.
 *
 * TanStack Query owns everything that lives on the server; component state owns only what is
 * local to a screen. The split matters here because jobs outlive the tab: a mutation cannot
 * assume it knows the outcome, it can only invalidate and let the next read tell the truth.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'

import { uploadFile } from './upload'

import type {
  AccountOut,
  BalanceOut,
  TariffOut,
  DubAudio,
  BeatsOut,
  ChannelOut,
  Hooks,
  JobOut,
  LedgerEntryOut,
  ProviderOut,
  PlanOut,
  PostCopy,
  FramingIn,
  TextLayerIn,
  BlurIn,
  ClipIn,
  SequenceOut,
  CaptionLayoutOut,
  LineEdit,
  TextStyleOut,
  FontsOut,
  PhaseOut,
  ProjectOut,
  QuoteOut,
  LanguageOut,
  VoiceOut,
  VoiceCloneOut,
  VoicePriceOut,
  NewProject,
  NewRender,
  RecipeOut,
  SceneEdit,
  RenderOut,
  SceneOut,
  SessionOut,
  Timing,
  CreationOut,
  PhotoVideoIn,
  AdPriceOut,
  ToolAsked,
  ComicVideoIn,
  EffectIn,
  ImageIn,
  TalkingIn,
  ScriptQuoteOut,
  ShopAdIn,
  StoryIn,
  ScriptVideoIn,
  MagicIn,
  IdeaOut,
  PagesOut,
  LibraryIn,
  LibraryEdit,
  LibraryItemOut,
  LibraryPriceOut,
  MotionIn,
  DrawQuoteOut,
  ExplainerIn,
  ExplainerPackOut,
} from '@lumina/client'
import {
  authProviders,
  authSignIn,
  authSignUp,
  authWhoami,
  channelDeleteVoice,
  channelEditChannel,
  channelGetChannel,
  channelGetVoice,
  channelMakeVoice,
  channelRenameVoice,
  creditsBalance,
  creditsTariff,
  creditsHistory,
  creditsQuote,
  jobsListJobs,
  jobsRetry,
  projectsCreateProject,
  projectsDraft,
  projectsGetPlan,
  projectsGetProject,
  projectsListProjects,
  projectsAddTrack,
  projectsDeleteProject,
  projectsDropTrack,
  projectsSetTracks,
  projectsLanguages,
  projectsChooseVoice,
  projectsSetFraming,
  projectsSetEditShape,
  projectsGenerateVoice,
  projectsSwitchLane,
  projectsSetDubAudio,
  projectsRenameProject,
  projectsSetTexts,
  projectsSetBlurs,
  projectsGetSequence,
  projectsSetSequence,
  projectsChooseMoments,
  projectsCaptionLayout,
  projectsChoosePicture,
  projectsJoinClip,
  projectsEditLines,
  projectsTextStyles,
  fontsListFonts,
  projectsFixTiming,
  projectsResetTiming,
  projectsVoices,
  projectsVoicePriceOf,
  projectsRecipes,
  rendersGetRender,
  rendersListRenders,
  rendersStartRender,
  scenesAddScene,
  scenesDeleteScene,
  scenesEditScene,
  scenesNameSource,
  scenesShift,
  scenesResetShift,
  scenesMove,
  scenesRegenerate,
  scenesRevert,
  scenesUpgrade,
  scriptAsk,
  scriptBeats,
  scriptHooks,
  scriptPostCopy,
  scriptReadTiming,
  scriptRewrite,
  accountAccount,
  accountChangePassword,
  accountDeleteAccount,
  accountLink,
  accountUnlink,
  adminGiveCredits,
  generatePhotoVideo,
  generateAdPrice,
  generateComicPrice,
  generateComicVideo,
  generateEffect,
  generateEffectPrice,
  generateAiImage,
  generateAsk,
  generateTalkingAvatar,
  generateTalkingQuote,
  generateImagePriceOf,
  generateScriptQuote,
  generateShopAd,
  generateStoryPrice,
  generateStoryVideo,
  generateScriptVideo,
  generateMagic,
  generateMagicPrice,
  generateKeepMagic,
  generateUndoMagic,
  generateIdeas,
  generateAnimate,
  generateAnimatePrice,
  generateCast,
  generateDraw,
  generateDrawPrice,
  generateMakeMusic,
  projectsShowCaptions,
  projectsCoverCaptions,
  generateExplainer,
  generateExplainerPacks,
  generateExplainerPrice,
  generateSetMotion,
  generateCastPrice,
  libraryCreate,
  libraryDelete,
  libraryEdit,
  libraryListItems,
  libraryPrice,
} from '@lumina/client'

import './client'
import { API_BASE, currentToken, setToken } from './client'
import { isNetworkError, isSignedOut, messageOf } from './errors'
import { markSessionEnded } from './signals'

/*
 * What a mutation can say about itself to the cache's error handler in `main.tsx`.
 *
 * `inline`: the screen that fired it shows its failure itself, next to the thing that was
 * pressed — so the cache must not also raise a toast saying the same thing somewhere else.
 * Every other mutation that fails says so in a toast; before, most of them failed silently
 * and the edit simply did not stick.
 */
declare module '@tanstack/react-query' {
  interface Register {
    mutationMeta: { inline?: boolean }
  }
}

const INLINE = { inline: true } as const

/**
 * The generated SDK's response generic widens `.data` to a union of the payload's field
 * types — the installed `@hey-api/client-fetch` and the generator disagree on that generic.
 * The schema types themselves are correct, so each call is pinned to the one it returns.
 * This is the only place that knowledge lives; if the versions align later, these go away.
 */
const as = <T>(value: unknown): T => value as T

/** How real moving footage is made: Standard is MiniMax H3, Premium is Wan 3.0. */
export type VideoQuality = 'standard' | 'premium'

export const keys = {
  session: ['session'] as const,
  channel: ['channel'] as const,
  recipes: ['recipes'] as const,
  languages: ['languages'] as const,
  voices: (language: string) => ['voices', language] as const,
  projects: ['projects'] as const,
  project: (id: string) => ['project', id] as const,
  plan: (id: string) => ['plan', id] as const,
  credits: ['credits'] as const,
  history: ['credits', 'history'] as const,
  quote: (id: string) => ['quote', id] as const,
  renders: (id: string) => ['renders', id] as const,
  jobs: (id: string | null) => ['jobs', id ?? 'all'] as const,
  myVoice: ['channel', 'voice'] as const,
}

/**
 * How often to re-read while work is in flight.
 *
 * `design-brief.md` asks for per-scene progress and never one global spinner, so the
 * storyboard polls itself rather than blocking on a single request. Two seconds is slow
 * enough not to hammer the API and fast enough that a scene landing feels immediate.
 */
const WHILE_WORKING = 2000

/**
 * Scene states that mean "something is still coming".
 *
 * `failed` is settled: it will not change without the user retrying, so polling it forever
 * is a request every two seconds for a scene that is never going to move on its own.
 */
const UNSETTLED = new Set(['draft', 'previewing', 'upgrading'])

// ---------------------------------------------------------------- identity

/**
 * Who is signed in.
 *
 * The one query allowed to decide that the session is over, and only on the server's word:
 * a 401 that says so. Any other failure — offline, a 502 while the API restarts — leaves the
 * last answer standing, so a creator is not dropped onto the sign-in form by a blip.
 *
 * The token is compared with the one the request was sent with before anything is cleared.
 * Otherwise a check that left before a fresh sign-in, and came back refused after it, would
 * throw away the session that had just been made.
 */
export function useSession() {
  const qc = useQueryClient()
  return useQuery({
    queryKey: keys.session,
    //: Twice more, only when the server could not be reached: a refusal will not change.
    retry: (n, e) => n < 2 && isNetworkError(e),
    queryFn: async () => {
      const sent = currentToken()
      try {
        return as<SessionOut>((await authWhoami({ throwOnError: true })).data)
      } catch (e) {
        if (sent && isSignedOut(e) && currentToken() === sent) {
          setToken(null)
          markSessionEnded()
          //: After this query has settled, not from inside its own fetch.
          setTimeout(() => qc.clear(), 0)
        }
        throw e
      }
    },
  })
}

/**
 * What both auth calls do once they succeed.
 *
 * The token is stored *before* invalidating, or every refetch fires without the header and
 * comes back 401 — which reads as a failed sign-in rather than as an ordering mistake.
 */
function onSignedIn(qc: ReturnType<typeof useQueryClient>) {
  return (session: SessionOut) => {
    setToken(session.token)
    qc.invalidateQueries()
  }
}

export function useSignUp() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (body: {
      email: string
      password: string
      display_name?: string
      language?: string
    }) => as<SessionOut>((await authSignUp({ body, throwOnError: true })).data),
    onSuccess: onSignedIn(qc),
    //: Under the form, in the server's words — see `Auth`.
    meta: INLINE,
  })
}

export function useSignIn() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (body: { email: string; password: string }) =>
      as<SessionOut>((await authSignIn({ body, throwOnError: true })).data),
    onSuccess: onSignedIn(qc),
    meta: INLINE,
  })
}

export function useSignOut() {
  const qc = useQueryClient()
  return () => {
    setToken(null)
    qc.clear()
  }
}

/**
 * Which sign-in providers this server can actually use.
 *
 * Cached for the session: it changes when the deployment changes, not while someone is
 * looking at the screen. Unconfigured ones come back too, so the button can be shown greyed
 * with a reason rather than silently missing.
 */
export function useProviders() {
  return useQuery({
    queryKey: ['providers'],
    staleTime: Infinity,
    retry: false,
    queryFn: async () => as<ProviderOut[]>((await authProviders({ throwOnError: true })).data),
  })
}

export function useChannel() {
  return useQuery({
    queryKey: keys.channel,
    queryFn: async () => as<ChannelOut>((await channelGetChannel({ throwOnError: true })).data),
  })
}

/** `inline` where the screen catches the save and says why itself (the voice recording). */
/**
 * `fromProject`: the video being edited, when the kit is changed from inside its editor. The
 * server counts the change as work on that video, so it comes first on Home.
 */
export function useEditChannel({
  inline = false,
  fromProject = null,
}: { inline?: boolean; fromProject?: string | null } = {}) {
  const qc = useQueryClient()
  return useMutation({
    meta: { inline },
    mutationFn: async (body: {
      name?: string
      language?: string
      voice_profile_asset_id?: string | null
      logo_asset_id?: string | null
      identity?: Record<string, unknown>
    }) =>
      as<ChannelOut>(
        (
          await channelEditChannel({
            body: fromProject ? { ...body, from_project: fromProject } : body,
            throwOnError: true,
          })
        ).data,
      ),
    // Optimistic: a caption dropped on the preview has to stay where it was dropped, not jump
    // back for the length of a save and a refetch. `identity` merges, as the server merges it.
    onMutate: async (body) => {
      await qc.cancelQueries({ queryKey: keys.channel })
      const before = qc.getQueryData<ChannelOut>(keys.channel)
      qc.setQueryData<ChannelOut>(keys.channel, (c) =>
        c
          ? {
              ...c,
              ...body,
              identity: body.identity ? { ...(c.identity ?? {}), ...body.identity } : c.identity,
            }
          : c,
      )
      return { before }
    },
    onError: (_e, _v, ctx) => {
      if (ctx?.before) qc.setQueryData(keys.channel, ctx.before)
    },
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: keys.channel })
      //: The video it was made from is now the last worked on.
      if (fromProject) void qc.invalidateQueries({ queryKey: keys.projects })
    },
  })
}

// ---------------------------------------------------------------- recipes and projects

export function useRecipes() {
  return useQuery({
    queryKey: keys.recipes,
    // The lanes change only when the backend ships. Refetching them on every mount is pure
    // noise, so this is cached for the session.
    staleTime: Infinity,
    queryFn: async () => as<RecipeOut[]>((await projectsRecipes({ throwOnError: true })).data),
  })
}

/**
 * Which languages this server can actually work in.
 *
 * From the server, because a language is renderable only if it has a pack — its font, its
 * reading speed, its unit segmentation. A hardcoded list here offered Japanese, Korean,
 * Chinese, Vietnamese and Tagalog, none of which have one, so choosing any of them made every
 * project fail with a 400 the picker had invited.
 */
export function useLanguages() {
  return useQuery({
    queryKey: keys.languages,
    staleTime: Infinity,
    queryFn: async () => as<LanguageOut[]>((await projectsLanguages({ throwOnError: true })).data),
  })
}

/**
 * The voices a dub can be spoken in, for one target language.
 *
 * Keyed by language because the answer genuinely differs — a language no engine here speaks
 * has none — and cached for the session like the other two capability lists. Skipped
 * entirely when there is no language yet, so the picker does not flash an empty state while
 * the creator is still choosing what to dub into.
 */
export function useVoices(language: string | null) {
  return useQuery({
    queryKey: keys.voices(language ?? ''),
    enabled: Boolean(language),
    //: Minutes, not for ever: whether the natural voices are available moves with the
    //: month's allowance, and a picker that kept offering spent voices would fail the dub.
    staleTime: 5 * 60_000,
    queryFn: async () =>
      as<VoiceOut[]>(
        (await projectsVoices({ query: { language: language ?? '' }, throwOnError: true })).data,
      ),
  })
}

/**
 * What generating this video's voice costs at each quality, in credits — worked out by the
 * server from the same lengths it charges on, so the number beside a quality is the number
 * taken. `key` changes when the lines do, which is when the price can.
 */
export function useVoicePrice(projectId: string | null, key: string) {
  return useQuery({
    queryKey: ['voice-price', projectId ?? '', key] as const,
    enabled: Boolean(projectId),
    queryFn: async () =>
      as<VoicePriceOut>(
        (await projectsVoicePriceOf({ path: { project_id: projectId! }, throwOnError: true })).data,
      ),
  })
}

/**
 * Committing to a voice.
 *
 * Stored on the project rather than held in the screen, because the render reads it and a
 * choice that lives only in a component is a choice that a refresh loses. Invalidates the
 * project list so the picker and the preview agree about what was chosen.
 */
export function useChooseVoice(projectId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (voiceId: string | null) =>
      as<ProjectOut>(
        (
          await projectsChooseVoice({
            path: { project_id: projectId, voice_id: voiceId ?? '-' },
            throwOnError: true,
          })
        ).data,
      ),
    //: The plan too: whether the voice on the timeline is still the one picked is read off
    //: it, and a new voice — or the same one at another quality — needs generating again.
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: keys.projects })
      void qc.invalidateQueries({ queryKey: keys.plan(projectId) })
    },
  })
}

/**
 * Where the picture sits inside one export shape.
 *
 * Optimistic, because it is set by dragging: the frame has to stay where the hand left it,
 * not jump back to the old position for the length of a round trip and then snap forward.
 * Rolled back if the server refuses.
 */
export function useSetFraming(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({ aspect, framing }: { aspect: string; framing: FramingIn }) =>
      as<ProjectOut>(
        (
          await projectsSetFraming({
            path: { project_id: projectId!, aspect },
            body: framing,
            throwOnError: true,
          })
        ).data,
      ),
    onMutate: async ({ aspect, framing }) => {
      await qc.cancelQueries({ queryKey: keys.projects })
      const before = qc.getQueryData<ProjectOut[]>(keys.projects)
      qc.setQueryData<ProjectOut[]>(keys.projects, (list) =>
        list?.map((p) =>
          p.id === projectId ? { ...p, framing: { ...(p.framing ?? {}), [aspect]: framing } } : p,
        ),
      )
      return { before }
    },
    onError: (_e, _v, ctx) => {
      if (ctx?.before) qc.setQueryData(keys.projects, ctx.before)
    },
    onSettled: () => qc.invalidateQueries({ queryKey: keys.projects }),
  })
}

/**
 * Speak a dub's subtitles in the voice picked, and put it on the timeline. Takes as long as
 * the lines take to synthesize — minutes for a long video the first time — and answers with
 * the plan, every line now carrying its voice track.
 */
export function useGenerateVoice(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    //: Answered at once: the voice is made by a job, followed on the project (`useProject`),
    //: which reads the plan again once it is done.
    mutationFn: async () =>
      as<ProjectOut>(
        (
          await projectsGenerateVoice({
            path: { project_id: projectId! },
            throwOnError: true,
          })
        ).data,
      ),
    onSuccess: (project) => {
      qc.setQueryData(keys.project(project.id), project)
      //: A drawn video's voice is its draft's own job, not a phase: the plan says when.
      return qc.invalidateQueries({ queryKey: keys.plan(project.id) })
    },
    //: Under the voice bar, as `voiceProblem`.
    meta: INLINE,
  })
}

/**
 * Make a subtitled video a dub, or a dub a subtitled video again — in place, everything else
 * kept. The plan carries the lane, and the project list shows it.
 */
export function useSwitchLane(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (recipe: 'dub' | 'subtitle_only') =>
      as<PlanOut>(
        (
          await projectsSwitchLane({
            path: { project_id: projectId!, recipe },
            throwOnError: true,
          })
        ).data,
      ),
    onSuccess: (plan) => {
      if (projectId) qc.setQueryData(keys.plan(projectId), plan)
      void qc.invalidateQueries({ queryKey: keys.projects })
    },
  })
}

/**
 * How the dub sits over the original sound. Optimistic: the preview follows the switch at
 * once, the way a mixer does, rather than after a save.
 */
export function useSetDubAudio(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (mix: DubAudio) =>
      as<PlanOut>(
        (
          await projectsSetDubAudio({
            path: { project_id: projectId! },
            body: mix,
            throwOnError: true,
          })
        ).data,
      ),
    onMutate: async (mix) => {
      if (!projectId) return { before: undefined }
      await qc.cancelQueries({ queryKey: keys.plan(projectId) })
      const before = qc.getQueryData<PlanOut>(keys.plan(projectId))
      qc.setQueryData<PlanOut>(keys.plan(projectId), (plan) =>
        plan ? { ...plan, dub_audio: mix } : plan,
      )
      return { before }
    },
    onError: (_e, _v, ctx) => {
      if (projectId && ctx?.before) qc.setQueryData(keys.plan(projectId), ctx.before)
    },
    //: The server's plan, not just the optimistic setting: a new pace leaves the voice out of
    //: date, and that is what sets the voice re-placing itself. Kept only the setting, the
    //: editor never heard the voice needed moving, and the speed seemed not to apply.
    onSuccess: (plan) => {
      if (projectId) qc.setQueryData(keys.plan(projectId), plan)
    },
  })
}

/**
 * The shape the editor is on, kept with the project. Optimistic: the preview changes shape
 * the moment one is picked, not after a save and a refetch.
 */
export function useSetEditShape(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (aspect: string) =>
      as<ProjectOut>(
        (
          await projectsSetEditShape({
            path: { project_id: projectId!, aspect },
            throwOnError: true,
          })
        ).data,
      ),
    onMutate: async (aspect) => {
      if (!projectId) return { before: undefined }
      await qc.cancelQueries({ queryKey: keys.plan(projectId) })
      const before = qc.getQueryData<PlanOut>(keys.plan(projectId))
      qc.setQueryData<PlanOut>(keys.plan(projectId), (plan) =>
        plan ? { ...plan, edit_shape: aspect } : plan,
      )
      return { before }
    },
    onError: (_e, _v, ctx) => {
      if (projectId && ctx?.before) qc.setQueryData(keys.plan(projectId), ctx.before)
    },
  })
}

/**
 * Call the project something else. Optimistic, because a name typed into the header should
 * be the name the moment Enter is pressed — and everywhere it shows: the list and the plan.
 */
export function useRenameProject(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (title: string) =>
      as<ProjectOut>(
        (
          await projectsRenameProject({
            path: { project_id: projectId! },
            body: { title },
            throwOnError: true,
          })
        ).data,
      ),
    onMutate: async (title) => {
      await qc.cancelQueries({ queryKey: keys.projects })
      const before = qc.getQueryData<ProjectOut[]>(keys.projects)
      qc.setQueryData<ProjectOut[]>(keys.projects, (list) =>
        list?.map((p) => (p.id === projectId ? { ...p, title } : p)),
      )
      if (projectId) {
        qc.setQueryData<PlanOut>(keys.plan(projectId), (plan) => (plan ? { ...plan, title } : plan))
      }
      return { before }
    },
    onError: (_e, _v, ctx) => {
      if (ctx?.before) qc.setQueryData(keys.projects, ctx.before)
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: keys.projects })
      if (projectId) qc.invalidateQueries({ queryKey: keys.plan(projectId) })
    },
  })
}

/**
 * Every text layer on the project, written as one list.
 *
 * Optimistic: layers are typed into and dragged, and the preview has to show each change at
 * once rather than the last saved list.
 */
export function useSetTexts(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (layers: TextLayerIn[]) =>
      as<ProjectOut>(
        (
          await projectsSetTexts({
            path: { project_id: projectId! },
            body: { layers },
            throwOnError: true,
          })
        ).data,
      ),
    onMutate: async (layers) => {
      await qc.cancelQueries({ queryKey: keys.projects })
      const before = qc.getQueryData<ProjectOut[]>(keys.projects)
      qc.setQueryData<ProjectOut[]>(keys.projects, (list) =>
        list?.map((p) => (p.id === projectId ? { ...p, texts: { layers } } : p)),
      )
      return { before }
    },
    onError: (_e, _v, ctx) => {
      if (ctx?.before) qc.setQueryData(keys.projects, ctx.before)
    },
    onSettled: () => qc.invalidateQueries({ queryKey: keys.projects }),
  })
}

/**
 * Many captions rewritten in one request — replace-all, and its undo.
 *
 * Awaited by the caller rather than fired and forgotten, because the undo it offers is only
 * honest once the replacement has actually landed.
 */
export function useEditLines(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (lines: LineEdit[]) =>
      (
        await projectsEditLines({
          path: { project_id: projectId! },
          body: { lines },
          throwOnError: true,
        })
      ).data,
    onSettled: () => qc.invalidateQueries({ queryKey: keys.plan(projectId ?? '') }),
    //: Find-and-replace says itself when a replacement did not save.
    meta: INLINE,
  })
}

/** The renderer's faces, and which family each language and typeface uses. */
export function useFonts() {
  return useQuery({
    queryKey: ['fonts'] as const,
    staleTime: Infinity,
    queryFn: async () => as<FontsOut>((await fontsListFonts({ throwOnError: true })).data),
  })
}

/** Every blur region on the project, written as one list. Optimistic: they are dragged. */
export function useSetBlurs(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (regions: BlurIn[]) =>
      as<ProjectOut>(
        (
          await projectsSetBlurs({
            path: { project_id: projectId! },
            body: { regions },
            throwOnError: true,
          })
        ).data,
      ),
    onMutate: async (regions) => {
      await qc.cancelQueries({ queryKey: keys.projects })
      const before = qc.getQueryData<ProjectOut[]>(keys.projects)
      qc.setQueryData<ProjectOut[]>(keys.projects, (list) =>
        list?.map((p) => (p.id === projectId ? { ...p, blurs: { regions } } : p)),
      )
      return { before }
    },
    onError: (_e, _v, ctx) => {
      if (ctx?.before) qc.setQueryData(keys.projects, ctx.before)
    },
    onSettled: () => qc.invalidateQueries({ queryKey: keys.projects }),
  })
}

/**
 * The edit — which stretches of which uploads make the video, in order — and every upload it
 * can draw from. Only for projects made from the creator's own footage.
 */
export function useSequence(projectId: string | null, enabled: boolean) {
  return useQuery({
    queryKey: ['sequence', projectId ?? ''] as const,
    enabled: Boolean(projectId) && enabled,
    queryFn: async () =>
      as<SequenceOut>(
        (await projectsGetSequence({ path: { project_id: projectId! }, throwOnError: true })).data,
      ),
  })
}

/** Save the edit. Optimistic: clips are trimmed by dragging and the preview must follow. */
export function useSetSequence(projectId: string | null) {
  const qc = useQueryClient()
  const key = ['sequence', projectId ?? ''] as const
  return useMutation({
    mutationFn: async (clips: ClipIn[]) =>
      as<SequenceOut>(
        (
          await projectsSetSequence({
            path: { project_id: projectId! },
            body: { clips },
            throwOnError: true,
          })
        ).data,
      ),
    onMutate: async (clips) => {
      await qc.cancelQueries({ queryKey: key })
      const before = qc.getQueryData<SequenceOut>(key)
      if (before) {
        qc.setQueryData<SequenceOut>(key, {
          ...before,
          clips,
          total_ms: clips.reduce((n, c) => n + (c.out_ms - c.in_ms), 0),
        })
      }
      return { before }
    },
    onError: (_e, _v, ctx) => {
      if (ctx?.before) qc.setQueryData(key, ctx.before)
    },
    onSettled: () => qc.invalidateQueries({ queryKey: key }),
  })
}

/**
 * Make the clip of these moments, each named by where it starts. The server rebuilds the edit
 * from them, so both the plan (which moments are ticked) and the sequence change.
 */
export function useChooseMoments(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (chosen: number[]) =>
      as<PlanOut>(
        (
          await projectsChooseMoments({
            path: { project_id: projectId! },
            body: { chosen },
            throwOnError: true,
          })
        ).data,
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: keys.plan(projectId ?? '') })
      void qc.invalidateQueries({ queryKey: ['sequence', projectId ?? ''] })
    },
  })
}

/** Join an upload onto the end of the video; its lines arrive in the plan. */
/** Put a different one of the narration's pictures under one line. Answers with the plan. */
export function useChoosePicture(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({ sceneId, assetId }: { sceneId: string; assetId: string }) =>
      as<PlanOut>(
        (
          await projectsChoosePicture({
            path: { project_id: projectId!, scene_id: sceneId },
            body: { asset_id: assetId },
            throwOnError: true,
          })
        ).data,
      ),
    onSuccess: (plan) => {
      if (projectId) qc.setQueryData(keys.plan(projectId), plan)
    },
  })
}

export function useJoinClip(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    //: Answered at once: the clip is heard and laid on by jobs, followed on the project
    //: (`useProject`), which reads the edit and the lines again once it is in.
    mutationFn: async (body: { asset_id: string; transcript_asset_id?: string | null }) =>
      as<ProjectOut>(
        (
          await projectsJoinClip({
            path: { project_id: projectId! },
            body,
            throwOnError: true,
          })
        ).data,
      ),
    onSuccess: (project) => {
      qc.setQueryData(keys.project(project.id), project)
    },
    //: The clip track says why a video could not be added.
    meta: INLINE,
  })
}

/**
 * The captions as the renderer draws them — its CSS for this shape and look, and every line
 * split its way — so the editor's preview is the export. `version` changes whenever a line's
 * words do, so an edit is reflected; the previous layout stays up while the next arrives.
 */
export function useCaptionLayout(
  projectId: string | null,
  look: {
    aspect: string
    style: string
    bottom: number
    scale: number
    /** The caption box: how wide its lines run, and where its middle sits — frame shares. */
    width?: number
    x?: number
    typeface: string
    color?: string
    bold: boolean
    italic?: boolean
    /** The burnt-in languages in order, comma-separated — the stack the editor is showing. */
    tracks?: string
    background?: string
    background_opacity?: number
    shadow?: string
    shadow_blur?: number
    stroke?: string
    stroke_width?: number
    ring?: string
    ring_width?: number
    highlight?: string
  },
  version: string,
) {
  return useQuery({
    queryKey: ['caption-layout', projectId ?? '', look, version] as const,
    enabled: Boolean(projectId),
    placeholderData: (previous) => previous,
    queryFn: async () =>
      as<CaptionLayoutOut>(
        (
          await projectsCaptionLayout({
            path: { project_id: projectId! },
            query: look,
            throwOnError: true,
          })
        ).data,
      ),
  })
}

/** The looks a text layer can take, with the renderer's own CSS. Fixed per deploy. */
export function useTextStyles() {
  return useQuery({
    queryKey: ['text-styles'] as const,
    staleTime: Infinity,
    queryFn: async () =>
      as<TextStyleOut[]>((await projectsTextStyles({ throwOnError: true })).data),
  })
}

/**
 * Giving every caption enough time to be read.
 *
 * Invalidates the plan, because it changes both the cue timings and — when the lines are too
 * long for the time available at all — the words themselves.
 */
export function useFixTiming(projectId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (condense: boolean) =>
      as<PlanOut>(
        (
          await projectsFixTiming({
            path: { project_id: projectId },
            query: { condense },
            throwOnError: true,
          })
        ).data,
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.plan(projectId) }),
  })
}

/**
 * Taking "Fix the pace" back: the timings and words it changed, as they were before it ran.
 * Lines changed by hand since are left as they are — the server decides that, line by line.
 */
export function useResetTiming(projectId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async () =>
      as<PlanOut>(
        (
          await projectsResetTiming({
            path: { project_id: projectId },
            throwOnError: true,
          })
        ).data,
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.plan(projectId) }),
  })
}

export function useProjects() {
  return useQuery({
    queryKey: keys.projects,
    queryFn: async () =>
      as<ProjectOut[]>((await projectsListProjects({ throwOnError: true })).data),
  })
}

/**
 * A project's preparation while there is something to wait for — its steps running, or one
 * failed — and null once it is ready (or was made before preparing ran in the background).
 */
export function preparingOf(project: ProjectOut | undefined): PhaseOut | null {
  return runningOf(project, 'prepare') ?? failedOf(project, 'prepare')
}

/** A phase of the project — `prepare`, `voice`, `join` — while its steps are running. */
export function runningOf(project: ProjectOut | undefined, phase: string): PhaseOut | null {
  const run = project?.phases?.[phase]
  return run?.status === 'running' ? run : null
}

/** A phase of the project whose last run stopped, with the sentence saying why. */
export function failedOf(project: ProjectOut | undefined, phase: string): PhaseOut | null {
  const run = project?.phases?.[phase]
  return run?.status === 'failed' ? run : null
}

/**
 * One project, read while one of its phases runs on the server.
 *
 * Polled only while steps are running: the server moves a step to done only once the job that
 * ran it said so, and this is how the page hears it. A failed phase stops the poll until it is
 * tried again.
 *
 * When a voice or a joined clip finishes, what it changed — the plan's lines and tracks, the
 * edit — is read again here, once, rather than by every screen that watches the phase.
 */
export function useProject(projectId: string | null) {
  const qc = useQueryClient()
  return useQuery({
    queryKey: keys.project(projectId ?? ''),
    enabled: Boolean(projectId),
    queryFn: async () => {
      const id = projectId!
      const before = qc.getQueryData<ProjectOut>(keys.project(id))
      const now = as<ProjectOut>(
        (await projectsGetProject({ path: { project_id: id }, throwOnError: true })).data,
      )
      const finished = Object.keys(now.phases ?? {}).some(
        (phase) =>
          before?.phases?.[phase]?.status === 'running' &&
          now.phases?.[phase]?.status !== 'running',
      )
      if (finished) {
        void qc.invalidateQueries({ queryKey: keys.plan(id) })
        void qc.invalidateQueries({ queryKey: ['sequence', id] })
      }
      return now
    },
    refetchInterval: (query) =>
      Object.values((query.state.data as ProjectOut | undefined)?.phases ?? {}).some(
        (run) => run?.status === 'running',
      )
        ? WHILE_WORKING
        : false,
  })
}

export function usePlan(projectId: string | null) {
  /*
   * Not asked for while the project is still being prepared: there is no plan yet, and the
   * screens that read one took an empty answer as final — auto-drafting nothing, seeding no
   * beats, and no longer polling. It is asked for the moment preparation is ready. A project
   * that cannot be read on its own is not held up by it.
   */
  const project = useProject(projectId)
  const settled = project.isError || (project.isSuccess && !preparingOf(project.data))
  return useQuery({
    queryKey: keys.plan(projectId ?? ''),
    enabled: Boolean(projectId) && settled,
    queryFn: async () =>
      as<PlanOut>(
        (await projectsGetPlan({ path: { project_id: projectId! }, throwOnError: true })).data,
      ),
    // Poll while anything is still coming, and stop once everything has settled — a
    // storyboard nothing is happening to is static until the user acts, and polling it is
    // wasted work.
    //
    // `draft` has to count as unsettled. It means "queued, not yet picked up by a worker",
    // and leaving it out made the storyboard stop refetching the instant it loaded: every
    // scene was still `draft`, so it looked finished, and the previews landed into a page
    // that had already stopped asking.
    //
    // But only on a lane that generates pictures. On every other lane a scene is `draft` for
    // good — nothing will ever pick it up — so a subtitle project polled every two seconds for
    // as long as it was open, re-rendering its two hundred lines each time, and the editor
    // spent most of its time redrawing a list that had not changed.
    refetchInterval: (query) => {
      const plan = query.state.data as PlanOut | undefined
      const generates = plan?.recipe === 'explainer'
      return plan?.scenes.some((s) => UNSETTLED.has(s.state) && (generates || s.state !== 'draft'))
        ? WHILE_WORKING
        : false
    },
  })
}

export function useCreateProject() {
  const qc = useQueryClient()
  return useMutation({
    // The generated request type, not a copy of it. The hand-written version silently went
    // stale the moment the server grew a field, and the compiler could not say so — it just
    // rejected the new one as unknown.
    //: Answered at once, with the project and its preparation; the plan comes when that is
    //: ready (`useProject`).
    mutationFn: async (body: NewProject) =>
      as<ProjectOut>((await projectsCreateProject({ body, throwOnError: true })).data),
    onSuccess: (project) => {
      qc.setQueryData(keys.project(project.id), project)
      return qc.invalidateQueries({ queryKey: keys.projects })
    },
    //: The brief says why, beside its button.
    meta: INLINE,
  })
}

/**
 * Move every cue by the same amount.
 *
 * Its own mutation rather than a loop of edits: a forty-cue track is forty requests, forty
 * cache invalidations and a visibly stuttering list, and it is the fix creators reach for
 * first — a subtitle file being a second out is the most ordinary thing wrong with one.
 */
export function useShiftCues(projectId: string | null) {
  return useSceneMutation(projectId, async (args: { planId: string; byMs: number }) =>
    as<SceneOut[]>(
      (
        await scenesShift({
          path: { plan_id: args.planId },
          query: { by_ms: args.byMs },
          throwOnError: true,
        })
      ).data,
    ),
  )
}

/** Take every "Shift all" back — each line where it was before the first one. */
export function useResetShift(projectId: string | null) {
  return useSceneMutation(projectId, async (args: { planId: string }) =>
    as<SceneOut[]>(
      (
        await scenesResetShift({
          path: { plan_id: args.planId },
          throwOnError: true,
        })
      ).data,
    ),
  )
}

/**
 * Add or remove a burnt-in caption language.
 *
 * Adding one is answered at once: the lines are translated by a job, followed on the project
 * (`useProject`, `phases.tracks`), which reads the plan again once they are in — and only then
 * is the language on screen. Removing one needs no translating, so it is done when answered.
 */
export function useTracks(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (args: {
      projectId: string
      language: string
      on: boolean
      /**
       * Whether the language goes on screen, or is only translated so it can be read.
       *
       * A creator subtitling Chinese into Burmese cannot check the Burmese against a source
       * they do not read, so the editor offers English alongside — a language to check
       * *against*, which is not one they want burnt into the video.
       */
      burn?: boolean
    }) => {
      const path = { project_id: args.projectId, language: args.language }
      if (!args.on) {
        await projectsDropTrack({ path, throwOnError: true })
        return null
      }
      const query = args.burn === false ? { burn: false } : undefined
      return as<ProjectOut>((await projectsAddTrack({ path, query, throwOnError: true })).data)
    },
    onSuccess: (project) => {
      if (project) qc.setQueryData(keys.project(project.id), project)
      if (projectId) void qc.invalidateQueries({ queryKey: keys.plan(projectId) })
    },
    //: Shown over the editor as `trackError`.
    meta: INLINE,
  })
}

/**
 * Every burnt-in language at once, in order — the first is the main caption.
 *
 * One request rather than a remove and an add: those raced, and switching the subtitle
 * language twice left three languages on the video. New languages are translated first, by a
 * job followed on the project as `useTracks` is, and the list is applied once they are in.
 */
export function useSetTracks(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (args: { projectId: string; languages: string[] }) =>
      as<ProjectOut>(
        (
          await projectsSetTracks({
            path: { project_id: args.projectId },
            body: { languages: args.languages },
            throwOnError: true,
          })
        ).data,
      ),
    /*
     * A reorder or a removal shows at once — the preview follows the plan's languages — and
     * is put back if the server refuses it. Not an addition: a new language has nothing to
     * show until it is translated, so that waits for the answer.
     */
    onMutate: async (args) => {
      const key = keys.plan(args.projectId)
      const before = qc.getQueryData<PlanOut>(key)
      const now = before?.caption_languages ?? []
      if (!before || !args.languages.every((c) => now.includes(c))) return { before: undefined }
      await qc.cancelQueries({ queryKey: key })
      qc.setQueryData<PlanOut>(key, { ...before, caption_languages: args.languages })
      return { before }
    },
    onSuccess: (project) => {
      qc.setQueryData(keys.project(project.id), project)
    },
    onError: (_error, args, context) => {
      if (context?.before) qc.setQueryData(keys.plan(args.projectId), context.before)
    },
    onSettled: () => {
      if (projectId) void qc.invalidateQueries({ queryKey: keys.plan(projectId) })
    },
    //: Shown in the subtitles picker as `tracksProblem`.
    meta: INLINE,
  })
}

/**
 * Throw a project away.
 *
 * The server refunds whatever the project was still holding before deleting it — see
 * `DELETE /projects/{id}` — so the balance is refetched too, not just the list.
 */
export function useDeleteProject() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (projectId: string) => {
      await projectsDeleteProject({ path: { project_id: projectId }, throwOnError: true })
      return projectId
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: keys.projects })
      void qc.invalidateQueries({ queryKey: keys.credits })
    },
  })
}

/** What everything costs — the server's price list, so nothing here can disagree with it. */
export function useTariff() {
  return useQuery({
    queryKey: ['tariff'],
    queryFn: async () => as<TariffOut>((await creditsTariff({ throwOnError: true })).data),
    staleTime: 60 * 60 * 1000,
  })
}

export function useCredits() {
  return useQuery({
    queryKey: keys.credits,
    queryFn: async () => as<BalanceOut>((await creditsBalance({ throwOnError: true })).data),
  })
}

export function useHistory() {
  return useQuery({
    queryKey: keys.history,
    queryFn: async () => as<LedgerEntryOut[]>((await creditsHistory({ throwOnError: true })).data),
  })
}

export function useQuote(projectId: string | null) {
  return useQuery({
    queryKey: keys.quote(projectId ?? ''),
    enabled: Boolean(projectId),
    queryFn: async () =>
      as<QuoteOut>(
        (await creditsQuote({ path: { project_id: projectId! }, throwOnError: true })).data,
      ),
  })
}

export function useDraft(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async () =>
      (await projectsDraft({ path: { project_id: projectId! }, throwOnError: true })).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.plan(projectId ?? '') }),
    //: `useLiveStudio` reads the failure: a shortfall for the storyboard, a toast otherwise.
    meta: INLINE,
  })
}

// ---------------------------------------------------------------- one scene at a time

/** Everything a scene action needs to invalidate, in one place so none of them forgets one. */
function useSceneMutation<A>(
  projectId: string | null,
  run: (args: A) => Promise<unknown>,
  { costs = false, inline = false }: { costs?: boolean; inline?: boolean } = {},
) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: run,
    meta: { inline },
    // Refetch rather than patching the cache by hand: the server is the only thing that
    // knows whether a worker also changed this scene while the request was in flight.
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.plan(projectId ?? '') })
      if (costs) {
        qc.invalidateQueries({ queryKey: keys.credits })
        qc.invalidateQueries({ queryKey: keys.quote(projectId ?? '') })
      }
    },
  })
}

export function useEditScene(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async (args: {
      sceneId: string
      // The generated type, not a copy: the hand-written one went stale the moment the
      // server grew a field, and the compiler could only say the new one was unknown.
      patch: SceneEdit
    }) =>
      (
        await scenesEditScene({
          path: { scene_id: args.sceneId },
          body: args.patch,
          throwOnError: true,
        })
      ).data,
  )
}

/**
 * The words of a line's original that became `spelled` in a translation of it.
 *
 * A name is saved from the translated line, but translation finds it by its source text —
 * which the creator may not be able to read. `null` when it could not be found, and the
 * creator is asked instead.
 */
export async function findNameSource(
  sceneId: string,
  line: string,
  spelled: string,
): Promise<string | null> {
  try {
    const found = as<{ term: string | null }>(
      (
        await scenesNameSource({
          path: { scene_id: sceneId },
          body: { line, spelled },
          throwOnError: true,
        })
      ).data,
    )
    return found?.term ?? null
  } catch {
    return null
  }
}

export function useRegenerate(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async (args: { sceneId: string; tier?: string }) =>
      (
        await scenesRegenerate({
          path: { scene_id: args.sceneId },
          query: args.tier ? { tier: args.tier } : undefined,
          throwOnError: true,
        })
      ).data,
    //: Read by `useLiveStudio`: a shortfall goes to the storyboard, anything else to a toast.
    { costs: true, inline: true },
  )
}

export function useUpgrade(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async (args: { sceneId: string; tier?: string }) =>
      (
        await scenesUpgrade({
          path: { scene_id: args.sceneId },
          query: args.tier ? { tier: args.tier } : undefined,
          throwOnError: true,
        })
      ).data,
    //: Read by `useLiveStudio`: a shortfall goes to the storyboard, anything else to a toast.
    { costs: true, inline: true },
  )
}

export function useRevert(projectId: string | null) {
  return useSceneMutation(projectId, async (args: { sceneId: string }) =>
    as<SceneOut>(
      (await scenesRevert({ path: { scene_id: args.sceneId }, throwOnError: true })).data,
    ),
  )
}

export function useAddScene(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async (args: {
      planId: string
      index?: number
      script_line?: string
      /** How long the new cue runs. */
      duration_ms?: number
      /**
       * Where it sits in the source video.
       *
       * Required for a subtitle track: without it the caption stage falls back to the running
       * total of the scenes before this one, which on a lane that hands the video back whole
       * is not a position in the video at all — the line would appear at the wrong moment.
       */
      source_start_ms?: number
      source_asset_id?: string | null
      /** A photo of the creator's to be the scene's picture as it is. */
      picture_asset_id?: string | null
      /** What the picture shows, for one drawn from its line. */
      prompt?: string
    }) =>
      as<SceneOut>(
        (
          await scenesAddScene({
            path: { plan_id: args.planId },
            body: {
              index: args.index ?? null,
              script_line: args.script_line ?? '',
              ...(args.duration_ms ? { duration_ms: args.duration_ms } : {}),
              ...(args.source_start_ms !== undefined
                ? { source_start_ms: args.source_start_ms }
                : {}),
              ...(args.source_asset_id ? { source_asset_id: args.source_asset_id } : {}),
              ...(args.picture_asset_id ? { picture_asset_id: args.picture_asset_id } : {}),
              ...(args.prompt ? { prompt: args.prompt } : {}),
            },
            throwOnError: true,
          })
        ).data,
      ),
  )
}

export function useDeleteScene(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async (args: { sceneId: string }) =>
      (await scenesDeleteScene({ path: { scene_id: args.sceneId }, throwOnError: true })).data,
  )
}

export function useMoveScene(projectId: string | null) {
  return useSceneMutation(projectId, async (args: { sceneId: string; index: number }) =>
    as<SceneOut[]>(
      (
        await scenesMove({
          path: { scene_id: args.sceneId },
          body: { index: args.index },
          throwOnError: true,
        })
      ).data,
    ),
  )
}

// ---------------------------------------------------------------- deliver

export function useRenders(projectId: string | null) {
  return useQuery({
    queryKey: keys.renders(projectId ?? ''),
    enabled: Boolean(projectId),
    queryFn: async () =>
      as<RenderOut[]>(
        (await rendersListRenders({ path: { project_id: projectId! }, throwOnError: true })).data,
      ),
    refetchInterval: (query) => {
      /*
       * Poll while anything is unfinished, not only while it is `queued`.
       *
       * A render row moves queued -> ready, but the check ran on the *cached* list: if the
       * page was opened before the render existed, that list was empty, `some` was false, and
       * the query never polled again. The row landed on the server and the screen went on
       * saying "not made yet" until something else happened to invalidate it.
       */
      const rows = query.state.data as RenderOut[] | undefined
      //: A failed render is finished too: polling it would never end.
      return rows?.some((r) => r.status !== 'ready' && r.status !== 'failed')
        ? WHILE_WORKING
        : false
    },
  })
}

export function useRender(renderId: string | null) {
  return useQuery({
    queryKey: ['render', renderId ?? ''],
    enabled: Boolean(renderId),
    queryFn: async () =>
      as<RenderOut>(
        (await rendersGetRender({ path: { render_id: renderId! }, throwOnError: true })).data,
      ),
  })
}

export function useStartRender(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    // The generated type, so a field added on the server is usable here without
    // the compiler rejecting it as unknown.
    mutationFn: async (body: NewRender) =>
      as<RenderOut[]>(
        (
          await rendersStartRender({
            path: { project_id: projectId! },
            body,
            throwOnError: true,
          })
        ).data,
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.renders(projectId ?? '') }),
    //: Deliver shows why, as `renderError`.
    meta: INLINE,
  })
}

// ---------------------------------------------------------------- jobs

export function useJobs(projectId: string | null) {
  return useQuery({
    queryKey: keys.jobs(projectId),
    queryFn: async () =>
      as<JobOut[]>(
        (
          await jobsListJobs({
            query: projectId ? { project_id: projectId } : undefined,
            throwOnError: true,
          })
        ).data,
      ),
    refetchInterval: (query) => {
      const rows = query.state.data as JobOut[] | undefined
      return rows?.some((j) => j.status === 'queued' || j.status === 'running')
        ? WHILE_WORKING
        : false
    },
  })
}

export function useRetryJob(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (jobId: string) =>
      as<JobOut>((await jobsRetry({ path: { job_id: jobId }, throwOnError: true })).data),
    //: The project too: a retried preparation step is running again, and its poll restarts.
    onSuccess: () =>
      Promise.all([
        qc.invalidateQueries({ queryKey: keys.jobs(projectId) }),
        qc.invalidateQueries({ queryKey: keys.project(projectId ?? '') }),
      ]),
  })
}

// ---------------------------------------------------------------- script studio

/**
 * Read-aloud length.
 *
 * Debounced by the caller, not here: this is arithmetic over the language pack's reading
 * speed with no model call behind it, so the only reason to debounce is the round trip.
 */
export function useTiming(text: string, language: string, targetMs: number) {
  return useQuery({
    queryKey: ['timing', text, language, targetMs],
    enabled: text.trim().length > 0,
    queryFn: async () =>
      as<Timing>(
        (
          await scriptReadTiming({
            body: { text, language, target_ms: targetMs },
            throwOnError: true,
          })
        ).data,
      ),
  })
}

export function useBeats(text: string, language: string, targetMs: number) {
  return useQuery({
    queryKey: ['beats', text, language, targetMs],
    enabled: text.trim().length > 0,
    queryFn: async () =>
      as<BeatsOut>(
        (await scriptBeats({ body: { text, language, target_ms: targetMs }, throwOnError: true }))
          .data,
      ),
  })
}

export function useHooks() {
  return useMutation({
    mutationFn: async (body: { text: string; language?: string }) =>
      as<Hooks>((await scriptHooks({ body, throwOnError: true })).data),
    //: The hooks panel says why there are none, with a way to ask again.
    meta: INLINE,
  })
}

export function useRewrite() {
  return useMutation({
    mutationFn: async (body: { line: string; operation: string; language?: string }) =>
      as<{ line: string }>((await scriptRewrite({ body, throwOnError: true })).data),
  })
}

/**
 * Post copy, per platform.
 *
 * A query rather than a mutation even though it POSTs: it is a read of "what should this
 * video's caption be", it has no side effect, and the Deliver screen wants it cached for as
 * long as the script has not changed. Keyed by the script so an edit invalidates it.
 */
export function usePostCopy(
  title: string,
  script: string,
  language: string,
  round = 0,
  context: { texts?: string[]; kind?: string } = {},
) {
  const texts = context.texts ?? []
  const kind = context.kind ?? ''
  return useQuery({
    //: `round` asks for another draft of the same video: a new key, so a new answer, and the
    //: drafts before it stay cached to go back to.
    queryKey: ['post-copy', title, script, language, round, texts, kind],
    enabled: script.trim().length > 0,
    staleTime: Infinity,
    queryFn: async () =>
      as<PostCopy[]>(
        (
          await scriptPostCopy({
            body: { title, script, language, texts, kind },
            throwOnError: true,
          })
        ).data,
      ),
  })
}

// ---------------------------------------------------------------- uploads

export function useUpload() {
  //: Bytes sent of the file going up now — what the screen draws the bar from.
  const [progress, setProgress] = useState<{ sent: number; total: number } | null>(null)
  const mutation = useMutation({
    /*
     * Every caller says why an upload failed in its own place — the brief, the recording, the
     * clip track — or in a toast worded for what was being added (a logo, the music). A
     * generic "That change was not saved" from the cache on top would say it twice.
     */
    meta: INLINE,
    mutationFn: async (file: File) => {
      try {
        return await uploadFile(file, (sent, total) => setProgress({ sent, total }))
      } finally {
        setProgress(null)
      }
    },
  })
  return Object.assign(mutation, { progress })
}

/*
 * The creator's own voice: null until one is made.
 */
export function useMyVoice() {
  return useQuery({
    queryKey: keys.myVoice,
    queryFn: async () => {
      const r = await channelGetVoice({ throwOnError: true })
      return (r.data ?? null) as VoiceCloneOut | null
    },
    staleTime: 60_000,
  })
}

export function useMakeVoice() {
  const qc = useQueryClient()
  return useMutation({
    meta: { inline: true },
    mutationFn: async (body: { asset_id: string; own: boolean; honest: boolean; name?: string }) =>
      as<VoiceCloneOut>((await channelMakeVoice({ body, throwOnError: true })).data),
    onSuccess: (made) => {
      qc.setQueryData(keys.myVoice, made)
      void qc.invalidateQueries({ queryKey: keys.channel })
      void qc.invalidateQueries({ queryKey: ['voices'] })
    },
  })
}

export function useRenameVoice() {
  const qc = useQueryClient()
  return useMutation({
    meta: { inline: true },
    mutationFn: async (name: string) =>
      as<VoiceCloneOut>((await channelRenameVoice({ body: { name }, throwOnError: true })).data),
    onSuccess: (made) => {
      qc.setQueryData(keys.myVoice, made)
      void qc.invalidateQueries({ queryKey: ['voices'] })
    },
  })
}

export function useDeleteVoice() {
  const qc = useQueryClient()
  return useMutation({
    meta: { inline: true },
    mutationFn: async () => {
      await channelDeleteVoice({ throwOnError: true })
    },
    onSuccess: () => {
      qc.setQueryData(keys.myVoice, null)
      void qc.invalidateQueries({ queryKey: keys.channel })
      void qc.invalidateQueries({ queryKey: ['voices'] })
    },
  })
}

/**
 * A change to the whole script, asked for in the creator's own words.
 *
 * Free, and it touches nothing on the server: the answer is the script as it would read, for
 * the Script screen to put in place (and take back). Inline, because the reason it fails —
 * the writing model is not configured — is a sentence for under the box, not a toast.
 */
export function useAskScript() {
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: {
      beats: { kind: string; text: string }[]
      instruction: string
      language?: string
      target_ms?: number
    }) =>
      as<{ beats: { kind: string; text: string }[]; said?: string }>(
        (await scriptAsk({ body, throwOnError: true })).data,
      ),
  })
}

const accountKey = ['account'] as const

/** How this account signs in, which providers could be added, and whether it is an admin. */
export function useAccount() {
  return useQuery({
    queryKey: accountKey,
    queryFn: async () => as<AccountOut>((await accountAccount({ throwOnError: true })).data),
    staleTime: 60_000,
  })
}

/** A new password. Inline: a wrong current password is said under the field, not as a toast. */
export function useChangePassword() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: { current?: string; new: string }) => {
      await accountChangePassword({ body, throwOnError: true })
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: accountKey }),
  })
}

/** Join a provider: the server mints the signed state, then the browser goes there. */
export function useLinkProvider() {
  return useMutation({
    meta: INLINE,
    mutationFn: async (provider: string) => {
      const next = `${window.location.origin}${window.location.pathname}`
      const r = await accountLink({ path: { provider }, query: { next }, throwOnError: true })
      window.location.assign(as<{ url: string }>(r.data).url)
    },
  })
}

export function useUnlinkProvider() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (provider: string) => {
      await accountUnlink({ path: { provider }, throwOnError: true })
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: accountKey }),
  })
}

/** Delete the account. The caller signs out on success: the session no longer has an owner. */
export function useDeleteAccount() {
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: { email: string; password?: string }) => {
      await accountDeleteAccount({ body, throwOnError: true })
    },
  })
}

/** An admin giving an account credits, by its email. */
export function useGiveCredits() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: { email: string; amount: number; reason: string }) =>
      as<{ email: string; balance: number }>(
        (await adminGiveCredits({ body, throwOnError: true })).data,
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: keys.session })
      void qc.invalidateQueries({ queryKey: keys.credits })
    },
  })
}

// ---------------------------------------------------------------- generate

/** Photo to video: one photo, one camera move. Answers with what is now being made. */
export function useGeneratePhoto() {
  const qc = useQueryClient()
  return useMutation({
    //: Said on the tool itself — a short balance in particular, next to the price it missed.
    meta: INLINE,
    mutationFn: async (body: PhotoVideoIn) =>
      as<CreationOut>((await generatePhotoVideo({ body, throwOnError: true })).data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.credits })
      qc.invalidateQueries({ queryKey: keys.projects })
    },
  })
}

/**
 * One generated clip, watched until it lands.
 *
 * Its own poll rather than `usePlan`'s: a clip waiting for a worker sits in `preview_ready`,
 * which the storyboard rightly counts as settled, so that poll would stop before the clip had
 * even started. This one stops only when the scene is final or has failed.
 */
export function useCreation(projectId: string | null, sceneId: string | null) {
  const qc = useQueryClient()
  return useQuery({
    queryKey: ['creation', projectId ?? '', sceneId ?? ''],
    enabled: Boolean(projectId && sceneId),
    queryFn: async () => {
      const plan = as<PlanOut>(
        (await projectsGetPlan({ path: { project_id: projectId! }, throwOnError: true })).data,
      )
      const scene = plan.scenes.find((x) => x.id === sceneId) ?? null
      //: A clip that failed was refunded; the balance on screen should say so at once.
      if (scene?.state === 'failed') qc.invalidateQueries({ queryKey: keys.credits })
      return { plan, scene }
    },
    refetchInterval: (query) => {
      const state = query.state.data?.scene?.state
      return state === 'final' || state === 'failed' ? false : WHILE_WORKING
    },
  })
}

/**
 * Video from a script: the scenes are made from the words, then the storyboard's draft is
 * started at once, so the creator lands on pictures arriving rather than on an empty board
 * with a button to press. Answers with the project to open.
 */
export function useGenerateScript() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: ScriptVideoIn) => {
      const made = as<CreationOut>((await generateScriptVideo({ body, throwOnError: true })).data)
      await projectsDraft({ path: { project_id: made.project_id }, throwOnError: true })
      return made
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.credits })
      qc.invalidateQueries({ queryKey: keys.projects })
    },
  })
}

/** What a script will cost and run to, asked once typing settles — the server splits and
 *  times it exactly as it will when the scenes are made, so the price shown is the price held. */
export function useScriptQuote(script: string, voice: string | null) {
  const [settled, setSettled] = useState(script)
  useEffect(() => {
    const t = setTimeout(() => setSettled(script), 400)
    return () => clearTimeout(t)
  }, [script])
  const text = settled.trim()
  return useQuery({
    queryKey: ['generate', 'script-quote', text, voice],
    enabled: /[\p{L}\p{N}]/u.test(text),
    retry: false,
    placeholderData: (previous) => previous,
    queryFn: async () =>
      as<ScriptQuoteOut>(
        (await generateScriptQuote({ body: { script: text, voice_id: voice }, throwOnError: true }))
          .data,
      ),
  })
}

/** What an ad of this length holds when its storyboard is drafted, and how many shots. */
export function useAdPrice(seconds: 15 | 30, voice: string | null) {
  return useQuery({
    queryKey: ['generate', 'ad-price', seconds, voice],
    placeholderData: (previous) => previous,
    staleTime: 10 * 60_000,
    queryFn: async () =>
      as<AdPriceOut>(
        (await generateAdPrice({ query: { seconds, voice }, throwOnError: true })).data,
      ),
  })
}

/** Shop ad: the shots are written, then drafted at once, like a script. */
export function useShopAd() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: ShopAdIn) => {
      const made = as<CreationOut>((await generateShopAd({ body, throwOnError: true })).data)
      await projectsDraft({ path: { project_id: made.project_id }, throwOnError: true })
      return made
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.credits })
      qc.invalidateQueries({ queryKey: keys.projects })
    },
  })
}

/** What a comic of this many pages holds, in this style and voice. */
export function useComicPrice(pages: number, style: string, voice: string | null) {
  return useQuery({
    queryKey: ['generate', 'comic-price', pages, style, voice],
    enabled: pages > 0,
    placeholderData: (previous) => previous,
    queryFn: async () =>
      as<AdPriceOut>(
        (await generateComicPrice({ query: { pages, style, voice }, throwOnError: true })).data,
      ),
  })
}

/** Comic to video: the pages are read and narrated, then drafted — redrawn if restyled. */
export function useComicVideo() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: ComicVideoIn) => {
      const made = as<CreationOut>((await generateComicVideo({ body, throwOnError: true })).data)
      if (body.style !== 'keep') {
        await projectsDraft({ path: { project_id: made.project_id }, throwOnError: true })
      }
      return made
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.credits })
      qc.invalidateQueries({ queryKey: keys.projects })
    },
  })
}

/** What this many pictures cost in this shape. */
export function useImagePrice(count: number, aspect: string) {
  return useQuery({
    queryKey: ['generate', 'image-price', count, aspect],
    staleTime: 10 * 60_000,
    placeholderData: (previous) => previous,
    queryFn: async () =>
      as<AdPriceOut>(
        (await generateImagePriceOf({ query: { count, aspect }, throwOnError: true })).data,
      ),
  })
}

export function useAiImage() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: ImageIn) =>
      as<CreationOut>((await generateAiImage({ body, throwOnError: true })).data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.credits })
      qc.invalidateQueries({ queryKey: keys.projects })
    },
  })
}

/** A Generate project's pictures as they land: polled until every one is drawn or failed. */
export function usePictures(projectId: string | null) {
  const qc = useQueryClient()
  return useQuery({
    queryKey: ['pictures', projectId ?? ''],
    enabled: Boolean(projectId),
    queryFn: async () => {
      const plan = as<PlanOut>(
        (await projectsGetPlan({ path: { project_id: projectId! }, throwOnError: true })).data,
      )
      if (plan.scenes.some((x) => x.state === 'failed')) {
        qc.invalidateQueries({ queryKey: keys.credits })
      }
      return plan.scenes
    },
    refetchInterval: (query) => {
      const scenes = query.state.data ?? []
      const done =
        scenes.length > 0 && scenes.every((x) => x.preview_asset_id || x.state === 'failed')
      return done ? false : WHILE_WORKING
    },
  })
}

/** What saying these words on camera costs, and how long they take — asked once typing settles. */
export function useTalkingQuote(words: string, voice: string | null) {
  const [settled, setSettled] = useState(words)
  useEffect(() => {
    const t = setTimeout(() => setSettled(words), 400)
    return () => clearTimeout(t)
  }, [words])
  const text = settled.trim()
  return useQuery({
    queryKey: ['generate', 'talking-quote', text, voice],
    enabled: /[\p{L}\p{N}]/u.test(text),
    retry: false,
    placeholderData: (previous) => previous,
    queryFn: async () =>
      as<ScriptQuoteOut>(
        (await generateTalkingQuote({ body: { words: text, voice_id: voice }, throwOnError: true }))
          .data,
      ),
  })
}

export function useTalkingAvatar() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: TalkingIn) =>
      as<CreationOut>((await generateTalkingAvatar({ body, throwOnError: true })).data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.credits })
      qc.invalidateQueries({ queryKey: keys.projects })
    },
  })
}

/** Ask Lumina: the request read, and one tool set up to make it. Free; changes nothing. */
export function useAsk() {
  return useMutation({
    meta: INLINE,
    mutationFn: async (text: string) =>
      as<ToolAsked>((await generateAsk({ body: { text }, throwOnError: true })).data),
  })
}

/** What a written video of this length holds, in this voice. */
export function useStoryPrice(seconds: 30 | 60 | 180, voice: string | null) {
  return useQuery({
    queryKey: ['generate', 'story-price', seconds, voice],
    placeholderData: (previous) => previous,
    queryFn: async () =>
      as<ScriptQuoteOut>(
        (await generateStoryPrice({ query: { seconds, voice }, throwOnError: true })).data,
      ),
  })
}

/** A story, the news, a recipe: written (or taken as written), then drafted at once. */
export function useStory() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: StoryIn) => {
      const made = as<CreationOut>((await generateStoryVideo({ body, throwOnError: true })).data)
      //: Not drafted here: the story is read first, then "Draw it" draws its cast and scenes.
      return made
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.credits })
      qc.invalidateQueries({ queryKey: keys.projects })
    },
  })
}

/** What a trend tool will hold, from the inputs it will be made from. */
export function useEffectPrice(
  effect: EffectIn['effect'],
  video: string | null,
  words: string,
  voice: string | null,
  quality: VideoQuality = 'standard',
) {
  const [settled, setSettled] = useState(words)
  useEffect(() => {
    const t = setTimeout(() => setSettled(words), 400)
    return () => clearTimeout(t)
  }, [words])
  return useQuery({
    queryKey: ['generate', 'effect-price', effect, video, settled, voice, quality],
    placeholderData: (previous) => previous,
    queryFn: async () =>
      as<AdPriceOut>(
        (
          await generateEffectPrice({
            query: { effect, video, words: settled, voice, quality },
            throwOnError: true,
          })
        ).data,
      ),
  })
}

/** A trend: one scene, one job, one hold — answered with what to watch. */
export function useMakeEffect() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: EffectIn) =>
      as<CreationOut>((await generateEffect({ body, throwOnError: true })).data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.credits })
      qc.invalidateQueries({ queryKey: keys.projects })
    },
  })
}

/** What a change to one scene in the editor will hold. Null `effect`: nothing to price yet. */
export function useMagicPrice(
  sceneId: string | null,
  effect: MagicIn['effect'] | 'move' | null,
  video: string | null,
  /** The scene's line, for a lip sync: priced by how long it takes to say. */
  words = '',
) {
  return useQuery({
    queryKey: ['generate', 'magic-price', sceneId, effect, video, words],
    enabled: Boolean(sceneId && effect),
    placeholderData: (previous) => previous,
    queryFn: async () =>
      as<AdPriceOut>(
        (
          await generateMagicPrice({
            path: { scene_id: sceneId ?? '' },
            query: { effect: effect ?? '', video },
            throwOnError: true,
          })
        ).data,
      ),
  })
}

/** Change one scene in the editor: one job, one hold, the picture before it kept. */
export function useMagic(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async (args: { sceneId: string; body: MagicIn }) =>
      as<SceneOut>(
        (
          await generateMagic({
            path: { scene_id: args.sceneId },
            body: args.body,
            throwOnError: true,
          })
        ).data,
      ),
    { costs: true, inline: true },
  )
}

/** Keep the change, or put the picture from before it back. */
export function useSettleMagic(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async (args: { sceneId: string; keep: boolean }) =>
      as<SceneOut>(
        (
          await (args.keep ? generateKeepMagic : generateUndoMagic)({
            path: { scene_id: args.sceneId },
            throwOnError: true,
          })
        ).data,
      ),
    { inline: true },
  )
}

/** Up to three changes that would lift this video. Asked once per set of lines. */
export function useIdeas(projectId: string | null, ready: boolean) {
  return useQuery({
    queryKey: ['generate', 'ideas', projectId],
    enabled: Boolean(projectId && ready),
    staleTime: 60_000,
    queryFn: async () =>
      as<IdeaOut[]>(
        (await generateIdeas({ path: { project_id: projectId ?? '' }, throwOnError: true })).data,
      ),
  })
}

/** What moving every still scene would hold. `version` refetches it when the scenes change. */
export function useAnimatePrice(projectId: string | null, version: string) {
  return useQuery({
    queryKey: ['generate', 'animate-price', projectId, version],
    enabled: Boolean(projectId),
    placeholderData: (previous) => previous,
    queryFn: async () =>
      as<AdPriceOut>(
        (
          await generateAnimatePrice({
            path: { project_id: projectId ?? '' },
            throwOnError: true,
          })
        ).data,
      ),
  })
}

/** Move every still scene at once — one hold per scene, refused whole when short. */
export function useAnimate(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async () =>
      as<AdPriceOut>(
        (await generateAnimate({ path: { project_id: projectId ?? '' }, throwOnError: true })).data,
      ),
    { costs: true, inline: true },
  )
}

/**
 * A PDF, CBZ or ZIP of a comic, split by the server into one picture per page.
 *
 * Sent as one plain form post: a chapter is a few megabytes, and the answer — the pages —
 * comes back with it, which the piece-by-piece upload path has no way to carry.
 */
export function useComicPages() {
  return useMutation({
    meta: INLINE,
    mutationFn: async (file: File) => {
      const form = new FormData()
      form.append('file', file)
      const token = currentToken()
      const res = await fetch(`${API_BASE}/generate/comic/pages`, {
        method: 'POST',
        body: form,
        credentials: 'include',
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      })
      const body = await res.json().catch(() => null)
      if (!res.ok)
        throw new Error(
          messageOf(body, 'That file could not be read.') ?? 'That file could not be read.',
        )
      return as<PagesOut>(body)
    },
  })
}

// ------------------------------------------------------------------------------ the library

const LIBRARY = ['library'] as const

/** The creator's characters and places. Asked again every few seconds while one is drawn. */
export function useLibrary() {
  return useQuery({
    queryKey: LIBRARY,
    queryFn: async () =>
      as<LibraryItemOut[]>((await libraryListItems({ throwOnError: true })).data),
    refetchInterval: (q) =>
      (q.state.data as LibraryItemOut[] | undefined)?.some((x) => x.state === 'drawing')
        ? 3000
        : false,
  })
}

/** What drawing a character or a place holds, from words or from a photo. */
export function useLibraryPrice(kind: 'person' | 'place', photo: boolean) {
  return useQuery({
    queryKey: ['library', 'price', kind, photo],
    queryFn: async () =>
      as<LibraryPriceOut>(
        (await libraryPrice({ query: { kind, photo }, throwOnError: true })).data,
      ),
  })
}

export function useCreateLibraryItem() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: LibraryIn) =>
      as<LibraryItemOut>((await libraryCreate({ body, throwOnError: true })).data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: LIBRARY })
      qc.invalidateQueries({ queryKey: keys.credits })
    },
  })
}

export function useEditLibraryItem() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (args: { id: string; body: LibraryEdit }) =>
      as<LibraryItemOut>(
        (await libraryEdit({ path: { item_id: args.id }, body: args.body, throwOnError: true }))
          .data,
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: LIBRARY })
      qc.invalidateQueries({ queryKey: keys.credits })
    },
  })
}

export function useDeleteLibraryItem() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (id: string) =>
      (await libraryDelete({ path: { item_id: id }, throwOnError: true })).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: LIBRARY }),
  })
}

/** How many scenes a cast change would draw in a video, and what that holds. */
export function useCastPrice(
  projectId: string | null,
  itemId: string | null,
  mode: 'add' | 'refresh',
  version: string,
) {
  return useQuery({
    queryKey: ['generate', 'cast-price', projectId, itemId, mode, version],
    enabled: Boolean(projectId && itemId),
    queryFn: async () =>
      as<AdPriceOut>(
        (
          await generateCastPrice({
            path: { project_id: projectId ?? '' },
            query: { item: itemId ?? '', mode },
            throwOnError: true,
          })
        ).data,
      ),
  })
}

/** Put a library character or place into a video, or redraw their scenes from a new picture. */
export function useCastApply(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async (args: { itemId: string; mode: 'add' | 'refresh' }) =>
      as<AdPriceOut>(
        (
          await generateCast({
            path: { project_id: projectId ?? '' },
            body: { item_id: args.itemId, mode: args.mode },
            throwOnError: true,
          })
        ).data,
      ),
    { costs: true, inline: true },
  )
}

/** How a generated video's scenes move and meet — Preview's Timing. Free; the export reads it. */
export function useSetMotion(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async (body: MotionIn) =>
      as<MotionIn>(
        (
          await generateSetMotion({
            path: { project_id: projectId ?? '' },
            body,
            throwOnError: true,
          })
        ).data,
      ),
    { inline: true },
  )
}

/** What "Draw it" will hold for a story, with the cast members left out of it. */
export function useDrawPrice(
  projectId: string | null,
  skip: string[],
  enabled: boolean,
  quality: VideoQuality = 'standard',
) {
  return useQuery({
    queryKey: ['generate', 'draw-price', projectId, skip.join(), quality],
    enabled: Boolean(projectId) && enabled,
    placeholderData: (previous) => previous,
    queryFn: async () =>
      as<DrawQuoteOut>(
        (
          await generateDrawPrice({
            path: { project_id: projectId ?? '' },
            query: { skip, quality },
            throwOnError: true,
          })
        ).data,
      ),
  })
}

/** Draw the story: its cast once each, every scene, the voice — one hold per job, all now. */
export function useDraw(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async ({ skip, quality }: { skip: string[]; quality: VideoQuality }) =>
      as<DrawQuoteOut>(
        (
          await generateDraw({
            path: { project_id: projectId ?? '' },
            body: { skip, quality },
            throwOnError: true,
          })
        ).data,
      ),
    { costs: true, inline: true },
  )
}

/** New music made for a video by Lyria, in place of what it has. Lands on the plan's mix. */
export function useMakeMusic(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async (mood: string) =>
      (
        await generateMakeMusic({
          path: { project_id: projectId ?? '' },
          body: { mood },
          throwOnError: true,
        })
      ).data,
    { costs: true, inline: true },
  )
}

/** Subtitles on or off for one video. Off keeps the lines; only the picture loses them. */
export function useShowCaptions(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (shown: boolean) =>
      as<PlanOut>(
        (
          await projectsShowCaptions({
            path: { project_id: projectId ?? '' },
            body: { shown },
            throwOnError: true,
          })
        ).data,
      ),
    onMutate: async (shown) => {
      if (!projectId) return
      await qc.cancelQueries({ queryKey: keys.plan(projectId) })
      qc.setQueryData<PlanOut>(keys.plan(projectId), (plan) =>
        plan ? { ...plan, captions_shown: shown } : plan,
      )
    },
    onSettled: () => qc.invalidateQueries({ queryKey: keys.plan(projectId ?? '') }),
    meta: INLINE,
  })
}

/** How hard the footage behind the captions is blurred, hiding its own subtitles — or not. */
export type CaptionCover = 'off' | 'soft' | 'medium' | 'hard'

/** Cover the footage's own subtitles: the plan says so at once, and the preview redraws. */
export function useCaptionCover(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (cover: CaptionCover) =>
      as<PlanOut>(
        (
          await projectsCoverCaptions({
            path: { project_id: projectId ?? '' },
            body: { cover },
            throwOnError: true,
          })
        ).data,
      ),
    onMutate: async (cover) => {
      if (!projectId) return
      await qc.cancelQueries({ queryKey: keys.plan(projectId) })
      qc.setQueryData<PlanOut>(keys.plan(projectId), (plan) =>
        plan ? { ...plan, caption_cover: cover } : plan,
      )
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: keys.plan(projectId ?? '') })
      qc.invalidateQueries({ queryKey: ['caption-layout', projectId ?? ''] })
    },
    meta: INLINE,
  })
}

/** The kinds of explainer, each with ideas to tap. */
export function useExplainerPacks() {
  return useQuery({
    queryKey: ['generate', 'explainer-packs'],
    staleTime: Infinity,
    queryFn: async () =>
      as<ExplainerPackOut[]>((await generateExplainerPacks({ throwOnError: true })).data),
  })
}

/** About what an explainer costs before it is written; the exact sum comes with its lines. */
export function useExplainerPrice(language: string | null, voice: string | null) {
  return useQuery({
    queryKey: ['generate', 'explainer-price', language, voice],
    placeholderData: (previous) => previous,
    queryFn: async () =>
      as<AdPriceOut>(
        (await generateExplainerPrice({ query: { language, voice }, throwOnError: true })).data,
      ),
  })
}

/** Research a topic and write it: lines, shots and sources, waiting for "Make it". */
export function useMakeExplainer() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: ExplainerIn) =>
      as<CreationOut>((await generateExplainer({ body, throwOnError: true })).data),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.projects }),
  })
}
