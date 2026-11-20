/**
 * The work, while it happens: the upload, then the server's own steps as they finish, then the first lines it heard.
 *
 * Once the upload is done the tab can be closed: preparing runs on the server, and the video reopens here — from a
 * reload or from Projects — until it is ready. A step that failed says why, and can be tried again without redoing the
 * steps before it. There is no Stop: the server finishes a step it has started, and charges only if it worked.
 */
import { type ReactNode, useEffect, useRef, useState } from 'react'

import type { PhaseOut } from '@lumina/client'

import type { Scene } from '../../app/data'
import { formatLength } from '../../app/time'
import { IconCheck, IconSpark } from '../../ui/icons'
import { COPY, doneShare, type Lane, sizeOf, type WorkStep } from './lanes'

/** How many of the heard lines the card shows; the rest are in the editor. */
const SHOWN = 8

export function Work({
  lane,
  steps,
  preparation,
  sending,
  ready,
  scenes,
  language,
  durationMs,
  held,
  retrying,
  onRetry,
  onStartOver,
  video = null,
}: {
  lane: Lane
  steps: WorkStep[]
  preparation: PhaseOut | null
  /** Bytes sent of the file going up now; null once it is up. */
  sending: { sent: number; total: number } | null
  ready: boolean
  scenes: Scene[]
  /** The language the lines are shown in — the captions' or the voice's. */
  language: string
  durationMs: number
  /** What it will cost, said while it is held: "About 4 credits · taken only once it has worked". */
  held: string
  retrying: boolean
  /** Tries the failed step again; null when nothing failed or it cannot be. */
  onRetry: (() => void) | null
  onStartOver: () => void
  /** The video, while a project that started from its sound waits for it (`Arriving`). */
  video?: ReactNode
}) {
  const copy = COPY[lane]
  const failed = preparation?.status === 'failed'
  const share = ready
    ? 1
    : sending
      ? (sending.sent / Math.max(1, sending.total)) * 0.25
      : doneShare(steps)
  const lines = lane === 'clip_long_video' ? [] : scenes

  return (
    <div className="tk-work">
      <section className="tk-job" aria-live="polite">
        <span
          className="tk-ring"
          data-state={ready ? 'ok' : failed ? 'bad' : 'busy'}
          aria-hidden="true"
        >
          {ready ? <IconCheck /> : <IconSpark />}
        </span>
        <h2>{failed ? 'This stopped before it was ready' : ready ? copy.done : copy.working}</h2>
        <div
          className="tk-prog"
          role="progressbar"
          aria-label="Progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(share * 100)}
        >
          <i style={{ transform: `scaleX(${share})` }} data-bad={failed || undefined} />
        </div>
        <small className="tk-pt">
          {sending ? (
            <Upload sent={sending.sent} total={sending.total} />
          ) : ready ? (
            [
              lines.length ? `${lines.length} ${lines.length === 1 ? 'line' : 'lines'}` : null,
              durationMs ? formatLength(durationMs) : null,
            ]
              .filter(Boolean)
              .join(' · ') || 'Ready'
          ) : failed ? (
            `${preparation?.error ?? 'One of the steps did not finish.'} Nothing was charged.`
          ) : (
            held
          )}
        </small>
        {video}

        {ready && lines.length ? (
          <ol className="tk-feed">
            {lines.slice(0, SHOWN).map((x, i) => (
              <li key={x.id} className="in" style={{ animationDelay: `${i * 60}ms` }}>
                <time>
                  {x.sourceStartMs != null
                    ? formatLength(x.sourceStartMs)
                    : String(i + 1).padStart(2, '0')}
                </time>
                <span lang={language}>{x.translations?.[language] ?? x.line}</span>
              </li>
            ))}
            {lines.length > SHOWN ? (
              <li className="tk-more">
                <span>and {lines.length - SHOWN} more, all in the editor</span>
              </li>
            ) : null}
          </ol>
        ) : ready ? null : (
          <ol className="tk-feed tk-rows">
            {steps.map((step) => (
              <li key={step.name} data-at={step.at}>
                <span className="tk-mark" aria-hidden="true">
                  {step.at === 'done' ? <IconCheck /> : null}
                </span>
                <span>
                  <b>{step.name}</b>
                  {step.note ? <small>{step.note}</small> : null}
                </span>
                <time>
                  {step.at === 'done' ? (
                    'done'
                  ) : step.at === 'now' ? (
                    <Since key={step.name} />
                  ) : step.at === 'failed' ? (
                    'stopped'
                  ) : (
                    ''
                  )}
                </time>
                <span className="sr-only">
                  {step.at === 'done'
                    ? 'Done'
                    : step.at === 'now'
                      ? 'Running now'
                      : step.at === 'failed'
                        ? 'Stopped'
                        : 'Waiting'}
                </span>
              </li>
            ))}
          </ol>
        )}

        {failed ? (
          <div className="tk-again">
            <button type="button" className="ui-chip" onClick={onStartOver}>
              Start over
            </button>
            {onRetry ? (
              <button type="button" className="ui-go" onClick={onRetry} disabled={retrying}>
                {retrying ? 'Trying again…' : 'Try again'}
              </button>
            ) : null}
          </div>
        ) : !ready && !video ? (
          <p className="tk-note">
            {sending
              ? 'Keep this tab open while it uploads.'
              : 'You can close this tab. It carries on, and opens from Projects.'}
          </p>
        ) : null}
      </section>
    </div>
  )
}

/**
 * Time on the running step, counted rather than predicted: the server does not say what is left, and a guess that runs
 * out before the work does is worse than a clock. Seeing it move says the page is alive.
 */
function Since() {
  const [began] = useState(() => Date.now())
  const [now, setNow] = useState(began)
  useEffect(() => {
    const tick = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(tick)
  }, [])
  return <>{formatLength(now - began)}</>
}

/** "Uploading 34% · 12 MB of 40 MB · 1 min left" — the rate measured since the bar appeared, not guessed. */
function Upload({ sent, total }: { sent: number; total: number }) {
  const began = useRef<{ at: number; sent: number } | null>(null)
  if (began.current === null) began.current = { at: Date.now(), sent }
  const pct = total ? Math.floor((sent / total) * 100) : 0
  const elapsed = (Date.now() - began.current.at) / 1000
  const rate = elapsed > 2 ? (sent - began.current.sent) / elapsed : 0
  const left = rate > 0 ? (total - sent) / rate : null
  const eta =
    pct >= 100
      ? 'putting it together…'
      : left === null
        ? 'starting…'
        : left < 60
          ? `${Math.max(1, Math.round(left))} s left`
          : `${Math.round(left / 60)} min left`
  return (
    <>
      Uploading {pct}% · {sizeOf(sent)} of {sizeOf(total)} · {eta}
    </>
  )
}
