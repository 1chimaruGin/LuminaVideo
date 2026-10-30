/**
 * A video's voice: made when the creator asks, following the subtitles' timing by itself, and
 * how it sits in the mix — the original kept or muted under it, its pace and level, the music.
 * And the lane switch that adds a voice to a subtitled video or takes it away.
 */
import { useCallback, useEffect, useRef, useState } from 'react'

import type { DubMusic, PlanOut, ProjectOut } from '@lumina/client'

import { messageOf, shortfallOf, type Shortfall } from '../api/errors'
import {
  failedOf,
  runningOf,
  useGenerateVoice,
  useSetDubAudio,
  useSwitchLane,
  useUpload,
} from '../api/queries'
import { toastError } from './toasts'

export function useVoice(
  projectId: string | null,
  recipe: string,
  plan: PlanOut | undefined,
  phased: ProjectOut | undefined,
  setShortfall: (short: Shortfall | null) => void,
) {
  /*
   * A dub's voice, generated when the creator asks — once the subtitles are how they want
   * them — and then on the timeline to play against the picture. `voiceState` says whether
   * it still says what the subtitles say: `stale` after a line, a timing or the voice changed.
   */
  const generateVoiceMut = useGenerateVoice(projectId)
  /*
   * The voice is made on the server after the request has answered, so "working" lasts as
   * long as its phase runs — and a phase that stopped says why. Read off the project, which
   * is polled while any runs.
   */
  const voicing = generateVoiceMut.isPending || runningOf(phased, 'voice') !== null
  const voiceStopped = failedOf(phased, 'voice')?.error ?? null
  const generateVoice = useCallback(() => {
    if (projectId)
      generateVoiceMut.mutate(undefined, { onError: (err) => setShortfall(shortfallOf(err)) })
  }, [projectId, generateVoiceMut, setShortfall])

  //: A subtitled video becomes a dub — the voice tools appear — or a dub goes back to being
  //: subtitled. In place: the lines, edit and look are the project's, not the lane's.
  const switchLaneMut = useSwitchLane(projectId)
  const switchLane = useCallback(
    (to: 'dub' | 'subtitle_only') => {
      if (projectId) switchLaneMut.mutate(to)
    },
    [projectId, switchLaneMut],
  )

  /*
   * The voice follows the subtitles' timing by itself.
   *
   * Moving or retiming a line changes where its speech goes, not what is said, and the server
   * says so: out of date with nothing to speak. Generating again is then placement alone — no
   * quota, a moment's work — so it is done without being asked, shortly after the last edit,
   * and the voice moves with the block that was dragged. Reworded lines still wait for
   * "Generate again": that spends quota, which is the creator's to spend.
   *
   * Once per set of timings: if placing ever came back still out of date, asking again with
   * the same timings would only loop.
   */
  const voiceFollowed = useRef<string | null>(null)
  const voiceNeedsPlacing =
    (recipe === 'dub' || recipe === 'recap' || recipe === 'narrate') &&
    plan?.voice_state === 'stale' &&
    (plan?.voice_unspoken ?? 0) === 0
  //: Everything placing depends on — the timings and the pace — so a new speed is a new
  //: attempt even when no line has moved.
  const timings = voiceNeedsPlacing
    ? [
        `speed:${plan?.dub_audio?.speed ?? 1}`,
        `volume:${plan?.dub_audio?.voice_volume ?? 1}`,
        ...(plan?.scenes ?? []).map((x) => `${x.id}:${x.source_start_ms}:${x.duration_ms}`),
      ].join('|')
    : ''
  useEffect(() => {
    if (!voiceNeedsPlacing || voicing || voiceFollowed.current === timings) return
    const t = setTimeout(() => {
      voiceFollowed.current = timings
      generateVoice()
    }, 600)
    return () => clearTimeout(t)
  }, [voiceNeedsPlacing, timings, voicing, generateVoice])

  //: How the dub sits over the original: kept between lines or muted, faded or switched.
  const dubAudioMut = useSetDubAudio(projectId)
  const dubAudio = {
    original: plan?.dub_audio?.original ?? ('under' as const),
    fade: plan?.dub_audio?.fade ?? true,
    //: How loud the original is wherever it is heard: 0 silent, 1 as recorded, 2 doubled.
    volume: plan?.dub_audio?.volume ?? 1,
    //: How fast the voice speaks, pitch kept. Changing it re-places the speech, for no quota.
    speed: plan?.dub_audio?.speed ?? 1,
    //: How loud the voice is, built into its track. Changing it re-places, for no quota.
    voice_volume: plan?.dub_audio?.voice_volume ?? 1,
    //: Background music under the voice, if any: the file and how it sits in the mix.
    music: plan?.dub_audio?.music ?? null,
  }
  const setDubAudio = useCallback(
    (mix: {
      original: 'under' | 'off'
      fade: boolean
      volume: number
      speed: number
      voice_volume: number
      music: DubMusic | null
    }) => {
      if (projectId) dubAudioMut.mutate(mix)
    },
    [projectId, dubAudioMut],
  )
  /*
   * Background music: the file goes up like any other, then onto the mix at a level that
   * sits under a voice rather than over it. Waits for the upload; the setting is optimistic.
   */
  const [addingMusic, setAddingMusic] = useState(false)
  //: The settings as they are when the upload lands, not as they were when it started.
  const dubAudioNow = useRef(dubAudio)
  dubAudioNow.current = dubAudio
  //: Its own upload, so adding music does not make the clip track say it is joining a video.
  const musicUpload = useUpload()
  const addMusic = useCallback(
    async (file: File) => {
      setAddingMusic(true)
      try {
        const up = await musicUpload.mutateAsync(file)
        setDubAudio({
          ...dubAudioNow.current,
          music: {
            asset_id: up.asset_id,
            name: file.name,
            duration_ms: up.duration_ms,
            volume: 0.3,
            duck: true,
            loop: true,
            fade_out: true,
          },
        })
      } catch (err) {
        //: Never rejects: the panel fires and forgets, so the failure is said here.
        toastError(err, 'That music could not be added. Try again.')
      } finally {
        setAddingMusic(false)
      }
    },
    [musicUpload, setDubAudio],
  )

  return {
    generateVoice,
    generatingVoice: voicing,
    voiceProblem: generateVoiceMut.error ? messageOf(generateVoiceMut.error) : voiceStopped,
    voiceShort: shortfallOf(generateVoiceMut.error) !== null,
    switchLane,
    switchingLane: switchLaneMut.isPending,
    dubAudio,
    setDubAudio,
    addMusic,
    addingMusic,
  }
}
