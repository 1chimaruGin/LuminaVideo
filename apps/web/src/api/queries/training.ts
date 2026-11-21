/**
 * The creator's own trained Burmese voice (#65): the line set and their takes, sending it to
 * our training machine, the versions it hands back, and choosing one.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type { TrainingOut, TrainTake } from '@lumina/client'
import {
  trainingAgree,
  trainingChoose,
  trainingDropTake,
  trainingForget,
  trainingGetTraining,
  trainingKeepTake,
  trainingPutTake,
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

/** One line's take: uploaded, checked, kept against the line. */
export function usePutTake() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (v: { line: string; file: File }) => {
      const asset = await uploadFile(v.file)
      const take = as<TrainTake>(
        (
          await trainingPutTake({
            path: { line_id: v.line },
            body: { asset_id: asset.asset_id },
            throwOnError: true,
          })
        ).data,
      )
      return { line: v.line, take }
    },
    onSuccess: ({ line, take }) =>
      qc.setQueryData<TrainingOut>(TRAINING, (was) =>
        was ? { ...was, takes: { ...was.takes, [line]: take } } : was,
      ),
  })
}

/** A flagged take kept as it is. */
export function useKeepTake() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (line: string) => {
      const take = as<TrainTake>(
        (
          await trainingKeepTake({
            path: { line_id: line },
            body: { kept: true },
            throwOnError: true,
          })
        ).data,
      )
      return { line, take }
    },
    onSuccess: ({ line, take }) =>
      qc.setQueryData<TrainingOut>(TRAINING, (was) =>
        was ? { ...was, takes: { ...was.takes, [line]: take } } : was,
      ),
  })
}

export function useDropTake() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (line: string) => {
      await trainingDropTake({ path: { line_id: line }, throwOnError: true })
      return line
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
