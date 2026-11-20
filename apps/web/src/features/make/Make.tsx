/**
 * A task's page — Subtitle, Dub, Recap, Clip and Narrate all start here: the form, then the work, with the task's
 * steps in the bar over both.
 *
 * The form's draft is kept here rather than in the form, so a send that fails comes back to the form as it was, and
 * the work card can say what was sent. Once the video exists the page follows the server: a reload, or opening the
 * video from Projects, lands on the same card.
 */
import { useEffect, useRef, useState } from 'react'

import { useQueryClient } from '@tanstack/react-query'

import { messageOf } from '../../api/errors'
import {
  preparingOf,
  useCreateProject,
  useLanguages,
  useProject,
  useRecipes,
  useRetryJob,
  useTariff,
  useUpload,
} from '../../api/queries'
import { sendVideo } from '../../app/arriving'
import { speechOf } from '../../app/audio'
import { afterBrief } from '../../app/data'
import type { Studio } from '../../app/live'
import { TASKS } from '../home/tasks'
import { Arriving } from './Arriving'
import { Bar, videoMeta } from './Bar'
import { type Draft, Form, newDraft } from './Form'
import { AUTO, COPY, type Lane, scripted, workSteps } from './lanes'
import { Work } from './Work'
import './make.css'

export function Make({ s, lane }: { s: Studio; lane: Lane }) {
  const copy = COPY[lane]
  const made = useProject(s.projectId)
  const preparation = made.data?.phases?.prepare ?? null
  const preparing = preparingOf(made.data)
  const upload = useUpload()
  const create = useCreateProject()
  const retry = useRetryJob(s.projectId)
  const langs = useLanguages()
  const tariff = useTariff()
  const qc = useQueryClient()
  //: Made from the video's sound alone, so it can start before the video is up (`hears_ahead`).
  const hearsAhead = Boolean(useRecipes().data?.find((r) => r.id === lane)?.hears_ahead)

  const [draft, setDraft] = useState<Draft>(() => newDraft(s, lane))
  const set = (change: Partial<Draft>) => setDraft((was) => ({ ...was, ...change }))
  //: What Home's start bar handed over is read once; a later visit starts empty.
  const { seed, setSeed } = s
  useEffect(() => {
    if (seed) setSeed(null)
  }, [seed, setSeed])

  //: Which of the two requests is in flight; the file's length and the estimate, as they stood when it was sent.
  const [phase, setPhase] = useState<'idle' | 'sending' | 'working'>('idle')
  const [failed, setFailed] = useState<string | null>(null)
  const [sent, setSent] = useState<{ length: number | null; credits: string }>({
    length: null,
    credits: '',
  })

  //: Started over, or a new video begun from elsewhere: back to the form, with what was given still in it.
  const had = useRef(s.projectId)
  useEffect(() => {
    if (had.current && !s.projectId) {
      setPhase('idle')
      create.reset()
    }
    had.current = s.projectId
  }, [s.projectId, create])

  const send = async (length: number | null, credits: string) => {
    setFailed(null)
    setSent({ length, credits })
    setPhase('sending')
    try {
      //: A Subtitle or a Dub is made from the video's sound alone (`hears_ahead`): the sound — a
      //: twentieth of the size — goes first and the project starts from it, while the video
      //: keeps uploading beside it and is attached when it is up (`app/arriving`). Where the
      //: browser cannot take the sound out, the video goes first, as it always did.
      const ahead =
        draft.file && !draft.words && hearsAhead && draft.file.type.startsWith('video/')
          ? await speechOf(draft.file)
          : null
      if (draft.file && ahead) {
        const heard = await upload.mutateAsync(ahead)
        setPhase('working')
        const project = await create.mutateAsync(made_(null, [], null, heard.asset_id))
        s.setProjectId(project.id)
        void sendVideo(project.id, draft.file, qc)
        return
      }
      //: Nothing to send when the video is already here — re-uploading it would be the slowest step done twice.
      const source = draft.file ? await upload.mutateAsync(draft.file) : null
      //: In order, because the order is the edit: picture one plays under line one.
      const pool: string[] = []
      for (const shot of draft.shots) pool.push((await upload.mutateAsync(shot)).asset_id)
      const words = draft.words ? await upload.mutateAsync(draft.words) : null
      setPhase('working')
      const project = await create.mutateAsync(
        made_(source?.asset_id ?? null, pool, words?.asset_id ?? null, null),
      )
      s.setProjectId(project.id)
    } catch (err) {
      //: The server's own words: it knows which task wanted what.
      setFailed(messageOf(err, 'That did not work. Try again.'))
      setPhase('idle')
    }
  }

  /** The new project, as sent: what it is made from, and what it is called. */
  const made_ = (
    sourceId: string | null,
    pool: string[],
    wordsId: string | null,
    soundId: string | null,
  ) => {
    const script = scripted(lane)
    const name = draft.text.trim()
    //: Started from the sound, the video comes later: nothing else stands in for it.
    const reused = soundId ? null : draft.reused
    return {
      brief: name || draft.file?.name || 'Untitled',
      //: The name, sent as a name: as the brief it became the title and was then overwritten by the plan's. Left
      //: empty, the video keeps its file's name, as the form showed it — not a date the creator never saw.
      title: script
        ? null
        : (name || draft.file?.name.replace(/\.[^.]+$/, '') || draft.reused?.title || '').slice(0, 80) ||
          null,
      recipe: lane,
      //: Narrate's language is read off the script; every other task says what comes out.
      language: script ? s.language : draft.into,
      source_language: script ? null : draft.spoken,
      ...(lane === 'recap' ? { narrator: draft.narrator, look: draft.look } : {}),
      source_asset_id: sourceId ?? reused?.assetId ?? null,
      source_asset_ids: pool.length ? pool : reused ? [reused.assetId] : [],
      transcript_asset_id: wordsId,
      listen_asset_id: soundId,
    }
  }

  const task = TASKS.find((t) => t.id === lane)
  const atForm = !s.projectId && phase === 'idle'
  //: Started from its sound, and its video not attached yet: the editor would have no picture.
  const waiting = Boolean(made.data && hearsAhead && !made.data.source_asset_id)
  const ready = Boolean(s.projectId && made.data && !preparing && !waiting)
  const nameOf = (code: string) => langs.data?.find((l) => l.code === code)?.english ?? code
  const title = s.projectId
    ? s.project
    : draft.text.trim() && !scripted(lane)
      ? draft.text.trim()
      : (draft.file?.name.replace(/\.[^.]+$/, '') ?? 'New video')
  const meta =
    s.projectId && s.planLanguage ? videoMeta(s) : `${task?.name ?? ''} · ${task?.line ?? ''}`

  //: What it is made from and into. The form's own while it is being sent; the project's once
  //: the page shows one it did not just send — reopened, or after a reload — when the form has
  //: started over at its defaults, and a Chinese video into Burmese said "Translating to
  //: English". No spoken language on the project means the same as what comes out.
  const pair =
    s.projectId && phase === 'idle' && made.data
      ? { spoken: made.data.source_language ?? made.data.language, into: made.data.language }
      : { spoken: draft.spoken, into: draft.into }
  const steps = workSteps(lane, {
    phase: phase === 'sending' ? 'sending' : 'working',
    preparation,
    file: draft.file && phase !== 'idle' ? draft.file : null,
    shots: phase !== 'idle' ? draft.shots : [],
    reused: phase !== 'idle' ? (draft.reused?.title ?? null) : null,
    words: phase !== 'idle' ? (draft.words?.name ?? null) : null,
    script: draft.text,
    spoken: pair.spoken === AUTO ? null : nameOf(pair.spoken),
    into: nameOf(pair.into),
    translating: !scripted(lane) && lane !== 'recap' && pair.spoken !== pair.into,
    narrator: draft.narrator,
  })
  const failedStep = preparing?.steps.find((step) => step.state === 'failed')
  const included = tariff.data?.included_minutes
  const held = sent.credits
    ? `About ${sent.credits} · taken only once it has worked`
    : sent.length !== null && included
      ? `Free so far · the first ${included} minutes are included`
      : 'Charged only once it has worked'

  return (
    <div className="tk">
      <Bar
        s={s}
        here="recipe"
        title={title || 'Untitled'}
        meta={meta}
        locked={!ready}
        next={
          atForm ? undefined : (
            <button
              type="button"
              className="ui-go tk-next"
              disabled={!ready}
              title={ready ? undefined : 'Opens once it is ready'}
              onClick={() => s.go(afterBrief(lane))}
            >
              {copy.next}
            </button>
          )
        }
      />
      <div className="tk-body">
        {atForm ? (
          <Form
            s={s}
            lane={lane}
            draft={draft}
            set={set}
            sending={phase !== 'idle'}
            failed={failed}
            onSend={(length, credits) => void send(length, credits)}
          />
        ) : (
          <Work
            lane={lane}
            steps={steps}
            preparation={preparation}
            sending={phase === 'sending' ? (upload.progress ?? { sent: 0, total: 1 }) : null}
            ready={ready}
            scenes={s.scenes}
            language={s.planLanguage}
            durationMs={s.durationMs}
            held={held}
            retrying={retry.isPending}
            onRetry={failedStep?.job_id ? () => retry.mutate(failedStep.job_id!) : null}
            onStartOver={() => s.setProjectId(null)}
            video={waiting && s.projectId ? <Arriving projectId={s.projectId} /> : null}
          />
        )}
      </div>
    </div>
  )
}
