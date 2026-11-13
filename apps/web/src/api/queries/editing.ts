/**
 * The editor's changes to a project: its shape, framing, text, blurs, edit, timing and
 * caption languages.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type {
  PlanOut,
  FramingIn,
  TextLayerIn,
  BlurIn,
  ClipIn,
  SequenceOut,
  QuietOut,
  CaptionLayoutOut,
  LineEdit,
  TextStyleOut,
  FontsOut,
  ProjectOut,
  SceneOut,
  StickerLayerIn,
  StickerOut,
} from '@lumina/client'
import {
  projectsAddTrack,
  projectsDropTrack,
  projectsSetTracks,
  projectsSetFraming,
  projectsSetEditShape,
  projectsSetTexts,
  projectsSetBlurs,
  projectsGetSequence,
  projectsSetSequence,
  projectsGetQuiet,
  projectsChooseMoments,
  projectsCaptionLayout,
  projectsChoosePicture,
  projectsJoinClip,
  projectsEditLines,
  projectsTextStyles,
  fontsListFonts,
  projectsFixTiming,
  projectsResetTiming,
  scenesShift,
  scenesResetShift,
  projectsShowCaptions,
  projectsCoverCaptions,
  projectsSetStickers,
  stickersListStickers,
} from '@lumina/client'

import '../client'
import { INLINE, as, keys } from './_shared'
import { useSceneMutation } from './scenes'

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

/** Every sticker on the project, written as one list. Optimistic: they are dragged. */
export function useSetStickers(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (layers: StickerLayerIn[]) =>
      as<ProjectOut>(
        (
          await projectsSetStickers({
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
        list?.map((p) => (p.id === projectId ? { ...p, stickers: { layers } } : p)),
      )
      return { before }
    },
    onError: (_e, _v, ctx) => {
      if (ctx?.before) qc.setQueryData(keys.projects, ctx.before)
    },
    onSettled: () => qc.invalidateQueries({ queryKey: keys.projects }),
  })
}

/** The built-in stickers the editor can place. Fixed per deploy, as the fonts are. */
export function useStickerCatalogue() {
  return useQuery({
    queryKey: ['stickers'] as const,
    staleTime: Infinity,
    queryFn: async () =>
      as<StickerOut[]>((await stickersListStickers({ throwOnError: true })).data),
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

/**
 * Where the voice says nothing inside its lines — the dead air a recap's clean-up offers to cut.
 * Measured once per voice track on the server; while it is (`finding`), asked again every two
 * seconds. Keyed by the track, so a recap voiced again is measured again.
 */
export function useQuiet(projectId: string | null, track: string | null) {
  return useQuery({
    queryKey: ['quiet', projectId ?? '', track ?? ''] as const,
    enabled: Boolean(projectId && track),
    queryFn: async () =>
      as<QuietOut>((await projectsGetQuiet({ path: { project_id: projectId! }, throwOnError: true })).data),
    refetchInterval: (q) => (q.state.data?.state === 'finding' ? 2000 : false),
    staleTime: Infinity,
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
    /** 1 to get each line's one-row pieces (`CaptionLineOut.pieces`); 2, or unset, for none. */
    rows?: 1 | 2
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
