/**
 * Create → Trends (`lumina.api.routers.trends`): the trends of the week, a clip made from one
 * photo, and that clip as it lands.
 */
import { useMutation, useQuery } from '@tanstack/react-query'

import type { CreationOut, PlanOut, TrendIn, TrendOut } from '@lumina/client'
import { projectsGetPlan, trendsMake, trendsTrends } from '@lumina/client'

import '../client'
import { INLINE, as } from './_shared'

export function useTrends() {
  return useQuery({
    queryKey: ['trends'],
    staleTime: 10 * 60_000,
    queryFn: async () => as<TrendOut[]>((await trendsTrends({ throwOnError: true })).data),
  })
}

export function useMakeTrend() {
  return useMutation({
    meta: INLINE,
    mutationFn: async ({ id, body }: { id: string; body: TrendIn }) =>
      as<CreationOut>(
        (await trendsMake({ path: { trend_id: id }, body, throwOnError: true })).data,
      ),
  })
}

/**
 * A one-scene clip being made (a trend, a talking avatar): its scene, asked again every few
 * seconds until it has landed or failed.
 */
export function useOneClip(projectId: string | null) {
  return useQuery({
    queryKey: ['one-clip', projectId ?? ''],
    enabled: Boolean(projectId),
    refetchInterval: (q) => {
      const scene = (q.state.data as PlanOut | undefined)?.scenes?.[0]
      return scene?.final_asset_id || scene?.state === 'failed' ? false : 4_000
    },
    queryFn: async () =>
      as<PlanOut>(
        (await projectsGetPlan({ path: { project_id: projectId! }, throwOnError: true })).data,
      ),
  })
}
