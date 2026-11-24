/**
 * Cloning the creator's own voice: two promises, a minute of reading aloud (or a recording
 * they already have), a listen back, and only then anything sent.
 *
 * The promises are not decoration: the voice is made at ElevenLabs, and the server refuses to
 * make one without both. Nothing leaves the browser before they are ticked.
 */
import { useCallback, useEffect, useRef, useState } from 'react'

import { messageOf } from '../../api/errors'
import { useMakeVoice, useUpload } from '../../api/queries'
import { fileFor, Recorder, TARGET_SECONDS } from '../../app/recorder'
import { formatLength } from '../../app/time'
import { Play, Wave } from './audio'

/** The shortest recording the server makes a voice from (`clone.MIN_SECONDS`). */
const MIN_SECONDS = 30

const PASSAGES: Record<'en' | 'my', string[]> = {
  en: [
    'I make short videos about the places I love.',
    'Street food at sunrise, tea shops at noon, and rivers at the end of the day.',
    'I want every video to sound like me — warm, a little curious, never rushed.',
    'When I am excited, my voice goes up. When I tell a story, I slow down.',
    'Thank you for listening. Now let’s make something worth watching.',
  ],
  my: [
    'ချစ်တဲ့ နေရာတွေအကြောင်း ဗီဒီယိုတိုလေးတွေ ရိုက်ပါတယ်။',
    'မနက်ခင်း လမ်းဘေးစာ၊ နေ့လယ် လက်ဖက်ရည်ဆိုင်၊ ညနေ မြစ်ကမ်းဘေး။',
    'ဗီဒီယိုတိုင်းမှာ ကိုယ့်အသံ အစစ်အတိုင်း ကြားရစေချင်တယ်။',
    'စိတ်လှုပ်ရှားရင် အသံမြင့်သွားတယ်၊ ပုံပြင်ပြောရင် ဖြည်းဖြည်းလေး ပြောတယ်။',
    'နားထောင်ပေးတဲ့အတွက် ကျေးဇူးတင်ပါတယ်။',
  ],
}

type Take = { file: File; url: string; seconds: number | null }

export function Clone({
  start,
  onDone,
  onCancel,
}: {
  /** How it was opened: to record, or to upload a file. */
  start: 'record' | 'upload'
  onDone: () => void
  onCancel: () => void
}) {
  const [own, setOwn] = useState(false)
  const [honest, setHonest] = useState(false)
  const [mode, setMode] = useState(start)
  const [take, setTake] = useState<Take | null>(null)
  const [name, setName] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const upload = useUpload()
  const make = useMakeVoice()
  const picker = useRef<HTMLInputElement>(null)
  const promised = own && honest
  const making = upload.isPending || make.isPending

  useEffect(() => () => (take ? URL.revokeObjectURL(take.url) : undefined), [take])

  const keep = useCallback(async (file: File, seconds: number | null) => {
    setProblem(null)
    setTake({ file, url: URL.createObjectURL(file), seconds: seconds ?? (await lengthOf(file)) })
  }, [])

  const send = async () => {
    if (!take || !promised) return
    setProblem(null)
    try {
      const asset = await upload.mutateAsync(take.file)
      await make.mutateAsync({
        asset_id: asset.asset_id,
        own,
        honest,
        ...(name.trim() ? { name: name.trim() } : {}),
      })
      onDone()
    } catch (err) {
      setProblem(messageOf(err, 'Your voice could not be made from that recording. Try again.'))
    }
  }

  const short = take?.seconds != null && take.seconds < MIN_SECONDS

  return (
    <div className="vx-clone">
      <div className="vx-clone-head">
        <div>
          <h3>Clone your voice</h3>
          <small>
            30 seconds to 3 minutes of you, reading aloud. Only you can use the voice it makes.
          </small>
        </div>
        <button type="button" className="ui-chip" onClick={onCancel}>
          Cancel
        </button>
      </div>

      <section className="vx-promise" aria-label="Your permission">
        <label>
          <input type="checkbox" checked={own} onChange={(e) => setOwn(e.target.checked)} />
          <span>This is my own voice, and I am the one recording it.</span>
        </label>
        <label>
          <input type="checkbox" checked={honest} onChange={(e) => setHonest(e.target.checked)} />
          <span>
            I will use it honestly: never to sound like someone else, never to mislead. I can delete
            it any time.
          </span>
        </label>
      </section>

      {take ? (
        <section className="vx-take">
          <div className="vx-take-row">
            <Play id="clone:take" src={take.url} label="your recording" size="md" />
            <span className="vx-ht">
              <b>Your recording</b>
              <small>
                {take.seconds != null ? formatLength(take.seconds * 1000) : 'Length unknown'}
                {short ? ` · at least ${MIN_SECONDS} seconds are needed` : ''}
              </small>
            </span>
            <Wave id="clone:take" src={take.url} height={36} />
          </div>
          <label className="vx-field">
            <small>Name it</small>
            <input
              value={name}
              maxLength={60}
              placeholder="My voice"
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <div className="vx-acts">
            <button
              type="button"
              className="ui-go"
              disabled={!promised || short || making}
              title={promised ? undefined : 'Tick both promises first'}
              onClick={() => void send()}
            >
              {upload.isPending
                ? 'Sending…'
                : make.isPending
                  ? 'Making your voice…'
                  : 'Make my voice'}
            </button>
            <button
              type="button"
              className="ui-chip"
              disabled={making}
              onClick={() => setTake(null)}
            >
              Start again
            </button>
          </div>
          {make.isPending ? (
            <p className="vx-note">Listening to how you sound. This takes about half a minute.</p>
          ) : null}
        </section>
      ) : mode === 'record' ? (
        <Reader
          locked={!promised}
          onTake={(f, seconds) => void keep(f, seconds)}
          onUpload={() => setMode('upload')}
        />
      ) : (
        <div className="vx-drop">
          <span className="vx-drop-ico" aria-hidden="true">
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="M12 16V4m-5 5 5-5 5 5M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" />
            </svg>
          </span>
          <span className="vx-ht">
            <b>A clean recording of you</b>
            <small>
              Audio or video, one voice, a quiet room. The first three minutes are used.
            </small>
          </span>
          <button
            type="button"
            className="ui-go"
            disabled={!promised}
            onClick={() => picker.current?.click()}
          >
            Choose a file
          </button>
          <button type="button" className="ui-chip" onClick={() => setMode('record')}>
            Record instead
          </button>
          <input
            ref={picker}
            type="file"
            accept="audio/*,video/*"
            hidden
            onChange={(e) => {
              const f = e.target.files?.[0]
              if (f) void keep(f, null)
              e.target.value = ''
            }}
          />
        </div>
      )}

      {problem ? (
        <p className="vx-problem" role="alert">
          {problem}
        </p>
      ) : null}
    </div>
  )
}

/** Reading the passages aloud: the line to read now, the time, and how loud the room is. */
function Reader({
  locked,
  onTake,
  onUpload,
}: {
  locked: boolean
  onTake: (file: File, seconds: number) => void
  onUpload: () => void
}) {
  const [lang, setLang] = useState<'en' | 'my'>('en')
  const [live, setLive] = useState(false)
  const [seconds, setSeconds] = useState(0)
  const [level, setLevel] = useState(0)
  const [blocked, setBlocked] = useState<string | null>(null)
  const recorder = useRef(new Recorder())

  useEffect(() => {
    const active = recorder.current
    return () => active.release()
  }, [])
  useEffect(() => {
    if (!live) return
    const tick = window.setInterval(() => setSeconds((n) => n + 1), 1000)
    return () => window.clearInterval(tick)
  }, [live])

  const stop = useCallback(async () => {
    setLive(false)
    onTake(fileFor(await recorder.current.stop()), seconds)
  }, [onTake, seconds])
  useEffect(() => {
    if (live && seconds >= TARGET_SECONDS) void stop()
  }, [live, seconds, stop])

  const begin = async () => {
    setBlocked(null)
    setSeconds(0)
    try {
      await recorder.current.start(setLevel)
      setLive(true)
    } catch (err) {
      const denied = (err as { name?: string })?.name === 'NotAllowedError'
      setBlocked(
        denied
          ? 'Your browser blocked the microphone. Allow it from the address bar, then try again.'
          : 'No microphone found. Plug one in, or upload a recording instead.',
      )
    }
  }

  if (!Recorder.supported()) {
    return (
      <p className="vx-note">
        This browser cannot record.{' '}
        <button type="button" className="vx-link" onClick={onUpload}>
          Upload a recording instead
        </button>
      </p>
    )
  }

  const lines = PASSAGES[lang]
  const per = TARGET_SECONDS / lines.length
  const at = Math.min(lines.length - 1, Math.floor(seconds / per))

  return (
    <section className="vx-reader">
      <div className="vx-reader-top">
        <span className="vx-seg" role="radiogroup" aria-label="Read in">
          {(['en', 'my'] as const).map((l) => (
            <button
              key={l}
              type="button"
              role="radio"
              aria-checked={lang === l}
              disabled={live}
              onClick={() => setLang(l)}
            >
              {l === 'en' ? 'English' : 'မြန်မာ'}
            </button>
          ))}
        </span>
        <span className="vx-clock">
          {formatLength(Math.min(seconds, TARGET_SECONDS) * 1000)} /{' '}
          {formatLength(TARGET_SECONDS * 1000)}
        </span>
      </div>
      <ol className="vx-lines" lang={lang}>
        {lines.map((line, k) => (
          <li key={k} data-at={live ? (k < at ? 'done' : k === at ? 'now' : 'next') : undefined}>
            {line}
          </li>
        ))}
      </ol>
      <div className="vx-meter" aria-hidden="true">
        <i style={{ transform: `scaleX(${live ? Math.min(1, level * 1.4) : 0})` }} />
      </div>
      <div className="vx-acts">
        {live ? (
          <button type="button" className="ui-go" onClick={() => void stop()}>
            {seconds < MIN_SECONDS
              ? `Keep reading · ${MIN_SECONDS - seconds} s`
              : 'Stop and listen back'}
          </button>
        ) : (
          <button
            type="button"
            className="ui-go"
            disabled={locked}
            title={locked ? 'Tick both promises first' : undefined}
            onClick={() => void begin()}
          >
            Start recording
          </button>
        )}
        {!live ? (
          <button type="button" className="ui-chip" onClick={onUpload}>
            Upload instead
          </button>
        ) : null}
      </div>
      {blocked ? (
        <p className="vx-problem" role="alert">
          {blocked}
        </p>
      ) : null}
    </section>
  )
}

/** A recording's length in seconds, read by the browser, or null if it cannot tell. */
function lengthOf(file: File): Promise<number | null> {
  return new Promise((resolve) => {
    const url = URL.createObjectURL(file)
    const el = document.createElement(file.type.startsWith('video/') ? 'video' : 'audio')
    const done = (v: number | null) => {
      URL.revokeObjectURL(url)
      resolve(v)
    }
    el.preload = 'metadata'
    el.onloadedmetadata = () => done(Number.isFinite(el.duration) ? Math.round(el.duration) : null)
    el.onerror = () => done(null)
    el.src = url
  })
}
