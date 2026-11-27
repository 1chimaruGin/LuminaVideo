/**
 * Work in progress — the Activity sheet.
 *
 * Jobs run for minutes and outlive the tab, so there has to be somewhere to see what is still
 * running and what finished while you were away. Without this the app has no answer to "I
 * closed it — did my render survive?", which DEVELOPMENT.md makes a hard requirement.
 *
 * There is no percentage here, and that is deliberate. A stage either has not started, is
 * running, or is done; inventing a progress bar out of elapsed time would be a number the
 * system does not actually know, and a bar that stalls at 80% is worse than no bar. The bar
 * that is shown moves without a figure, which says "working" and nothing more.
 */
import { useEffect } from 'react'

import type { JobOut } from '@lumina/client'

import { useJobs, useRetryJob } from '../../api/queries'
import { IconBack, IconCheck, IconClose } from '../icons'
import { LoadError } from '../Trouble'

/** What each stage is called in the interface. The API's names are for the API. */
const STAGE_LABEL: Record<string, string> = {
  ingest: 'Reading your file',
  audio: 'Getting the sound ready',
  transcribe: 'Listening',
  analyze: 'Finding the moments',
  plan: 'Planning',
  generate: 'Picture',
  separate: 'Taking the voices out of the sound',
  speak: 'Speaking the lines',
  voice: 'Voice',
  preview: 'Speaking the preview',
  audition: 'Voice preview',
  captions: 'Words on screen',
  compose: 'Putting it together',
}

export function Jobs({
  onClose,
  onBack,
  projectId,
}: {
  onClose: () => void
  /** Present when the sheet was opened from the menu: a way back to it. */
  onBack?: () => void
  projectId: string | null
}) {
  const jobs = useJobs(projectId)
  const retry = useRetryJob(projectId)

  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [onClose])

  const rows = jobs.data ?? []
  const working = rows.filter((j) => j.status === 'running' || j.status === 'queued')
  const needs = rows.filter((j) => j.status === 'failed')
  //: Finished, and stopped: both are over and neither needs anything from you.
  const done = rows.filter((j) => j.status === 'succeeded' || j.status === 'cancelled')
  //: Never answered: "nothing is running" would be a guess, and often a wrong one.
  const failed = jobs.isError && !jobs.data

  return (
    <>
      <div className="scrim" onClick={onClose} />
      <aside className="sheet act-sheet" role="dialog" aria-label="Activity">
        <div className="grab" />
        <div className="act-top">
          {onBack ? (
            <button
              className="btn quiet sm mn-close"
              onClick={onBack}
              aria-label="Back to the menu"
            >
              <IconBack size={15} />
            </button>
          ) : null}
          <span className="act-title">
            <b>Activity</b>
            <span>Everything carries on with the tab closed</span>
          </span>
          <button className="btn quiet sm mn-close" onClick={onClose} aria-label="Close">
            <IconClose size={15} />
          </button>
        </div>

        {failed ? (
          <LoadError
            error={jobs.error}
            onRetry={() => jobs.refetch()}
            what="The work in progress could not be loaded."
          />
        ) : null}

        {jobs.isLoading ? (
          <div className="act-group" aria-busy="true">
            <span className="act-label">Looking…</span>
            <div className="act-job act-ghost" />
            <div className="act-job act-ghost" />
          </div>
        ) : null}

        {jobs.isSuccess && !rows.length ? (
          <div className="act-empty">
            <span className="act-empty-icon">
              <IconCheck size={18} />
            </span>
            <b>Nothing is running right now.</b>
            <span>Work you start shows up here, and keeps going if you close the tab.</span>
          </div>
        ) : null}

        {working.length ? (
          <div className="act-group">
            <span className="act-label">Working now</span>
            {working.map((job) => (
              <Working key={job.id} job={job} />
            ))}
          </div>
        ) : null}

        {needs.length ? (
          <div className="act-group">
            <span className="act-label">Needs you</span>
            {needs.map((job) => (
              <Failed
                key={job.id}
                job={job}
                onRetry={() => retry.mutate(job.id)}
                //: One press is one retry: a second while the first is on its way queues the
                //: same work twice.
                retrying={retry.isPending && retry.variables === job.id}
              />
            ))}
          </div>
        ) : null}

        {done.length ? (
          <div className="act-group">
            {/* "Done", not "Done today": the jobs carry no finish time to say which day. */}
            <span className="act-label">Done</span>
            {done.map((job) => (
              <div className="act-job act-done" key={job.id}>
                <span className={`act-dot${job.status === 'cancelled' ? ' off' : ''}`} />
                <span className="act-name">{STAGE_LABEL[job.stage] ?? job.stage}</span>
                <span className="act-state">
                  {job.status === 'cancelled' ? 'Stopped' : 'Ready'}
                </span>
              </div>
            ))}
          </div>
        ) : null}
      </aside>
    </>
  )
}

function Working({ job }: { job: JobOut }) {
  const queued = job.status === 'queued'
  return (
    <div className="act-job">
      <div className="act-row">
        <span className="act-text">
          <span className="act-name">{STAGE_LABEL[job.stage] ?? job.stage}</span>
          <span className="act-state">
            {queued ? 'Waiting for a free worker' : 'Working'}
            {job.attempts > 1 ? ` · try ${job.attempts}` : ''}
          </span>
        </span>
      </div>
      {/* Indeterminate while it runs: the system knows the stage has started and not that
          it is 62% through it. */}
      <span className={`act-bar${queued ? ' queued' : ''}`} aria-hidden="true">
        <i />
      </span>
    </div>
  )
}

function Failed({
  job,
  onRetry,
  retrying,
}: {
  job: JobOut
  onRetry: () => void
  retrying: boolean
}) {
  return (
    <div className="act-job act-failed">
      <div className="act-row">
        <span className="act-text">
          <span className="act-name">{STAGE_LABEL[job.stage] ?? job.stage}</span>
          <span className="act-state">{job.error ?? 'This step did not finish.'}</span>
        </span>
        <button
          className="btn sm"
          onClick={onRetry}
          disabled={retrying}
          title="Try this one again"
        >
          {retrying ? 'Trying…' : 'Try again'}
        </button>
      </div>
    </div>
  )
}
