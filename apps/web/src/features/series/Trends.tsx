/**
 * Create → Trends: this week's trends, one photo each, five seconds back (`lumina.api.routers.trends`).
 *
 * Each trend is shown by a clip Lumina made of it, playing only while it is on screen so the page
 * stays light. Pick one, add a photo — and, for "Copy a trend", the trend video to copy — and
 * the clip is made while the page waits, then shown here to watch and download. A trend that
 * changes how someone looks keeps their face: it ends on a picture drawn from their own photo.
 */
import { useEffect, useRef, useState } from 'react'

import type { TrendOut } from '@lumina/client'

import { assetUrl, downloadUrl } from '../../api/client'
import { messageOf, shortfallOf } from '../../api/errors'
import { useMakeTrend, useOneClip, useTrends, useUpload } from '../../api/queries'
import { IconBack } from '../../ui/icons'

/** What each trend is, in a line, by its id. */
const LINE: Record<string, string> = {
  wings: 'A plain photo, then glammed up as butterfly wings unfold.',
  moves: 'Bring the trend video you want: your photo does exactly what it does.',
}
/** Who the photo should show. */
const PHOTO: Record<string, string> = {
  wings: 'A photo of you, standing, from the knees up or more',
  moves: 'A photo of you, standing, as much of you as the video shows',
}

export function Trends({ onBack }: { onBack: () => void }) {
  const trends = useTrends()
  const [picked, setPicked] = useState<string | null>(null)
  const t = trends.data?.find((x) => x.id === picked) ?? null
  return (
    <div className="sr tr">
      <button type="button" className="sr-back" onClick={onBack}>
        <IconBack />
        Create
      </button>
      <span className="sr-eyebrow">Trends</span>
      <h1 className="sr-h1">Your photo, in this week’s trends</h1>
      <p className="sr-lede">
        Pick a trend and add one photo. Five seconds back, ready to post with the trending sound.
        New trends arrive as they rise.
      </p>
      {trends.isError ? <p className="tk-problem">{messageOf(trends.error)}</p> : null}
      <div className="tr-grid">
        {(trends.data ?? []).map((x) => (
          <TrendCard key={x.id} t={x} on={picked === x.id} onPick={() => setPicked(x.id)} />
        ))}
      </div>
      {t ? <Make key={t.id} t={t} /> : null}
    </div>
  )
}

function TrendCard({ t, on, onPick }: { t: TrendOut; on: boolean; onPick: () => void }) {
  const video = useRef<HTMLVideoElement>(null)
  //: Plays only while it can be seen: three clips playing off screen is weight for nothing.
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
    <button type="button" className="tr-card" aria-pressed={on} onClick={onPick}>
      {t.video ? (
        //: Any trend the creator brings: there is no clip of ours to show, so the card says
        //: what goes in — their trend video and their photo.
        <span className="tr-copy" aria-hidden="true">
          <i>
            <svg viewBox="0 0 24 24" width="30" height="30">
              <rect x="3" y="5" width="13" height="14" rx="2.5" />
              <path d="M16 10l5-3v10l-5-3" />
            </svg>
          </i>
          <b>+</b>
          <i>
            <svg viewBox="0 0 24 24" width="30" height="30">
              <circle cx="12" cy="8" r="3.5" />
              <path d="M5 20c.8-3.6 3.6-5.5 7-5.5s6.2 1.9 7 5.5" />
            </svg>
          </i>
          <small>The trend video · your photo</small>
        </span>
      ) : (
        <video
          ref={video}
          src={`/trends/${t.id}.mp4`}
          poster={`/trends/${t.id}.webp`}
          muted
          loop
          playsInline
          preload="none"
          aria-hidden="true"
        />
      )}
      <span>
        <b>{t.name}</b>
        <small>{LINE[t.id] ?? ''}</small>
        <em>{t.video ? `Up to ${t.price} credits` : `${t.price} credits`}</em>
      </span>
    </button>
  )
}

function Make({ t }: { t: TrendOut }) {
  const upload = useUpload()
  const make = useMakeTrend()
  const [photo, setPhoto] = useState<{ id: string; url: string } | null>(null)
  //: "Copy a trend": the trend video whose moves the photo copies.
  const [moves, setMoves] = useState<{ id: string; url: string; name: string } | null>(null)
  const [words, setWords] = useState('')
  const [consent, setConsent] = useState(false)
  const [project, setProject] = useState<string | null>(null)
  const clip = useOneClip(project)
  const here = useRef<HTMLElement>(null)
  //: Opened below the cards, out of sight on most screens: brought into view once picked.
  useEffect(() => {
    here.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }, [])
  const scene = clip.data?.scenes?.[0]
  const done = scene?.final_asset_id ?? null
  const failed = scene?.state === 'failed'
  const pick = (file: File | undefined) => {
    if (!file) return
    const url = URL.createObjectURL(file)
    upload.mutate(file, {
      onSuccess: (up) => setPhoto({ id: (up as { asset_id: string }).asset_id, url }),
    })
  }
  const pickVideo = (file: File | undefined) => {
    if (!file) return
    const url = URL.createObjectURL(file)
    upload.mutate(file, {
      onSuccess: (up) =>
        setMoves({ id: (up as { asset_id: string }).asset_id, url, name: file.name }),
    })
  }
  const missing =
    t.video && !moves
      ? 'Add the trend video'
      : !photo
        ? 'Add a photo'
        : !consent
          ? 'Confirm the photo is yours to use'
          : null
  const go = () =>
    photo &&
    make.mutate(
      {
        id: t.id,
        body: {
          picture_asset_id: photo.id,
          video_asset_id: moves?.id ?? null,
          consent,
          words: words.trim(),
        },
      },
      { onSuccess: (made) => setProject(String(made.project_id)) },
    )
  const short = shortfallOf(make.error)
  if (project)
    return (
      <section ref={here} className="tr-make" aria-live="polite">
        <h2>{t.name}</h2>
        {done ? (
          <div className="tr-done">
            <video src={assetUrl(done)} controls autoPlay loop playsInline />
            <div className="sr-acts">
              <a className="ui-go" href={downloadUrl(done, `${t.name}.mp4`)}>
                Download
              </a>
              <button
                type="button"
                className="ui-chip"
                onClick={() => {
                  setProject(null)
                  setPhoto(null)
                  setMoves(null)
                  setConsent(false)
                }}
              >
                Make another
              </button>
            </div>
          </div>
        ) : failed ? (
          <p className="tk-problem">
            {scene?.error || 'It could not be made this time. Your credits are back.'}
          </p>
        ) : (
          <p className="tr-wait">
            <i aria-hidden="true" />
            Making it, about a minute. You can leave this page; it waits in Projects.
          </p>
        )}
      </section>
    )
  return (
    <section ref={here} className="tr-make">
      <h2>{t.name}</h2>
      <div className="tr-form" data-video={t.video || undefined}>
        {t.video ? (
          <label className="tr-photo" data-has={moves ? true : undefined}>
            {moves ? <video src={moves.url} muted loop autoPlay playsInline /> : <b>+</b>}
            <span>
              {moves
                ? 'Change the video'
                : 'The trend video you want to copy, up to 10 seconds, one person in it'}
            </span>
            <input
              type="file"
              accept="video/*"
              onChange={(ev) => pickVideo(ev.target.files?.[0])}
              aria-label="Trend video"
            />
          </label>
        ) : null}
        <label className="tr-photo" data-has={photo ? true : undefined}>
          {photo ? <img src={photo.url} alt="" /> : <b>+</b>}
          <span>{upload.isPending ? 'Uploading…' : photo ? 'Change the photo' : PHOTO[t.id]}</span>
          <input
            type="file"
            accept="image/*"
            onChange={(ev) => pick(ev.target.files?.[0])}
            aria-label="Photo"
          />
        </label>
        <div className="tr-fields">
          {t.asks ? (
            <label className="sr-field">
              <input
                value={words}
                maxLength={200}
                placeholder={`Change into… e.g. ${t.asks}`}
                aria-label="What to change into"
                onChange={(ev) => setWords(ev.target.value)}
              />
            </label>
          ) : null}
          <label className="tr-consent">
            <input
              type="checkbox"
              checked={consent}
              onChange={(ev) => setConsent(ev.target.checked)}
            />
            This photo is of me or my pet, or I have permission to use it.
          </label>
          {upload.error ? <p className="tk-problem">{messageOf(upload.error)}</p> : null}
          {make.error ? (
            <p className="tk-problem" role="alert">
              {short
                ? `This needs ${short.needed} credits and you have ${short.available}.`
                : messageOf(make.error)}
            </p>
          ) : null}
          <small className="sr-cost">
            {missing ??
              (t.video
                ? `Up to ${t.price} credits · as long as your video, up to 10 seconds`
                : `${t.price} credits for five seconds`)}
          </small>
          <button
            type="button"
            className="ui-go"
            disabled={Boolean(missing) || make.isPending}
            onClick={go}
          >
            {make.isPending ? 'Starting…' : 'Make it'}
          </button>
        </div>
      </div>
    </section>
  )
}
