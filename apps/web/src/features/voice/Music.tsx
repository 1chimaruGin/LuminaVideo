/**
 * Music: a description and a mood in, half a minute of instrumental music out — kept, played,
 * downloadable. Made by a job, so it carries on if the creator moves on.
 */
import { useEffect, useState } from 'react'

import type { MusicMade } from '@lumina/client'

import { assetUrl, downloadUrl } from '../../api/client'
import { messageOf } from '../../api/errors'
import { useJob, useMakeTrack, useStudioTracks } from '../../api/queries'
import { ago, formatLength } from '../../app/time'
import { Play, Wave } from './audio'

const MOODS = ['Calm', 'Suspense', 'Happy', 'Epic', 'Lo-fi', 'Traditional']
const IDEAS = [
  'Warm lo-fi beat for a cooking video, slow and cosy',
  'Tense strings under a true-crime story',
  'Bright ukulele for a travel montage',
]

export function Music() {
  const tracks = useStudioTracks()
  const make = useMakeTrack()
  const [prompt, setPrompt] = useState('')
  const [mood, setMood] = useState<string | null>(null)
  const [jobId, setJobId] = useState<string | null>(null)
  const job = useJob(jobId)
  const working =
    make.isPending ||
    (jobId !== null &&
      !job.isError &&
      !['succeeded', 'failed', 'cancelled'].includes(job.data?.status ?? ''))
  const failed = job.data?.status === 'failed'
  const { refetch } = tracks
  //: A job that could not be followed may still have finished: the list says.
  useEffect(() => {
    if (job.isError) void refetch()
  }, [job.isError, refetch])

  const go = () => {
    if (!prompt.trim() || working) return
    make.mutate(
      { prompt: prompt.trim(), mood: mood ? [mood] : [] },
      { onSuccess: (started) => setJobId(started.job_id) },
    )
  }

  return (
    <>
      <div className="vx-prompt">
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          aria-hidden="true"
        >
          <path d="M9 18V6l11-2v12" />
          <circle cx="6" cy="18" r="3" />
          <circle cx="17" cy="16" r="3" />
        </svg>
        <input
          value={prompt}
          maxLength={400}
          placeholder="Describe the music: what it is for, how it should feel"
          aria-label="Describe the music"
          onChange={(e) => setPrompt(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && go()}
        />
        <span className="vx-hint">Instrumental · about 30 s · 6 credits</span>
        <button type="button" className="ui-go" disabled={!prompt.trim() || working} onClick={go}>
          {working ? 'Making…' : 'Make music'}
        </button>
      </div>
      <div className="vx-ideas">
        <span>Mood:</span>
        {MOODS.map((m) => (
          <button
            key={m}
            type="button"
            className="ui-chip"
            aria-pressed={mood === m}
            onClick={() => setMood((was) => (was === m ? null : m))}
          >
            {m}
          </button>
        ))}
      </div>
      {!prompt ? (
        <div className="vx-ideas">
          <span>Try:</span>
          {IDEAS.map((idea) => (
            <button key={idea} type="button" className="ui-chip" onClick={() => setPrompt(idea)}>
              {idea}
            </button>
          ))}
        </div>
      ) : null}

      {make.isError || failed ? (
        <p className="vx-problem" role="alert">
          {failed
            ? (job.data?.error ?? 'The music could not be made. Nothing was charged — try again.')
            : messageOf(make.error, 'The music could not be started. Try again.')}
        </p>
      ) : null}

      <div className="vx-tracks">
        {working ? (
          <div className="vx-row vx-track" data-wait>
            <span className="vx-tile" aria-hidden="true">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeLinecap="round">
                <path d="M9 18V6l11-2v12" />
                <circle cx="6" cy="18" r="3" />
                <circle cx="17" cy="16" r="3" />
              </svg>
            </span>
            <span className="vx-ht">
              <b>{prompt || 'New music'}</b>
              <small>Composing · about a minute</small>
            </span>
            <span className="vx-wait-bar" aria-hidden="true" />
          </div>
        ) : null}
        {tracks.data?.map((t) => (
          <Track key={`${t.asset_id}:${t.created_at}`} t={t} />
        ))}
        {!working && tracks.data && !tracks.data.length ? (
          <p className="vx-quiet">
            The music you make appears here, to play, download, or use in a video.
          </p>
        ) : null}
      </div>
    </>
  )
}

/** One track made in Music: its wave, play, and the file. Also listed in the Library. */
export function Track({ t }: { t: MusicMade }) {
  return (
    <div className="vx-row vx-track">
      <span className="vx-tile" aria-hidden="true">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeLinecap="round">
          <path d="M9 18V6l11-2v12" />
          <circle cx="6" cy="18" r="3" />
          <circle cx="17" cy="16" r="3" />
        </svg>
      </span>
      <span className="vx-ht">
        <b>{t.prompt}</b>
        <small>
          {formatLength(t.duration_ms)} · {ago(t.created_at)}
        </small>
      </span>
      <Wave id={`music:${t.asset_id}`} src={assetUrl(t.asset_id)} height={36} />
      <Play id={`music:${t.asset_id}`} src={assetUrl(t.asset_id)} label="this music" />
      <a
        className="vx-iconbtn"
        href={downloadUrl(t.asset_id, `music-${t.created_at.slice(0, 10)}`)}
        aria-label="Download"
      >
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <path d="M12 4v11m-5-5 5 5 5-5M5 20h14" />
        </svg>
      </a>
    </div>
  )
}
