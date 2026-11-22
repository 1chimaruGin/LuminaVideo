/**
 * Series: the formats, the creator's shows, and episodes made in checked steps (`/series`).
 *
 * An episode is followed while a step is running — every few seconds — and left alone while it
 * waits for the creator's check.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type {
  EpisodeEdit,
  EpisodeIn,
  EpisodeOut,
  AngleOut,
  FormatOut,
  MakeIn,
  PricesOut,
  RedrawIn,
  SampleOut,
  ShowEdit,
  ShowIn,
  ShowOut,
  SeveralIn,
} from '@lumina/client'
import {
  seriesAnimate,
  seriesBeginNow,
  seriesBoard,
  seriesEdit,
  seriesEditShow,
  seriesEpisode,
  seriesEpisodes,
  seriesAngles,
  seriesFormats,
  seriesMake,
  seriesNewIdeas,
  seriesNewSample,
  seriesNewShow,
  seriesOneSample,
  seriesPrices,
  seriesReclip,
  seriesRedraw,
  seriesRemove,
  seriesRemoveShow,
  seriesResearchAgain,
  seriesSeveral,
  seriesShows,
  seriesStart,
  seriesWrite,
} from '@lumina/client'

import '../client'
import { uploadFile } from '../upload'
import { INLINE, as } from './_shared'

const EPISODES = ['series', 'episodes'] as const
const SHOWS = ['series', 'shows'] as const
const episodeKey = (id: string) => ['series', 'episode', id] as const

/** The states in which a step is running, and the episode is asked about again. */
export const WORKING = new Set([
  'researching',
  'writing',
  'making',
  'rendering',
  'drawing',
  'animating',
])

/** An episode of a show asked for with others, waiting for the one before it to be ready. */
export const WAITING = 'waiting'
/** Asked about again while a step runs, and, less often, while it waits its turn. */
const followed = (state: string | undefined, every: number) =>
  WORKING.has(state ?? '') ? every : state === WAITING ? 10_000 : false

const sampleKey = (id: string) => ['series', 'sample', id] as const

/** A video the creator loves, sent up and then read as a recipe. */
export function useNewSample() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (file: File) => {
      const up = await uploadFile(file)
      return as<SampleOut>(
        (
          await seriesNewSample({
            body: { asset_id: up.asset_id, name: file.name },
            throwOnError: true,
          })
        ).data,
      )
    },
    onSuccess: (x) => {
      qc.setQueryData(sampleKey(x.id), x)
      void qc.invalidateQueries({ queryKey: ['credits'] })
    },
  })
}

/** A sample, asked about every few seconds while it is being read. */
export function useSample(id: string | null) {
  return useQuery({
    queryKey: sampleKey(id ?? ''),
    enabled: Boolean(id),
    queryFn: async () =>
      as<SampleOut>((await seriesOneSample({ path: { sample_id: id! }, throwOnError: true })).data),
    refetchInterval: (q) =>
      (q.state.data as SampleOut | undefined)?.state === 'studying' ? 3000 : false,
  })
}

export function useSeriesFormats() {
  return useQuery({
    queryKey: ['series', 'formats'],
    queryFn: async () => as<FormatOut[]>((await seriesFormats({ throwOnError: true })).data),
    staleTime: 60 * 60 * 1000,
  })
}

/** The ways an Explainer is told, each with ideas that suit it (Create → Explainer). */
export function useAngles() {
  return useQuery({
    queryKey: ['series', 'angles'],
    queryFn: async () => as<AngleOut[]>((await seriesAngles({ throwOnError: true })).data),
    staleTime: 60 * 60 * 1000,
  })
}

export function useSeriesPrices() {
  return useQuery({
    queryKey: ['series', 'prices'],
    queryFn: async () => as<PricesOut>((await seriesPrices({ throwOnError: true })).data),
    staleTime: 60 * 60 * 1000,
  })
}

/** The creator's shows, newest first, each with its episode count and latest episode. */
export function useShows() {
  return useQuery({
    queryKey: SHOWS,
    queryFn: async () => as<ShowOut[]>((await seriesShows({ throwOnError: true })).data),
  })
}

export function useNewShow() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: ShowIn) =>
      as<ShowOut>((await seriesNewShow({ body, throwOnError: true })).data),
    onSuccess: () => void qc.invalidateQueries({ queryKey: SHOWS }),
  })
}

export function useEditShow(id: string) {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: ShowEdit) =>
      as<ShowOut>((await seriesEditShow({ path: { show_id: id }, body, throwOnError: true })).data),
    onSuccess: () => void qc.invalidateQueries({ queryKey: SHOWS }),
  })
}

export function useDeleteShow() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (id: string) => {
      await seriesRemoveShow({ path: { show_id: id }, throwOnError: true })
      return id
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: SHOWS })
      void qc.invalidateQueries({ queryKey: EPISODES })
    },
  })
}

export function useEpisodes() {
  return useQuery({
    queryKey: EPISODES,
    queryFn: async () => as<EpisodeOut[]>((await seriesEpisodes({ throwOnError: true })).data),
    refetchInterval: (q) => {
      const all = (q.state.data as EpisodeOut[] | undefined) ?? []
      return all.some((e) => WORKING.has(e.state))
        ? 5000
        : all.some((e) => e.state === WAITING)
          ? 10_000
          : false
    },
  })
}

export function useEpisode(id: string | null) {
  return useQuery({
    queryKey: episodeKey(id ?? ''),
    enabled: Boolean(id),
    queryFn: async () =>
      as<EpisodeOut>((await seriesEpisode({ path: { episode_id: id! }, throwOnError: true })).data),
    refetchInterval: (q) => followed((q.state.data as EpisodeOut | undefined)?.state, 3000),
  })
}

/** What every step's answer does: the episode as it now is, the list and the balance. */
function useSettle() {
  const qc = useQueryClient()
  return (e: EpisodeOut) => {
    qc.setQueryData(episodeKey(e.id), e)
    void qc.invalidateQueries({ queryKey: EPISODES })
    void qc.invalidateQueries({ queryKey: SHOWS })
    void qc.invalidateQueries({ queryKey: ['credits'] })
  }
}

export function useStartEpisode() {
  const settle = useSettle()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: EpisodeIn) =>
      as<EpisodeOut>((await seriesStart({ body, throwOnError: true })).data),
    onSuccess: settle,
  })
}

/** Several episodes of a show, on Autopilot, made one after another (`/shows/{id}/episodes`). */
export function useSeveral(show: string) {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: SeveralIn) =>
      as<EpisodeOut[]>(
        (await seriesSeveral({ path: { show_id: show }, body, throwOnError: true })).data,
      ),
    onSuccess: (made) => {
      for (const e of made) qc.setQueryData(episodeKey(e.id), e)
      void qc.invalidateQueries({ queryKey: EPISODES })
      void qc.invalidateQueries({ queryKey: SHOWS })
      void qc.invalidateQueries({ queryKey: ['credits'] })
    },
  })
}

/** New topic ideas for a show, none it has made; kept on the show until it asks again. */
export function useShowIdeas(show: string) {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async () =>
      as<ShowOut>((await seriesNewIdeas({ path: { show_id: show }, throwOnError: true })).data),
    onSuccess: (x) =>
      qc.setQueryData<ShowOut[]>(SHOWS, (all) => all?.map((y) => (y.id === x.id ? x : y))),
  })
}

/** An episode waiting its turn, started now. */
export function useBeginNow(id: string) {
  const settle = useSettle()
  return useMutation({
    meta: INLINE,
    mutationFn: async () =>
      as<EpisodeOut>((await seriesBeginNow({ path: { episode_id: id }, throwOnError: true })).data),
    onSuccess: settle,
  })
}

export function useEditEpisode(id: string) {
  const settle = useSettle()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: EpisodeEdit) =>
      as<EpisodeOut>(
        (await seriesEdit({ path: { episode_id: id }, body, throwOnError: true })).data,
      ),
    onSuccess: settle,
  })
}

/** The facts looked up again, or the script written from the checked facts. */
export function useEpisodeStep(id: string) {
  const settle = useSettle()
  return useMutation({
    meta: INLINE,
    mutationFn: async (step: 'research' | 'write') => {
      const call = step === 'research' ? seriesResearchAgain : seriesWrite
      return as<EpisodeOut>((await call({ path: { episode_id: id }, throwOnError: true })).data)
    },
    onSuccess: settle,
  })
}

/** Made like a sample: the storyboard drawn, one picture again, every picture moved, one clip again. */
export function useRecipeStep(id: string) {
  const settle = useSettle()
  return useMutation({
    meta: INLINE,
    mutationFn: async (
      ask:
        | { step: 'board' }
        | { step: 'animate'; engine?: 'standard' | 'premium' | 'ultra' }
        | { step: 'redraw'; shot: number; body: RedrawIn }
        | { step: 'reclip'; shot: number },
    ) => {
      const path = { episode_id: id }
      if (ask.step === 'board')
        return as<EpisodeOut>((await seriesBoard({ path, throwOnError: true })).data)
      if (ask.step === 'animate')
        return as<EpisodeOut>(
          (
            await seriesAnimate({
              path,
              body: { engine: ask.engine ?? 'standard' },
              throwOnError: true,
            })
          ).data,
        )
      if (ask.step === 'redraw')
        return as<EpisodeOut>(
          (
            await seriesRedraw({
              path: { ...path, shot: ask.shot },
              body: ask.body,
              throwOnError: true,
            })
          ).data,
        )
      return as<EpisodeOut>(
        (await seriesReclip({ path: { ...path, shot: ask.shot }, throwOnError: true })).data,
      )
    },
    onSuccess: settle,
  })
}

export function useMakeEpisode(id: string) {
  const settle = useSettle()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: MakeIn) =>
      as<EpisodeOut>(
        (await seriesMake({ path: { episode_id: id }, body, throwOnError: true })).data,
      ),
    onSuccess: settle,
  })
}

export function useDeleteEpisode() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (id: string) => {
      await seriesRemove({ path: { episode_id: id }, throwOnError: true })
      return id
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: EPISODES }),
  })
}
