/**
 * Train your Burmese voice (#65): agree, read the line set a line at a time, look over the
 * takes, send them, and choose a version by ear once our training machine hands them back.
 *
 * Every take is uploaded and checked as soon as it is recorded, so a line too quiet, cut off
 * or noisy is said at once and can be recorded again while the creator is still in the mood.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import type { TrainingOut } from '@lumina/client'

import { assetUrl, tryMyVoice } from '../../api/client'
import { messageOf } from '../../api/errors'
import {
  useAgree,
  useChooseTrained,
  useForgetTraining,
  useKeepTake,
  usePutTake,
  useSendTraining,
  useTraining,
} from '../../api/queries'
import { fileFor, Recorder } from '../../app/recorder'
import { formatLength } from '../../app/time'
import { Play } from './audio'
import './tts.css'

type View = 'record' | 'review'

export function Train({ onClose }: { onClose: () => void }) {
  const training = useTraining()
  const t = training.data

  if (!t) {
    return training.isError ? (
      <p className="vx-problem">{messageOf(training.error, 'That could not be opened.')}</p>
    ) : null
  }
  if (t.status === 'new' || !t.consent_at) return <Start t={t} onClose={onClose} />
  if (t.status === 'queued' || t.status === 'training' || t.status === 'ready')
    return <Versions t={t} onClose={onClose} />
  return <Recording t={t} onClose={onClose} />
}

/** What it takes, and the agreement. */
function Start({ t, onClose }: { t: TrainingOut; onClose: () => void }) {
  const agree = useAgree()
  const [ok, setOk] = useState(false)
  return (
    <div className="tts">
      <section className="tts-card tv-start" aria-label="Train your Burmese voice">
        <div className="tts-ch">
          <h3 className="tv-h">Your own Burmese voice</h3>
          <span className="tts-sp" />
          <button type="button" className="tts-link" onClick={onClose}>
            Back
          </button>
        </div>
        <p className="tts-note tv-lede">
          You read short lines aloud, half everyday talk and half narration. We clean the takes,
          train a voice from them on our own machines, and give you a few versions to choose from by
          ear. Nothing is sent to another company.
        </p>
        <div className="tv-facts">
          <div>
            <b>{t.lines.length} lines</b>
            <small>About 40 minutes. Stop and come back any time.</small>
          </div>
          <div>
            <b>3–4 hours</b>
            <small>To train, after you send it. Each version appears as it is ready.</small>
          </div>
          <div>
            <b>Only you</b>
            <small>No other account can see, hear or use it. Delete it any time.</small>
          </div>
        </div>
        <label className="tv-consent">
          <input type="checkbox" checked={ok} onChange={(e) => setOk(e.target.checked)} />
          <span>{t.consent}</span>
        </label>
        <div className="tts-ctl">
          <small className="tts-note">
            A quiet room and the same distance from the microphone work best.
          </small>
          <span className="tts-sp" />
          <button
            type="button"
            className="ui-go"
            disabled={!ok || agree.isPending}
            onClick={() => agree.mutate()}
          >
            Start recording
          </button>
        </div>
        {agree.isError ? (
          <p className="vx-problem">{messageOf(agree.error, 'That could not be saved.')}</p>
        ) : null}
      </section>
    </div>
  )
}

/** Recording a line at a time, and looking the takes over. */
function Recording({ t, onClose }: { t: TrainingOut; onClose: () => void }) {
  const firstOpen = useMemo(() => {
    const i = t.lines.findIndex((l) => !t.takes[l.id])
    return i < 0 ? 0 : i
    // Only where it starts: moving on is the creator's.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  const [at, setAt] = useState(firstOpen)
  const [view, setView] = useState<View>('record')
  const done = Object.keys(t.takes).length

  return view === 'record' ? (
    <Recorder1
      t={t}
      at={at}
      setAt={setAt}
      done={done}
      onReview={() => setView('review')}
      onClose={onClose}
    />
  ) : (
    <Review
      t={t}
      onRecord={(i) => {
        setAt(i)
        setView('record')
      }}
      onClose={onClose}
    />
  )
}

/** What kind of line this is, as the line set names its parts. */
const PARTS: Record<string, [string, string]> = {
  talk: ['Everyday talk', 'Say it the way you would to a friend.'],
  mix: ['Everyday talk', 'Say it the way you would to a friend, English words and all.'],
  feel: ['Feelings', 'Let the feeling come through.'],
  hook: ['Opening line', 'Say it to make someone stop and listen.'],
  numbers: ['Numbers', 'Read the numbers the way you would say them.'],
  hard: ['Hard words', 'Take it slowly and clearly.'],
  long: ['Long line', 'Take a breath where it feels natural.'],
  explain: ['Explaining', 'Read it as if explaining to a friend.'],
  story: ['Story', 'Read it as if telling a story.'],
  tell: ['Story', 'Read it as if telling a story.'],
  script: ['Narration', 'Read it as a narrator would.'],
}
const partOf = (part: string) => PARTS[part] ?? ['Narration', 'Read it as a narrator would.']

function Recorder1({
  t,
  at,
  setAt,
  done,
  onReview,
  onClose,
}: {
  t: TrainingOut
  at: number
  setAt: (i: number) => void
  done: number
  onReview: () => void
  onClose: () => void
}) {
  const put = usePutTake()
  const rec = useRef<Recorder | null>(null)
  const [recording, setRecording] = useState(false)
  const [level, setLevel] = useState(0)
  const [seconds, setSeconds] = useState(0)
  const [problem, setProblem] = useState<string | null>(null)
  const line = t.lines[at]!
  const before = at > 0 ? t.lines[at - 1]! : null
  const take = t.takes[line.id]
  const prev = before ? t.takes[before.id] : undefined

  useEffect(() => {
    if (!recording) return
    const tick = window.setInterval(() => setSeconds((s) => s + 1), 1000)
    return () => window.clearInterval(tick)
  }, [recording])
  useEffect(() => () => rec.current?.release(), [])

  const next = useCallback(() => {
    const after = t.lines.findIndex((l, i) => i > at && !t.takes[l.id])
    setAt(after >= 0 ? after : Math.min(at + 1, t.lines.length - 1))
  }, [t, at, setAt])

  const start = async () => {
    setProblem(null)
    const r = new Recorder()
    rec.current = r
    try {
      await r.start(setLevel)
      setSeconds(0)
      setRecording(true)
    } catch {
      r.release()
      setProblem('No microphone found. Allow it in the browser and try again.')
    }
  }
  const stop = async () => {
    const r = rec.current
    if (!r) return
    setRecording(false)
    const blob = await r.stop()
    put.mutate(
      { line: line.id, file: fileFor(blob) },
      {
        onSuccess: ({ take: made }) => {
          if (!made.flags?.length) next()
        },
        onError: (err) => setProblem(messageOf(err, 'That take could not be kept. Try again.')),
      },
    )
  }

  //: Space starts and stops, so the hands can stay off the mouse while reading.
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.code !== 'Space' || (e.target as HTMLElement).closest('input, textarea, button')) return
      e.preventDefault()
      void (recording ? stop() : start())
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  })

  return (
    <div className="tts">
      <section className="tts-card" aria-label="Recording">
        <div className="tts-ch">
          <h3>
            Line {at + 1} of {t.lines.length} · {partOf(line.part)[0]}
          </h3>
          <span className="tts-sp" />
          <small>{done} recorded</small>
          <button type="button" className="tts-ghost" onClick={onReview}>
            Review takes
          </button>
          <button type="button" className="tts-link" onClick={onClose}>
            Close
          </button>
        </div>
        <span className="tts-prog">
          <i style={{ width: `${Math.round((done / t.lines.length) * 100)}%` }} />
        </span>
        <p className="tv-big" lang="my">
          {line.text}
        </p>
        {line.en ? <p className="tv-gloss">{line.en}</p> : null}
        <span className="tts-lvl tv-lvl" aria-hidden="true">
          <i style={{ width: `${recording ? Math.round(level * 100) : 0}%` }} />
        </span>
        <button
          type="button"
          className={`tv-rec${recording ? ' tv-rec-on' : ''}`}
          aria-label={recording ? 'Stop recording' : 'Record this line'}
          disabled={put.isPending}
          onClick={() => void (recording ? stop() : start())}
        >
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
            aria-hidden="true"
          >
            <rect x="9" y="3" width="6" height="11" rx="3" />
            <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
          </svg>
        </button>
        <p className="tv-state">
          {recording
            ? `Recording… ${formatLength(seconds * 1000)}`
            : put.isPending
              ? 'Checking the take…'
              : take
                ? take.flags?.length && !take.kept
                  ? take.flags.map((f) => (t.flags ?? {})[f] ?? f).join(' · ') +
                    ' — record it again?'
                  : `Recorded · ${formatLength(take.ms)}`
                : 'Press to record, or the space bar.'}
        </p>
        {take?.flags?.length && !take.kept && !recording ? (
          <div className="tv-row-acts">
            <Play
              id={`take:${take.asset_id}`}
              src={assetUrl(take.asset_id)}
              label="this take"
              size="line"
            />
            <KeepIt line={line.id} />
            <button type="button" className="tts-link" onClick={next}>
              Next line
            </button>
          </div>
        ) : null}
        {problem ? <p className="vx-problem">{problem}</p> : null}
        <div className="tts-ctl">
          <button
            type="button"
            className="tts-ghost"
            disabled={at === 0 || recording}
            onClick={() => setAt(at - 1)}
          >
            ‹ Back
          </button>
          <span className="tts-sp" />
          <small className="tts-note">{partOf(line.part)[1]}</small>
          <span className="tts-sp" />
          <button
            type="button"
            className="tts-ghost"
            disabled={at >= t.lines.length - 1 || recording}
            onClick={() => setAt(at + 1)}
          >
            Skip ›
          </button>
        </div>
      </section>
      {before && prev ? (
        <section className="tts-card" aria-label="The line before">
          <div className="tts-ch">
            <h3>Line {at}</h3>
            <small>{formatLength(prev.ms)}</small>
            <span className="tts-sp" />
            <Play
              id={`take:${prev.asset_id}`}
              src={assetUrl(prev.asset_id)}
              label="the take before"
              size="line"
            />
            <button type="button" className="tts-ghost" onClick={() => setAt(at - 1)}>
              Record again
            </button>
          </div>
          <p className="tts-old" lang="my">
            {before.text}
          </p>
        </section>
      ) : null}
    </div>
  )
}

function KeepIt({ line }: { line: string }) {
  const keep = useKeepTake()
  return (
    <button
      type="button"
      className="tts-ghost"
      disabled={keep.isPending}
      onClick={() => keep.mutate(line)}
    >
      It sounds fine
    </button>
  )
}

/** Every take, the ones to look at first, and sending them. */
function Review({
  t,
  onRecord,
  onClose,
}: {
  t: TrainingOut
  onRecord: (i: number) => void
  onClose: () => void
}) {
  const send = useSendTraining()
  const [only, setOnly] = useState(t.to_look_at > 0)
  const recorded = t.lines.map((l, i) => ({ l, i, take: t.takes[l.id] })).filter((x) => x.take)
  const rows = only ? recorded.filter((x) => x.take!.flags?.length && !x.take!.kept) : recorded
  const usable = recorded.length - t.to_look_at
  const enough = recorded.length >= (t.least ?? 200)

  return (
    <div className="tts">
      <section className="tts-card" aria-label="Check your takes">
        <div className="tts-ch">
          <h3>Check your takes</h3>
          <span className="tts-sp" />
          <div className="vx-seg tts-ab" role="group" aria-label="Show">
            <button type="button" aria-pressed={!only} onClick={() => setOnly(false)}>
              All {recorded.length}
            </button>
            <button type="button" aria-pressed={only} onClick={() => setOnly(true)}>
              To look at {t.to_look_at}
            </button>
          </div>
          <button type="button" className="tts-link" onClick={onClose}>
            Close
          </button>
        </div>
        <p className="tts-note">
          We listened for takes that are too quiet, cut off or noisy. Record those again, or keep
          them if they sound fine to you.
        </p>
        <div className="tts-lines">
          {rows.length ? (
            rows.map(({ l, i, take }) => (
              <div key={l.id} className="tts-l">
                <span className="tts-n">{i + 1}</span>
                <span className="tts-tx" lang="my">
                  {l.text}
                </span>
                <span className="tts-st">
                  {take!.flags?.length && !take!.kept ? (
                    take!.flags.map((f) => (
                      <span key={f} className="tv-flag">
                        {(t.flags ?? {})[f] ?? f}
                      </span>
                    ))
                  ) : (
                    <span className="tv-good">Good</span>
                  )}
                  {formatLength(take!.ms)}
                  <Play
                    id={`take:${take!.asset_id}`}
                    src={assetUrl(take!.asset_id)}
                    label={`line ${i + 1}`}
                    size="line"
                  />
                  {take!.flags?.length && !take!.kept ? <KeepIt line={l.id} /> : null}
                  <button type="button" className="tts-ghost" onClick={() => onRecord(i)}>
                    Record again
                  </button>
                </span>
              </div>
            ))
          ) : (
            <p className="tts-note">Nothing to look at. Every take sounds fine.</p>
          )}
        </div>
        <div className="tts-ctl">
          <small className="tts-note">
            {usable} ready · {t.to_look_at} to look at · You can send it with {t.least ?? 200} or
            more.
          </small>
          <span className="tts-sp" />
          <button
            type="button"
            className="tts-ghost"
            onClick={() => onRecord(t.lines.findIndex((l) => !t.takes[l.id]))}
          >
            Record more
          </button>
          <button
            type="button"
            className="ui-go"
            disabled={!enough || send.isPending}
            onClick={() => send.mutate()}
          >
            Train my voice
          </button>
        </div>
        {send.isError ? (
          <p className="vx-problem">{messageOf(send.error, 'That could not be sent.')}</p>
        ) : null}
        {t.status === 'failed' && t.error ? <p className="vx-problem">{t.error}</p> : null}
      </section>
    </div>
  )
}

/** Training, and the versions it hands back to choose from by ear. */
function Versions({ t, onClose }: { t: TrainingOut; onClose: () => void }) {
  const choose = useChooseTrained()
  const forget = useForgetTraining()
  const [asking, setAsking] = useState(false)
  const busy = t.status === 'queued' || t.status === 'training'
  const left = 4 - t.versions.length

  return (
    <div className="tts">
      {busy ? (
        <section className="tts-card" aria-label="Training" aria-live="polite">
          <div className="tts-ch">
            <span className="tts-spin" aria-hidden="true" />
            <h3>{t.status === 'queued' ? 'Waiting to train your voice' : 'Training your voice'}</h3>
            <span className="tts-sp" />
            {t.started_at ? (
              <small>
                started{' '}
                {new Date(t.started_at).toLocaleTimeString([], {
                  hour: '2-digit',
                  minute: '2-digit',
                })}
              </small>
            ) : null}
            <button type="button" className="tts-link" onClick={onClose}>
              Close
            </button>
          </div>
          <span className="tts-prog">
            <i style={{ width: `${Math.round((t.progress ?? 0) * 100)}%` }} />
          </span>
          <p className="tts-note">
            {t.note ? `${t.note}.` : 'Our training machine takes the oldest first.'} You can close
            Lumina: each version appears here as it is ready.
          </p>
        </section>
      ) : null}
      <section className="tts-card" aria-label="Versions">
        <div className="tts-ch">
          <h3>{t.versions.length ? 'Choose by ear' : 'Versions'}</h3>
          <span className="tts-sp" />
          <small>Each reads the same short sentence</small>
          {!busy ? (
            <button type="button" className="tts-link" onClick={onClose}>
              Close
            </button>
          ) : null}
        </div>
        {t.versions.map((v) => (
          <div key={v.voice} className="tv-ver">
            <Play
              id={`version:${v.voice}`}
              src={async () => (await tryMyVoice('my', '', v.voice)).url}
              label={`version ${v.version}`}
              size="line"
            />
            <span className="tv-ver-t">
              <b>Version {v.version}</b>
              <small>
                After {v.hours} {v.hours === 1 ? 'hour' : 'hours'} of training
              </small>
            </span>
            {t.chosen === v.voice ? (
              <span className="tts-here">In use</span>
            ) : (
              <button
                type="button"
                className="ui-go tts-small"
                disabled={choose.isPending}
                onClick={() => choose.mutate(v.voice)}
              >
                Use this one
              </button>
            )}
          </div>
        ))}
        {busy && left > 0 ? (
          <div className="tv-ver tv-ver-wait">
            <span className="tts-spin" aria-hidden="true" />
            <span className="tv-ver-t">
              <b>
                {left === 1
                  ? `Version ${t.versions.length + 1}`
                  : `Versions ${t.versions.length + 1} to 4`}
              </b>
              <small>One about every hour</small>
            </span>
          </div>
        ) : null}
        {t.error ? <p className="vx-problem">{t.error}</p> : null}
        {!busy ? (
          <div className="tts-foot">
            <small>
              {t.chosen
                ? 'Your voice is in every task, as "My Burmese voice".'
                : 'Choose one to use it in every task.'}
            </small>
            <span className="tts-sp" />
            {asking ? (
              <>
                <small>Delete the recordings and the voice?</small>
                <button
                  type="button"
                  className="tts-ghost"
                  disabled={forget.isPending}
                  onClick={() => forget.mutate()}
                >
                  Delete
                </button>
                <button type="button" className="tts-link" onClick={() => setAsking(false)}>
                  Keep
                </button>
              </>
            ) : (
              <button type="button" className="tts-link" onClick={() => setAsking(true)}>
                Delete my voice
              </button>
            )}
          </div>
        ) : null}
      </section>
    </div>
  )
}
