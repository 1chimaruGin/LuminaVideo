/**
 * The lines themselves, as the editor changes them: adding and removing them, their words and
 * their timing, shifting them all, and which languages are burnt in or read beside them.
 */
import { useCallback } from 'react'

import type { PlanOut, ProjectOut } from '@lumina/client'

import { messageOf } from '../api/errors'
import {
  failedOf,
  runningOf,
  useAddScene,
  useDeleteScene,
  useEditScene,
  useResetShift,
  useSetTracks,
  useShiftCues,
  useTracks,
} from '../api/queries'

export function useLines(
  projectId: string | null,
  plan: PlanOut | undefined,
  language: string,
  phased: ProjectOut | undefined,
) {
  const addSceneMutation = useAddScene(projectId)
  const deleteSceneMutation = useDeleteScene(projectId)
  const editScene = useEditScene(projectId)
  const shift = useShiftCues(projectId)
  const unshift = useResetShift(projectId)
  const tracks = useTracks(projectId)
  const setTracksMut = useSetTracks(projectId)
  //: A new caption language is translated on the server after the request has answered, so
  //: "working" lasts as long as its phase runs — and a phase that stopped says why.
  const tracksRunning = runningOf(phased, 'tracks') !== null
  const tracksStopped = failedOf(phased, 'tracks')?.error ?? null

  /** Add an empty card. The user fills it in; demanding a line up front makes this a form. */
  const addScene = useCallback(() => {
    const planId = plan?.id
    if (planId) addSceneMutation.mutate({ planId })
  }, [plan?.id, addSceneMutation])

  const removeScene = useCallback(
    (id: string) => deleteSceneMutation.mutate({ sceneId: id }),
    [deleteSceneMutation],
  )

  /**
   * Add a caption between two existing ones.
   *
   * The new line takes the *gap* between its neighbours — that is the only span it can have
   * without pushing something else out of sync, and it is what "put a line here" means when
   * every cue is pinned to a moment in the video. Where there is no gap it borrows a second
   * from the end of the line before, which is preferable to refusing: a creator who wants a
   * line there wants a line there, and the edges are draggable afterwards.
   *
   * `after` is the index to insert behind, or -1 for the very start.
   */
  const insertCue = useCallback(
    (after: number) => {
      const planId = plan?.id
      if (!planId) return
      const rows = plan?.scenes ?? []
      const before = rows[after]
      const next = rows[after + 1]

      const opens = before ? (before.source_start_ms ?? 0) + before.duration_ms : 0
      const closes = next?.source_start_ms ?? opens + 2000
      //: A second borrowed from the previous line when the cues already touch.
      const gap = closes - opens
      const startMs = gap >= 400 ? opens : Math.max(0, closes - 1000)
      const durationMs = Math.max(400, Math.min(gap > 0 ? gap : 1000, 6000))

      addSceneMutation.mutate({
        planId,
        index: after + 1,
        duration_ms: durationMs,
        source_start_ms: startMs,
      })
    },
    [plan?.id, plan?.scenes, addSceneMutation],
  )

  /**
   * A new line at a moment of one upload — how the editor adds a line once the video has
   * been edited, when "after line four" no longer says which video or when.
   */
  const addLine = useCallback(
    (startMs: number, durationMs: number, assetId: string | null) => {
      const planId = plan?.id
      if (!planId) return
      addSceneMutation.mutate({
        planId,
        duration_ms: Math.round(durationMs),
        source_start_ms: Math.max(0, Math.round(startMs)),
        source_asset_id: assetId,
      })
    },
    [plan?.id, addSceneMutation],
  )

  const setPrompt = useCallback(
    (id: string, prompt: string) => editScene.mutate({ sceneId: id, patch: { prompt } }),
    [editScene],
  )
  const setLine = useCallback(
    (id: string, line: string) => editScene.mutate({ sceneId: id, patch: { script_line: line } }),
    [editScene],
  )
  /**
   * Correct the caption itself, in whichever language it is written in.
   *
   * One action rather than two, because from the creator's side it is one thing: they are
   * fixing the words that will be burnt into the video. Where those words *live* differs —
   * a translation is a scene's `translations` entry and an untranslated caption is its own
   * `script_line` — and that is a storage detail they should never have to know.
   */
  const setCaptionText = useCallback(
    (id: string, text: string) => {
      const spoken = plan?.source_language
      const target = plan?.language ?? language
      editScene.mutate({
        sceneId: id,
        patch:
          spoken && spoken !== target
            ? { translations: { [target]: text } }
            : //: Both, because the renderer burns in `caption` when there is one (it is the
              //: on-screen label for the lanes that write their own), and on these lanes it
              //: holds the same words. Writing only `script_line` left the old text in
              //: `caption`: the editor showed the edit and the video kept the original.
              { script_line: text, caption: text },
      })
    },
    [editScene, plan?.source_language, plan?.language, language],
  )
  /**
   * When a cue appears and how long it stays.
   *
   * Both in one call because they are one edit: dragging a cue's end changes its duration,
   * dragging its start changes both, and sending them separately makes the list flicker
   * through a state the creator never asked for.
   */
  //: `onFail` lets a row that is showing the new timing ahead of the save put the saved
  //: one back when the save is refused, instead of showing a time that never landed.
  const setCueTime = useCallback(
    (id: string, startMs: number, durationMs: number, onFail?: () => void) =>
      editScene.mutate(
        {
          sceneId: id,
          patch: {
            source_start_ms: Math.max(0, Math.round(startMs)),
            duration_ms: Math.max(200, Math.round(durationMs)),
          },
        },
        { onError: () => onFail?.() },
      ),
    [editScene],
  )
  /**
   * Turn a burnt-in caption language on or off.
   *
   * Adding one translates every line into it; removing one keeps the translations, so putting
   * a track back does not pay for the same words twice.
   */
  const setTrack = useCallback(
    (language: string, on: boolean) => {
      if (projectId) tracks.mutate({ projectId, language, on })
    },
    [tracks, projectId],
  )
  /** Every burnt-in language, in order — see `useSetTracks`. */
  const setTracks = useCallback(
    (languages: string[]) => {
      if (projectId) setTracksMut.mutate({ projectId, languages })
    },
    [setTracksMut, projectId],
  )
  /**
   * Translate a language for *reading*, not for burning in.
   *
   * The editor shows one reference line beside each caption so a creator can check the
   * translation. When the video was spoken in a language they do not read — Chinese into
   * Burmese — the reference has to be a third language, and asking for it must not put it
   * on screen. Hence `burn: false`.
   */
  const readIn = useCallback(
    (code: string) => {
      if (projectId) tracks.mutate({ projectId, language: code, on: true, burn: false })
    },
    [tracks, projectId],
  )
  const shiftCues = useCallback(
    (byMs: number) => {
      if (plan?.id) shift.mutate({ planId: plan.id, byMs })
    },
    [shift, plan?.id],
  )
  //: Back to where the lines were before any "Shift all" — exactly, even past a clamp at 0:00.
  const resetShift = useCallback(() => {
    if (plan?.id) unshift.mutate({ planId: plan.id })
  }, [unshift, plan?.id])
  /**
   * Pace is not persisted.
   *
   * There is no column for it and inventing one client-side would be a control that appears
   * to save and does not. It stays a no-op until voice direction has somewhere to live.
   */
  const setPace = useCallback((_id: string, _pace: number) => {}, [])

  return {
    addScene,
    insertCue,
    addLine,
    removeScene,
    setPrompt,
    setLine,
    setCaptionText,
    setCueTime,
    shiftCues,
    resetShift,
    setPace,
    setTrack,
    setTracks,
    readIn,
    translating: tracks.isPending || tracksRunning,
    //: Why the last track change failed, in the server's own words — refused when asked, or
    //: stopped while translating. Surfaced because the common reason — no translation engine
    //: configured — is one the creator can act on, and a button that silently does nothing is
    //: the worst possible way to say so.
    trackError: tracks.isError
      ? messageOf(tracks.error, 'That did not work.')
      : (tracksStopped ?? null),
    settingTracks: setTracksMut.isPending || tracksRunning,
    tracksProblem: setTracksMut.error ? messageOf(setTracksMut.error) : tracksStopped,
  }
}
