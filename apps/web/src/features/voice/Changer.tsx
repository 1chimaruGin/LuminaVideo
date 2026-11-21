/**
 * Voice Changer, in the Studio's own style (the approved prototype, 21 Nov): Home's prompt bar
 * as the place a recording comes in, the round tool icons under it, then a board beside the
 * voice card, and what was changed before as cards.
 *
 * Before a recording: how it works, with an example. With one: the original, to hear as it is.
 * While it changes: Lumina listens, then says each part in the voice where it was said. Once
 * made: the original and the new voice side by side, any part heard, said again or fixed.
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'

import type { LanguageOut, UploadOut, VoiceOut } from '@lumina/client'

import { assetUrl, downloadUrl } from '../../api/client'
import { messageOf } from '../../api/errors'
import {
  useChange,
  useChanged,
  useDropReading,
  useUpload,
  useVoices,
  useWords,
} from '../../api/queries'
import { fileFor, Recorder } from '../../app/recorder'
import { ago, formatLength } from '../../app/time'
import { Select } from '../../ui/Select'
import { IconMic, IconUpload } from '../../ui/icons'
import { Play, usePlayer } from './audio'
import { Board, Ev, groupOf, IconDown, IconPause, IconPlay, Settings } from './Speech'
import {
  bareName,
  kindOf as voiceKind,
  languageGroups,
  nameOf,
  sampleOf,
  VoicePick,
} from './voices'
import './tts.css'
import './studio.css'

/** A change this new is marked as just made. */
const NEW_MS = 3 * 60_000

/** The voices a recording can be changed into: Lumina's, and the creator's own. */
function ours(voices: VoiceOut[]): VoiceOut[] {
  return voices.filter((v) => !v.unavailable && (v.mine || v.house))
}

/** The example on the empty board: words, and where in the recording each was said. Burmese
 *  from one of our own episodes; other languages see an English one. */
const EXAMPLE: Record<string, [string, number, number][]> = {
  my: [
    ['အမှန်က ဒီလိုပါ။', 0, 1100],
    ['ကျန်းမာတဲ့ လူကြီးတစ်ယောက်အတွက် ရေငတ်တာ နောက်မကျဘူး။', 1600, 5400],
    ['ကိုအာလာ့ ပုလင်းက သူမလိုတဲ့ သကြားကိုပဲ ပိုထည့်ပေးတာ။', 5900, 9600],
    [
      'ဒါပေမဲ့ တစ်နာရီနဲ့အထက် ချွေးရွှဲအောင် ပင်ပင်ပန်းပန်း လုပ်ပြီးရင်၊ ဒါမှမဟုတ် တကယ်ပူတဲ့နေမှာ တစ်နေကုန် အလုပ်ကြမ်းလုပ်ပြီးရင်တော့ ဒီအချိုရည်က အကူအညီ ဖြစ်တယ်။',
      10200,
      21600,
    ],
  ],
  en: [
    ["So here's what happened.", 0, 1100],
    ['I left the house at six, and the street was already full.', 1600, 5400],
    ['Nobody had told us the bridge was closed.', 5900, 9600],
    [
      'We walked the long way round, and honestly, it turned out to be the best part of the whole trip.',
      10200,
      21600,
    ],
  ],
}

export function Changer({
  language,
  languages,
  onLanguage,
  tools,
  onDub,
}: {
  language: string
  languages: LanguageOut[]
  onLanguage: (code: string) => void
  /** The studio's round tool icons, shown under the drop bar as on Home. */
  tools?: ReactNode
  /** Open Dub, to put the new voice on a video. */
  onDub?: () => void
}) {
  const voices = useVoices(language)
  const changed = useChanged()
  const change = useChange()
  const upload = useUpload()
  const drop = useDropReading('changed')
  const [source, setSource] = useState<UploadOut | null>(null)
  const [voice, setVoice] = useState<string | null>(null)
  const [open, setOpen] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [over, setOver] = useState(false)
  const [words, setWords] = useState(false)
  const picker = useRef<HTMLInputElement>(null)
  const all = useMemo(() => ours(voices.data ?? []), [voices.data])
  const everyVoice = useMemo(() => voices.data ?? [], [voices.data])
  const chosen = all.find((v) => v.id === voice) ?? null

  useEffect(() => setVoice(null), [language])
  useEffect(() => {
    if (!all.length) return
    if (!voice || !all.some((v) => v.id === voice))
      setVoice((all.find((v) => v.mine) ?? all.find((v) => v.house) ?? all[0]!).id)
  }, [all, voice])

  const minutes = source ? Math.max(1, Math.ceil(source.duration_ms / 60_000)) : 1
  const price = chosen ? minutes * (chosen.per_minute ?? 0) : null
  const names = new Map(everyVoice.map((v) => [v.id, nameOf(v)]))
  const nameFor = (id: string) => names.get(id) ?? bareName(id)
  const languageName = (code: string) => languages.find((l) => l.code === code)?.name ?? code

  const list = changed.data ?? []
  const working = list.find((x) => x.status === 'reading')
  //: A recording just added shows as it is; otherwise the one opened, or the newest.
  const shown = open
    ? (list.find((x) => x.id === open) ?? null)
    : source
      ? null
      : (working ?? list[0] ?? null)
  const rest = list.filter((x) => x !== shown).slice(0, 6)
  const again = !!shown && !!source && shown.source_asset_id === source.asset_id

  const take = async (file: File) => {
    setProblem(null)
    try {
      const up = await upload.mutateAsync(file)
      setSource(up)
      setOpen(null)
    } catch (err) {
      setProblem(messageOf(err, 'That file could not be added. Try another.'))
    }
  }

  const go = () => {
    if (!source || !voice || change.isPending) return
    setProblem(null)
    change.mutate(
      { asset_id: source.asset_id, language, voice, name: source.filename },
      {
        onSuccess: (made) => setOpen(made.id),
        onError: (err) => setProblem(messageOf(err, 'That could not be started. Try again.')),
      },
    )
  }

  return (
    <div className="ts">
      <div
        className="ts-ask vc-drop"
        data-over={over || undefined}
        onDragOver={(e) => {
          e.preventDefault()
          setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault()
          setOver(false)
          const file = e.dataTransfer.files[0]
          if (file) void take(file)
        }}
      >
        <Source
          source={source}
          busy={upload.isPending}
          languageName={languageName(language)}
          onPick={() => picker.current?.click()}
          onFile={(f) => void take(f)}
          onClear={() => {
            setSource(null)
            setOpen(null)
          }}
        />
        <input
          ref={picker}
          type="file"
          accept="audio/*,video/*"
          hidden
          onChange={(e) => {
            const file = e.target.files?.[0]
            if (file) void take(file)
            e.target.value = ''
          }}
        />
        <div className="ts-askbar">
          <Select
            className="vx-langbtn ts-chip ts-lang"
            label="Spoken in"
            value={language}
            groups={languageGroups(languages)}
            onChange={onLanguage}
          />
          <VoicePick voices={all} value={voice} language={language} onPick={setVoice} detail />
          <div className="ts-set">
            {words ? (
              <Settings
                language={language}
                text={shown?.text ?? ''}
                voice={chosen}
                onClose={() => setWords(false)}
              />
            ) : null}
          </div>
          <span className="ts-sp" />
          <span className="ts-meta">
            {source
              ? `${formatLength(source.duration_ms)} · in ${chosen ? nameOf(chosen) : '…'}`
              : 'Your recording, in our voice'}
          </span>
          {working ? (
            <button
              type="button"
              className="ts-go"
              data-busy
              disabled={drop.isPending}
              onClick={() => drop.mutate(working.id)}
            >
              <span className="tts-spin" />
              {working.lines.length
                ? `Part ${Math.min(working.done + 1, working.lines.length)} of ${working.lines.length}`
                : 'Listening'}{' '}
              · Stop
            </button>
          ) : (
            <button
              type="button"
              className="ts-go"
              disabled={!source || !voice || change.isPending}
              onClick={go}
            >
              {change.isPending ? 'Starting…' : again ? 'Change again' : 'Change voice'}
              {price ? <em>{price} credits</em> : null}
            </button>
          )}
        </div>
      </div>
      {problem ? (
        <p className="vx-problem" role="alert">
          {problem}
        </p>
      ) : null}
      {!all.length && voices.isSuccess ? (
        <p className="vx-quiet">
          None of our voices speaks {languageName(language)} yet. Make your own in Voice Creation.
        </p>
      ) : null}

      {tools}

      <div className="ts-week">
        {shown ? (
          <Board
            key={shown.id}
            made={shown}
            voiceName={nameFor(shown.voice)}
            languageName={languageName(shown.language)}
            perMinute={everyVoice.find((v) => v.id === shown.voice)?.per_minute ?? 0}
            fresh={shown === list[0] && Date.now() - Date.parse(shown.created_at) < NEW_MS}
            next={
              onDub ? (
                <div className="ts-hint">
                  <Ev tone="blue">Next</Ev>
                  <span className="vc-next">
                    Put it in a video: Dub keeps your pictures and swaps the voice for{' '}
                    {nameFor(shown.voice)}.
                  </span>
                  <span className="ts-sp" />
                  <button type="button" className="ts-go ts-go-sm" onClick={onDub}>
                    Use in a video
                  </button>
                </div>
              ) : null
            }
          />
        ) : source ? (
          <Original source={source} voiceName={chosen ? nameOf(chosen) : 'our voice'} />
        ) : (
          <How voiceName={chosen ? nameOf(chosen) : 'M1'} language={language} />
        )}
        <Side voice={chosen} language={language} price={price} onWords={() => setWords(true)} />
      </div>

      {rest.length ? (
        <>
          <div className="ts-rowh">
            <h2>Changed before</h2>
            <small>Play again, or open one to fix a part</small>
          </div>
          <div className="ts-recent">
            {rest.map((x) => (
              <div key={x.id} className="ts-rc">
                <button
                  type="button"
                  className="ts-rc-q"
                  lang={x.language}
                  onClick={() => {
                    setOpen(x.id)
                    setSource(null)
                  }}
                >
                  {x.text || x.source_name}
                </button>
                <div className="ts-rc-f">
                  {x.status === 'ready' && x.asset_id ? (
                    <Play
                      id={`speech:${x.asset_id}`}
                      src={assetUrl(x.asset_id)}
                      label="this recording"
                      size="md"
                    />
                  ) : (
                    <span className="tts-spin" />
                  )}
                  <span className="ts-rc-n">
                    <b>{x.source_name}</b>
                    <small>
                      In {nameFor(x.voice)} ·{' '}
                      {x.status === 'reading'
                        ? 'Being made…'
                        : x.status === 'failed'
                          ? 'Could not be made'
                          : formatLength(x.duration_ms)}{' '}
                      · {ago(x.created_at)}
                    </small>
                  </span>
                  {x.status === 'ready' && x.asset_id ? (
                    <a
                      className="ts-ib"
                      href={downloadUrl(
                        x.mp3_asset_id || x.asset_id,
                        `voice-${x.created_at.slice(0, 10)}`,
                      )}
                      aria-label="Download"
                    >
                      <IconDown />
                    </a>
                  ) : null}
                </div>
              </div>
            ))}
          </div>
        </>
      ) : null}
    </div>
  )
}

/** The top of the drop bar: what to bring, the microphone while recording, or the recording. */
function Source({
  source,
  busy,
  languageName,
  onPick,
  onFile,
  onClear,
}: {
  source: UploadOut | null
  busy: boolean
  languageName: string
  onPick: () => void
  onFile: (file: File) => void
  onClear: () => void
}) {
  const { playing, toggle } = usePlayer()
  const rec = useRef<Recorder | null>(null)
  const [recording, setRecording] = useState(false)
  const [level, setLevel] = useState(0)
  const [seconds, setSeconds] = useState(0)
  const [problem, setProblem] = useState<string | null>(null)

  useEffect(() => {
    if (!recording) return
    const t = window.setInterval(() => setSeconds((s) => s + 1), 1000)
    return () => window.clearInterval(t)
  }, [recording])
  useEffect(() => () => rec.current?.release(), [])

  const start = async () => {
    setProblem(null)
    const r = new Recorder()
    rec.current = r
    try {
      await r.start(setLevel)
      setSeconds(0)
      setRecording(true)
    } catch {
      r.release()
      setProblem('No microphone found. Allow it, or drop a recording instead.')
    }
  }
  const stop = async () => {
    const r = rec.current
    if (!r) return
    setRecording(false)
    onFile(fileFor(await r.stop()))
  }

  if (recording)
    return (
      <div className="vc-row">
        <button
          type="button"
          className="vc-ic vc-rec"
          aria-label="Stop recording"
          onClick={() => void stop()}
        >
          <IconStop />
        </button>
        <span className="vc-t">
          <b>Recording… {formatLength(seconds * 1000)}</b>
          <span className="vc-lvl" aria-hidden="true">
            <i style={{ width: `${Math.round(level * 100)}%` }} />
          </span>
        </span>
        <button type="button" className="ts-chip" onClick={() => void stop()}>
          <IconStop />
          Stop
        </button>
      </div>
    )

  if (source) {
    const id = `source:${source.asset_id}`
    const on = playing === id
    return (
      <div className="vc-row">
        <button
          type="button"
          className="vc-ic vc-on"
          aria-label={on ? 'Pause your recording' : 'Play your recording'}
          onClick={() => toggle(id, assetUrl(source.asset_id))}
        >
          {on ? <IconPause /> : <IconPlay />}
        </button>
        <span className="vc-t">
          <b>{source.filename || 'Your recording'}</b>
          <small>
            {formatLength(source.duration_ms)} · {languageName}
          </small>
        </span>
        <button type="button" className="ts-chip" onClick={onClear}>
          Replace
        </button>
      </div>
    )
  }

  return (
    <div className="vc-row">
      <button
        type="button"
        className="vc-ic"
        aria-label="Choose a file"
        disabled={busy}
        onClick={onPick}
      >
        {busy ? <span className="tts-spin" /> : <IconUpload />}
      </button>
      <span className="vc-t">
        <b>{busy ? 'Adding your recording…' : 'Drop a recording, or record one'}</b>
        <small>
          Audio or video, up to 10 minutes. The same words and timing come back in the voice you
          choose.
        </small>
        {problem ? <span className="vx-problem">{problem}</span> : null}
      </span>
      <button type="button" className="ts-chip" disabled={busy} onClick={onPick}>
        Choose a file
      </button>
      {Recorder.supported() ? (
        <button type="button" className="ts-chip" disabled={busy} onClick={() => void start()}>
          <IconMic />
          Record
        </button>
      ) : null}
    </div>
  )
}

/** The three steps from a recording to the new voice; `added` once one is in. */
function Steps({ voiceName, added }: { voiceName: string; added?: boolean }) {
  return (
    <div className="vc-steps">
      <div className="vc-step" data-done={added || undefined}>
        <Ev tone="gold">{added ? 'Done' : '1'}</Ev>
        <b>Bring a recording</b>
        <small>A take, a voice note, a video. One person speaking.</small>
      </div>
      <div className="vc-step">
        <Ev tone="blue">2</Ev>
        <b>Lumina hears it</b>
        <small>Every word, and the moment it was said.</small>
      </div>
      <div className="vc-step">
        <Ev tone="violet">3</Ev>
        <b>Said in {voiceName}</b>
        <small>Each part in its own place, so it still fits your video.</small>
      </div>
    </div>
  )
}

/** The board before anything is changed: the three steps, and an example of what comes back. */
function How({ voiceName, language }: { voiceName: string; language: string }) {
  const example = EXAMPLE[language] ?? EXAMPLE.en!
  const lang = EXAMPLE[language] ? language : 'en'
  return (
    <section className="ts-board ts-panel" aria-label="How it works">
      <div className="ts-bh">
        <h2>How it works</h2>
        <span className="ts-sp" />
        <small>About a minute for a minute of you</small>
      </div>
      <Steps voiceName={voiceName} />
      <div className="ts-bh vc-exh">
        <span className="ts-kick">Example</span>
        <span className="ts-sp" />
        <small>interview_take2.m4a · in {voiceName}</small>
      </div>
      <div className="ts-track ts-track-pre">
        {example.map(([, a, b]) => (
          <span key={a} className="ts-s" style={{ flex: b - a }}>
            <em>{formatLength(a)}</em>
          </span>
        ))}
      </div>
      <div className="ts-lines">
        {example.slice(0, 3).map(([t, a, b]) => (
          <div key={a} className="ts-ln ts-ln-pre">
            <span className="ts-t">{formatLength(a)}</span>
            <span className="ts-tx" lang={lang}>
              {t}
            </span>
            <span className="ts-r">{formatLength(b - a)}</span>
          </div>
        ))}
      </div>
      <span className="ts-grow" />
      <div className="ts-hint">
        <Ev tone="violet">Tip</Ev>
        <span>
          One person speaking, little noise behind. Only our voices and your own can change a
          recording.
        </span>
      </div>
    </section>
  )
}

/** The board with a recording added: heard as it is, before it is changed. */
function Original({ source, voiceName }: { source: UploadOut; voiceName: string }) {
  const { playing, at, toggle, seek } = usePlayer()
  const id = `source:${source.asset_id}`
  const on = playing === id
  const length = source.duration_ms
  const t = on ? at * length : 0
  const from = (to: number) => {
    if (on) return seek(to)
    toggle(id, assetUrl(source.asset_id))
    window.setTimeout(() => seek(to), 250)
  }
  return (
    <section className="ts-board ts-panel" aria-label="Your recording">
      <div className="ts-bh">
        <h2>Your recording</h2>
        <Ev tone="violet">Original</Ev>
        <span className="ts-sp" />
        <small>{formatLength(length)}</small>
      </div>
      <div
        className="ts-track"
        role="slider"
        tabIndex={0}
        aria-label="Where in your recording"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(at * 100)}
        onClick={(e) => {
          const r = e.currentTarget.getBoundingClientRect()
          from(Math.max(0, Math.min(0.999, (e.clientX - r.left) / r.width)))
        }}
      >
        <span className="ts-s" style={{ flex: 1 }} data-now={on || undefined}>
          <u style={{ width: `${on ? at * 100 : 0}%` }} />
          <em>0:00</em>
        </span>
        {on ? <span className="ts-now" style={{ left: `${at * 100}%` }} /> : null}
      </div>
      <div className="ts-ctl">
        <button
          type="button"
          className="ts-play"
          aria-label={on ? 'Pause' : 'Play'}
          onClick={() => toggle(id, assetUrl(source.asset_id))}
        >
          {on ? <IconPause /> : <IconPlay />}
        </button>
        <span className="ts-time">
          {formatLength(t)} / {formatLength(length)}
        </span>
        <span className="ts-sp" />
        <span className="ts-fine">Hear it as it is, then change it</span>
      </div>
      <Steps voiceName={voiceName} added />
      <span className="ts-grow" />
      <div className="ts-hint">
        <Ev tone="gold">Ready</Ev>
        <span>
          Press <b>Change voice</b>. We find what was said, then say each part in {voiceName} where
          it was said.
        </span>
      </div>
    </section>
  )
}

/** Beside the board, as Home's side card: the voice, the timing promise, how words are said,
 *  and what it costs. */
function Side({
  voice,
  language,
  price,
  onWords,
}: {
  voice: VoiceOut | null
  language: string
  price: number | null
  onWords: () => void
}) {
  const words = useWords()
  const mine = (words.data?.mine ?? []).filter((w) => w.language === language)
  const lumina = words.data?.lumina[language] ?? []
  const shown = [...mine, ...lumina].slice(0, 2)
  const more = mine.length + lumina.length - shown.length
  const [group, tone] = groupOf(voice ?? undefined)
  return (
    <aside className="ts-insp ts-panel" aria-label="Voice">
      <section>
        <span className="ts-kick">Say it in</span>
        {voice ? (
          <div className="ts-vcard">
            <div className="ts-vtop">
              <span className="ts-av">{(nameOf(voice)[0] ?? '·').toUpperCase()}</span>
              <span className="ts-vn">
                <b>{nameOf(voice)}</b>
                <small>{voiceKind(voice)}</small>
              </span>
              <button
                type="button"
                className="ts-chip ts-chip-sm"
                onClick={() =>
                  document.querySelector<HTMLButtonElement>('.ts-ask .vx-pill')?.click()
                }
              >
                Change
              </button>
            </div>
            <div className="ts-vrow">
              <Play
                id={`sample:${voice.id}:${language}`}
                src={sampleOf(voice, language)}
                label={nameOf(voice)}
                size="line"
              />
              <span className="ts-fine ts-nowrap">Sample</span>
              <span className="ts-sp" />
              <Ev tone={tone}>{group}</Ev>
            </div>
          </div>
        ) : (
          <p className="ts-fine">None of our voices speaks this language yet.</p>
        )}
      </section>
      <section>
        <span className="ts-kick">Keeps your timing</span>
        <p className="ts-fine">
          Each part starts where you said it. One that runs long is gently sped up, never cut.
        </p>
      </section>
      <section>
        <span className="ts-kick ts-kick-row">
          How words are said
          <button type="button" className="ts-link" data-words onClick={onWords}>
            {more > 0 ? `All ${mine.length + lumina.length}` : 'Add'}
          </button>
        </span>
        {shown.length ? (
          shown.map((w) => (
            <div key={`${w.written}:${w.say}`} className="ts-wr">
              <span lang={w.language}>{w.written}</span>
              <span className="ts-ar">→</span>
              <span className="ts-say" lang={w.language}>
                {w.say}
              </span>
            </div>
          ))
        ) : (
          <p className="ts-fine">Tell the voice how to say a name it gets wrong.</p>
        )}
      </section>
      <section className="ts-costrow">
        <span className="ts-kick">Cost</span>
        <div className="ts-cost">
          <b>{price ?? '—'}</b>
          <span>credits · per started minute</span>
        </div>
      </section>
    </aside>
  )
}

const IconStop = () => (
  <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <rect x="6.5" y="6.5" width="11" height="11" rx="2" />
  </svg>
)
