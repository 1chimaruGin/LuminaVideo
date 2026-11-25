/**
 * Voice Creation, in the Studio's own style (the approved prototype, 22 Nov): the creator's own
 * Burmese voice, trained the way ElevenLabs' professional voices are made — minutes of them, not
 * a line at a time.
 *
 * Home's prompt bar is where recordings come in, with the minutes so far against 30 (enough),
 * an hour (good) and three (best). The board shows how it works, the agreement before anything
 * is kept, the script page while they read aloud — a ring breathing with their voice, the words
 * lighting up at their pace while they speak, live checks on level and room — then their
 * recordings with what each check found, and the versions training hands back, one an hour,
 * to hear and choose. The side card keeps the quicker ways in: a one-minute copy of their voice
 * in any language, and Lumina's own voices below.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'

import type {
  LanguageOut,
  Mark,
  RecordingOut,
  ScriptOut,
  TrainingOut,
  VoiceOut,
} from '@lumina/client'

import { assetUrl, tryMyVoice } from '../../api/client'
import { messageOf } from '../../api/errors'
import {
  useAddRecording,
  useAgree,
  useChooseTrained,
  useDeleteVoice,
  useDropRecording,
  useEditRecording,
  useForgetTraining,
  useSeenTraining,
  useSendTraining,
  useTraining,
  useVoices,
} from '../../api/queries'
import { fileFor, Recorder } from '../../app/recorder'
import { ago, formatLength } from '../../app/time'
import { IconMic, IconUpload } from '../../ui/icons'
import { Play } from './audio'
import { Clone } from './Clone'
import { Ev, IconTick } from './Speech'
import { Face, grouped, nameOf, sampleOf, voiceLine } from './voices'
import './tts.css'
import './studio.css'

/** Training is in Burmese. */
const TRAINED_IN = 'my'
/** Characters of Burmese said in a second, reading aloud: how fast the words light up. */
const READ_CPS = 14
/** The voice's level above which it is speaking, and below which a speaker is too quiet. */
const SPEAKING = 0.07
const TOO_QUIET = 0.14
/** The room's level between words above which something is running behind. */
const NOISY_ROOM = 0.035
/** Still speaking through the dips between syllables: quiet this long first. */
const HOLD_MS = 350

const mins = (ms: number) => {
  const m = Math.floor(ms / 60_000)
  return m >= 60 ? `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ''}` : `${m} min`
}

/** Minutes of the creator the server asks for, until it says (`training.NEED_MS` …). */
const NEED_MS = 600_000
/** Clear sentences the training needs, until the server says (`training.LEAST_SENTENCES`). */
const NEED_SENTENCES = 100
const GOOD_MS = 1_800_000
const BEST_MS = 7_200_000

/** A whole length on the meter: "10 min", "2 hours". */
function span(ms: number): string {
  return ms >= 3_600_000
    ? `${ms / 3_600_000} hour${ms === 3_600_000 ? '' : 's'}`
    : `${ms / 60_000} min`
}

/** Where on the meter: enough a third of the way, good past half, best the end. */
function meterAt(ms: number, st: TrainingOut | undefined): number {
  const need = st?.need_ms ?? NEED_MS
  const good = st?.good_ms ?? GOOD_MS
  const best = st?.best_ms ?? BEST_MS
  if (ms <= need) return (ms / need) * 30
  if (ms <= good) return 30 + ((ms - need) / (good - need)) * 22
  return Math.min(100, 52 + ((ms - good) / (best - good)) * 48)
}

type Mode = 'how' | 'consent' | 'record' | 'recordings' | 'versions'
type Pending = { key: string; name: string; share: number }

export function Create({
  language,
  tools,
  onTool,
}: {
  language: string
  languages: LanguageOut[]
  /** The studio's round tool icons, shown under the prompt bar as on Home. */
  tools?: ReactNode
  /** Open another tool: Text to Speech, to try the trained voice. */
  onTool?: (id: 'tts') => void
}) {
  const training = useTraining()
  const st = training.data
  const voices = useVoices(language)
  const agree = useAgree()
  const add = useAddRecording()
  const edit = useEditRecording()
  const send = useSendTraining()
  const seen = useSeenTraining()
  //: Their news, seen here: the dot on Voice and the notice on Home go once they have looked.
  const news = training.data?.news
  useEffect(() => {
    if (!news) return
    const t = window.setTimeout(() => seen.mutate(), 1500)
    return () => window.clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once a piece of news arrives
  }, [news])
  const [cloning, setCloning] = useState(false)
  const [browsing, setBrowsing] = useState(false)
  const [asked, setAsked] = useState<'record' | 'upload' | null>(null)
  const [recording, setRecording] = useState(false)
  const [live, setLive] = useState(false)
  const [view, setView] = useState<'recordings' | 'versions' | null>(null)
  const [pending, setPending] = useState<Pending[]>([])
  const [problem, setProblem] = useState<string | null>(null)
  const [over, setOver] = useState(false)
  const [scripting, setScripting] = useState<string | null>(null)
  //: Voice Creation opens on its kinds of voice; the professional clone has its own page.
  const [page, setPage] = useState<'home' | 'pro'>('home')
  const picker = useRef<HTMLInputElement>(null)

  const status = st?.status ?? 'new'
  const busy = status === 'review' || status === 'queued' || status === 'training'
  const recs = st?.recordings ?? []
  const ms = st?.ms ?? 0
  const need = st?.need_ms ?? NEED_MS
  const hasVersions = (st?.versions.length ?? 0) > 0
  const sendable = ms >= need && (st?.sentences ?? 0) >= (st?.need_sentences ?? NEED_SENTENCES)
  const chosenVersion = st?.versions.find((v) => v.voice === st.chosen)
  //: The steps: add recordings, send them, our team approves, trained.
  const step =
    status === 'review'
      ? 2
      : status === 'queued' || status === 'training'
        ? 3
        : hasVersions
          ? 4
          : sendable
            ? 1
            : 0
  const title =
    status === 'review'
      ? 'Sent · our team checks it'
      : status === 'queued'
        ? 'Approved · waiting for our training machine'
        : status === 'training'
          ? 'Training your voice'
          : st?.rejected
            ? 'Not approved yet'
            : chosenVersion
              ? `Version ${chosenVersion.version} is your voice`
              : recs.length
                ? 'Add more of you'
                : 'Train a voice that’s yours'
  const line =
    status === 'training'
      ? 'Each version takes about an hour. We tell you here when it is ready. You can close this page.'
      : busy
        ? 'We check every voice by hand, then train it when our training machine is free, so it can take a few days. We tell you here when it is ready. You can close this page.'
        : st?.rejected
          ? st.rejected
          : recs.length
            ? 'Read a script page here, or add recordings of you with their scripts: a .txt with the same name.'
            : 'Burmese. Read our script pages here, or bring recordings of you with their scripts. Free, trained on our own machines.'

  const mode: Mode = recording
    ? 'record'
    : asked
      ? 'consent'
      : busy || (hasVersions && view !== 'recordings')
        ? view === 'recordings'
          ? 'recordings'
          : 'versions'
        : recs.length || pending.length
          ? 'recordings'
          : 'how'

  /*
   * Recordings, and their scripts as text files.
   *
   * A `.txt` goes with the recording of the same name (`part2.txt` with `part2.wav`): one chosen
   * in the same batch, or one already here still waiting for its words. So twenty recordings and
   * their twenty scripts are one choice of files, not twenty pastes.
   */
  const upload = useCallback(
    async (files: File[]) => {
      setProblem(null)
      const texts = new Map<string, File>()
      const sounds: File[] = []
      for (const f of files) {
        if (isText(f)) texts.set(stem(f.name), f)
        else sounds.push(f)
      }
      const left: string[] = []
      for (const [k, f] of texts) {
        if (sounds.some((a) => stem(a.name) === k)) continue
        const r = recs.find((x) => x.how === 'uploaded' && stem(x.name) === k)
        const words = (await f.text()).trim()
        if (!r || !words) {
          left.push(f.name)
          continue
        }
        try {
          await edit.mutateAsync({ id: r.id, text: words })
        } catch (err) {
          setProblem(messageOf(err, `${f.name} could not be added. Try again.`))
        }
      }
      for (const file of sounds) {
        const key = `${file.name}:${file.size}:${Date.now()}`
        const words = (await texts.get(stem(file.name))?.text())?.trim() || undefined
        setPending((p) => [{ key, name: file.name, share: 0 }, ...p])
        try {
          const made = await add.mutateAsync({
            file,
            how: 'uploaded',
            text: words,
            onProgress: (share) =>
              setPending((p) => p.map((x) => (x.key === key ? { ...x, share } : x))),
          })
          //: Its words are asked for at once when they did not come with it: it counts only
          //: with them.
          if (!words && made.check !== 'short' && made.check !== 'silent')
            setScripting((x) => x ?? made.id)
        } catch (err) {
          setProblem(messageOf(err, `${file.name} could not be added. Try another.`))
        } finally {
          setPending((p) => p.filter((x) => x.key !== key))
        }
      }
      if (left.length)
        setProblem(
          `${left.join(', ')}: no recording here has the same name. Choose each script together with its recording.`,
        )
      setView('recordings')
    },
    [add, edit, recs],
  )

  /** Nothing is kept before the agreement: asked for first, then on to what they wanted. */
  const want = (what: 'record' | 'upload') => {
    if (busy || recording) return
    if (!st?.consent_at) return setAsked(what)
    if (what === 'record') setRecording(true)
    else picker.current?.click()
  }
  const agreed = () =>
    agree.mutate(undefined, {
      onSuccess: () => {
        const then = asked
        setAsked(null)
        if (then === 'record') setRecording(true)
        else window.setTimeout(() => picker.current?.click(), 0)
      },
    })

  if (cloning)
    return (
      <>
        {tools}
        <article className="vx-ws">
          <div className="vx-wsb">
            <Clone
              start="record"
              onDone={() => setCloning(false)}
              onCancel={() => setCloning(false)}
            />
          </div>
        </article>
      </>
    )

  if (page === 'home' && !recording && !asked)
    return (
      <div className="ts">
        {tools}
        <Kinds
          st={st}
          voices={voices.data ?? []}
          onInstant={() => setCloning(true)}
          onPro={() => setPage('pro')}
          onLibrary={() => {
            setBrowsing(true)
            window.setTimeout(
              () => document.querySelector('.vk-shelf')?.scrollIntoView({ behavior: 'smooth' }),
              50,
            )
          }}
        />
        <div className="vk-shelf">
          <Shelf
            voices={voices.data ?? []}
            language={language}
            browsing={browsing}
            onBrowse={setBrowsing}
          />
        </div>
      </div>
    )
  return (
    <div className="ts">
      {tools}
      <button type="button" className="ts-link vk-back" onClick={() => setPage('home')}>
        ← Voice Creation
      </button>
      <div
        className="ts-ask vc-drop"
        data-over={over || undefined}
        onDragOver={(e) => {
          e.preventDefault()
          if (!busy && !recording) setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault()
          setOver(false)
          const files = [...e.dataTransfer.files]
          if (!files.length || busy || recording) return
          if (!st?.consent_at) return setAsked('upload')
          void upload(files)
        }}
      >
        <div className="vc-row">
          {live ? (
            <>
              <span className="vc-ic vc-rec tr-glow" aria-hidden="true">
                <IconMic />
              </span>
              <span className="vc-t">
                <b>Recording</b>
                <small>
                  Every minute counts toward your {need / 60_000}. A mistake is fine: pause, and say
                  the sentence again.
                </small>
              </span>
            </>
          ) : (
            <>
              <span className="vc-t">
                <b>{title}</b>
                <small>{line}</small>
              </span>
              {busy ? null : (
                <span className="tp-acts">
                  <button
                    type="button"
                    className="ts-chip"
                    disabled={recording}
                    onClick={() => want('upload')}
                  >
                    {pending.length ? <span className="tts-spin" /> : <IconUpload />}
                    Choose files
                  </button>
                  <button
                    type="button"
                    className="ts-chip"
                    disabled={recording}
                    onClick={() => want('record')}
                  >
                    <IconMic />
                    Record yourself
                  </button>
                </span>
              )}
            </>
          )}
        </div>
        {live ? null : <Steps at={step} />}
        <Meter ms={ms} st={st} />
        {live || busy || !st || !recs.length ? null : <Needs st={st} />}
        <div className="ts-askbar">
          <span className="ts-sp" />
          <span className="ts-meta">
            {live ? 'Kept when you stop' : 'Checked by hand · can take a few days'}
          </span>
          {busy ? (
            <button type="button" className="ts-go" data-busy disabled>
              <span className="tts-spin" />
              {status === 'training' ? 'Training' : 'Waiting'}
            </button>
          ) : (
            <button
              type="button"
              className="ts-go"
              disabled={!sendable || recording || send.isPending}
              onClick={() => send.mutate(undefined, { onSuccess: () => setView(null) })}
            >
              {send.isPending ? 'Sending…' : 'Send for approval'}
              <em>Free</em>
            </button>
          )}
        </div>
        <input
          ref={picker}
          type="file"
          accept="audio/*,video/*,.txt,text/plain"
          multiple
          hidden
          onChange={(e) => {
            const files = [...(e.target.files ?? [])]
            e.target.value = ''
            if (files.length) void upload(files)
          }}
        />
      </div>
      {problem || send.isError ? (
        <p className="vx-problem" role="alert">
          {problem ?? messageOf(send.error, 'That could not be sent just now. Try again.')}
        </p>
      ) : null}

      <div className="ts-week">
        {mode === 'consent' ? (
          <Consent
            text={st?.consent ?? ''}
            then={asked}
            busy={agree.isPending}
            onAgree={agreed}
            onBack={() => setAsked(null)}
          />
        ) : mode === 'record' ? (
          <RecordPage
            scripts={st?.scripts ?? []}
            onLive={setLive}
            onDone={() => {
              setRecording(false)
              setView('recordings')
            }}
          />
        ) : mode === 'versions' && st ? (
          <Versions
            st={st}
            sample={sampleSentence(st.scripts)}
            onView={setView}
            onTry={() => onTool?.('tts')}
          />
        ) : mode === 'recordings' && st ? (
          <Recordings
            st={st}
            pending={pending}
            scripting={scripting}
            onScripting={setScripting}
            onView={hasVersions ? setView : undefined}
          />
        ) : (
          <How />
        )}
        <Side st={st} onQuick={() => setCloning(true)} />
      </div>

      <Shelf
        voices={voices.data ?? []}
        language={language}
        browsing={browsing}
        onBrowse={setBrowsing}
      />
    </div>
  )
}

/**
 * The ways to a voice. Training on the creator's own recordings leads, with how far they have
 * come; beside it, a quick copy from one short clip, and our ready voices.
 */
function Kinds({
  st,
  voices,
  onInstant,
  onPro,
  onLibrary,
}: {
  st: TrainingOut | undefined
  voices: VoiceOut[]
  onInstant: () => void
  onPro: () => void
  onLibrary: () => void
}) {
  const ms = st?.ms ?? 0
  const status = st?.status ?? 'new'
  const ours = voices.filter((v) => v.house && !v.mine && !v.unavailable)
  const need = st?.need_ms ?? NEED_MS
  const good = st?.good_ms ?? GOOD_MS
  const best = st?.best_ms ?? BEST_MS
  const pro =
    status === 'review' || status === 'queued'
      ? 'Waiting · open'
      : status === 'training'
        ? 'Training · open'
        : st?.versions.length
          ? 'Open your voice'
          : ms > 0
            ? 'Continue'
            : 'Start recording'
  return (
    <section className="vk" aria-label="Make a voice">
      <article className="vk-main">
        <span className="vk-band" aria-hidden="true" />
        <div className="vk-body">
          <span className="vk-tag">Burmese · trained on our machines · free</span>
          <b className="vk-name">Train your own voice</b>
          <p>
            Sounds the most like you. It learns from your own recordings: ready from {span(need)},
            at its best near {span(best)}.
          </p>
          <div className="vk-scale">
            <span className="vk-sofar">
              {ms > 0 ? (
                <>
                  <b>{mins(ms)}</b> of you so far
                </>
              ) : (
                'Nothing recorded yet'
              )}
            </span>
            <div className="tr-bar" aria-hidden="true">
              <i style={{ width: `${meterAt(ms, st)}%` }} />
              <span className="tr-mk" style={{ left: '30%' }} />
              <span className="tr-mk" style={{ left: '52%' }} />
            </div>
            <div className="tr-marks">
              <span style={{ left: '30%' }} data-on={ms >= need || undefined}>
                {span(need)} · ready
              </span>
              <span style={{ left: '52%' }} data-on={ms >= good || undefined}>
                {span(good)} · good
              </span>
              <span style={{ left: '100%' }} data-on={ms >= best || undefined}>
                {span(best)} · best
              </span>
            </div>
          </div>
          <button type="button" className="ts-go vk-go" onClick={onPro}>
            {pro}
          </button>
        </div>
      </article>
      <div className="vk-side">
        <article className="vk-alt">
          <span className="vk-thumb" style={{ backgroundImage: 'url(/themes/fjord-th.webp)' }} />
          <div>
            <b>Quick copy</b>
            <p>One clip of 30 seconds to 3 minutes, any language. Ready in about a minute.</p>
          </div>
          <button type="button" className="ts-chip vk-chip" onClick={onInstant}>
            Record or upload
          </button>
        </article>
        <article className="vk-alt">
          <span className="vk-thumb" style={{ backgroundImage: 'url(/themes/sea-th.webp)' }} />
          <div>
            <b>Lumina voices</b>
            <p>
              {ours.length ? `${ours.length} ready voices` : 'Ready voices'}, Burmese and more.
              Nothing to record.
            </p>
          </div>
          <button type="button" className="ts-chip vk-chip" onClick={onLibrary}>
            Browse
          </button>
        </article>
      </div>
    </section>
  )
}

/** The first sentence of the first script page: what each version is heard saying. */
function sampleSentence(scripts: ScriptOut[]): string {
  const first = scripts[0]?.paragraphs[0] ?? ''
  return first.split(/(?<=[။?!])\s*/)[0] ?? first
}

/** The four steps to a trained voice, the one it is at lit. */
function Steps({ at }: { at: number }) {
  const steps = ['Add recordings', 'Send for approval', 'Our team approves', 'Trained · 4 versions']
  return (
    <ol className="tp-steps">
      {steps.map((name, k) => (
        <li key={name} data-state={k < at ? 'done' : k === at ? 'now' : undefined}>
          <span className="tp-n">{k < at ? <IconTick /> : k + 1}</span>
          {name}
        </li>
      ))}
    </ol>
  )
}

/** What sending needs beyond the minutes: clear sentences, and every upload's script. */
function Needs({ st }: { st: TrainingOut }) {
  const found = st.sentences ?? 0
  const wanted = st.need_sentences ?? NEED_SENTENCES
  const uploads = st.recordings.filter((r) => r.how === 'uploaded').length
  const needing = st.recordings.filter(needsScript).length
  return (
    <ul className="tp-needs">
      <li data-ok={found >= wanted || undefined}>
        <span className="tp-n">{found >= wanted ? <IconTick /> : '!'}</span>
        <b>≈ {found} clear sentences</b>
        <small>{wanted} needed</small>
      </li>
      {uploads ? (
        <li data-ok={!needing || undefined}>
          <span className="tp-n">{needing ? '!' : <IconTick />}</span>
          <b>
            {needing
              ? `${needing} ${needing === 1 ? 'upload needs its' : 'uploads need their'} script`
              : 'Every upload has its script'}
          </b>
          {needing ? <small>Choose the .txt with the same name</small> : null}
        </li>
      ) : null}
    </ul>
  )
}

/** The minutes of the creator so far, against enough, good and best. */
function Meter({ ms, st }: { ms: number; st: TrainingOut | undefined }) {
  const need = st?.need_ms ?? NEED_MS
  const good = st?.good_ms ?? GOOD_MS
  const best = st?.best_ms ?? BEST_MS
  const shown = useCounted(ms)
  return (
    <div className="tr-meter">
      <div className="tr-mh">
        <b>{shown < 60_000 ? formatLength(shown) : mins(shown)}</b>
        <span>
          {ms >= need ? 'of you · enough to train' : `of you · ${mins(need - ms)} more to train`}
        </span>
      </div>
      <div className="tr-bar" aria-hidden="true">
        <i style={{ width: `${meterAt(ms, st)}%` }} />
        <span className="tr-mk" style={{ left: '30%' }} />
        <span className="tr-mk" style={{ left: '52%' }} />
      </div>
      <div className="tr-marks">
        <span style={{ left: '30%' }} data-on={ms >= need || undefined}>
          {span(need)} · enough
        </span>
        <span style={{ left: '52%' }} data-on={ms >= good || undefined}>
          {span(good)} · good
        </span>
        <span style={{ left: '100%' }} data-on={ms >= best || undefined}>
          {span(best)} · best
        </span>
      </div>
    </div>
  )
}

/** A number that counts up to where it is going, rather than jumping. */
function useCounted(to: number): number {
  const [shown, setShown] = useState(to)
  const from = useRef(to)
  useEffect(() => {
    const start = from.current
    const t0 = performance.now()
    let frame = 0
    const run = (now: number) => {
      const k = Math.min(1, (now - t0) / 700)
      const v = start + (to - start) * (1 - Math.pow(1 - k, 3))
      from.current = v
      setShown(v)
      if (k < 1) frame = requestAnimationFrame(run)
    }
    frame = requestAnimationFrame(run)
    return () => cancelAnimationFrame(frame)
  }, [to])
  return shown
}

/** The board before anything is brought: how it works, and what it will look like. */
function How() {
  const example: { name: string; ms: number; how: string; check: ReactNode }[] = [
    {
      name: 'Story · recorded here',
      ms: 848_000,
      how: 'Recorded here',
      check: <Ev tone="blue">Clean</Ev>,
    },
    {
      name: 'podcast_ep3.m4a',
      ms: 1_300_000,
      how: 'Uploaded',
      check: <Ev tone="gold">Noise behind you</Ev>,
    },
    {
      name: 'live_talk_march.mp4',
      ms: 845_000,
      how: 'Uploaded',
      check: <Ev tone="blue">Clean</Ev>,
    },
  ]
  return (
    <section className="ts-board ts-panel tr-board" aria-label="How it works">
      <div className="ts-bh">
        <h2>How it works</h2>
        <span className="ts-sp" />
        <small>Burmese for now</small>
      </div>
      <div className="vc-steps">
        <div className="vc-step">
          <Ev tone="gold">1</Ev>
          <b>Bring 10 minutes of you</b>
          <small>
            Read our script pages aloud, or add talks and videos of you with what you said. 30
            minutes is good, 2 hours is best.
          </small>
        </div>
        <div className="vc-step">
          <Ev tone="blue">2</Ev>
          <b>Lumina checks each one</b>
          <small>
            Level and room, as it comes in. Noise can be taken out. Each is cut into sentences.
          </small>
        </div>
        <div className="vc-step">
          <Ev tone="violet">3</Ev>
          <b>Approved, then trained</b>
          <small>
            Our team looks at it by hand, then it trains when our machine is free. It can take a few
            days; we tell you when its four versions are ready to hear.
          </small>
        </div>
      </div>
      <div className="ts-bh vc-exh">
        <span className="ts-kick">Example</span>
        <span className="ts-sp" />
        <small>50 min · good to train</small>
      </div>
      <div className="tr-recs">
        {example.map((r) => (
          <div key={r.name} className="tr-rec tr-pre">
            <span className="tr-dot" aria-hidden="true" />
            <span className="tr-n">
              <b>{r.name}</b>
              <small>
                {formatLength(r.ms)} · {r.how} · Today
              </small>
            </span>
            <span className="tr-r">{r.check}</span>
          </div>
        ))}
      </div>
      <span className="ts-grow" />
      <div className="ts-hint">
        <Ev tone="violet">Tip</Ev>
        <span>
          A quiet room and the same microphone each time. Talk the way you talk in your videos.
        </span>
      </div>
    </section>
  )
}

/** The agreement, before anything is kept. */
function Consent({
  text,
  then,
  busy,
  onAgree,
  onBack,
}: {
  text: string
  then: 'record' | 'upload' | null
  busy: boolean
  onAgree: () => void
  onBack: () => void
}) {
  const [ok, setOk] = useState(false)
  return (
    <section className="ts-board ts-panel tr-board" aria-label="Before anything is kept">
      <div className="ts-bh">
        <h2>Before anything is kept</h2>
        <Ev tone="violet">Your voice</Ev>
      </div>
      <div className="tr-consent">
        <h3>This voice is yours, and only yours</h3>
        <p>{text}</p>
        <button
          type="button"
          className="tr-check"
          role="checkbox"
          aria-checked={ok}
          onClick={() => setOk((x) => !x)}
        >
          <i>
            <IconTick />
          </i>
          <span>It is my own voice in every recording, or I have the speaker’s permission.</span>
        </button>
        <div className="ts-edrow">
          <button type="button" className="ts-go ts-go-sm" disabled={!ok || busy} onClick={onAgree}>
            {busy
              ? 'Saving…'
              : `Agree and ${then === 'record' ? 'start recording' : 'choose files'}`}
          </button>
          <button type="button" className="ts-link" onClick={onBack}>
            Not now
          </button>
        </div>
      </div>
      <span className="ts-grow" />
    </section>
  )
}

/**
 * The script page: tabs of our pages and the creator's own, the paragraph being read lit, its
 * words lighting up at their pace while the microphone hears them speak and waiting while they
 * are quiet — pacing, not recognition: no browser hears Burmese. Where each paragraph began is
 * kept with the recording, so the training machine can line the words up with the voice.
 */
function RecordPage({
  scripts,
  onLive,
  onDone,
}: {
  scripts: ScriptOut[]
  onLive: (live: boolean) => void
  onDone: () => void
}) {
  const add = useAddRecording()
  const [tab, setTab] = useState(scripts[0]?.key ?? 'own')
  const [own, setOwn] = useState('')
  const [phase, setPhase] = useState<'ready' | 'live' | 'saving'>('ready')
  const [para, setPara] = useState(0)
  const [word, setWord] = useState(0)
  const [heard, setHeard] = useState(0)
  const [elapsed, setElapsed] = useState(0)
  const [checks, setChecks] = useState<{ level: boolean; room: boolean }>({
    level: true,
    room: true,
  })
  const [share, setShare] = useState(0)
  const [problem, setProblem] = useState<string | null>(null)
  const rec = useRef<Recorder | null>(null)
  const level = useRef(0)
  const marks = useRef<Mark[]>([])
  const started = useRef(0)
  const spoke = useRef(0)
  const loudAt = useRef(0)
  const recent = useRef<{ lv: number; t: number }[]>([])
  const box = useRef<HTMLDivElement>(null)

  const paragraphs = useMemo(() => {
    if (tab !== 'own') return scripts.find((s) => s.key === tab)?.paragraphs ?? []
    const said = own
      .split(/(?<=[။?!.])\s+|\n+/)
      .map((s) => s.trim())
      .filter(Boolean)
    const out: string[] = []
    for (let i = 0; i < said.length; i += 4) out.push(said.slice(i, i + 4).join(' '))
    return out
  }, [scripts, tab, own])
  const words = useMemo(
    () => (paragraphs[para] ?? '').split(/\s+/).filter(Boolean),
    [paragraphs, para],
  )

  const now = () => Date.now() - started.current
  const moveTo = useCallback(
    (k: number) => {
      setPara(k)
      setWord(0)
      spoke.current = 0
      if (phase === 'live' && paragraphs[k])
        marks.current.push({ at_ms: now(), text: paragraphs[k] })
    },
    [phase, paragraphs],
  )

  //: The page follows the reader: only the script scrolls, never the window.
  useEffect(() => {
    const el = box.current?.querySelector<HTMLElement>('[data-now]')
    const b = box.current
    if (el && b)
      b.scrollTo({
        top: el.offsetTop - b.clientHeight / 2 + el.offsetHeight / 2,
        behavior: 'smooth',
      })
  }, [para])

  //: While live: the ring breathes with the voice, the words move at the reader's pace while
  //: they speak, and the level and the room are checked from what the microphone hears.
  useEffect(() => {
    if (phase !== 'live') return
    let smooth = 0
    let frame = 0
    const breathe = () => {
      smooth += (level.current - smooth) * 0.25
      if (level.current > SPEAKING) loudAt.current = Date.now()
      document.documentElement.style.setProperty('--lv', Math.min(1, smooth * 1.6).toFixed(3))
      frame = requestAnimationFrame(breathe)
    }
    frame = requestAnimationFrame(breathe)
    const tick = window.setInterval(() => {
      const lv = level.current
      const t = now()
      setElapsed(t)
      recent.current = [...recent.current.filter((x) => t - x.t < 3000), { lv, t }]
      if (Date.now() - loudAt.current < HOLD_MS) spoke.current += 100
      const speech = recent.current.filter((x) => x.lv > SPEAKING)
      const quiet = recent.current.filter((x) => x.lv <= SPEAKING)
      setChecks({
        level: speech.length < 5 || Math.max(...speech.map((x) => x.lv)) >= TOO_QUIET,
        room: quiet.length < 5 || quiet.reduce((a, x) => a + x.lv, 0) / quiet.length < NOISY_ROOM,
      })
    }, 100)
    return () => {
      cancelAnimationFrame(frame)
      window.clearInterval(tick)
      document.documentElement.style.removeProperty('--lv')
    }
  }, [phase])

  //: A word lit once enough speaking has passed for it: its length at reading pace.
  useEffect(() => {
    if (phase !== 'live' || (tab === 'own' && !paragraphs.length)) return
    const t = window.setInterval(() => {
      const w = words[word]
      if (!w) return
      const need = Math.max(220, (w.length / READ_CPS) * 1000)
      if (spoke.current < need) return
      spoke.current -= need
      if (/[။?!]$/.test(w)) setHeard((h) => h + 1)
      if (word + 1 < words.length) setWord(word + 1)
      else if (para + 1 < paragraphs.length) moveTo(para + 1)
      else setWord(words.length)
    }, 80)
    return () => window.clearInterval(t)
  }, [phase, words, word, para, paragraphs.length, moveTo, tab])

  //: Leaving the page mid-take loses it: the browser asks first.
  useEffect(() => {
    if (phase !== 'live') return
    const stay = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', stay)
    return () => window.removeEventListener('beforeunload', stay)
  }, [phase])
  useEffect(() => () => rec.current?.release(), [])
  useEffect(() => onLive(phase === 'live'), [phase, onLive])

  const start = async () => {
    setProblem(null)
    const r = new Recorder()
    rec.current = r
    try {
      await r.start((lv) => (level.current = lv), { raw: true })
    } catch {
      r.release()
      setProblem('No microphone found. Allow it in the browser, or add recordings instead.')
      return
    }
    started.current = Date.now()
    marks.current = paragraphs[para] ? [{ at_ms: 0, text: paragraphs[para] }] : []
    spoke.current = 0
    setHeard(0)
    setElapsed(0)
    setPhase('live')
  }
  const stop = async () => {
    const r = rec.current
    if (!r) return
    const length = now()
    setPhase('saving')
    const blob = await r.stop()
    rec.current = null
    if (length < 20_000) {
      setProblem('That was under 20 seconds, too short to use. Read on for longer.')
      setPhase('ready')
      return
    }
    const page =
      tab === 'own' ? 'Your own script' : (scripts.find((s) => s.key === tab)?.name ?? 'Script')
    add.mutate(
      {
        file: fileFor(blob),
        how: 'recorded',
        name: `${page} · recorded here`,
        script: tab,
        marks: marks.current,
        onProgress: setShare,
      },
      {
        onSuccess: onDone,
        onError: (err) => {
          setProblem(messageOf(err, 'That recording could not be kept. Try again.'))
          setPhase('ready')
        },
      },
    )
  }

  return (
    <section className="ts-board ts-panel tr-board" aria-label="Read aloud">
      <div className="ts-bh">
        <h2>Read aloud</h2>
        <span className="ts-sp" />
        {phase === 'live' ? (
          <span className="tr-live" aria-live="polite">
            {checks.level ? (
              <Ev tone="blue">Level good</Ev>
            ) : (
              <Ev tone="gold">A little quiet · come closer</Ev>
            )}
            {checks.room ? <Ev tone="blue">Quiet room</Ev> : <Ev tone="gold">Noise behind you</Ev>}
          </span>
        ) : (
          <small>Pick any page. Your words or ours both work.</small>
        )}
      </div>
      <div className="tr-tabs" role="group" aria-label="Script">
        {[...scripts.map((s) => [s.key, s.name] as const), ['own', 'Your own script'] as const].map(
          ([k, name]) => (
            <button
              key={k}
              type="button"
              className="tr-tab"
              aria-pressed={tab === k}
              disabled={phase === 'saving' || (phase === 'live' && k === 'own' && !own.trim())}
              onClick={() => {
                setTab(k)
                setPara(0)
                setWord(0)
                spoke.current = 0
                const first = k === 'own' ? null : scripts.find((s) => s.key === k)?.paragraphs[0]
                if (phase === 'live' && first) marks.current.push({ at_ms: now(), text: first })
              }}
            >
              {name}
            </button>
          ),
        )}
      </div>
      {tab === 'own' && phase !== 'live' ? (
        <div className="tr-prompter">
          <textarea
            className="tr-own"
            lang="my"
            value={own}
            placeholder="Paste a script you would say in your videos, then start and read it out."
            onChange={(e) => setOwn(e.target.value)}
          />
        </div>
      ) : (
        <div className="tr-prompter" ref={box}>
          {paragraphs.map((p, k) => (
            <p
              key={k}
              className="tr-para"
              lang="my"
              data-now={k === para || undefined}
              data-read={k < para || undefined}
              onClick={() => moveTo(k)}
            >
              {k === para && phase === 'live'
                ? words.map((w, j) => (
                    <span key={j}>
                      <span
                        className="tr-w"
                        data-h={j < word || undefined}
                        data-cur={j === word || undefined}
                      >
                        {w}
                      </span>{' '}
                    </span>
                  ))
                : p}
            </p>
          ))}
        </div>
      )}
      {problem ? (
        <p className="vx-problem" role="alert">
          {problem}
        </p>
      ) : null}
      <div className="tr-recbar">
        <span
          className="tr-orb tr-glow"
          data-live={phase === 'live' || undefined}
          aria-hidden="true"
        >
          <i>
            <IconMic />
          </i>
        </span>
        <span className="tr-rt">
          <span className="tr-big">{formatLength(elapsed)}</span>
          <small>
            {phase === 'saving'
              ? share < 1
                ? `Saving · ${Math.round(share * 100)}%`
                : 'Checking it…'
              : `${heard} ${heard === 1 ? 'sentence' : 'sentences'} read`}
          </small>
        </span>
        <span className="ts-fine tr-rnote">
          {phase === 'live'
            ? 'The words follow your voice as you read · tap a paragraph to jump'
            : 'Read on without stopping, a page or two at a time. Stop whenever you like.'}
        </span>
        {phase === 'live' ? (
          <button type="button" className="ts-go ts-go-sm" onClick={() => void stop()}>
            <IconStop />
            Stop and keep
          </button>
        ) : (
          <button
            type="button"
            className="ts-go ts-go-sm"
            disabled={phase === 'saving' || !paragraphs.length || !Recorder.supported()}
            onClick={() => void start()}
          >
            {phase === 'saving' ? <span className="tts-spin" /> : <IconMic />}
            {phase === 'saving' ? 'Keeping it' : 'Start recording'}
          </button>
        )}
      </div>
    </section>
  )
}

/** What each check means for the creator, and whether a recording counts. */
function Check({ r }: { r: RecordingOut }) {
  const denoise = useEditRecording()
  if (r.check === 'clean') return <Ev tone="blue">Clean</Ev>
  if (r.check === 'noise')
    return (
      <>
        <Ev tone="gold">Noise behind you</Ev>
        <button
          type="button"
          className="tr-sw"
          role="switch"
          aria-checked={r.denoise}
          disabled={denoise.isPending}
          onClick={() => denoise.mutate({ id: r.id, denoise: !r.denoise })}
        >
          <i />
          Remove noise
        </button>
      </>
    )
  if (r.check === 'quiet') return <Ev tone="gold">Too quiet · closer next time</Ev>
  if (r.check === 'loud') return <Ev tone="gold">Too loud · further next time</Ev>
  return (
    <Ev tone="violet">
      {r.check === 'short' ? 'Too short · not counted' : 'No speech · not counted'}
    </Ev>
  )
}

/** An upload's script: what was said in it, as it was said — what the voice is learned from. */
function Script({ r, onClose }: { r: RecordingOut; onClose: () => void }) {
  const edit = useEditRecording()
  const [text, setText] = useState('')
  const box = useRef<HTMLDivElement>(null)
  const file = useRef<HTMLInputElement>(null)
  //: Opened at the foot of a board that scrolls: brought into view, its button too.
  useEffect(() => {
    void box.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [])
  return (
    <div className="tr-script" ref={box}>
      <textarea
        lang="my"
        value={text}
        rows={3}
        aria-label={`What you said in ${r.name}`}
        placeholder={
          r.script_chars
            ? 'Paste the whole script again to change it.'
            : 'Paste what you said in it, as you said it: the script of the video, or the notes you read.'
        }
        onChange={(e) => setText(e.target.value)}
      />
      <input
        ref={file}
        type="file"
        accept=".txt,text/plain"
        hidden
        onChange={(e) => {
          const f = e.target.files?.[0]
          e.target.value = ''
          if (f) void f.text().then((t) => setText(t.trim()))
        }}
      />
      <div className="ts-edrow">
        <button
          type="button"
          className="ts-go ts-go-sm"
          disabled={!text.trim() || edit.isPending}
          onClick={() => edit.mutate({ id: r.id, text: text.trim() }, { onSuccess: onClose })}
        >
          {edit.isPending ? 'Saving…' : 'Save its script'}
        </button>
        <button type="button" className="ts-chip ts-chip-sm" onClick={() => file.current?.click()}>
          Choose a .txt file
        </button>
        <button type="button" className="ts-link" onClick={onClose}>
          Later
        </button>
        <span className="ts-fine">
          Only words you really said are learned from. Parts not in the script are passed over.
        </span>
      </div>
      {edit.isError ? (
        <p className="vx-problem" role="alert">
          {messageOf(edit.error, 'That could not be saved. Try again.')}
        </p>
      ) : null}
    </div>
  )
}

/** A script chosen as a file. */
const isText = (f: File) => f.type === 'text/plain' || /\.txt$/i.test(f.name)
/** A file's name without its extension, for pairing a script with its recording. */
const stem = (name: string) =>
  name
    .replace(/\.[^.]+$/, '')
    .trim()
    .toLowerCase()

/** Whether an upload still waits for its words to count. */
const needsScript = (r: RecordingOut) =>
  r.how === 'uploaded' && !r.counts && r.check !== 'short' && r.check !== 'silent'

function Recordings({
  st,
  pending,
  scripting,
  onScripting,
  onView,
}: {
  st: TrainingOut
  pending: Pending[]
  /** The upload whose script is being written. */
  scripting: string | null
  onScripting: (id: string | null) => void
  onView?: (v: 'recordings' | 'versions') => void
}) {
  const drop = useDropRecording()
  const [asking, setAsking] = useState<string | null>(null)
  const locked = st.status === 'review' || st.status === 'queued' || st.status === 'training'
  return (
    <section className="ts-board ts-panel tr-board" aria-label="Your recordings">
      <div className="ts-bh">
        <h2>Your recordings</h2>
        <Ev tone="blue">{st.recordings.length}</Ev>
        <span className="ts-sp" />
        {onView ? (
          <Switch on="recordings" onView={onView} count={st.recordings.length} />
        ) : (
          <small>Checked as they come in</small>
        )}
      </div>
      <div className="tr-recs ts-lines">
        {pending.map((p) => (
          <div key={p.key} className="tr-rec" data-fresh>
            <span className="tr-dot">
              <span className="tts-spin" />
            </span>
            <span className="tr-n">
              <b>{p.name}</b>
              <small>
                {p.share < 1 ? `Adding · ${Math.round(p.share * 100)}%` : 'Checking it…'}
              </small>
            </span>
            <span className="tr-r" />
          </div>
        ))}
        {st.recordings.map((r) => (
          <div key={r.id} className="tr-recw">
            <div
              className="tr-rec"
              data-fresh={Date.now() - Date.parse(r.created_at) < 8000 || undefined}
            >
              <Play id={`rec:${r.asset_id}`} src={assetUrl(r.asset_id)} label={r.name} size="md" />
              <span className="tr-n">
                <b>{r.name}</b>
                <small>
                  {formatLength(r.ms)}
                  {r.counts ? ` · ≈ ${r.sentences ?? 0} sentences` : ''} ·{' '}
                  {r.how === 'recorded' ? 'Recorded here' : 'Uploaded'} · {ago(r.created_at)}
                  {r.how === 'uploaded' && r.script_chars ? (
                    <>
                      {' · with its script · '}
                      <button
                        type="button"
                        className="ts-link"
                        disabled={locked}
                        onClick={() => onScripting(r.id)}
                      >
                        Change
                      </button>
                    </>
                  ) : null}
                </small>
              </span>
              <span className="tr-r">
                {needsScript(r) ? (
                  <>
                    <Ev tone="gold">Needs its script</Ev>
                    {locked ? null : (
                      <button
                        type="button"
                        className="ts-chip ts-chip-sm"
                        onClick={() => onScripting(r.id)}
                      >
                        Add what you said
                      </button>
                    )}
                  </>
                ) : (
                  <Check r={r} />
                )}
                {locked ? null : asking === r.id ? (
                  <>
                    <button
                      type="button"
                      className="ts-link tr-bad"
                      disabled={drop.isPending}
                      onClick={() => drop.mutate(r.id, { onSettled: () => setAsking(null) })}
                    >
                      Delete for good
                    </button>
                    <button type="button" className="ts-link" onClick={() => setAsking(null)}>
                      Keep
                    </button>
                  </>
                ) : (
                  <button type="button" className="ts-link" onClick={() => setAsking(r.id)}>
                    Remove
                  </button>
                )}
              </span>
            </div>
            {scripting === r.id && !locked ? (
              <Script r={r} onClose={() => onScripting(null)} />
            ) : null}
          </div>
        ))}
      </div>
    </section>
  )
}

/** Between the versions and the recordings, once there are versions. */
function Switch({
  on,
  onView,
  count,
}: {
  on: 'recordings' | 'versions'
  onView: (v: 'recordings' | 'versions') => void
  count: number
}) {
  return (
    <div className="ts-seg ts-seg-sm" role="group" aria-label="Show">
      <button type="button" aria-pressed={on === 'versions'} onClick={() => onView('versions')}>
        Versions
      </button>
      <button type="button" aria-pressed={on === 'recordings'} onClick={() => onView('recordings')}>
        Recordings · {count}
      </button>
    </div>
  )
}

/** The versions training hands back, one an hour: heard on the same sentence, one chosen. */
function Versions({
  st,
  sample,
  onView,
  onTry,
}: {
  st: TrainingOut
  sample: string
  onView: (v: 'recordings' | 'versions') => void
  onTry: () => void
}) {
  const choose = useChooseTrained()
  const busy = st.status === 'review' || st.status === 'queued' || st.status === 'training'
  const made = busy ? (st.made ?? 0) : 4
  const each = Math.max(0, Math.min(1, ((st.progress ?? 0) - 0.05) / 0.93)) * 4
  return (
    <section className="ts-board ts-panel tr-board" aria-label="Versions">
      <div className="ts-bh">
        <h2>{busy ? 'Hear each version' : 'Choose the one most like you'}</h2>
        <Ev tone={busy ? 'gold' : 'blue'}>
          {busy ? (st.status === 'training' ? 'Live' : 'Waiting') : 'Ready'}
        </Ev>
        <span className="ts-sp" />
        <Switch on="versions" onView={onView} count={st.recordings.length} />
      </div>
      <div className="tr-say">
        <small>Each version says</small>
        <span lang="my">{sample}</span>
      </div>
      <div className="tr-vers">
        {[1, 2, 3, 4].map((k) => {
          const v = st.versions.find((x) => x.version === k)
          const ready = v && (!busy || k <= made)
          const now = busy && st.status === 'training' && k === made + 1
          const share = now ? Math.max(0, Math.min(1, each - made)) : 0
          return (
            <div
              key={k}
              className="tr-ver"
              data-state={ready ? 'ready' : now ? 'now' : 'wait'}
              data-chosen={(v && st.chosen === v.voice) || undefined}
            >
              <div className="tr-vh">
                <b>Version {k}</b>
                {v && st.chosen === v.voice ? (
                  <Ev tone="gold">Yours</Ev>
                ) : now ? (
                  <span className="tts-spin" />
                ) : null}
              </div>
              <small>
                {ready
                  ? `After ${k} ${k === 1 ? 'hour' : 'hours'} of training`
                  : now
                    ? `Training · ${Math.round(share * 100)}%`
                    : st.status === 'review' || st.status === 'queued'
                      ? 'Waiting to start'
                      : `In about ${k - made} h`}
              </small>
              {ready && v ? (
                <div className="tr-vrow">
                  <Play
                    id={`version:${v.voice}`}
                    src={async () => (await tryMyVoice(TRAINED_IN, sample, v.voice)).url}
                    label={`version ${k}`}
                    size="md"
                  />
                  {st.chosen === v.voice ? (
                    <span className="ts-fine">In every task</span>
                  ) : (
                    <button
                      type="button"
                      className="ts-chip"
                      disabled={choose.isPending}
                      onClick={() => choose.mutate(v.voice)}
                    >
                      Use this one
                    </button>
                  )}
                </div>
              ) : (
                <div className="tr-pb">
                  <i style={{ width: `${Math.round(share * 100)}%` }} />
                </div>
              )}
            </div>
          )
        })}
      </div>
      <span className="ts-grow" />
      <div className="ts-hint">
        {st.status === 'failed' || st.error ? (
          <>
            <Ev tone="gold">Stopped</Ev>
            <span>{st.error || 'Training stopped.'} Nothing was charged.</span>
          </>
        ) : st.chosen ? (
          <>
            <Ev tone="blue">Next</Ev>
            <span className="vc-next">
              Your voice is in Text to Speech, the Voice Changer, Dub and Narrate now.
            </span>
            <span className="ts-sp" />
            <button type="button" className="ts-go ts-go-sm" onClick={onTry}>
              Try it
            </button>
          </>
        ) : (
          <>
            <Ev tone="violet">Tip</Ev>
            <span>
              Listen to each on the same sentence. Later is not always better: pick the one that
              sounds most like you.
            </span>
          </>
        )}
      </div>
    </section>
  )
}

/** Beside the board: the creator's voice, how to record well, the quicker way in, and cost. */
function Side({ st, onQuick }: { st: TrainingOut | undefined; onQuick: () => void }) {
  const forget = useForgetTraining()
  const [asking, setAsking] = useState(false)
  const chosen = st?.versions.find((v) => v.voice === st.chosen)
  const line = chosen
    ? `Version ${chosen.version} · in use`
    : st?.status === 'training'
      ? 'Training on our machines'
      : st?.status === 'review' || st?.status === 'queued'
        ? 'Waiting to be trained'
        : st?.versions.length
          ? 'Ready to choose'
          : 'Not trained yet'
  const anything = Boolean(st?.recordings.length || st?.versions.length)
  return (
    <aside className="ts-insp ts-panel" aria-label="Your voice">
      <section>
        <span className="ts-kick">Your voice</span>
        <div className="ts-vcard">
          <div className="ts-vtop">
            <span className="ts-av tr-me">
              <IconMic />
            </span>
            <span className="ts-vn">
              <b>My Burmese voice</b>
              <small>{line}</small>
            </span>
          </div>
          <div className="ts-vrow">
            <Ev tone="gold">Only you</Ev>
            <span className="ts-sp" />
            {anything ? (
              asking ? (
                <>
                  <button
                    type="button"
                    className="ts-link tr-bad"
                    disabled={forget.isPending}
                    onClick={() => forget.mutate(undefined, { onSettled: () => setAsking(false) })}
                  >
                    Delete all
                  </button>
                  <button type="button" className="ts-link" onClick={() => setAsking(false)}>
                    Keep
                  </button>
                </>
              ) : (
                <button type="button" className="ts-link" onClick={() => setAsking(true)}>
                  Delete
                </button>
              )
            ) : (
              <span className="ts-fine">Delete it any time</span>
            )}
          </div>
        </div>
      </section>
      <section>
        <span className="ts-kick">Good recordings</span>
        <ul className="tr-tips">
          <li>A quiet room, no music</li>
          <li>The same microphone each time</li>
          <li>Talk as you do in your videos</li>
        </ul>
      </section>
      <section>
        <span className="ts-kick">Right now instead</span>
        <div className="tr-alt">
          <span className="tr-n">
            <b>Quick copy</b>
            <small>30 s to 3 min of you · any language</small>
          </span>
          <button type="button" className="ts-chip ts-chip-sm" onClick={onQuick}>
            Start
          </button>
        </div>
      </section>
      <section className="ts-costrow">
        <span className="ts-kick">Cost</span>
        <div className="ts-cost">
          <b>Free</b>
          <span>trained on our own machines</span>
        </div>
      </section>
    </aside>
  )
}

/** The creator's voices first, then Lumina's, ready now; all of them a press away. */
function Shelf({
  voices,
  language,
  browsing,
  onBrowse,
}: {
  voices: VoiceOut[]
  language: string
  browsing: boolean
  onBrowse: (b: boolean) => void
}) {
  const remove = useDeleteVoice()
  const [asking, setAsking] = useState(false)
  const usable = voices.filter((v) => !v.unavailable)
  const mine = usable.filter((v) => v.mine)
  const ours = usable.filter((v) => v.house && !v.mine)
  const shown = [...mine, ...ours].slice(0, 3)
  if (!shown.length) return null
  return (
    <>
      <div className="ts-rowh">
        <h2>{mine.length ? 'Your voices' : 'Ready now'}</h2>
        <small>
          {mine.length ? 'Yours first, then ours' : 'Or use one of ours today'} ·{' '}
          <button type="button" className="ts-link" onClick={() => onBrowse(!browsing)}>
            {browsing ? 'Fewer' : `All ${usable.length}`}
          </button>
        </small>
      </div>
      {browsing ? (
        <Library voices={voices} language={language} />
      ) : (
        <div className="ts-recent">
          {shown.map((v) => {
            const clone = v.mine && v.id.startsWith('eleven')
            return (
              <div key={v.id} className="ts-rc">
                <span className="ts-rc-q tr-rcq">{voiceLine(v)}</span>
                <div className="ts-rc-f">
                  <Play
                    id={`sample:${v.id}:${language}`}
                    src={sampleOf(v, language)}
                    label={nameOf(v)}
                    size="md"
                  />
                  <span className="ts-rc-n">
                    <b>{nameOf(v)}</b>
                    <small>{v.mine ? 'Yours · only you' : 'Lumina voice'}</small>
                  </span>
                  {clone ? (
                    asking ? (
                      <button
                        type="button"
                        className="ts-link tr-bad"
                        disabled={remove.isPending}
                        onClick={() =>
                          remove.mutate(undefined, { onSettled: () => setAsking(false) })
                        }
                      >
                        Delete for good
                      </button>
                    ) : (
                      <button type="button" className="ts-link" onClick={() => setAsking(true)}>
                        Delete
                      </button>
                    )
                  ) : null}
                </div>
              </div>
            )
          })}
        </div>
      )}
    </>
  )
}

/** Every voice for this language, grouped as the picker groups them, each playable. */
function Library({ voices, language }: { voices: VoiceOut[]; language: string }) {
  const groups = grouped(voices)
  if (!groups.length)
    return (
      <div className="vx-empty">
        <b>No voices for this language yet</b>
        <small>Pick another language in Text to Speech.</small>
      </div>
    )
  return (
    <div className="vx-lib">
      {groups.map(([heading, vs]) => (
        <section key={heading}>
          <h4>{heading}</h4>
          <div className="vx-lib-grid">
            {vs.map((v) => (
              <div key={v.id} className="vx-row vx-row-sm">
                <Face id={v.id} name={nameOf(v)} />
                <span className="vx-ht">
                  <b>{nameOf(v)}</b>
                  <small>{voiceLine(v, false)}</small>
                </span>
                <Play
                  id={`sample:${v.id}:${language}`}
                  src={sampleOf(v, language)}
                  label={nameOf(v)}
                />
              </div>
            ))}
          </div>
        </section>
      ))}
    </div>
  )
}

const IconStop = () => (
  <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <rect x="6.5" y="6.5" width="11" height="11" rx="2" />
  </svg>
)
