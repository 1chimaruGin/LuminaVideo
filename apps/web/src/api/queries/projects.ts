/**
 * Recipes, projects and their phases, the plan, uploads, and what things cost.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import type {
  BalanceOut,
  TariffOut,
  LedgerEntryOut,
  MonthOut,
  PlanOut,
  PhaseOut,
  ProjectOut,
  QuoteOut,
  LanguageOut,
  NewProject,
  RecipeOut,
} from '@lumina/client'
import {
  creditsBalance,
  creditsTariff,
  creditsHistory,
  creditsMonth,
  creditsQuote,
  projectsCreateProject,
  projectsDraft,
  projectsGetPlan,
  projectsGetProject,
  projectsListProjects,
  projectsDeleteProject,
  projectsLanguages,
  projectsSwitchLane,
  projectsRenameProject,
  projectsRecipes,
} from '@lumina/client'

import { hasToken } from '../client'
import { uploadFile } from '../upload'
import { INLINE, as, keys, WHILE_WORKING, UNSETTLED } from './_shared'

export function useRecipes() {
  return useQuery({
    queryKey: keys.recipes,
    // The lanes change only when the backend ships. Refetching them on every mount is pure
    // noise, so this is cached for the session.
    staleTime: Infinity,
    queryFn: async () => as<RecipeOut[]>((await projectsRecipes({ throwOnError: true })).data),
  })
}

/**
 * Which languages this server can actually work in.
 *
 * From the server, because a language is renderable only if it has a pack — its font, its
 * reading speed, its unit segmentation. A hardcoded list here offered Japanese, Korean,
 * Chinese, Vietnamese and Tagalog, none of which have one, so choosing any of them made every
 * project fail with a 400 the picker had invited.
 */
export function useLanguages() {
  return useQuery({
    queryKey: keys.languages,
    staleTime: Infinity,
    queryFn: async () => as<LanguageOut[]>((await projectsLanguages({ throwOnError: true })).data),
  })
}

/**
 * Make a subtitled video a dub, or a dub a subtitled video again — in place, everything else
 * kept. The plan carries the lane, and the project list shows it.
 */
export function useSwitchLane(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (recipe: 'dub' | 'subtitle_only') =>
      as<PlanOut>(
        (
          await projectsSwitchLane({
            path: { project_id: projectId!, recipe },
            throwOnError: true,
          })
        ).data,
      ),
    onSuccess: (plan) => {
      if (projectId) qc.setQueryData(keys.plan(projectId), plan)
      void qc.invalidateQueries({ queryKey: keys.projects })
    },
  })
}

/**
 * Call the project something else. Optimistic, because a name typed into the header should
 * be the name the moment Enter is pressed — and everywhere it shows: the list and the plan.
 */
export function useRenameProject(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (title: string) =>
      as<ProjectOut>(
        (
          await projectsRenameProject({
            path: { project_id: projectId! },
            body: { title },
            throwOnError: true,
          })
        ).data,
      ),
    onMutate: async (title) => {
      await qc.cancelQueries({ queryKey: keys.projects })
      const before = qc.getQueryData<ProjectOut[]>(keys.projects)
      qc.setQueryData<ProjectOut[]>(keys.projects, (list) =>
        list?.map((p) => (p.id === projectId ? { ...p, title } : p)),
      )
      if (projectId) {
        qc.setQueryData<PlanOut>(keys.plan(projectId), (plan) => (plan ? { ...plan, title } : plan))
      }
      return { before }
    },
    onError: (_e, _v, ctx) => {
      if (ctx?.before) qc.setQueryData(keys.projects, ctx.before)
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: keys.projects })
      if (projectId) qc.invalidateQueries({ queryKey: keys.plan(projectId) })
    },
  })
}

export function useProjects() {
  return useQuery({
    queryKey: keys.projects,
    enabled: hasToken,
    queryFn: async () =>
      as<ProjectOut[]>((await projectsListProjects({ throwOnError: true })).data),
  })
}

/**
 * A project's preparation while there is something to wait for — its steps running, or one
 * failed — and null once it is ready (or was made before preparing ran in the background).
 */
export function preparingOf(project: ProjectOut | undefined): PhaseOut | null {
  return runningOf(project, 'prepare') ?? failedOf(project, 'prepare')
}

/** A phase of the project — `prepare`, `voice`, `join` — while its steps are running. */
export function runningOf(project: ProjectOut | undefined, phase: string): PhaseOut | null {
  const run = project?.phases?.[phase]
  return run?.status === 'running' ? run : null
}

/** A phase of the project whose last run stopped, with the sentence saying why. */
export function failedOf(project: ProjectOut | undefined, phase: string): PhaseOut | null {
  const run = project?.phases?.[phase]
  return run?.status === 'failed' ? run : null
}

/**
 * One project, read while one of its phases runs on the server.
 *
 * Polled only while steps are running: the server moves a step to done only once the job that
 * ran it said so, and this is how the page hears it. A failed phase stops the poll until it is
 * tried again.
 *
 * When a voice or a joined clip finishes, what it changed — the plan's lines and tracks, the
 * edit — is read again here, once, rather than by every screen that watches the phase.
 */
export function useProject(projectId: string | null) {
  const qc = useQueryClient()
  return useQuery({
    queryKey: keys.project(projectId ?? ''),
    enabled: Boolean(projectId),
    queryFn: async () => {
      const id = projectId!
      const before = qc.getQueryData<ProjectOut>(keys.project(id))
      const now = as<ProjectOut>(
        (await projectsGetProject({ path: { project_id: id }, throwOnError: true })).data,
      )
      const finished = Object.keys(now.phases ?? {}).some(
        (phase) =>
          before?.phases?.[phase]?.status === 'running' &&
          now.phases?.[phase]?.status !== 'running',
      )
      if (finished) {
        void qc.invalidateQueries({ queryKey: keys.plan(id) })
        void qc.invalidateQueries({ queryKey: ['sequence', id] })
      }
      return now
    },
    refetchInterval: (query) =>
      Object.values((query.state.data as ProjectOut | undefined)?.phases ?? {}).some(
        (run) => run?.status === 'running',
      )
        ? WHILE_WORKING
        : false,
  })
}

export function usePlan(projectId: string | null) {
  /*
   * Not asked for while the project is still being prepared: there is no plan yet, and the
   * screens that read one took an empty answer as final — auto-drafting nothing, seeding no
   * beats, and no longer polling. It is asked for the moment preparation is ready. A project
   * that cannot be read on its own is not held up by it.
   */
  const project = useProject(projectId)
  const settled = project.isError || (project.isSuccess && !preparingOf(project.data))
  return useQuery({
    queryKey: keys.plan(projectId ?? ''),
    enabled: Boolean(projectId) && settled,
    queryFn: async () =>
      as<PlanOut>(
        (await projectsGetPlan({ path: { project_id: projectId! }, throwOnError: true })).data,
      ),
    // Poll while anything is still coming, and stop once everything has settled — a
    // storyboard nothing is happening to is static until the user acts, and polling it is
    // wasted work.
    //
    // `draft` has to count as unsettled. It means "queued, not yet picked up by a worker",
    // and leaving it out made the storyboard stop refetching the instant it loaded: every
    // scene was still `draft`, so it looked finished, and the previews landed into a page
    // that had already stopped asking.
    //
    // But only on a lane that generates pictures. On every other lane a scene is `draft` for
    // good — nothing will ever pick it up — so a subtitle project polled every two seconds for
    // as long as it was open, re-rendering its two hundred lines each time, and the editor
    // spent most of its time redrawing a list that had not changed.
    refetchInterval: (query) => {
      const plan = query.state.data as PlanOut | undefined
      const generates = plan?.recipe === 'explainer'
      //: A typed voice-over being spoken is put on the mix by a job (`useSayVoiceOver`).
      const saying = plan?.dub_audio?.voiceovers?.some((p) => p.job)
      return saying ||
        plan?.scenes.some((s) => UNSETTLED.has(s.state) && (generates || s.state !== 'draft'))
        ? WHILE_WORKING
        : false
    },
  })
}

export function useCreateProject() {
  const qc = useQueryClient()
  return useMutation({
    // The generated request type, not a copy of it. The hand-written version silently went
    // stale the moment the server grew a field, and the compiler could not say so — it just
    // rejected the new one as unknown.
    //: Answered at once, with the project and its preparation; the plan comes when that is
    //: ready (`useProject`).
    mutationFn: async (body: NewProject) =>
      as<ProjectOut>((await projectsCreateProject({ body, throwOnError: true })).data),
    onSuccess: (project) => {
      qc.setQueryData(keys.project(project.id), project)
      return qc.invalidateQueries({ queryKey: keys.projects })
    },
    //: The brief says why, beside its button.
    meta: INLINE,
  })
}

/**
 * Throw a project away.
 *
 * The server refunds whatever the project was still holding before deleting it — see
 * `DELETE /projects/{id}` — so the balance is refetched too, not just the list.
 */
export function useDeleteProject() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (projectId: string) => {
      await projectsDeleteProject({ path: { project_id: projectId }, throwOnError: true })
      return projectId
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: keys.projects })
      void qc.invalidateQueries({ queryKey: keys.credits })
    },
  })
}

/** What everything costs — the server's price list, so nothing here can disagree with it. */
export function useTariff() {
  return useQuery({
    queryKey: ['tariff'],
    queryFn: async () => as<TariffOut>((await creditsTariff({ throwOnError: true })).data),
    staleTime: 60 * 60 * 1000,
  })
}

export function useCredits() {
  return useQuery({
    queryKey: keys.credits,
    enabled: hasToken,
    queryFn: async () => as<BalanceOut>((await creditsBalance({ throwOnError: true })).data),
  })
}

export function useHistory() {
  return useQuery({
    queryKey: keys.history,
    //: The server's most, so "Show all" is all of it.
    queryFn: async () =>
      as<LedgerEntryOut[]>(
        (await creditsHistory({ query: { limit: 200 }, throwOnError: true })).data,
      ),
  })
}

/** Used and received since `since` (the start of the creator's month), over every entry. */
export function useMonth(since: string) {
  return useQuery({
    queryKey: [...keys.credits, 'month', since],
    queryFn: async () =>
      as<MonthOut>((await creditsMonth({ query: { since }, throwOnError: true })).data),
  })
}

export function useQuote(projectId: string | null) {
  return useQuery({
    queryKey: keys.quote(projectId ?? ''),
    enabled: Boolean(projectId),
    queryFn: async () =>
      as<QuoteOut>(
        (await creditsQuote({ path: { project_id: projectId! }, throwOnError: true })).data,
      ),
  })
}

export function useDraft(projectId: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async () =>
      (await projectsDraft({ path: { project_id: projectId! }, throwOnError: true })).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.plan(projectId ?? '') }),
    //: `useLiveStudio` reads the failure: a shortfall for the storyboard, a toast otherwise.
    meta: INLINE,
  })
}

export function useUpload() {
  //: Bytes sent of the file going up now — what the screen draws the bar from.
  const [progress, setProgress] = useState<{ sent: number; total: number } | null>(null)
  const mutation = useMutation({
    /*
     * Every caller says why an upload failed in its own place — the brief, the recording, the
     * clip track — or in a toast worded for what was being added (a logo, the music). A
     * generic "That change was not saved" from the cache on top would say it twice.
     */
    meta: INLINE,
    mutationFn: async (file: File) => {
      try {
        return await uploadFile(file, (sent, total) => setProgress({ sent, total }))
      } finally {
        setProgress(null)
      }
    },
  })
  return Object.assign(mutation, { progress })
}
