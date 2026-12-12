/**
 * The voice: which one, its price, speaking it, how it sits in the mix, and the
 * creator's own cloned voice.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type {
  DubAudio,
  PlanOut,
  ProjectOut,
  VoiceOut,
  VoiceCloneOut,
  VoiceOverSayIn,
  VoicePriceOut,
} from '@lumina/client'
import {
  channelDeleteVoice,
  channelGetVoice,
  channelMakeVoice,
  channelRenameVoice,
  projectsChooseVoice,
  projectsGenerateVoice,
  projectsSayVoiceover,
  projectsSetDubAudio,
  projectsVoices,
  projectsVoicePriceOf,
} from '@lumina/client'

import '../client'
import { INLINE, as, keys } from './_shared'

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
      //: A voice-over's words are a text layer the server keeps in step with it.
      void qc.invalidateQueries({ queryKey: keys.projects })
    },
  })
}

/**
 * Typed words to be spoken as a voice-over — a new piece, or one said again. Answers at once
 * with the piece on the mix, marked with the job speaking it; the plan is asked again until
 * the job has put its sound on (`usePlan`), and its words come on the picture as a text layer.
 */
export function useSayVoiceOver(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: VoiceOverSayIn) =>
      as<PlanOut>(
        (
          await projectsSayVoiceover({
            path: { project_id: projectId! },
            body,
            throwOnError: true,
          })
        ).data,
      ),
    onSuccess: (plan) => {
      if (projectId) qc.setQueryData(keys.plan(projectId), plan)
      void qc.invalidateQueries({ queryKey: keys.projects })
      void qc.invalidateQueries({ queryKey: ['credits'] })
    },
  })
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
