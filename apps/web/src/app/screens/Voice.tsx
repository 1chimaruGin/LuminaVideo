/**
 * Your voice — made once, then every video can speak in it.
 *
 * Three steps, as the redesign settled them:
 *
 *   1. Before you start — record now or use a recording you have, and two promises: that it is
 *      your own voice, and that it will be used honestly. Nothing is sent before both are ticked.
 *   2. Record — a minute, reading five short lines that light up as they are said, with the
 *      voice drawn as sound, measured from the microphone, never decoration. Stopping keeps the
 *      recording here to listen back to; only "Make my voice" sends it.
 *   3. Check it — your recording beside Lumina speaking as you, the same voice in another
 *      language, its name, and a delete that deletes it at the engine too.
 *
 * The voice is a Premium voice in every way that matters (`eleven:<id>`): chosen in any
 * video's Voice panel, priced per minute like the others.
 */
import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

import { assetUrl, tryMyVoice } from '../../api/client'
import { messageOf } from '../../api/errors'
import {
  useChannel,
  useDeleteVoice,
  useLanguages,
  useMakeVoice,
  useMyVoice,
  useRenameVoice,
  useUpload,
} from '../../api/queries'
import { Recorder, TARGET_SECONDS, fileFor } from '../recorder'
import type { Studio } from '../live'
import { View, useTopbarSlot } from '../Shell'
import { IconMic } from '../icons'

type Step = 'start' | 'record' | 'making' | 'check'

/** The voice engine refuses anything shorter (`clone.MIN_SECONDS`), so the button says so first. */
const MIN_SECONDS = 20
/** Tries of the made voice a day (`voice.TRIES_PER_DAY`): each is real speech on the paid engine. */
const TRIES_PER_DAY = 20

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

export function Voice({ s }: { s: Studio }) {
  const mine = useMyVoice()
  const [step, setStep] = useState<Step | null>(null)
  const [own, setOwn] = useState(false)
  const [honest, setHonest] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const upload = useUpload()
  const make = useMakeVoice()
  const file = useRef<HTMLInputElement>(null)

  const current: Step = step ?? (mine.data ? 'check' : 'start')

  /** Upload the recording, then make the voice from it. */
  const makeFrom = useCallback(
    async (f: File) => {
      setProblem(null)
      setStep('making')
      try {
        const asset = await upload.mutateAsync(f)
        await make.mutateAsync({ asset_id: asset.asset_id, own, honest })
        setStep('check')
      } catch (err) {
        setProblem(messageOf(err, 'Your voice could not be made from that recording. Try again.'))
        setStep('start')
      }
    },
    [upload, make, own, honest],
  )

  if (mine.isLoading) {
    return (
      <View center mid>
        <div className="vo-wait">
          <span className="spinner" aria-hidden="true" />
        </div>
      </View>
    )
  }

  const pickFile = () => file.current?.click()

  return (
    <View center={current === 'record' || current === 'making'} wide>
      <Steps current={current} />
      <input
        ref={file}
        type="file"
        accept="audio/*,video/*"
        hidden
        onChange={(e) => {
          const f = e.target.files?.[0]
          if (f) void makeFrom(f)
          e.target.value = ''
        }}
      />

      {current === 'start' ? (
        <Start
          own={own}
          honest={honest}
          onOwn={setOwn}
          onHonest={setHonest}
          problem={problem}
          remade={Boolean(mine.data)}
          onRecord={() => {
            setProblem(null)
            setStep('record')
          }}
          onFile={pickFile}
          onKeep={() => setStep('check')}
        />
      ) : current === 'record' ? (
        <Record onMake={(f) => void makeFrom(f)} onFile={pickFile} onReady={() => s.go('voices')} />
      ) : current === 'making' ? (
        <div className="card vo-making">
          <span className="spinner" aria-hidden="true" />
          <h1 className="vo-h2">Making your voice</h1>
          <p className="vo-small">Listening to how you sound. This takes about half a minute.</p>
        </div>
      ) : mine.data ? (
        <Check
          s={s}
          name={mine.data.name}
          perMinute={mine.data.per_minute}
          seconds={mine.data.seconds}
          made={mine.data.created_at}
          onRemake={() => {
            setOwn(false)
            setHonest(false)
            setStep('start')
          }}
        />
      ) : null}
    </View>
  )
}

/**
 * Where the voice is up to, in the header's middle as the boards draw it.
 *
 * The header lends its middle to the screen below (`useTopbarSlot`); until it has mounted the
 * strip sits at the top of the page instead. A phone has no room for it there, so it counts
 * the step in a line of its own.
 */
function Steps({ current }: { current: Step }) {
  const slot = useTopbarSlot()
  const order = ['start', 'record', 'making', 'check'].indexOf(current)
  const now = current === 'making' ? 2 : ['start', 'record', 'check'].indexOf(current)
  const strip = (
    <ol className="vo-steps" aria-label="Steps">
      {(['start', 'record', 'check'] as const).map((id, i) => {
        const at = ['start', 'record', 'making', 'check'].indexOf(id)
        const state = i === now ? 'now' : at < order ? 'done' : undefined
        return (
          <li key={id} data-state={state} aria-current={state === 'now' ? 'step' : undefined}>
            <b>{state === 'done' ? '✓' : i + 1}</b>
            {id === 'start' ? 'Before you start' : id === 'record' ? 'Record' : 'Check it'}
          </li>
        )
      })}
    </ol>
  )
  return (
    <>
      {slot ? createPortal(strip, slot) : strip}
      <p className="vo-phonestep">Step {now + 1} of 3</p>
    </>
  )
}

/* ---------------------------------------------------------------- 1. before you start */

function Start({
  own,
  honest,
  onOwn,
  onHonest,
  problem,
  remade,
  onRecord,
  onFile,
  onKeep,
}: {
  own: boolean
  honest: boolean
  onOwn: (v: boolean) => void
  onHonest: (v: boolean) => void
  problem: string | null
  remade: boolean
  onRecord: () => void
  onFile: () => void
  onKeep: () => void
}) {
  const [way, setWay] = useState<'record' | 'upload'>('record')
  const ok = own && honest
  return (
    <div className="vo-start">
      <section className="vo-pitch">
        <div className="vo-pitch-head">
          <span className="vo-kicker">Your voice</span>
          <h1 className="big vo-title">
            Every video, in your own voice.
            <span className="vo-desk">
              <br />
              Even in languages you don’t speak.
            </span>
          </h1>
          <p className="vo-body vo-desk">
            Give Lumina about a minute of you talking. It learns how you sound, then reads your
            scripts, dubs and recaps the way you would.
          </p>
          <p className="vo-body vo-phone">
            About a minute of you talking. Then Lumina can read, dub and recap in your voice — in
            Burmese, English and more.
          </p>
        </div>
        <div className="vo-ways" role="radiogroup" aria-label="How">
          <button
            type="button"
            role="radio"
            aria-checked={way === 'record'}
            className="vo-way"
            onClick={() => setWay('record')}
          >
            <span className="vo-way-ic" aria-hidden="true">
              <i />
            </span>
            <span className="vo-way-t">
              <b>Record it now</b>
              <small>Read a short passage on screen, in the browser</small>
            </span>
            <em>About 1 minute</em>
          </button>
          <button
            type="button"
            role="radio"
            aria-checked={way === 'upload'}
            className="vo-way"
            onClick={() => setWay('upload')}
          >
            <span className="vo-way-ic" aria-hidden="true">
              ↑
            </span>
            <span className="vo-way-t">
              <b>Use a recording you have</b>
              <small>A voice note or a clip of you talking · MP3, WAV, M4A or a video</small>
            </span>
            <em>1 to 3 minutes</em>
          </button>
        </div>
        <div className="vo-tips">
          <span>
            <b>A quiet room</b>No music, fan or TV behind you
          </span>
          <span>
            <b>Your normal voice</b>Talk the way you do in your videos
          </span>
          <span>
            <b>Only you talking</b>One speaker, the whole time
          </span>
        </div>
      </section>

      <section className="card vo-consent" aria-label="Your permission">
        <div className="vo-consent-head">
          <h2 className="vo-h2">Before you start</h2>
          <p className="vo-small">A copy of a voice is powerful. These keep it yours.</p>
        </div>
        <div className="vo-ticks">
          <label className="vo-tick">
            <input type="checkbox" checked={own} onChange={(e) => onOwn(e.target.checked)} />
            <span>This is my own voice, and I am the one recording it.</span>
          </label>
          <label className="vo-tick">
            <input type="checkbox" checked={honest} onChange={(e) => onHonest(e.target.checked)} />
            <span>
              I won’t use it to pretend to be someone else
              <span className="vo-desk">, or to say things I wouldn’t say</span>.
            </span>
          </label>
        </div>
        <hr className="vo-rule" />
        <ul className="vo-promises">
          <li>Only your account can use it.</li>
          <li>Delete it any time from your identity kit.</li>
          <li className="vo-desk">Videos made with it are labelled as AI voice.</li>
          <li className="vo-phone">Free to make · 20 credits a minute to use</li>
        </ul>
        <hr className="vo-rule" />
        <div className="vo-price">
          <span>Making your voice</span>
          <b className="good">Free</b>
        </div>
        <div className="vo-price">
          <span>Using it</span>
          <b>20 credits a minute</b>
        </div>
        <small className="vo-label vo-desk">
          Priced like Premium voices — it runs on the same engine.
        </small>
        {problem ? (
          <p className="fineprint" data-bad role="alert">
            {problem}
          </p>
        ) : null}
        <button
          type="button"
          className="btn primary block vo-go"
          disabled={!ok}
          onClick={() => (way === 'record' ? onRecord() : onFile())}
        >
          {!ok
            ? 'Tick both to continue'
            : way === 'record'
              ? 'Start recording'
              : 'Choose the recording'}
        </button>
        {/* A phone has no room for the two ways, so the second is a quiet button under the first. */}
        <button
          type="button"
          className="btn quiet block sm vo-phone"
          disabled={!ok}
          onClick={onFile}
        >
          Use a recording I have
        </button>
        {remade ? (
          <button type="button" className="btn quiet block sm" onClick={onKeep}>
            Keep my current voice
          </button>
        ) : null}
      </section>
    </div>
  )
}

/* ---------------------------------------------------------------- 2. record */

function Record({
  onMake,
  onFile,
  onReady,
}: {
  onMake: (f: File) => void
  onFile: () => void
  onReady: () => void
}) {
  const [lang, setLang] = useState<'en' | 'my'>('en')
  const [live, setLive] = useState(false)
  const [seconds, setSeconds] = useState(0)
  const [level, setLevel] = useState(0)
  const [blocked, setBlocked] = useState<string | null>(null)
  const [take, setTake] = useState<{ file: File; url: string } | null>(null)
  const [hearing, setHearing] = useState(false)
  const recorder = useRef(new Recorder())
  const back = useRef<HTMLAudioElement | null>(null)
  const supported = Recorder.supported()
  const phase = useRef(0)
  phase.current += 0.18

  useEffect(() => {
    const active = recorder.current
    return () => {
      active.release()
      back.current?.pause()
    }
  }, [])
  useEffect(() => () => (take ? URL.revokeObjectURL(take.url) : undefined), [take])
  useEffect(() => {
    if (!live) return
    const tick = window.setInterval(() => setSeconds((n) => n + 1), 1000)
    return () => window.clearInterval(tick)
  }, [live])

  /** Stop and keep the take here, to listen back to before anything is sent. */
  const stop = useCallback(async () => {
    setLive(false)
    const f = fileFor(await recorder.current.stop())
    setTake({ file: f, url: URL.createObjectURL(f) })
  }, [])
  useEffect(() => {
    if (live && seconds >= TARGET_SECONDS) void stop()
  }, [live, seconds, stop])

  const start = async () => {
    back.current?.pause()
    setHearing(false)
    setTake(null)
    setBlocked(null)
    setSeconds(0)
    try {
      await recorder.current.start(setLevel)
      setLive(true)
    } catch (err) {
      const denied = (err as { name?: string })?.name === 'NotAllowedError'
      setBlocked(
        denied
          ? 'Your browser blocked it. Click the lock or camera icon in the address bar, allow the microphone, then try again.'
          : 'No microphone found. Plug one in, or upload a recording instead.',
      )
    }
  }
  const again = () => {
    back.current?.pause()
    setHearing(false)
    setTake(null)
    setSeconds(0)
  }
  const listen = () => {
    if (!take) return
    if (hearing) {
      back.current?.pause()
      setHearing(false)
      return
    }
    const el = new Audio(take.url)
    back.current = el
    el.onended = () => setHearing(false)
    setHearing(true)
    void el.play().catch(() => setHearing(false))
  }

  const done = Boolean(take)
  const lines = PASSAGES[lang]
  const per = TARGET_SECONDS / lines.length
  const at = done ? lines.length : Math.min(lines.length - 1, Math.floor(seconds / per))
  const within = live ? (seconds - at * per) / per : 0
  const quietRoom = !live || level < 0.85
  const shown = done ? [lines.length - 2, lines.length - 1] : [at - 1, at, at + 1]

  const wave = useMemo(
    () => ribbon(live ? 0.25 + level * 0.9 : done ? 0.5 : 0.12, phase.current),
    [live, level, done],
  )

  return (
    <div className="vo-recwrap">
      <div className="vo-checks">
        <span className="vo-chk" data-warn={blocked || !supported ? true : undefined}>
          <b>{blocked || !supported ? '!' : '✓'}</b>
          {blocked
            ? 'Microphone blocked'
            : supported
              ? 'Microphone ready'
              : 'This browser cannot record'}
        </span>
        <span className="vo-chk" data-warn={!quietRoom || undefined}>
          <b>{quietRoom ? '✓' : '!'}</b>
          {quietRoom ? 'Quiet room' : 'Very loud — move back a little'}
        </span>
        <span className="vo-seg" role="radiogroup" aria-label="Read in">
          {(['en', 'my'] as const).map((l) => (
            <button
              key={l}
              type="button"
              role="radio"
              aria-checked={lang === l}
              disabled={live}
              onClick={() => setLang(l)}
            >
              {l === 'en' ? 'English' : 'Burmese'}
            </button>
          ))}
        </span>
      </div>

      <section className="card vo-rec" aria-label="Read this out loud">
        {blocked ? (
          <div className="vo-blocked">
            <span className="vo-blocked-ic" aria-hidden="true">
              <IconMic size={24} />
            </span>
            <h1 className="vo-h2">Lumina can’t hear your microphone</h1>
            <p className="vo-small">{blocked}</p>
            <div className="vo-row">
              <button type="button" className="btn primary sm" onClick={() => void start()}>
                Try again
              </button>
              <button type="button" className="btn sm" onClick={onFile}>
                Upload a recording instead
              </button>
            </div>
          </div>
        ) : (
          <>
            <span className="vo-eyebrow">
              {done
                ? 'That’s everything'
                : live
                  ? `Line ${at + 1} of ${lines.length}`
                  : `Read these ${lines.length} lines out loud`}
            </span>
            <div className="vo-prompt" lang={lang}>
              {shown
                .filter((i) => i >= 0 && i < lines.length)
                .map((i) => {
                  const words = lines[i]!.split(' ')
                  const now = i === at && !done
                  const said = now && live ? Math.round(words.length * within) : 0
                  return (
                    <p key={i} data-place={i < at ? 'past' : now ? 'now' : 'next'}>
                      <span className="vo-said">{words.slice(0, said).join(' ')}</span>
                      {said && said < words.length ? ' ' : ''}
                      {words.slice(said).join(' ')}
                    </p>
                  )
                })}
            </div>

            <svg
              className="vo-wave"
              viewBox="0 0 640 96"
              preserveAspectRatio="none"
              aria-hidden="true"
              data-quiet={!live && !done ? true : undefined}
            >
              <defs>
                <linearGradient id="vo-sound" x1="0" y1="0" x2="1" y2="0">
                  <stop offset="0" stopColor="#3ee6ff" />
                  <stop offset=".5" stopColor="#8b7bff" />
                  <stop offset="1" stopColor="#ff5fd2" />
                </linearGradient>
              </defs>
              <path className="w3" d={wave.far} />
              <path className="w2" d={wave.back} />
              <path className="w1" d={wave.front} />
              <path className="crest" d={wave.crest} />
            </svg>

            <div className="vo-recctl">
              <div className="vo-recbtn" data-live={live || undefined}>
                <span className="vo-ring" />
                <span className="vo-ring" />
                <span className="vo-ring" />
                <svg className="vo-prog" viewBox="0 0 120 120" aria-hidden="true">
                  <circle
                    cx="60"
                    cy="60"
                    r="56"
                    fill="none"
                    stroke="rgba(255,255,255,.1)"
                    strokeWidth="3"
                  />
                  <circle
                    cx="60"
                    cy="60"
                    r="56"
                    fill="none"
                    stroke="#f2b65a"
                    strokeWidth="3"
                    strokeLinecap="round"
                    strokeDasharray="351.9"
                    strokeDashoffset={(
                      351.9 *
                      (1 - Math.min(seconds, TARGET_SECONDS) / TARGET_SECONDS)
                    ).toFixed(1)}
                  />
                </svg>
                <button
                  type="button"
                  disabled={!supported}
                  aria-label={live ? 'Stop recording' : done ? 'Record again' : 'Start recording'}
                  onClick={() => (live ? void stop() : done ? again() : void start())}
                >
                  {live ? (
                    <span className="vo-stop" />
                  ) : done ? (
                    <svg width="28" height="28" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                      <path
                        d="M3.5 8.5l3 3 6-7"
                        stroke="currentColor"
                        strokeWidth="1.8"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                      />
                    </svg>
                  ) : (
                    <IconMic size={28} />
                  )}
                </button>
              </div>
              <span className="vo-clock">
                {clock(Math.min(seconds, TARGET_SECONDS))} <i>/ {clock(TARGET_SECONDS)}</i>
              </span>
              <span className="vo-small vo-hint">
                {live
                  ? seconds < 20
                    ? 'Listening… read at your normal pace. Tap to stop early.'
                    : 'Good — keep going, or tap to finish now.'
                  : done
                    ? seconds >= TARGET_SECONDS
                      ? 'Got it — a full minute of you.'
                      : seconds < MIN_SECONDS
                        ? `A little short — it needs at least ${MIN_SECONDS} seconds. A minute is best.`
                        : 'Got it. A full minute sounds more like you, but this is enough.'
                    : 'Tap to start. The words light up as you go.'}
              </span>
            </div>

            {done ? (
              <div className="vo-row vo-fade">
                <button type="button" className="btn sm" onClick={listen}>
                  {hearing ? (
                    <svg width="10" height="10" viewBox="0 0 12 12" aria-hidden="true">
                      <rect x="2.5" y="2" width="2.5" height="8" rx="1" fill="currentColor" />
                      <rect x="7" y="2" width="2.5" height="8" rx="1" fill="currentColor" />
                    </svg>
                  ) : (
                    <svg width="10" height="10" viewBox="0 0 12 12" aria-hidden="true">
                      <path d="M3 2l7 4-7 4z" fill="currentColor" />
                    </svg>
                  )}
                  Listen back
                </button>
                <button type="button" className="btn quiet sm" onClick={again}>
                  Record again
                </button>
                <button
                  type="button"
                  className="btn primary sm"
                  disabled={seconds < MIN_SECONDS}
                  onClick={() => take && onMake(take.file)}
                >
                  Make my voice
                </button>
              </div>
            ) : null}
          </>
        )}
      </section>

      <div className="vo-foot">
        <span>Only your account can use this voice. Delete it any time.</span>
        <i aria-hidden="true" />
        <button type="button" onClick={onFile}>
          Upload a recording instead
        </button>
        <i aria-hidden="true" />
        <button type="button" onClick={onReady}>
          Use a ready-made voice
        </button>
      </div>
    </div>
  )
}

/* ---------------------------------------------------------------- 3. check it */

function Check({
  s,
  name,
  perMinute,
  seconds,
  made,
  onRemake,
}: {
  s: Studio
  name: string
  perMinute: number
  seconds: number
  made: string
  onRemake: () => void
}) {
  const channel = useChannel()
  const langs = useLanguages()
  const rename = useRenameVoice()
  const remove = useDeleteVoice()
  const [title, setTitle] = useState(name)
  const [lang, setLang] = useState(s.language === 'en' ? 'my' : s.language || 'my')
  const [text, setText] = useState('')
  const [pick, setPick] = useState<'you' | 'copy'>('copy')
  const [playing, setPlaying] = useState<'you' | 'copy' | 'try' | null>(null)
  const [trying, setTrying] = useState(false)
  const [left, setLeft] = useState<number | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [confirm, setConfirm] = useState(false)
  const audio = useRef<HTMLAudioElement | null>(null)

  useEffect(() => setTitle(name), [name])
  useEffect(() => () => audio.current?.pause(), [])

  const play = (src: string, which: 'you' | 'copy' | 'try') => {
    audio.current?.pause()
    const el = new Audio(src)
    audio.current = el
    setPlaying(which)
    el.onended = () => setPlaying(null)
    el.onerror = () => setPlaying(null)
    void el.play().catch(() => setPlaying(null))
  }
  const speak = async (language: string, words: string, which: 'copy' | 'try') => {
    setProblem(null)
    setTrying(true)
    try {
      const got = await tryMyVoice(language, words)
      setLeft(got.left)
      play(got.url, which)
    } catch (err) {
      setProblem(messageOf(err, 'Your voice could not be played just now.'))
    } finally {
      setTrying(false)
    }
  }
  /** The name as typed, saved if it changed; an empty box keeps the old one. */
  const saveName = async () => {
    const next = title.trim()
    if (next && next !== name) await rename.mutateAsync(next).catch(() => undefined)
  }
  const recording = channel.data?.voice_profile_asset_id
  const speakable = (langs.data ?? []).filter((l) => l.can_render)
  const enough = seconds >= 45
  const madeOn = made ? new Date(made) : null

  return (
    <div className="vo-check">
      <section className="vo-check-main">
        <div className="vo-check-head">
          <span className="chip vo-ready">
            <i />
            Ready
          </span>
          <h1 className="big vo-h1">Does it sound like you?</h1>
          <p className="vo-body">
            Play both. If it doesn’t, record again — a quieter room usually fixes it.
          </p>
        </div>

        <div className="vo-ab" role="radiogroup" aria-label="Listen">
          <button
            type="button"
            role="radio"
            className="vo-abcard"
            aria-checked={pick === 'you'}
            disabled={!recording}
            onClick={() => {
              setPick('you')
              if (recording) play(assetUrl(recording), 'you')
            }}
          >
            <span className="vo-ab-top">
              <span className="vo-ab-t">
                <b>You</b>
                <small>Your recording · {clock(Math.round(seconds))}</small>
              </span>
              <span className="vo-ab-play" aria-hidden="true">
                <PlayGlyph on={playing === 'you'} />
              </span>
            </span>
            <Ribbon seed={1} width={300} height={40} quiet={pick !== 'you'} />
          </button>
          <button
            type="button"
            role="radio"
            className="vo-abcard"
            aria-checked={pick === 'copy'}
            disabled={trying}
            onClick={() => {
              setPick('copy')
              void speak(s.language || 'en', '', 'copy')
            }}
          >
            <span className="vo-ab-top">
              <span className="vo-ab-t">
                <b>Lumina, as you</b>
                <small>{trying && playing !== 'try' ? 'Speaking…' : 'The same voice, made'}</small>
              </span>
              <span className="vo-ab-play" aria-hidden="true">
                <PlayGlyph on={playing === 'copy'} />
              </span>
            </span>
            <Ribbon seed={1.15} width={300} height={40} quiet={pick !== 'copy'} />
          </button>
        </div>

        <div className="card vo-try">
          <div className="vo-try-head">
            <b>Try it in another language</b>
            <small>Type anything. This is how your dubs and recaps will sound.</small>
          </div>
          <div className="vo-try-row">
            <select aria-label="Language" value={lang} onChange={(e) => setLang(e.target.value)}>
              {speakable.map((l) => (
                <option key={l.code} value={l.code}>
                  {l.english}
                </option>
              ))}
            </select>
            <input
              aria-label="Words to try"
              lang={lang}
              value={text}
              maxLength={200}
              placeholder="Leave empty for a sample sentence"
              onChange={(e) => setText(e.target.value)}
            />
            <button
              type="button"
              className="btn ai sm"
              disabled={trying}
              onClick={() => void speak(lang, text, 'try')}
            >
              {trying && playing !== 'copy' ? 'Speaking…' : 'Play'}
            </button>
          </div>
          <small className="vo-label">
            Trying is free ·{' '}
            {left != null
              ? `${left} ${left === 1 ? 'try' : 'tries'} left today`
              : `up to ${TRIES_PER_DAY} tries a day`}
          </small>
          {problem ? (
            <p className="fineprint" data-bad role="alert">
              {problem}
            </p>
          ) : null}
        </div>

        {/* What is known about the recording. The board's noise and loudness are not measured. */}
        <div className="vo-facts">
          <span>
            <small>Length</small>
            <b>
              <i data-tone={enough ? 'good' : 'gold'} />
              {clock(Math.round(seconds))} — {enough ? 'enough' : 'a minute is best'}
            </b>
          </span>
          <span>
            <small>Made</small>
            <b>
              <i data-tone="good" />
              {madeOn && !Number.isNaN(madeOn.getTime())
                ? madeOn.toLocaleDateString(undefined, {
                    day: 'numeric',
                    month: 'short',
                    year: 'numeric',
                  })
                : 'Ready'}
            </b>
          </span>
          <span>
            <small>Using it</small>
            <b>
              <i data-tone="gold" />
              {perMinute} credits a minute
            </b>
          </span>
        </div>
      </section>

      <aside className="vo-side">
        <div className="card vo-use">
          <b className="vo-h3">Use it</b>
          <small className="vo-label">
            Choose <em>Your voice</em> in the Voice panel of any video — dubs, recaps and narration.
          </small>
          <button
            type="button"
            className="btn primary block vo-save"
            disabled={rename.isPending}
            onClick={() => void saveName().then(() => s.go('identity'))}
          >
            {rename.isPending ? 'Saving…' : 'Save my voice'}
          </button>
          <button type="button" className="btn quiet block sm" onClick={onRemake}>
            Record again
          </button>
        </div>
        <label className="card vo-name">
          <span>Name it</span>
          <input
            value={title}
            maxLength={60}
            onChange={(e) => setTitle(e.target.value)}
            onBlur={() => void saveName()}
            onKeyDown={(e) => {
              if (e.key === 'Enter') (e.target as HTMLInputElement).blur()
            }}
          />
        </label>
        {confirm ? (
          <div className="card vo-delete" role="alertdialog" aria-label="Delete your voice">
            <span>Delete your voice? Videos already made keep it; new ones can’t use it.</span>
            <div className="vo-row vo-row-end">
              <button type="button" className="btn quiet sm" onClick={() => setConfirm(false)}>
                Keep it
              </button>
              <button
                type="button"
                className="btn sm vo-danger"
                disabled={remove.isPending}
                onClick={() =>
                  remove.mutate(undefined, {
                    onSuccess: () => {
                      setConfirm(false)
                      s.go('identity')
                    },
                  })
                }
              >
                {remove.isPending ? 'Deleting…' : 'Delete'}
              </button>
            </div>
            {remove.error ? (
              <p className="fineprint" data-bad role="alert">
                {messageOf(remove.error, 'It could not be deleted just now.')}
              </p>
            ) : null}
          </div>
        ) : (
          <button type="button" className="btn quiet sm vo-del" onClick={() => setConfirm(true)}>
            Delete this voice
          </button>
        )}
      </aside>
    </div>
  )
}

function PlayGlyph({ on }: { on: boolean }) {
  return on ? (
    <svg width="10" height="10" viewBox="0 0 12 12">
      <rect x="2.5" y="2" width="2.5" height="8" rx="1" fill="currentColor" />
      <rect x="7" y="2" width="2.5" height="8" rx="1" fill="currentColor" />
    </svg>
  ) : (
    <svg width="10" height="10" viewBox="0 0 12 12">
      <path d="M3 2l7 4-7 4z" fill="currentColor" />
    </svg>
  )
}

/* ---------------------------------------------------------------- sound, drawn */

/** A voice drawn as a ribbon of sound: three layers and a crest, calm at the edges. */
function ribbon(level: number, phase: number) {
  const W = 640
  const H = 96
  const n = 64
  const path = (amp: number, ph: number, freq: number, base: number, close: boolean) => {
    let d = close ? `M0 ${H}` : ''
    for (let i = 0; i <= n; i++) {
      const x = (i / n) * W
      const env = Math.pow(Math.sin((Math.PI * i) / n), 1.4)
      const y =
        base -
        amp * env * (Math.sin(i * freq + ph) * 0.7 + Math.sin(i * freq * 2.3 + ph * 1.7) * 0.3)
      d += `${i === 0 && !close ? 'M' : ' L'}${x.toFixed(1)} ${y.toFixed(1)}`
    }
    return close ? `${d} L${W} ${H} Z` : d
  }
  return {
    far: path(H * 0.36 * level, phase * 0.6 + 1.3, 0.21, H * 0.56, true),
    back: path(H * 0.42 * level, phase * 0.8 + 0.6, 0.26, H * 0.58, true),
    front: path(H * 0.46 * level, phase, 0.31, H * 0.62, true),
    crest: path(H * 0.46 * level, phase, 0.31, H * 0.62, false),
  }
}

/**
 * A short, still ribbon for a sample card: a front layer in the voice's colours, a softer one
 * behind it and a bright crest — grey while the card is not the one in play.
 */
export function Ribbon({
  seed,
  width,
  height,
  quiet,
}: {
  seed: number
  width: number
  height: number
  quiet: boolean
}) {
  //: useId's colons are not safe inside url(#…), so only its letters and digits are kept.
  const id = `vo-r${useId().replace(/[^a-zA-Z0-9]/g, '')}`
  const shape = useMemo(() => {
    const n = 48
    const mid = height / 2
    const a: number[] = []
    for (let i = 0; i <= n; i++)
      a.push(
        Math.pow(Math.sin((Math.PI * i) / n), 1.1) *
          (0.5 + 0.5 * Math.abs(Math.sin(i * 0.43 + seed) * Math.cos(i * 0.17 + seed * 2))),
      )
    const layer = (amp: number, lift: number) => {
      let top = ''
      const bot: string[] = []
      a.forEach((v, i) => {
        const x = ((i / n) * width).toFixed(1)
        top += `${i ? ' L' : 'M'}${x} ${(mid - v * amp - lift).toFixed(1)}`
        bot.unshift(` L${x} ${(mid + v * amp * 0.7 - lift).toFixed(1)}`)
      })
      return { top, d: `${top}${bot.join('')} Z` }
    }
    const front = layer(mid * 0.9, 0)
    return { front: front.d, back: layer(mid * 1.05, 1.5).d, crest: front.top }
  }, [seed, width, height])
  return (
    <svg
      className="vo-ribbon"
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="none"
      aria-hidden="true"
      data-quiet={quiet || undefined}
      style={{ height }}
    >
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#3ee6ff" />
          <stop offset=".5" stopColor="#8b7bff" />
          <stop offset="1" stopColor="#ff5fd2" />
        </linearGradient>
      </defs>
      <path className="w2" d={shape.back} />
      <path className="w1" d={shape.front} fill={`url(#${id})`} />
      <path className="crest" d={shape.crest} />
    </svg>
  )
}

function clock(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
}
