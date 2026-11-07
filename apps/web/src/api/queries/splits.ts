/**
 * Splitting a long upload into episodes: starting one, placing its cuts, cutting, listing.
 *
 * Measuring and cutting are jobs on the server, and a split is not a project, so the project
 * event stream says nothing about it: a split is asked again every two seconds while it is
 * being measured or cut, and left alone otherwise.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type { EpisodesIn, SplitOut, SplitSummaryOut } from '@lumina/client'
import {
  splitsCutSplit,
  splitsDeleteSplit,
  splitsGetSplit,
  splitsListSplits,
  splitsRescanSplit,
  splitsSetEpisodes,
  splitsStartSplit,
} from '@lumina/client'

import '../client'
import { INLINE, as } from './_shared'

const SPLITS = ['splits'] as const
const split = (id: string) => ['split', id] as const

/** Still working on the server: measuring the video, or writing the episodes. */
export const splitBusy = (state: SplitOut['state'] | undefined) =>
  state === 'scanning' || state === 'cutting'

export function useSplits() {
  return useQuery({
    queryKey: SPLITS,
    queryFn: async () => as<SplitSummaryOut[]>((await splitsListSplits({ throwOnError: true })).data),
    refetchInterval: (q) =>
      (q.state.data as SplitSummaryOut[] | undefined)?.some((x) => splitBusy(x.state)) ? 4000 : false,
  })
}

export function useSplit(id: string | null) {
  return useQuery({
    queryKey: split(id ?? ''),
    enabled: Boolean(id),
    queryFn: async () =>
      as<SplitOut>((await splitsGetSplit({ path: { split_id: id! }, throwOnError: true })).data),
    refetchInterval: (q) => (splitBusy((q.state.data as SplitOut | undefined)?.state) ? 2000 : false),
  })
}

/** Each change answers with the whole split; it goes straight into the cache. */
function useSplitChange<A>(call: (args: A) => Promise<SplitOut>) {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: call,
    onSuccess: (got) => {
      qc.setQueryData(split(got.id), got)
      qc.invalidateQueries({ queryKey: SPLITS })
    },
  })
}

export function useStartSplit() {
  return useSplitChange(async (body: { asset_id: string; title: string }) =>
    as<SplitOut>((await splitsStartSplit({ body, throwOnError: true })).data),
  )
}

export function useSetEpisodes() {
  return useSplitChange(async (args: { id: string; body: EpisodesIn }) =>
    as<SplitOut>(
      (await splitsSetEpisodes({ path: { split_id: args.id }, body: args.body, throwOnError: true }))
        .data,
    ),
  )
}

export function useCutSplit() {
  return useSplitChange(async (id: string) =>
    as<SplitOut>((await splitsCutSplit({ path: { split_id: id }, throwOnError: true })).data),
  )
}

export function useRescanSplit() {
  return useSplitChange(async (id: string) =>
    as<SplitOut>((await splitsRescanSplit({ path: { split_id: id }, throwOnError: true })).data),
  )
}

export function useDeleteSplit() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (id: string) => {
      await splitsDeleteSplit({ path: { split_id: id }, throwOnError: true })
      return id
    },
    onSuccess: (id) => {
      qc.removeQueries({ queryKey: split(id) })
      qc.invalidateQueries({ queryKey: SPLITS })
    },
  })
}
