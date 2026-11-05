/**
 * Make one like this (`research/ui/app` #like): the creator brings a video they love, and Lumina
 * reads it as a recipe — the kind of story it tells, its beats and pace, how it is told, the roles
 * in it — never its content.
 *
 * This page sends the video up and follows it while it is read (about a minute). The recipe and
 * the cast are set on the next page (`LikeSetup`).
 */
import { useEffect, useRef, useState, type DragEvent } from 'react'

import { assetUrl } from '../../api/client'
import { messageOf, shortfallOf } from '../../api/errors'
import { useNewSample, useSample, useSeriesPrices } from '../../api/queries'
import { IconBack, IconUpload } from '../../ui/icons'

const FEED: [string, string][] = [
  ['Hearing the narration', 'Who speaks, and what they say'],
  ['Finding the shots', 'Where each one starts, how long they last'],
  ['Reading the pictures', 'The look, the cast, the motion, the words on screen'],
  ['Writing the recipe', 'What it is, its beats, and what not to copy'],
]

export function Like({
  sample,
  file,
  onBack,
  onStudied,
  onRead,
}: {
  /** The sample being read, once it has been sent. */
  sample: string | null
  /** A video dropped on Home, sent as soon as the page opens. */
  file?: File | null
  onBack: () => void
  /** Sent: its id, to follow it in the address. */
  onStudied: (id: string) => void
  /** Read: on to its recipe. */
  onRead: (id: string) => void
}) {
  const prices = useSeriesPrices()
  const send = useNewSample()
  const read = useSample(sample)
  const [over, setOver] = useState(false)
  const picker = useRef<HTMLInputElement>(null)
  const x = read.data
  const pick = (file: File | undefined) => {
    if (!file || send.isPending) return
    const video = asVideo(file)
    if (!video) return
    send.mutate(video, { onSuccess: (made) => onStudied(made.id) })
  }
  //: Dropped on Home: sent at once, once.
  const sent = useRef(false)
  useEffect(() => {
    if (file && !sample && !sent.current) {
      sent.current = true
      pick(file)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [file, sample])
  const drop = (e: DragEvent) => {
    e.preventDefault()
    setOver(false)
    pick(e.dataTransfer.files[0])
  }
  const short = shortfallOf(send.error)
  return (
    <div className="sr lk">
      <button type="button" className="sr-back" onClick={onBack}>
        <IconBack />
        Series
      </button>
      <span className="sr-eyebrow">Make one like this</span>
      <h1 className="sr-h1">Bring a video you love. Get your own series like it.</h1>
      <p className="sr-lede">
        Lumina watches it and writes down how it’s made: the kind of story, the pace, the look. Then
        it makes new episodes that way, with your topic and your characters.
      </p>

      <div className="lk-up">
        {!sample ? (
          <label
            className="lk-drop lk-empty"
            data-over={over || undefined}
            onDragOver={(e) => {
              e.preventDefault()
              setOver(true)
            }}
            onDragLeave={() => setOver(false)}
            onDrop={drop}
          >
            <input
              ref={picker}
              type="file"
              accept="video/*"
              hidden
              onChange={(e) => pick(e.target.files?.[0])}
            />
            <span className="lk-up-ico" aria-hidden="true">
              <IconUpload />
            </span>
            <b>{send.isPending ? 'Sending it…' : 'Drop a video here'}</b>
            <small>
              Or choose one · a short video, up to 6 minutes
              {prices.data ? ` · reading it is ${prices.data.study} credits` : ''}
            </small>
            {send.error ? (
              <p className="tk-problem" role="alert">
                {short
                  ? `This needs ${short.needed} credits and you have ${short.available}.`
                  : messageOf(send.error)}
              </p>
            ) : null}
          </label>
        ) : (
          <div className="lk-drop">
            <div className="lk-file">
              {x?.video_asset_id ? (
                <video
                  src={assetUrl(x.video_asset_id)}
                  muted
                  loop
                  playsInline
                  autoPlay
                  aria-hidden="true"
                />
              ) : (
                <span className="lk-file-wait" />
              )}
              <div className="lk-fmeta">
                <b>{x?.name || 'Your video'}</b>
              </div>
            </div>
            <Watching state={x?.state ?? 'studying'} since={x?.created_at} />
            {x?.state === 'failed' ? (
              <div className="lk-acts">
                <p className="tk-problem" role="alert">
                  {x.problem ?? 'It could not be read.'} Nothing was charged for it.
                </p>
                <button type="button" className="ui-chip" onClick={onBack}>
                  Try another video
                </button>
              </div>
            ) : (
              <div className="lk-acts">
                <button
                  type="button"
                  className="ui-go"
                  disabled={x?.state !== 'ready'}
                  onClick={() => sample && onRead(sample)}
                >
                  See the recipe
                </button>
                <small>{x?.state === 'ready' ? 'The recipe is ready' : 'About a minute'}</small>
              </div>
            )}
          </div>
        )}
        <aside className="lk-side">
          <div className="lk-box">
            <span className="lk-l">What Lumina takes from it</span>
            <ul className="lk-takes">
              <li>
                <b>The kind of story</b>
                <small>and its beats, in order</small>
              </li>
              <li>
                <b>The pace</b>
                <small>how often it cuts, how long it runs</small>
              </li>
              <li>
                <b>How it’s told</b>
                <small>narrator, tone, subtitles</small>
              </li>
              <li>
                <b>Who’s in it</b>
                <small>the roles, not the characters</small>
              </li>
              <li>
                <b>The look</b>
                <small>or one you choose</small>
              </li>
            </ul>
          </div>
          <div className="lk-box lk-never">
            <span className="lk-l">What it never takes</span>
            <p>
              Its characters, its words, its pictures or its channel. You get the recipe, never the
              video.
            </p>
          </div>
        </aside>
      </div>
    </div>
  )
}

/** The four things Lumina does while it reads a video, ticking off as the time it usually takes passes. */
function Watching({ state, since }: { state: string; since?: string }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (state !== 'studying') return
    const t = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(t)
  }, [state])
  const elapsed = since ? Math.max(0, (now - Date.parse(since)) / 1000) : 0
  //: Where each part usually ends, in seconds; the last waits for the answer.
  const ends = [12, 22, 35, Infinity]
  const done = state === 'ready'
  return (
    <div className="lk-watch">
      <span className="lk-l">
        {done ? 'The recipe is ready' : state === 'failed' ? 'Stopped' : 'Watching it…'}
      </span>
      <div className="lk-prog">
        <i style={{ width: done ? '100%' : `${Math.min(92, (elapsed / 60) * 100)}%` }} />
      </div>
      <ol className="lk-feed">
        {FEED.map(([b, s], k) => {
          const at =
            done || elapsed > ends[k]! ? 'ok' : k === 0 || elapsed > ends[k - 1]! ? 'now' : 'wait'
          return (
            <li key={b} data-s={state === 'failed' && at !== 'ok' ? 'wait' : at}>
              <span className="lk-mark" />
              <span>
                <b>{b}</b>
                <small>{s}</small>
              </span>
            </li>
          )
        })}
      </ol>
    </div>
  )
}

/** The file as a video, or null when it is not one. A .mov often arrives with no type at all
 *  (and the server takes a file by its type), so the name decides when the type does not. */
const KINDS: Record<string, string> = {
  mov: 'video/quicktime',
  mp4: 'video/mp4',
  m4v: 'video/mp4',
  webm: 'video/webm',
  mkv: 'video/x-matroska',
}
function asVideo(file: File): File | null {
  if (file.type.startsWith('video/')) return file
  const type = KINDS[file.name.split('.').pop()?.toLowerCase() ?? '']
  return type ? new File([file], file.name, { type }) : null
}
