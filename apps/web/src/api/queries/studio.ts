/**
 * The Voice studio's own tools: scripts spoken and kept, and music made for no video in
 * particular.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type { JobOut, MusicMade, MusicStarted, SpeechIn, SpeechOut } from '@lumina/client'
import {
  jobsGetJob,
  studioMakeMusic,
  studioSpeakScript,
  studioSpoken,
  studioTracks,
} from '@lumina/client'

import '../client'
import { INLINE, as } from './_shared'

const SPOKEN = ['studio', 'speech'] as const
const TRACKS = ['studio', 'music'] as const
//: A job that will not change again.
const DONE = new Set(['succeeded', 'failed', 'cancelled'])

/** The scripts this channel has had spoken, newest first. */
export function useSpoken() {
  return useQuery({
    queryKey: SPOKEN,
    queryFn: async () => as<SpeechOut[]>((await studioSpoken({ throwOnError: true })).data),
  })
}

/** A script read aloud — answered once it has been said, a few seconds a sentence. */
export function useSpeak() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: SpeechIn) =>
      as<SpeechOut>((await studioSpeakScript({ body, throwOnError: true })).data),
    onSuccess: (made) => {
      qc.setQueryData<SpeechOut[]>(SPOKEN, (was) => [made, ...(was ?? [])])
      void qc.invalidateQueries({ queryKey: ['credits'] })
    },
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
