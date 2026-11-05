/**
 * Series: formats a faceless channel makes episode after episode (`research/ui/app` #series).
 *
 * The creator's episodes first, then the formats, each shown by the pilot made for it. One is
 * made here so far — Could You Survive? — and its card starts an episode; the others are shown,
 * playing their pilots, as coming. An episode opens in its workspace (`Episode`), in the same
 * window as the tasks.
 */
import { useEffect, useRef, useState } from 'react'

import type { EpisodeOut, FormatOut } from '@lumina/client'

import { assetUrl } from '../../api/client'
import { useEpisodes, useSeriesFormats, WORKING } from '../../api/queries'
import type { Studio } from '../../app/live'
import { ago } from '../../app/time'
import { Skeleton } from '../../ui/Img'
import { Still } from '../../ui/Still'
import { IconClose } from '../../ui/icons'
import { PlayerProvider } from '../voice/audio'
import { Episode } from './Episode'
import '../make/make.css'
import '../voice/voice.css'
import './series.css'

/** Each format's pilot, made with the research pipelines and approved: `public/series/`. */
const PILOT: Record<string, string> = {
  survive: 'survive',
  long_con: 'longcon',
  origins: 'origins',
  one_day: 'oneday',
}

/** What an episode is waiting on, in a few words. */
export function stateLine(e: EpisodeOut): string {
  if (e.problem && !WORKING.has(e.state)) return 'Stopped · open to try again'
  switch (e.state) {
    case 'researching':
      return 'Looking up the facts…'
    case 'facts':
      return 'Facts ready for your check'
    case 'writing':
      return 'Writing the script…'
    case 'script':
      return 'Script ready for your check'
    case 'making':
      return 'Drawing, voicing, scoring…'
    case 'rendering':
      return 'Putting the video together…'
    case 'ready':
      return 'Ready to watch'
    default:
      return 'Stopped · open to try again'
  }
}

/** The episode being worked on, kept in the address (`#/series?e=<id>`), so a reload returns. */
function readOpen(): string | null {
  const q = new URLSearchParams(window.location.hash.split('?')[1] ?? '')
  return q.get('e')
}
function writeOpen(id: string | null) {
  const base = window.location.hash.split('?')[0] || '#/series'
  window.history.replaceState(null, '', id ? `${base}?e=${id}` : base)
}

export function Series({ s }: { s: Studio }) {
  //: Home's Series task, or its start bar with a topic typed: a new episode, the topic filled in.
  const [seed] = useState(() => s.seed)
  const [open, setOpen] = useState<string | null>(() => readOpen() ?? (seed ? 'new' : null))
  const { setSeed } = s
  useEffect(() => {
    if (seed) setSeed(null)
  }, [seed, setSeed])
  //: The address changed by a link or the browser's back button: follow it.
  useEffect(() => {
    const follow = () => setOpen(readOpen())
    window.addEventListener('hashchange', follow)
    return () => window.removeEventListener('hashchange', follow)
  }, [])
  const go = (id: string | null) => {
    setOpen(id)
    writeOpen(id)
    window.scrollTo({ top: 0 })
  }
  return (
    <PlayerProvider>
      {open ? (
        <Episode
          s={s}
          id={open === 'new' ? null : open}
          topic={seed?.text ?? ''}
          onBack={() => go(null)}
          onOpen={(id) => go(id)}
        />
      ) : (
        <Shelf onOpen={go} />
      )}
    </PlayerProvider>
  )
}

function Shelf({ onOpen }: { onOpen: (id: string) => void }) {
  const formats = useSeriesFormats()
  const episodes = useEpisodes()
  const [watching, setWatching] = useState<FormatOut | null>(null)
  const mine = episodes.data ?? []

  return (
    <div className="sr">
      <div className="sr-head">
        <span className="sr-eyebrow">Series</span>
        <h1>Set up a show once. Post an episode every week.</h1>
        <p>
          Pick a format. Lumina keeps its look, its voice and its rules the same in every episode,
          so all you bring is the topic — and you check the facts and the script before anything is
          made.
        </p>
      </div>

      {mine.length ? (
        <section className="sr-sec" aria-label="Your episodes">
          <div className="sr-sub">
            <h2>Your episodes</h2>
            <span>{mine.length}</span>
          </div>
          <div className="sr-rows">
            {mine.map((e) => (
              <button key={e.id} type="button" className="sr-row" onClick={() => onOpen(e.id)}>
                <span className="sr-th">
                  {e.video_asset_id ? (
                    <Still src={assetUrl(e.video_asset_id)} at={2} />
                  ) : (
                    <img src={`/series/${PILOT[e.format] ?? 'survive'}.webp`} alt="" />
                  )}
                </span>
                <span className="sr-t">
                  <b>{e.title || e.topic}</b>
                  <small>
                    {WORKING.has(e.state) ? <i className="sr-dot" aria-hidden="true" /> : null}
                    {stateLine(e)} · {ago(e.updated_at)}
                  </small>
                </span>
                <span className="sr-tag">Could You Survive?</span>
              </button>
            ))}
          </div>
        </section>
      ) : null}

      <section className="sr-sec" aria-label="Formats">
        <div className="sr-sub">
          <h2>Formats</h2>
          <span>{formats.data?.length ?? ''}</span>
        </div>
        <div className="sr-grid">
          {formats.isLoading
            ? [0, 1, 2, 3].map((i) => <Skeleton key={i} className="sr-skel" />)
            : (formats.data ?? []).map((f) => (
                <Format
                  key={f.id}
                  f={f}
                  onStart={() => onOpen('new')}
                  onWatch={() => setWatching(f)}
                />
              ))}
        </div>
        <p className="sr-note">
          Every pilot here was made with Lumina. More formats arrive as each one is ready.
        </p>
      </section>

      {watching ? <Pilot f={watching} onClose={() => setWatching(null)} /> : null}
    </div>
  )
}

/** A format, shown by its pilot playing silently while it is on screen. */
function Format({
  f,
  onStart,
  onWatch,
}: {
  f: FormatOut
  onStart: () => void
  onWatch: () => void
}) {
  const video = useRef<HTMLVideoElement>(null)
  const pilot = PILOT[f.id] ?? 'survive'
  useEffect(() => {
    const v = video.current
    if (!v) return
    const seen = new IntersectionObserver(([e]) => {
      if (e?.isIntersecting) void v.play().catch(() => {})
      else v.pause()
    })
    seen.observe(v)
    return () => seen.disconnect()
  }, [])
  return (
    <article className="sr-card" data-ready={f.ready || undefined}>
      <button
        type="button"
        className="sr-pic"
        onClick={onWatch}
        aria-label={`Watch the ${f.name} pilot`}
      >
        <video
          ref={video}
          src={`/series/${pilot}.mp4`}
          poster={`/series/${pilot}.webp`}
          muted
          loop
          playsInline
          preload="metadata"
          aria-hidden="true"
        />
        <span className="sr-badge">{f.ready ? 'Made with Lumina' : 'Pilot'}</span>
        <span className="sr-watch" aria-hidden="true">
          <svg viewBox="0 0 24 24" fill="currentColor">
            <path d="M8 5.5v13l11-6.5z" />
          </svg>
        </span>
      </button>
      <div className="sr-ct">
        <b>{f.name}</b>
        <small>{f.line}</small>
        <span className="sr-look">{f.look}</span>
      </div>
      <div className="sr-acts">
        {f.ready ? (
          <button type="button" className="ui-go" onClick={onStart}>
            New episode
          </button>
        ) : (
          <span className="ui-soon">Soon</span>
        )}
      </div>
    </article>
  )
}

/** The pilot with its sound, over the page. */
function Pilot({ f, onClose }: { f: FormatOut; onClose: () => void }) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose])
  return (
    <div className="sr-lb" role="dialog" aria-label={`${f.name} pilot`} onClick={onClose}>
      <div className="sr-lb-box" onClick={(e) => e.stopPropagation()}>
        <video src={`/series/${PILOT[f.id] ?? 'survive'}.mp4`} controls autoPlay playsInline />
        <div className="sr-lb-t">
          <b>{f.name}</b>
          <small>{f.look}</small>
        </div>
        <button type="button" className="ui-round sr-lb-x" aria-label="Close" onClick={onClose}>
          <IconClose />
        </button>
      </div>
    </div>
  )
}
