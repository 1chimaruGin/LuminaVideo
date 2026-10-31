/**
 * One scene at a time: editing, redrawing, upgrading, adding, removing and moving.
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'

import type { SceneEdit, SceneOut } from '@lumina/client'
import {
  scenesAddScene,
  scenesDeleteScene,
  scenesEditScene,
  scenesNameSource,
  scenesMove,
  scenesRegenerate,
  scenesRevert,
  scenesUpgrade,
} from '@lumina/client'

import '../client'
import { as, keys } from './_shared'

/** Everything a scene action needs to invalidate, in one place so none of them forgets one. */
export function useSceneMutation<A>(
  projectId: string | null,
  run: (args: A) => Promise<unknown>,
  {
    costs = false,
    inline = false,
    queue,
  }: { costs?: boolean; inline?: boolean; queue?: string } = {},
) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: run,
    meta: { inline },
    //: Mutations sharing a `queue` are sent one after another, each once the last has answered.
    ...(queue ? { scope: { id: queue } } : {}),
    // Refetch rather than patching the cache by hand: the server is the only thing that
    // knows whether a worker also changed this scene while the request was in flight.
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.plan(projectId ?? '') })
      if (costs) {
        qc.invalidateQueries({ queryKey: keys.credits })
        qc.invalidateQueries({ queryKey: keys.quote(projectId ?? '') })
      }
    },
  })
}

export function useEditScene(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async (args: {
      sceneId: string
      // The generated type, not a copy: the hand-written one went stale the moment the
      // server grew a field, and the compiler could only say the new one was unknown.
      patch: SceneEdit
    }) =>
      (
        await scenesEditScene({
          path: { scene_id: args.sceneId },
          body: args.patch,
          throwOnError: true,
        })
      ).data,
    /*
     * One after another, in the order they were made. Each edit carries a line's whole timing
     * or text, so the last to land wins; sent side by side, three quick presses on + could
     * land out of order and leave the line where the second put it.
     */
    { queue: `scene-edit:${projectId ?? ''}` },
  )
}

/**
 * The words of a line's original that became `spelled` in a translation of it.
 *
 * A name is saved from the translated line, but translation finds it by its source text —
 * which the creator may not be able to read. `null` when it could not be found, and the
 * creator is asked instead.
 */
export async function findNameSource(
  sceneId: string,
  line: string,
  spelled: string,
): Promise<string | null> {
  try {
    const found = as<{ term: string | null }>(
      (
        await scenesNameSource({
          path: { scene_id: sceneId },
          body: { line, spelled },
          throwOnError: true,
        })
      ).data,
    )
    return found?.term ?? null
  } catch {
    return null
  }
}

export function useRegenerate(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async (args: { sceneId: string; tier?: string }) =>
      (
        await scenesRegenerate({
          path: { scene_id: args.sceneId },
          query: args.tier ? { tier: args.tier } : undefined,
          throwOnError: true,
        })
      ).data,
    //: Read by `useLiveStudio`: a shortfall goes to the storyboard, anything else to a toast.
    { costs: true, inline: true },
  )
}

export function useUpgrade(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async (args: { sceneId: string; tier?: string }) =>
      (
        await scenesUpgrade({
          path: { scene_id: args.sceneId },
          query: args.tier ? { tier: args.tier } : undefined,
          throwOnError: true,
        })
      ).data,
    //: Read by `useLiveStudio`: a shortfall goes to the storyboard, anything else to a toast.
    { costs: true, inline: true },
  )
}

export function useRevert(projectId: string | null) {
  return useSceneMutation(projectId, async (args: { sceneId: string }) =>
    as<SceneOut>(
      (await scenesRevert({ path: { scene_id: args.sceneId }, throwOnError: true })).data,
    ),
  )
}

export function useAddScene(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async (args: {
      planId: string
      index?: number
      script_line?: string
      /** How long the new cue runs. */
      duration_ms?: number
      /**
       * Where it sits in the source video.
       *
       * Required for a subtitle track: without it the caption stage falls back to the running
       * total of the scenes before this one, which on a lane that hands the video back whole
       * is not a position in the video at all — the line would appear at the wrong moment.
       */
      source_start_ms?: number
      source_asset_id?: string | null
      /** A photo of the creator's to be the scene's picture as it is. */
      picture_asset_id?: string | null
      /** What the picture shows, for one drawn from its line. */
      prompt?: string
    }) =>
      as<SceneOut>(
        (
          await scenesAddScene({
            path: { plan_id: args.planId },
            body: {
              index: args.index ?? null,
              script_line: args.script_line ?? '',
              ...(args.duration_ms ? { duration_ms: args.duration_ms } : {}),
              ...(args.source_start_ms !== undefined
                ? { source_start_ms: args.source_start_ms }
                : {}),
              ...(args.source_asset_id ? { source_asset_id: args.source_asset_id } : {}),
              ...(args.picture_asset_id ? { picture_asset_id: args.picture_asset_id } : {}),
              ...(args.prompt ? { prompt: args.prompt } : {}),
            },
            throwOnError: true,
          })
        ).data,
      ),
  )
}

export function useDeleteScene(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async (args: { sceneId: string }) =>
      (await scenesDeleteScene({ path: { scene_id: args.sceneId }, throwOnError: true })).data,
  )
}

export function useMoveScene(projectId: string | null) {
  return useSceneMutation(projectId, async (args: { sceneId: string; index: number }) =>
    as<SceneOut[]>(
      (
        await scenesMove({
          path: { scene_id: args.sceneId },
          body: { index: args.index },
          throwOnError: true,
        })
      ).data,
    ),
  )
}
