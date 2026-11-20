/**
 * Combining several videos into one: what can be combined, starting, listing, deleting.
 *
 * The joining is a job on the server, and a combined video is not a project, so the project
 * event stream says nothing about it: one is asked again every two seconds while it is being
 * joined, and left alone otherwise — as a split is.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type { CombineIn, CombineOut, CombineSourceOut } from '@lumina/client'
import {
  combinesDeleteCombine,
  combinesGetCombine,
  combinesListCombines,
  combinesRecombine,
  combinesSources,
  combinesStartCombine,
} from '@lumina/client'

import '../client'
import { INLINE, as } from './_shared'

const COMBINES = ['combines'] as const
const SOURCES = ['combine-sources'] as const
const combine = (id: string) => ['combine', id] as const

/** Still being joined on the server. */
export const combineBusy = (state: CombineOut['state'] | undefined) => state === 'working'

/** Every video the creator already has that can go into a combined video, newest first. */
export function useCombineSources() {
  return useQuery({
    queryKey: SOURCES,
    queryFn: async () =>
      as<CombineSourceOut[]>((await combinesSources({ throwOnError: true })).data),
  })
}

export function useCombines() {
  return useQuery({
    queryKey: COMBINES,
    queryFn: async () => as<CombineOut[]>((await combinesListCombines({ throwOnError: true })).data),
    refetchInterval: (q) =>
      (q.state.data as CombineOut[] | undefined)?.some((x) => combineBusy(x.state)) ? 4000 : false,
  })
}

export function useCombine(id: string | null) {
  const qc = useQueryClient()
  return useQuery({
    queryKey: combine(id ?? ''),
    enabled: Boolean(id),
    queryFn: async () => {
      const got = as<CombineOut>(
        (await combinesGetCombine({ path: { combine_id: id! }, throwOnError: true })).data,
      )
      //: Done: it is now one of the videos that can be combined, and its card has changed.
      if (got.state === 'done') {
        void qc.invalidateQueries({ queryKey: SOURCES })
        void qc.invalidateQueries({ queryKey: COMBINES })
      }
      return got
    },
    refetchInterval: (q) => (combineBusy((q.state.data as CombineOut | undefined)?.state) ? 2000 : false),
  })
}

export function useStartCombine() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: CombineIn) =>
      as<CombineOut>((await combinesStartCombine({ body, throwOnError: true })).data),
    onSuccess: (got) => {
      qc.setQueryData(combine(got.id), got)
      void qc.invalidateQueries({ queryKey: COMBINES })
    },
  })
}

/** The same combined video made again, as asked now: another order, videos in or out, a name. */
export function useRecombine() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (args: {
      id: string
      body: CombineIn
    }) =>
      as<CombineOut>(
        (
          await combinesRecombine({
            path: { combine_id: args.id },
            body: args.body,
            throwOnError: true,
          })
        ).data,
      ),
    onSuccess: (got) => {
      qc.setQueryData(combine(got.id), got)
      void qc.invalidateQueries({ queryKey: COMBINES })
      void qc.invalidateQueries({ queryKey: SOURCES })
    },
  })
}

export function useDeleteCombine() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (id: string) => {
      await combinesDeleteCombine({ path: { combine_id: id }, throwOnError: true })
      return id
    },
    onSuccess: (id) => {
      qc.removeQueries({ queryKey: combine(id) })
      void qc.invalidateQueries({ queryKey: COMBINES })
      void qc.invalidateQueries({ queryKey: SOURCES })
    },
  })
}
