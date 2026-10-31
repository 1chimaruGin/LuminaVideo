/**
 * The storyboard and the script: one `Scene` per line, which are marked to finish, redoing and
 * upgrading them, the first draft started by itself, and the beats the script is edited as.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import type { PlanOut, SceneOut } from '@lumina/client'

import { useDraft, useEditScene, useRegenerate, useUpgrade } from '../api/queries'
import { beatsOf, toScene } from './rows'
import type { Beat, Scene } from './data'

/** The tier a "finish this scene" upgrade buys. Never implicit — the user picks the scenes. */
const UPGRADE_TIER = 'mid_video'

export function useBoard(
  projectId: string | null,
  currentPlan: PlanOut | undefined,
  refused: (err: unknown) => void,
) {
  const [beats, setBeats] = useState<Beat[]>([])
  /** The plan the beats were seeded from, so an edit is never clobbered by a refetch. */
  const seeded = useRef<string | null>(null)
  /** Which scenes are marked to finish. Local: the server has no opinion about a selection. */
  const [picked, setPicked] = useState<ReadonlySet<string>>(() => new Set())

  const editScene = useEditScene(projectId)
  const regenerate = useRegenerate(projectId)
  const upgradeScene = useUpgrade(projectId)
  const draft = useDraft(projectId)

  /*
   * One `Scene` per server row, made again only when that row changed.
   *
   * A refetch keeps every unchanged row the identical object (TanStack's structural sharing),
   * but mapping them all through `toScene` threw that away: one line saved, and every line on
   * the screen was a new object, so every row in the editor re-rendered with its text boxes.
   */
  const sceneCache = useRef(new WeakMap<SceneOut, Scene>())
  const scenes = useMemo(() => {
    const cache = sceneCache.current
    return (currentPlan?.scenes ?? []).map((row) => {
      const selected = picked.has(row.id)
      const was = cache.get(row)
      if (was && was.selected === selected) return was
      const made = toScene(row, selected)
      cache.set(row, made)
      return made
    })
  }, [currentPlan, picked])

  /**
   * Start the preview tier as soon as there is a plan to run it on.
   *
   * "Every scene is first generated cheaply — the user sees the whole video in seconds, for
   * almost nothing." That is the product's central mechanic, and it is not something to make
   * the creator ask for: landing on a storyboard of empty cards with a button labelled
   * "generate" puts a decision in front of them that has already been made.
   *
   * Guarded by plan id rather than a boolean, so switching projects drafts the new one and
   * re-rendering never re-enqueues. The enqueue is idempotent server-side too, but relying on
   * that alone would send a request per render.
   */
  const drafted = useRef<string | null>(null)
  useEffect(() => {
    if (!currentPlan || drafted.current === currentPlan.id) return
    //: A story waits to be read, with its cast and its exact price, until "Draw it".
    if (currentPlan.await_draw) return
    const untouched = currentPlan.scenes.every(
      (row) => row.state === 'draft' && !row.preview_asset_id,
    )
    if (!untouched) return
    drafted.current = currentPlan.id
    draft.mutate(undefined, { onError: refused })
  }, [currentPlan, draft, refused])

  /**
   * Seed the beats from the plan, once.
   *
   * Once, and not on every refetch: the plan query polls while scenes are landing, and
   * re-deriving the beats each time would wipe whatever the creator was in the middle of
   * typing. They are seeded when the plan first arrives and are theirs from then on.
   */
  useEffect(() => {
    if (!currentPlan || seeded.current === currentPlan.id) return
    seeded.current = currentPlan.id
    setBeats(beatsOf(currentPlan.scenes))
  }, [currentPlan])

  /** Push the edited script back onto the scenes it came from. */
  const saveBeats = useCallback(() => {
    for (const beat of beats) {
      if (!beat.sceneId) continue
      const scene = currentPlan?.scenes.find((row) => row.id === beat.sceneId)
      if (scene && scene.script_line !== beat.text) {
        editScene.mutate({ sceneId: beat.sceneId, patch: { script_line: beat.text } })
      }
    }
  }, [beats, currentPlan, editScene])

  const toggleScene = useCallback(
    (id: string) =>
      setPicked((current) => {
        const next = new Set(current)
        if (next.has(id)) next.delete(id)
        else next.add(id)
        return next
      }),
    [],
  )

  /**
   * Redo one scene.
   *
   * Fires and returns. The scene's own state moves to `previewing` server-side and the plan
   * query polls until it settles, which is what makes progress per-scene rather than one
   * global spinner.
   */
  const regen = useCallback(
    (id: string) => {
      regenerate.mutate({ sceneId: id }, { onError: refused })
    },
    [regenerate, refused],
  )

  /** Promote the marked scenes to real video generation. The upsell, per scene. */
  const upgrade = useCallback(() => {
    for (const id of picked) {
      upgradeScene.mutate({ sceneId: id, tier: UPGRADE_TIER }, { onError: refused })
    }
    setPicked(new Set())
  }, [picked, upgradeScene, refused])

  const setBeat = useCallback(
    (id: number, text: string) => setBeats((b) => b.map((x) => (x.id === id ? { ...x, text } : x))),
    [],
  )
  const addBeat = useCallback(
    (after: number) =>
      setBeats((b) => {
        const i = b.findIndex((x) => x.id === after)
        const next = [...b]
        next.splice(i + 1, 0, { id: Date.now(), kind: 'turn', text: '' })
        return next
      }),
    [],
  )
  const removeBeat = useCallback((id: number) => setBeats((b) => b.filter((x) => x.id !== id)), [])

  return {
    scenes,
    toggleScene,
    regen,
    upgrade,
    draft,
    beats,
    setBeats,
    saveBeats,
    setBeat,
    addBeat,
    removeBeat,
  }
}
