/**
 * The creator's own trained Burmese voice (#65): minutes of them — script pages read here and
 * recordings they had — each checked as it comes in, sent to our training machine, the versions
 * it hands back, and choosing one.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type { Mark, RecordingOut, TrainingOut } from '@lumina/client'
import {
  trainingAddRecording,
  trainingAgree,
  trainingChoose,
  trainingDropRecording,
  trainingEditRecording,
  trainingForget,
  trainingGetTraining,
  trainingSeen,
  trainingSend,
} from '@lumina/client'

import '../client'
import { uploadFile } from '../upload'
import { INLINE, as } from './_shared'

const TRAINING = ['voice', 'training'] as const

/** Where the voice is — asked again every half minute while it waits or trains. */
export function useTraining(enabled = true) {
  return useQuery({
    queryKey: TRAINING,
    enabled,
    queryFn: async () => as<TrainingOut>((await trainingGetTraining({ throwOnError: true })).data),
    refetchInterval: (q) => {
      const st = (q.state.data as TrainingOut | undefined)?.status
      return st === 'queued' || st === 'training' ? 30_000 : false
    },
  })
}

function useSet() {
  const qc = useQueryClient()
  return (made: TrainingOut) => qc.setQueryData(TRAINING, made)
}

export function useAgree() {
  const set = useSet()
  return useMutation({
    meta: INLINE,
    mutationFn: async () =>
      as<TrainingOut>((await trainingAgree({ body: { agree: true }, throwOnError: true })).data),
    onSuccess: set,
  })
}

/** A recording of the creator: uploaded, listened to, kept with the others. */
export function useAddRecording() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (v: {
      file: File
      how: 'recorded' | 'uploaded'
      name?: string
      script?: string
      /** An upload's script, when its words came with it (a .txt of the same name). */
      text?: string
      marks?: Mark[]
      /** How much of the file is up, 0 to 1. */
      onProgress?: (share: number) => void
    }) => {
      const asset = await uploadFile(v.file, (sent, total) =>
        v.onProgress?.(total ? sent / total : 0),
      )
      return as<RecordingOut>(
        (
          await trainingAddRecording({
            body: {
              asset_id: asset.asset_id,
              how: v.how,
              name: (v.name ?? v.file.name).slice(0, 200),
              script: v.script ?? '',
              text: v.text ?? '',
              marks: v.marks ?? [],
            },
            throwOnError: true,
          })
        ).data,
      )
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: TRAINING }),
  })
}

/** A recording changed: its noise taken out or kept, or an upload's script given. */
export function useEditRecording() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (v: { id: string; denoise?: boolean; text?: string }) =>
      as<RecordingOut>(
        (
          await trainingEditRecording({
            path: { rec_id: v.id },
            body: { denoise: v.denoise ?? null, text: v.text ?? null },
            throwOnError: true,
          })
        ).data,
      ),
    //: Asked again: whether a recording counts moves the minutes too.
    onSuccess: () => void qc.invalidateQueries({ queryKey: TRAINING }),
  })
}

export function useDropRecording() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (id: string) => {
      await trainingDropRecording({ path: { rec_id: id }, throwOnError: true })
      return id
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: TRAINING }),
  })
}

export function useSendTraining() {
  const set = useSet()
  return useMutation({
    meta: INLINE,
    mutationFn: async () => as<TrainingOut>((await trainingSend({ throwOnError: true })).data),
    onSuccess: set,
  })
}

/** The news about their voice seen: the dot and the notices go. */
export function useSeenTraining() {
  const set = useSet()
  return useMutation({
    meta: INLINE,
    mutationFn: async () => as<TrainingOut>((await trainingSeen({ throwOnError: true })).data),
    onSuccess: set,
  })
}

/** Which version is the creator's voice; the voice lists change with it. */
export function useChooseTrained() {
  const set = useSet()
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (voice: string) =>
      as<TrainingOut>((await trainingChoose({ body: { voice }, throwOnError: true })).data),
    onSuccess: (made) => {
      set(made)
      void qc.invalidateQueries({ queryKey: ['voices'] })
    },
  })
}

/** The recordings and the voice, deleted. */
export function useForgetTraining() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async () => {
      await trainingForget({ throwOnError: true })
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: TRAINING })
      void qc.invalidateQueries({ queryKey: ['voices'] })
    },
  })
}
