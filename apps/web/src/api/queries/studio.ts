/**
 * The Voice studio's own tools: scripts spoken and kept, and music made for no video in
 * particular.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type {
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
  studioChooseTake,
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
export type Line = { text: string; takes: TakeOut[]; take: number }
/** A reading as the studio shows it: what the server leaves out filled with its default. */
export type Reading = Omit<Required<SpeechOut>, 'lines'> & { lines: Line[] }

function whole(x: SpeechOut): Reading {
  return {
    id: x.id || x.asset_id || '',
    status: x.status ?? 'ready',
    asset_id: x.asset_id ?? '',
    mp3_asset_id: x.mp3_asset_id ?? '',
    text: x.text,
    voice: x.voice,
    language: x.language,
    pause: x.pause ?? 'normal',
    lines: (x.lines ?? []).map((l) => ({ text: l.text, takes: l.takes ?? [], take: l.take ?? 0 })),
    done: x.done ?? 0,
    duration_ms: x.duration_ms ?? 0,
    credits: x.credits ?? 0,
    held: x.held ?? 0,
    error: x.error ?? '',
    created_at: x.created_at,
  }
}
const TRACKS = ['studio', 'music'] as const
//: A job that will not change again.
const DONE = new Set(['succeeded', 'failed', 'cancelled'])

/** The scripts this channel has had read, newest first — asked again every second and a half
 *  while one is still being read, so its sentences tick off as they are said. */
export function useSpoken() {
  const qc = useQueryClient()
  return useQuery({
    queryKey: SPOKEN,
    queryFn: async () => {
      const was = qc.getQueryData<Reading[]>(SPOKEN)
      const now = as<SpeechOut[]>((await studioSpoken({ throwOnError: true })).data).map(whole)
      //: A reading that has just finished has been charged: the balance is read again.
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

/** A script sent to be read: answered at once with the reading, which `useSpoken` follows. */
export function useSpeak() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: SpeechIn) =>
      whole(as<SpeechOut>((await studioSpeakScript({ body, throwOnError: true })).data)),
    onSuccess: (made) => {
      qc.setQueryData<Reading[]>(SPOKEN, (was) => [made, ...(was ?? [])])
      void qc.invalidateQueries({ queryKey: SPOKEN })
      void qc.invalidateQueries({ queryKey: ['credits'] })
    },
  })
}

/** A reading taken off the list — and stopped, with nothing charged, if it was still going. */
export function useDropReading() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (id: string) => {
      await studioDropReading({ path: { reading_id: id }, throwOnError: true })
      return id
    },
    onSuccess: (id) => {
      qc.setQueryData<Reading[]>(SPOKEN, (was) => (was ?? []).filter((x) => x.id !== id))
      void qc.invalidateQueries({ queryKey: ['credits'] })
    },
  })
}

function replaced(qc: ReturnType<typeof useQueryClient>, made: Reading) {
  qc.setQueryData<Reading[]>(SPOKEN, (was) => (was ?? []).map((x) => (x.id === made.id ? made : x)))
}

/** One sentence read again, as it was or with new words, and the reading put back together. */
export function useReadLineAgain() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (v: { id: string; n: number; text?: string }) =>
      whole(
        as<SpeechOut>(
          (
            await studioReadLineAgain({
              path: { reading_id: v.id, n: v.n },
              body: { text: v.text ?? '' },
              throwOnError: true,
            })
          ).data,
        ),
      ),
    onSuccess: (made) => {
      replaced(qc, made)
      void qc.invalidateQueries({ queryKey: ['credits'] })
    },
  })
}

/** Which take of a sentence the reading uses. */
export function useChooseTake() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (v: { id: string; n: number; take: number }) =>
      whole(
        as<SpeechOut>(
          (
            await studioChooseTake({
              path: { reading_id: v.id, n: v.n },
              body: { take: v.take },
              throwOnError: true,
            })
          ).data,
        ),
      ),
    onSuccess: (made) => replaced(qc, made),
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
