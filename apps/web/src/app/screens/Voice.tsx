/**
 * Your voice — made once, then every video can speak in it.
 *
 * Three steps, as the redesign settled them:
 *
 *   1. Before you start — record now or use a recording you have, and two promises: that it is
 *      your own voice, and that it will be used honestly. Nothing is sent before both are ticked.
 *   2. Record — a minute, reading five short lines that light up as they are said, with the
 *      voice drawn as sound, measured from the microphone, never decoration.
 *   3. Check it — your recording beside Lumina speaking as you, the same voice in another
 *      language, its name, and a delete that deletes it at the engine too.
 *
 * The voice is a Premium voice in every way that matters (`eleven:<id>`): chosen in any
 * video's Voice panel, priced per minute like the others.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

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
import { View } from '../Shell'
import { IconMic } from '../icons'

type Step = 'start' | 'record' | 'making' | 'check'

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

  const current: Step = step ?? (mine.data ? 'check' : 'start')

  /** Upload the recording, then make the voice from it. */
  const makeFrom = useCallback(
    async (file: File) => {
      setProblem(null)
      setStep('making')
      try {
        const asset = await upload.mutateAsync(file)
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
        <div className="vc-wait">
          <span className="spinner" aria-hidden="true" />
        </div>
      </View>
    )
  }

  return (
    <View center wide>
      <ol className="vc-steps" aria-label="Steps">
        {(['start', 'record', 'check'] as const).map((id, i) => {
          const order = ['start', 'record', 'making', 'check'].indexOf(current)
          const mineAt = ['start', 'record', 'making', 'check'].indexOf(id === 'check' ? 'check' : id)
          const state = current === id || (current === 'making' && id === 'check') ? 'now' : mineAt < order ? 'done' : ''
          return (
            <li key={id} data-state={state || undefined}>
              <b>{state === 'done' ? '✓' : i + 1}</b>
              {id === 'start' ? 'Before you start' : id === 'record' ? 'Record' : 'Check it'}
            </li>
          )
        })}
      </ol>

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
          onFile={(f) => void makeFrom(f)}
          onBack={mine.data ? () => setStep('check') : () => s.go('identity')}
        />
      ) : current === 'record' ? (
        <Record onDone={(f) => void makeFrom(f)} onBack={() => setStep('start')} />
      ) : current === 'making' ? (
        <div className="card vc-making">
          <span className="spinner" aria-hidden="true" />
          <h1 className="vc-h">Making your voice</h1>
          <p className="lede">Listening to how you sound. This takes about half a minute.</p>
        </div>
      ) : mine.data ? (
        <Check
          s={s}
          name={mine.data.name}
          perMinute={mine.data.per_minute}
          seconds={mine.data.seconds}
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
  onBack,
}: {
  own: boolean
  honest: boolean
  onOwn: (v: boolean) => void
  onHonest: (v: boolean) => void
  problem: string | null
  remade: boolean
  onRecord: () => void
  onFile: (f: File) => void
  onBack: () => void
}) {
  const [way, setWay] = useState<'record' | 'upload'>('record')
  const file = useRef<HTMLInputElement>(null)
  const ok = own && honest
  return (
    <div className="vc-start">
      <section className="vc-pitch">
        <span className="kicker">Your voice</span>
        <h1 className="big">Every video, in your own voice. Even in languages you don’t speak.</h1>
        <p className="lede">
          Give Lumina about a minute of you talking. It learns how you sound, then reads your
          scripts, dubs and recaps the way you would.
        </p>
        <div className="vc-ways" role="radiogroup" aria-label="How">
          <button type="button" role="radio" aria-checked={way === 'record'} className="tile" aria-pressed={way === 'record'} onClick={() => setWay('record')}>
            <span className="vc-way-ic" aria-hidden="true">
              <IconMic size={18} />
            </span>
            <span className="vc-way-t">
              <b>Record it now</b>
              <small>Read five short lines on screen, in the browser</small>
            </span>
            <em>About a minute</em>
          </button>
          <button type="button" role="radio" aria-checked={way === 'upload'} className="tile" aria-pressed={way === 'upload'} onClick={() => setWay('upload')}>
            <span className="vc-way-ic" aria-hidden="true">↑</span>
            <span className="vc-way-t">
              <b>Use a recording you have</b>
              <small>A voice note or a clip of you talking · MP3, WAV, M4A or a video</small>
            </span>
            <em>1 to 3 minutes</em>
          </button>
        </div>
        <div className="vc-tips">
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

      <section className="card vc-consent" aria-label="Your permission">
        <h2 className="vc-h2">Before you start</h2>
        <p className="muted">A copy of a voice is powerful. These keep it yours.</p>
        <label className="vc-tick">
          <input type="checkbox" checked={own} onChange={(e) => onOwn(e.target.checked)} />
          <span>This is my own voice, and I am the one recording it.</span>
        </label>
        <label className="vc-tick">
          <input type="checkbox" checked={honest} onChange={(e) => onHonest(e.target.checked)} />
          <span>I won’t use it to pretend to be someone else, or to say things I wouldn’t say.</span>
        </label>
        <ul className="vc-promises">
          <li>Only your account can use it.</li>
          <li>Delete it any time — it is deleted at the voice engine too.</li>
          <li>Videos made with it are labelled as AI voice.</li>
        </ul>
        <div className="vc-price">
          <span>Making your voice</span>
          <b className="good">Free</b>
        </div>
        <div className="vc-price">
          <span>Speaking with it</span>
          <b>20 credits a minute</b>
        </div>
        <small className="muted">Priced like Premium voices — it runs on the same engine.</small>
        {problem ? (
          <p className="fineprint" data-bad role="alert">
            {problem}
          </p>
        ) : null}
        <input
          ref={file}
          type="file"
          accept="audio/*,video/*"
          hidden
          onChange={(e) => {
            const f = e.target.files?.[0]
            if (f) onFile(f)
            e.target.value = ''
          }}
        />
        <button
          type="button"
          className="btn primary block"
          disabled={!ok}
          onClick={() => (way === 'record' ? onRecord() : file.current?.click())}
        >
          {!ok ? 'Tick both to continue' : way === 'record' ? 'Start recording' : 'Choose the recording'}
        </button>
        <button type="button" className="btn quiet block sm" onClick={onBack}>
          {remade ? 'Keep my current voice' : 'Use a ready-made voice instead'}
        </button>
      </section>
    </div>
  )
}

/* ---------------------------------------------------------------- 2. record */

function Record({ onDone, onBack }: { onDone: (f: File) => void; onBack: () => void }) {
  const [lang, setLang] = useState<'en' | 'my'>('en')
  const [live, setLive] = useState(false)
  const [seconds, setSeconds] = useState(0)
  const [level, setLevel] = useState(0)
  const [blocked, setBlocked] = useState<string | null>(null)
  const recorder = useRef(new Recorder())
  const supported = Recorder.supported()
  const phase = useRef(0)
  phase.current += 0.18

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
    const blob = await recorder.current.stop()
    onDone(fileFor(blob))
  }, [onDone])
  useEffect(() => {
    if (live && seconds >= TARGET_SECONDS) void stop()
  }, [live, seconds, stop])

  const start = async () => {
    setBlocked(null)
    setSeconds(0)
    try {
      await recorder.current.start(setLevel)
      setLive(true)
    } catch (err) {
      const denied = (err as { name?: string })?.name === 'NotAllowedError'
      setBlocked(
        denied
          ? 'Your browser blocked the microphone. Click the lock or camera icon in the address bar, allow the microphone, then try again.'
          : 'No microphone found. Plug one in, or use a recording you have instead.',
      )
    }
  }

  const lines = PASSAGES[lang]
  const per = TARGET_SECONDS / lines.length
  const at = Math.min(lines.length - 1, Math.floor(seconds / per))
  const within = live ? (seconds - at * per) / per : 0
  const quietRoom = !live || level < 0.85

  const wave = useMemo(() => ribbon(live ? 0.25 + level * 0.9 : 0.08, phase.current), [live, level])

  if (blocked) {
    return (
      <div className="card vc-rec vc-blocked">
        <span className="vc-blocked-ic" aria-hidden="true">
          <IconMic size={24} />
        </span>
        <h1 className="vc-h">Lumina can’t hear your microphone</h1>
        <p className="lede">{blocked}</p>
        <div className="vc-row">
          <button type="button" className="btn primary" onClick={() => void start()}>
            Try again
          </button>
          <button type="button" className="btn" onClick={onBack}>
            Use a recording instead
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="vc-recwrap">
      <div className="vc-checks">
        <span className="vc-chk">
          <b>✓</b>
          {supported ? 'Microphone ready' : 'This browser cannot record'}
        </span>
        <span className="vc-chk" data-warn={!quietRoom || undefined}>
          <b>{quietRoom ? '✓' : '!'}</b>
          {quietRoom ? 'Quiet room' : 'Very loud — move back a little'}
        </span>
        <span className="vc-seg" role="radiogroup" aria-label="Read in">
          {(['en', 'my'] as const).map((l) => (
            <button key={l} type="button" role="radio" aria-checked={lang === l} data-on={lang === l || undefined} disabled={live} onClick={() => setLang(l)}>
              {l === 'en' ? 'English' : 'Burmese'}
            </button>
          ))}
        </span>
      </div>

      <section className="card vc-rec" aria-label="Read this out loud">
        <span className="vc-eyebrow">{live ? `Line ${at + 1} of ${lines.length}` : `Read these ${lines.length} lines out loud`}</span>
        <div className="vc-prompt" lang={lang}>
          {[at - 1, at, at + 1]
            .filter((i) => i >= 0 && i < lines.length)
            .map((i) => {
              const words = lines[i]!.split(' ')
              const said = i < at ? words.length : i === at ? Math.round(words.length * within) : 0
              return (
                <p key={i} data-place={i < at ? 'past' : i === at ? 'now' : 'next'}>
                  <span className="vc-said">{words.slice(0, said).join(' ')}</span>
                  {said && said < words.length ? ' ' : ''}
                  {words.slice(said).join(' ')}
                </p>
              )
            })}
        </div>

        <svg className="vc-wave" viewBox="0 0 640 96" preserveAspectRatio="none" aria-hidden="true" data-quiet={!live || undefined}>
          <defs>
            <linearGradient id="vc-sound" x1="0" y1="0" x2="1" y2="0">
              <stop offset="0" stopColor="#3ee6ff" />
              <stop offset=".5" stopColor="#8b7bff" />
              <stop offset="1" stopColor="#ff5fd2" />
            </linearGradient>
          </defs>
          <path d={wave.back} fill="rgba(139,123,255,.28)" />
          <path d={wave.front} fill="url(#vc-sound)" />
          <path d={wave.crest} fill="none" stroke="rgba(255,255,255,.8)" strokeWidth="1.2" />
        </svg>

        <div className="vc-recbtn" data-live={live || undefined}>
          <span className="vc-ring" />
          <span className="vc-ring" />
          <span className="vc-ring" />
          <svg className="vc-prog" viewBox="0 0 120 120" aria-hidden="true">
            <circle cx="60" cy="60" r="56" fill="none" stroke="rgba(255,255,255,.1)" strokeWidth="3" />
            <circle
              cx="60"
              cy="60"
              r="56"
              fill="none"
              stroke="#f2b65a"
              strokeWidth="3"
              strokeLinecap="round"
              strokeDasharray="351.9"
              strokeDashoffset={(351.9 * (1 - seconds / TARGET_SECONDS)).toFixed(1)}
            />
          </svg>
          <button
            type="button"
            disabled={!supported}
            aria-label={live ? 'Stop recording' : 'Start recording'}
            onClick={() => (live ? void stop() : void start())}
          >
            {live ? <span className="vc-stop" /> : <IconMic size={28} />}
          </button>
        </div>
        <span className="vc-clock">
          {clock(seconds)} <i>/ {clock(TARGET_SECONDS)}</i>
        </span>
        <span className="muted vc-hint">
          {live
            ? seconds < 20
              ? 'Listening… read at your normal pace.'
              : 'Good — keep going, or tap to finish now.'
            : 'Tap to start. The words light up as you go.'}
        </span>
      </section>
      <p className="vc-foot muted">
        Only your account can use this voice. Delete it any time.
        <button type="button" className="linky" onClick={onBack}>
          Back
        </button>
      </p>
    </div>
  )
}

/* ---------------------------------------------------------------- 3. check it */

function Check({
  s,
  name,
  perMinute,
  seconds,
  onRemake,
}: {
  s: Studio
  name: string
  perMinute: number
  seconds: number
  onRemake: () => void
}) {
  const channel = useChannel()
  const langs = useLanguages()
  const rename = useRenameVoice()
  const remove = useDeleteVoice()
  const [title, setTitle] = useState(name)
  const [lang, setLang] = useState(s.language === 'en' ? 'my' : s.language || 'my')
  const [text, setText] = useState('')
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
  const recording = channel.data?.voice_profile_asset_id
  const speakable = (langs.data ?? []).filter((l) => l.can_render)

  return (
    <div className="vc-check">
      <section className="vc-check-main">
        <span className="tag good">Ready</span>
        <h1 className="big">Does it sound like you?</h1>
        <p className="lede">Play both. If it doesn’t, record again — a quieter room usually fixes it.</p>

        <div className="vc-ab">
          <button
            type="button"
            className="tile"
            disabled={!recording}
            aria-pressed={playing === 'you'}
            onClick={() => recording && play(assetUrl(recording), 'you')}
          >
            <span className="vc-ab-t">
              <b>You</b>
              <small>Your recording · {Math.round(seconds)} s</small>
            </span>
            <Ribbon seed={1} quiet={playing !== 'you'} />
          </button>
          <button
            type="button"
            className="tile"
            aria-pressed={playing === 'copy'}
            disabled={trying}
            onClick={() => void speak(s.language || 'en', '', 'copy')}
          >
            <span className="vc-ab-t">
              <b>Lumina, as you</b>
              <small>{trying && playing !== 'try' ? 'Speaking…' : 'The same voice, made'}</small>
            </span>
            <Ribbon seed={1.15} quiet={playing !== 'copy'} />
          </button>
        </div>

        <div className="card pad vc-try">
          <div>
            <b>Try it in another language</b>
            <small className="muted">Type anything. This is how your dubs and recaps will sound.</small>
          </div>
          <div className="vc-try-row">
            <label className="field">
              <span>Language</span>
              <select value={lang} onChange={(e) => setLang(e.target.value)}>
                {speakable.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="field vc-try-text">
              <span>Words</span>
              <input value={text} maxLength={200} placeholder="Leave empty for a sample sentence" onChange={(e) => setText(e.target.value)} />
            </label>
            <button type="button" className="btn ai" disabled={trying} onClick={() => void speak(lang, text, 'try')}>
              {trying && playing !== 'copy' ? 'Speaking…' : 'Play'}
            </button>
          </div>
          <small className="muted">
            Trying is free{left != null ? ` · ${left} ${left === 1 ? 'try' : 'tries'} left today` : ' · a few times a day'}
          </small>
          {problem ? (
            <p className="fineprint" data-bad role="alert">
              {problem}
            </p>
          ) : null}
        </div>
      </section>

      <aside className="vc-side">
        <div className="card pad vc-use">
          <b>Use it</b>
          <p className="muted">
            Choose <em>Your voice</em> in the Voice panel of any video — dubs, recaps and narration.
          </p>
          <div className="vc-price">
            <span>Speaking with it</span>
            <b>{perMinute} credits a minute</b>
          </div>
          <button type="button" className="btn primary block" onClick={() => s.go('home')}>
            Make a video with it
          </button>
          <button type="button" className="btn quiet block sm" onClick={onRemake}>
            Record again
          </button>
        </div>
        <label className="card pad field vc-name">
          <span>Name it</span>
          <input
            value={title}
            maxLength={60}
            onChange={(e) => setTitle(e.target.value)}
            onBlur={() => {
              if (title.trim() && title.trim() !== name) rename.mutate(title.trim())
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter') (e.target as HTMLInputElement).blur()
            }}
          />
        </label>
        {confirm ? (
          <div className="card pad vc-delete" role="alertdialog" aria-label="Delete your voice">
            <span>Delete your voice? Videos already made keep it; new ones can’t use it.</span>
            <div className="vc-row">
              <button type="button" className="btn quiet sm" onClick={() => setConfirm(false)}>
                Keep it
              </button>
              <button
                type="button"
                className="btn sm vc-danger"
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
          <button type="button" className="linky vc-del" onClick={() => setConfirm(true)}>
            Delete this voice
          </button>
        )}
      </aside>
    </div>
  )
}

/* ---------------------------------------------------------------- sound, drawn */

/** A voice drawn as a ribbon of sound: two layers and a crest, calm at the edges. */
function ribbon(level: number, phase: number) {
  const W = 640
  const H = 96
  const n = 64
  const path = (amp: number, ph: number, freq: number, base: number, close: boolean) => {
    let d = close ? `M0 ${H}` : ''
    for (let i = 0; i <= n; i++) {
      const x = (i / n) * W
      const env = Math.pow(Math.sin((Math.PI * i) / n), 1.4)
      const y = base - amp * env * (Math.sin(i * freq + ph) * 0.7 + Math.sin(i * freq * 2.3 + ph * 1.7) * 0.3)
      d += `${i === 0 && !close ? 'M' : ' L'}${x.toFixed(1)} ${y.toFixed(1)}`
    }
    return close ? `${d} L${W} ${H} Z` : d
  }
  return {
    back: path(H * 0.42 * level, phase * 0.8 + 0.6, 0.26, H * 0.58, true),
    front: path(H * 0.46 * level, phase, 0.31, H * 0.62, true),
    crest: path(H * 0.46 * level, phase, 0.31, H * 0.62, false),
  }
}

/** A short, still ribbon for a sample card. */
function Ribbon({ seed, quiet }: { seed: number; quiet: boolean }) {
  const d = useMemo(() => {
    const n = 48
    const W = 300
    const mid = 20
    const a: number[] = []
    for (let i = 0; i <= n; i++)
      a.push(Math.pow(Math.sin((Math.PI * i) / n), 1.1) * (0.5 + 0.5 * Math.abs(Math.sin(i * 0.43 + seed) * Math.cos(i * 0.17 + seed * 2))))
    let top = ''
    const bot: string[] = []
    a.forEach((v, i) => {
      const x = ((i / n) * W).toFixed(1)
      top += `${i ? ' L' : 'M'}${x} ${(mid - v * 18).toFixed(1)}`
      bot.unshift(` L${x} ${(mid + v * 12.6).toFixed(1)}`)
    })
    return `${top}${bot.join('')} Z`
  }, [seed])
  return (
    <svg className="vc-ribbon" viewBox="0 0 300 40" preserveAspectRatio="none" aria-hidden="true" data-quiet={quiet || undefined}>
      <defs>
        <linearGradient id={`vc-r-${seed}`} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#3ee6ff" />
          <stop offset=".5" stopColor="#8b7bff" />
          <stop offset="1" stopColor="#ff5fd2" />
        </linearGradient>
      </defs>
      <path d={d} fill={quiet ? 'rgba(134,140,161,.35)' : `url(#vc-r-${seed})`} />
    </svg>
  )
}

function clock(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
}

