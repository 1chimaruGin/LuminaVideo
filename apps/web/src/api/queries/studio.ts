/**
 * The Voice studio's own tools: scripts spoken and kept, and music made for no video in
 * particular.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type {
  ChangeIn,
  JobOut,
  MusicMade,
  MusicStarted,
  SpeechIn,
  SpeechOut,
  TakeOut,
  WordIn,
  WordsOut,
} from '@lumina/client'
import {
  jobsGetJob,
  studioChangedList,
  studioChangeLineAgain,
  studioChangeTake,
  studioChangeVoice,
  studioChooseTake,
  studioDropChanged,
  studioDropReading,
  studioMakeMusic,
  studioReadLineAgain,
  studioSetWords,
  studioSpeakScript,
  studioSpoken,
  studioTracks,
  studioWords,
} from '@lumina/client'

import '../client'
import { INLINE, as } from './_shared'

const SPOKEN = ['studio', 'speech'] as const

/** One sentence of a reading, every field filled. */
export type Line = {
  text: string
  takes: TakeOut[]
  take: number
  start_ms: number | null
  end_ms: number | null
}
/** A reading as the studio shows it: what the server leaves out filled with its default. */
export type Reading = Omit<Required<SpeechOut>, 'lines'> & { lines: Line[] }

function whole(x: SpeechOut): Reading {
  return {
    id: x.id || x.asset_id || '',
    kind: x.kind ?? 'read',
    status: x.status ?? 'ready',
    asset_id: x.asset_id ?? '',
    mp3_asset_id: x.mp3_asset_id ?? '',
    text: x.text,
    voice: x.voice,
    language: x.language,
    pause: x.pause ?? 'normal',
    lines: (x.lines ?? []).map((l) => ({
      text: l.text,
      takes: l.takes ?? [],
      take: l.take ?? 0,
      start_ms: l.start_ms ?? null,
      end_ms: l.end_ms ?? null,
    })),
    done: x.done ?? 0,
    duration_ms: x.duration_ms ?? 0,
    credits: x.credits ?? 0,
    held: x.held ?? 0,
    error: x.error ?? '',
    source_asset_id: x.source_asset_id ?? '',
    source_name: x.source_name ?? '',
    source_ms: x.source_ms ?? 0,
    created_at: x.created_at,
  }
}
const TRACKS = ['studio', 'music'] as const
//: A job that will not change again.
const DONE = new Set(['succeeded', 'failed', 'cancelled'])

/** Where each kind of reading is kept: scripts read aloud, and recordings said in another
 *  voice. */
export type Kind = 'speech' | 'changed'
const LIST = { speech: SPOKEN, changed: ['studio', 'changed'] as const }

/** Readings of one kind, newest first — asked again every second and a half while one is
 *  still being made, so its sentences tick off as they are said. */
function useKept(kind: Kind) {
  const qc = useQueryClient()
  const key = LIST[kind]
  return useQuery({
    queryKey: key,
    queryFn: async () => {
      const was = qc.getQueryData<Reading[]>(key)
      const got =
        kind === 'speech'
          ? (await studioSpoken({ throwOnError: true })).data
          : (await studioChangedList({ throwOnError: true })).data
      const now = as<SpeechOut[]>(got).map(whole)
      //: One that has just finished has been charged: the balance is read again.
      if (
        was?.some(
          (x) => x.status === 'reading' && now.find((y) => y.id === x.id)?.status !== 'reading',
        )
      )
        void qc.invalidateQueries({ queryKey: ['credits'] })
      return now
    },
    refetchInterval: (query) =>
      (query.state.data as Reading[] | undefined)?.some((x) => x.status === 'reading')
        ? 1500
        : false,
  })
}

/** The scripts this channel has had read. */
export const useSpoken = () => useKept('speech')
/** The recordings said again in another voice. */
export const useChanged = () => useKept('changed')

function started(qc: ReturnType<typeof useQueryClient>, kind: Kind, made: Reading) {
  qc.setQueryData<Reading[]>(LIST[kind], (was) => [made, ...(was ?? [])])
  void qc.invalidateQueries({ queryKey: LIST[kind] })
  void qc.invalidateQueries({ queryKey: ['credits'] })
}

/** A script sent to be read: answered at once with the reading, which `useSpoken` follows. */
export function useSpeak() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: SpeechIn) =>
      whole(as<SpeechOut>((await studioSpeakScript({ body, throwOnError: true })).data)),
    onSuccess: (made) => started(qc, 'speech', made),
  })
}

/** A recording sent to be said in another voice, followed by `useChanged`. */
export function useChange() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: ChangeIn) =>
      whole(as<SpeechOut>((await studioChangeVoice({ body, throwOnError: true })).data)),
    onSuccess: (made) => started(qc, 'changed', made),
  })
}

/** One taken off the list — and stopped, with nothing charged, if it was still being made. */
export function useDropReading(kind: Kind = 'speech') {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (id: string) => {
      if (kind === 'speech')
        await studioDropReading({ path: { reading_id: id }, throwOnError: true })
      else await studioDropChanged({ path: { reading_id: id }, throwOnError: true })
      return id
    },
    onSuccess: (id) => {
      qc.setQueryData<Reading[]>(LIST[kind], (was) => (was ?? []).filter((x) => x.id !== id))
      void qc.invalidateQueries({ queryKey: ['credits'] })
    },
  })
}

function replaced(qc: ReturnType<typeof useQueryClient>, kind: Kind, made: Reading) {
  qc.setQueryData<Reading[]>(LIST[kind], (was) =>
    (was ?? []).map((x) => (x.id === made.id ? made : x)),
  )
}

/** One sentence read again, as it was or with new words, and the whole put back together. */
export function useReadLineAgain(kind: Kind = 'speech') {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (v: { id: string; n: number; text?: string }) => {
      const options = {
        path: { reading_id: v.id, n: v.n },
        body: { text: v.text ?? '' },
        throwOnError: true as const,
      }
      const got =
        kind === 'speech'
          ? (await studioReadLineAgain(options)).data
          : (await studioChangeLineAgain(options)).data
      return whole(as<SpeechOut>(got))
    },
    onSuccess: (made) => {
      replaced(qc, kind, made)
      void qc.invalidateQueries({ queryKey: ['credits'] })
    },
  })
}

/** Which take of a sentence is used. */
export function useChooseTake(kind: Kind = 'speech') {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (v: { id: string; n: number; take: number }) => {
      const options = {
        path: { reading_id: v.id, n: v.n },
        body: { take: v.take },
        throwOnError: true as const,
      }
      const got =
        kind === 'speech'
          ? (await studioChooseTake(options)).data
          : (await studioChangeTake(options)).data
      return whole(as<SpeechOut>(got))
    },
    onSuccess: (made) => replaced(qc, kind, made),
  })
}

const WORDS = ['studio', 'words'] as const

/** The words the voice says another way: the creator's own, and Lumina's. */
export function useWords() {
  return useQuery({
    queryKey: WORDS,
    queryFn: async () => as<WordsOut>((await studioWords({ throwOnError: true })).data),
  })
}

/** The creator's own words, all of them, saved. */
export function useSetWords() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (words: WordIn[]) =>
      as<WordsOut>((await studioSetWords({ body: words, throwOnError: true })).data),
    onSuccess: (made) => qc.setQueryData(WORDS, made),
  })
}

/** The music made in the studio, newest first. */
export function useStudioTracks() {
  return useQuery({
    queryKey: TRACKS,
    queryFn: async () => as<MusicMade[]>((await studioTracks({ throwOnError: true })).data),
  })
}

/** Music asked for: a job, followed with `useJob` until the track is in `useStudioTracks`. */
export function useMakeTrack() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: { prompt: string; mood: string[] }) =>
      as<MusicStarted>((await studioMakeMusic({ body, throwOnError: true })).data),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['credits'] }),
  })
}

/**
 * A job, asked about every two seconds until it has finished. When it does, the lists it
 * adds to are read again.
 */
export function useJob(jobId: string | null) {
  const qc = useQueryClient()
  return useQuery({
    queryKey: ['job', jobId ?? ''],
    enabled: Boolean(jobId),
    queryFn: async () => {
      const job = as<JobOut>(
        (await jobsGetJob({ path: { job_id: jobId! }, throwOnError: true })).data,
      )
      if (DONE.has(job.status)) {
        void qc.invalidateQueries({ queryKey: TRACKS })
        void qc.invalidateQueries({ queryKey: ['credits'] })
      }
      return job
    },
    //: A job that cannot be read is not asked about again; the list is read instead.
    refetchInterval: (query) => {
      if (query.state.status === 'error') return false
      const status = (query.state.data as JobOut | undefined)?.status
      return status && DONE.has(status) ? false : 2000
    },
  })
}
