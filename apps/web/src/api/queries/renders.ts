/**
 * Exports and the jobs behind them.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type { JobOut, NewRender, RenderOut } from '@lumina/client'
import {
  jobsListJobs,
  jobsRetry,
  rendersGetRender,
  rendersListRenders,
  rendersStartRender,
} from '@lumina/client'

import '../client'
import { INLINE, as, keys, WHILE_WORKING } from './_shared'

export function useRenders(projectId: string | null) {
  return useQuery({
    queryKey: keys.renders(projectId ?? ''),
    enabled: Boolean(projectId),
    queryFn: async () =>
      as<RenderOut[]>(
        (await rendersListRenders({ path: { project_id: projectId! }, throwOnError: true })).data,
      ),
    refetchInterval: (query) => {
      /*
       * Poll while anything is unfinished, not only while it is `queued`.
       *
       * A render row moves queued -> ready, but the check ran on the *cached* list: if the
       * page was opened before the render existed, that list was empty, `some` was false, and
       * the query never polled again. The row landed on the server and the screen went on
       * saying "not made yet" until something else happened to invalidate it.
       */
      const rows = query.state.data as RenderOut[] | undefined
      //: A failed render is finished too: polling it would never end.
      return rows?.some((r) => r.status !== 'ready' && r.status !== 'failed')
        ? WHILE_WORKING
        : false
    },
  })
}

export function useRender(renderId: string | null) {
  return useQuery({
    queryKey: ['render', renderId ?? ''],
    enabled: Boolean(renderId),
    queryFn: async () =>
      as<RenderOut>(
        (await rendersGetRender({ path: { render_id: renderId! }, throwOnError: true })).data,
      ),
  })
}

export function useStartRender(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    // The generated type, so a field added on the server is usable here without
    // the compiler rejecting it as unknown.
    mutationFn: async (body: NewRender) =>
      as<RenderOut[]>(
        (
          await rendersStartRender({
            path: { project_id: projectId! },
            body,
            throwOnError: true,
          })
        ).data,
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.renders(projectId ?? '') }),
    //: Deliver shows why, as `renderError`.
    meta: INLINE,
  })
}

export function useJobs(projectId: string | null) {
  return useQuery({
    queryKey: keys.jobs(projectId),
    queryFn: async () =>
      as<JobOut[]>(
        (
          await jobsListJobs({
            query: projectId ? { project_id: projectId } : undefined,
            throwOnError: true,
          })
        ).data,
      ),
    refetchInterval: (query) => {
      const rows = query.state.data as JobOut[] | undefined
      return rows?.some((j) => j.status === 'queued' || j.status === 'running')
        ? WHILE_WORKING
        : false
    },
  })
}

export function useRetryJob(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (jobId: string) =>
      as<JobOut>((await jobsRetry({ path: { job_id: jobId }, throwOnError: true })).data),
    //: The project too: a retried preparation step is running again, and its poll restarts.
    onSuccess: () =>
      Promise.all([
        qc.invalidateQueries({ queryKey: keys.jobs(projectId) }),
        qc.invalidateQueries({ queryKey: keys.project(projectId ?? '') }),
      ]),
  })
}
