/**
 * Text to Speech, in the Studio's own style (the approved prototype, 22 Nov): Home's prompt bar
 * as the script box, the round tool icons under it, then the reading on a board beside an
 * inspector — voice, pause, how words are said, cost — and the readings before as cards.
 *
 * Before reading, the board previews the script: a line a sentence, each with its expected
 * length, on the track it will play on. While reading, the lines tick off. Once read, a glowing
 * now-line plays across the track, the line being said lights up, and any line can be heard,
 * read again or changed on its own. Every language: Burmese in Lumina's voices and the Premium
 * voices, every other language in the Premium voices, the creator's own voice everywhere.
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'

import type { LanguageOut, VoiceOut, WordIn } from '@lumina/client'

import { assetUrl, downloadUrl, tryMyVoice } from '../../api/client'
import { messageOf } from '../../api/errors'
import {
  useChooseTake,
  useDropReading,
  useReadLineAgain,
  useSetWords,
  useSpeak,
  useSpoken,
  useVoices,
  useWords,
} from '../../api/queries'
import type { Kind, Reading as Made } from '../../api/queries/studio'
import { ago, formatLength } from '../../app/time'
import { Select } from '../../ui/Select'
import { Play, usePlayer } from './audio'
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

const MAX = 5000
/** Characters a second when a language does not say: a middling reading pace. */
const CPS = 14
/** A reading this new is marked as just made. */
const NEW_MS = 3 * 60_000
/** A Lumina voice that has said nothing after this long is waking up. */
const WAKING_AFTER_MS = 8_000
/** The silence between sentences, as the server puts it (`execution.reading.PAUSE_MS`). */
const PAUSE_MS: Record<string, number> = { short: 120, normal: 300, long: 650 }

type Pause = 'short' | 'normal' | 'long'
const PAUSES: [Pause, string][] = [
  ['short', 'Short'],
  ['normal', 'Normal'],
  ['long', 'Long'],
]

/** Where a script is split into the lines it is read in (`execution.reading.sentences`). */
const sentencesOf = (text: string) =>
  text
    .split(/(?<=[.!?။\n])\s*/)
    .map((s) => s.trim())
    .filter(Boolean)

/** The voices Text to Speech offers: the creator's own, Lumina's, and the Premium voices. */
function offered(voices: VoiceOut[]): VoiceOut[] {
  return voices.filter((v) => !v.unavailable && (v.mine || v.house || v.quality === 'premium'))
}

/** One sentence read again: by the second at the voice's rate a minute, at least one credit. */
function linePrice(ms: number, perMinute: number): number {
  return perMinute ? Math.max(1, Math.ceil((ms * perMinute) / 60_000)) : 0
}

/** The dashed label the week's events wear on Home. */
export function Ev({ tone, children }: { tone: 'gold' | 'blue' | 'violet'; children: ReactNode }) {
  return <span className={`ts-ev ts-ev-${tone}`}>{children}</span>
}

export const groupOf = (v: VoiceOut | undefined): [string, 'violet' | 'blue' | 'gold'] =>
  v?.mine
    ? ['Your voice', 'gold']
    : v?.house
      ? ['Lumina voice', 'violet']
      : ['Premium voice', 'blue']

export function Speech({
  language,
  languages,
  onLanguage,
  tools,
}: {
  language: string
  languages: LanguageOut[]
  onLanguage: (code: string) => void
  /** The studio's round tool icons, shown under the script box as on Home. */
  tools?: ReactNode
}) {
  const voices = useVoices(language)
  const spoken = useSpoken()
  const speak = useSpeak()
  const [text, setText] = useState('')
  const [voice, setVoice] = useState<string | null>(null)
  const [pause, setPause] = useState<Pause>('normal')
  const [settings, setSettings] = useState(false)
  const [open, setOpen] = useState<string | null>(null)
  //: The board previews the script while it is being written; a reading once one is opened.
  const [previewing, setPreviewing] = useState(false)
  const ta = useRef<HTMLTextAreaElement>(null)
  const all = useMemo(() => offered(voices.data ?? []), [voices.data])
  const everyVoice = useMemo(() => voices.data ?? [], [voices.data])
  const chosen = all.find((v) => v.id === voice) ?? null
  const pack = languages.find((l) => l.code === language)

  //: A new language starts from its own first choice — the creator's voice, then Lumina's — not
  //: from a voice that happens to speak both, kept from the language the page opened in.
  useEffect(() => setVoice(null), [language])
  useEffect(() => {
    if (!all.length) return
    if (!voice || !all.some((v) => v.id === voice))
      setVoice((all.find((v) => v.mine) ?? all.find((v) => v.house) ?? all[0]!).id)
  }, [all, voice])

  //: The box grows with the script.
  useEffect(() => {
    const el = ta.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${el.scrollHeight}px`
  }, [text])

  const lines = sentencesOf(text)
  const cps = pack?.cps || CPS
  const msOf = (s: string) => Math.max(900, Math.round((s.length / cps) * 1000))
  const estimate = lines.reduce((a, s) => a + msOf(s), 0)
  const minutes = Math.max(1, Math.ceil(estimate / 60_000))
  const price = chosen ? minutes * (chosen.per_minute ?? 0) : null
  const names = new Map(everyVoice.map((v) => [v.id, nameOf(v)]))
  const nameFor = (id: string) => names.get(id) ?? bareName(id)
  const languageName = (code: string) => languages.find((l) => l.code === code)?.name ?? code

  const list = spoken.data ?? []
  const reading = list.find((x) => x.status === 'reading')
  const shown =
    previewing && text.trim() ? null : (list.find((x) => x.id === open) ?? list[0] ?? null)
  const rest = list.filter((x) => x !== shown).slice(0, 6)

  const go = () => {
    if (!voice || !text.trim() || speak.isPending) return
    speak.mutate(
      { text: text.trim(), language, voice, pause },
      {
        onSuccess: (made) => {
          setOpen(made.id)
          setPreviewing(false)
        },
      },
    )
  }
  const drop = useDropReading()

  return (
    <div className="ts">
      <div className="ts-ask">
        <textarea
          ref={ta}
          value={text}
          maxLength={MAX}
          lang={language}
          rows={3}
          placeholder="Type or paste what you want said"
          aria-label="Your script"
          onChange={(e) => {
            setText(e.target.value)
            setPreviewing(true)
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
              e.preventDefault()
              go()
            }
          }}
        />
        <div className="ts-askbar">
          <Select
            className="vx-langbtn ts-chip ts-lang"
            label="Language"
            value={language}
            groups={languageGroups(languages)}
            onChange={onLanguage}
          />
          <VoicePick voices={all} value={voice} language={language} onPick={setVoice} detail />
          <div className="ts-set">
            <button
              type="button"
              className="ts-chip ts-gear"
              aria-expanded={settings}
              onClick={() => setSettings((o) => !o)}
            >
              <IconSliders />
              Settings
            </button>
            {settings ? (
              <Settings
                language={language}
                text={text}
                voice={chosen}
                pause={pause}
                onPause={setPause}
                onClose={() => setSettings(false)}
              />
            ) : null}
          </div>
          <span className="ts-sp" />
          <span className="ts-meta">
            {lines.length} {lines.length === 1 ? 'sentence' : 'sentences'} · about{' '}
            {formatLength(estimate)} · {text.length.toLocaleString()} / {MAX.toLocaleString()}
          </span>
          {reading ? (
            <button
              type="button"
              className="ts-go"
              data-busy
              disabled={drop.isPending}
              onClick={() => drop.mutate(reading.id)}
            >
              <span className="tts-spin" />
              Reading {Math.min(reading.done + 1, reading.lines.length || 1)} of{' '}
              {reading.lines.length || 1} · Stop
            </button>
          ) : (
            <button
              type="button"
              className="ts-go"
              disabled={!voice || !text.trim() || speak.isPending}
              onClick={go}
            >
              {speak.isPending ? 'Starting…' : 'Read it'}
              {price ? <em>{price} credits</em> : null}
              <kbd>⌘↵</kbd>
            </button>
          )}
        </div>
      </div>
      {speak.isError ? (
        <p className="vx-problem" role="alert">
          {messageOf(speak.error, 'That could not be read just now. Try again.')}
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
          />
        ) : (
          <Preview
            lines={lines}
            msOf={msOf}
            gap={PAUSE_MS[pause]!}
            voiceName={chosen ? nameOf(chosen) : ''}
            language={language}
          />
        )}
        <Inspector
          voice={chosen}
          language={language}
          text={text}
          pause={pause}
          onPause={setPause}
          price={price}
          onSettings={() => setSettings(true)}
        />
      </div>

      {rest.length ? (
        <>
          <div className="ts-rowh">
            <h2>Your readings</h2>
            <small>Play again, or open one to fix a line</small>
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
                    setPreviewing(false)
                  }}
                >
                  {x.text}
                </button>
                <div className="ts-rc-f">
                  {x.status === 'ready' && x.asset_id ? (
                    <Play
                      id={`speech:${x.asset_id}`}
                      src={assetUrl(x.asset_id)}
                      label="this reading"
                      size="md"
                    />
                  ) : (
                    <span className="tts-spin" />
                  )}
                  <span className="ts-rc-n">
                    <b>{nameFor(x.voice)}</b>
                    <small>
                      {x.status === 'reading'
                        ? 'Reading…'
                        : x.status === 'failed'
                          ? 'Could not be read'
                          : formatLength(x.duration_ms)}{' '}
                      · {ago(x.created_at)}
                    </small>
                  </span>
                  {x.status === 'ready' && x.asset_id ? (
                    <a
                      className="ts-ib"
                      href={downloadUrl(
                        x.mp3_asset_id || x.asset_id,
                        `speech-${x.created_at.slice(0, 10)}`,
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

/** The board before anything is read: the script as the lines it will be read in. */
function Preview({
  lines,
  msOf,
  gap,
  voiceName,
  language,
}: {
  lines: string[]
  msOf: (s: string) => number
  gap: number
  voiceName: string
  language: string
}) {
  if (!lines.length)
    return (
      <section className="ts-board ts-panel">
        <div className="ts-bh">
          <h2>This reading</h2>
        </div>
        <div className="ts-empty">
          <b>Write something above</b>
          <span>
            Each sentence becomes its own line here, so you can fix one without reading the rest
            again.
          </span>
        </div>
      </section>
    )
  const total = lines.reduce((a, s) => a + msOf(s), 0) + gap * (lines.length - 1)
  let at = 0
  return (
    <section className="ts-board ts-panel" aria-label="This reading">
      <div className="ts-bh">
        <h2>This reading</h2>
        <Ev tone="violet">Preview</Ev>
        <span className="ts-sp" />
        <small>
          {lines.length} {lines.length === 1 ? 'sentence' : 'sentences'} · about{' '}
          {formatLength(total)}
          {voiceName ? ` · ${voiceName}` : ''}
        </small>
      </div>
      <div className="ts-track ts-track-pre">
        {lines.map((t, i) => (
          <span key={i} className="ts-s" style={{ flex: msOf(t) }}>
            <em>{i + 1}</em>
          </span>
        ))}
      </div>
      <div className="ts-lines">
        {lines.map((t, i) => {
          const start = at
          at += msOf(t) + gap
          return (
            <div key={i} className="ts-ln ts-ln-pre">
              <span className="ts-t">{formatLength(start)}</span>
              <span className="ts-tx" lang={language}>
                {t}
              </span>
              <span className="ts-r">≈ {formatLength(msOf(t))}</span>
            </div>
          )
        })}
      </div>
      <span className="ts-grow" />
      <div className="ts-hint">
        <Ev tone="gold">Ready</Ev>
        <span>
          Press <b>Read it</b> or <kbd>⌘↵</kbd>. Each sentence is read on its own, so you can fix
          one later without reading the rest again.
        </span>
      </div>
    </section>
  )
}

/** Where a reading is kept: scripts read aloud, or recordings said in another voice. */
const keptAs = (made: Made): Kind => (made.kind === 'change' ? 'changed' : 'speech')

/** Each line's start in the whole reading: where it was said (a changed voice), or one after
 *  another with the reading's pause between. */
function startsOf(made: Made): number[] {
  const gap = PAUSE_MS[made.pause] ?? PAUSE_MS.normal!
  let at = 0
  return made.lines.map((l) => {
    if (l.start_ms != null) return l.start_ms
    const start = at
    const take = l.takes[l.take] ?? l.takes[0]
    at += (take?.ms ?? 0) + gap
    return start
  })
}

/**
 * A reading on the board: how far it has got while it is read, then the track with the glowing
 * now-line, the play button and every line — heard, read again, changed, or put back to an
 * earlier take. A recording said in another voice (the Voice Changer) uses it too.
 */
export function Board({
  made,
  voiceName,
  languageName,
  perMinute,
  fresh,
  next,
}: {
  made: Made
  voiceName: string
  languageName: string
  perMinute: number
  fresh: boolean
  /** What to do with it once made, above the board's foot. */
  next?: ReactNode
}) {
  const drop = useDropReading(keptAs(made))
  const changing = made.kind === 'change'
  const lines = made.lines
  const count = lines.length || 1
  const unit = changing ? 'parts' : 'sentences'

  if (made.status === 'reading') {
    const waited = Date.now() - Date.parse(made.created_at)
    const hearing = changing && !lines.length
    const waking =
      !hearing && made.voice.startsWith('house:') && made.done === 0 && waited > WAKING_AFTER_MS
    return (
      <section className="ts-board ts-panel" aria-label="Reading now" aria-live="polite">
        <div className="ts-bh">
          <span className="tts-spin" />
          <h2>
            {hearing ? (
              <>Listening to {made.source_name}</>
            ) : waking ? (
              <>Waking {voiceName}</>
            ) : (
              `${changing ? 'Saying it in' : 'Reading with'} ${voiceName}`
            )}
          </h2>
          <Ev tone="gold">{waking ? 'Up to 3 min' : 'Live'}</Ev>
          <span className="ts-sp" />
          <small>
            {waking || hearing ? (
              <Clock since={made.created_at} />
            ) : (
              `${made.done} of ${count} said`
            )}
          </small>
          <button
            type="button"
            className="ts-chip"
            disabled={drop.isPending}
            onClick={() => drop.mutate(made.id)}
          >
            Stop
          </button>
        </div>
        {hearing ? (
          <>
            <div className="ts-track">
              <span className="ts-s vc-scan" style={{ flex: 1 }}>
                <u className="vc-sweep" />
              </span>
            </div>
            <p className="ts-fine">
              Finding what was said, and where. Then each part is said in {voiceName} in its own
              place. You can leave this page: it keeps going.
            </p>
            <div className="ts-lines">
              {[70, 52, 64, 40].map((w) => (
                <div key={w} className="ts-ln" data-state="wait">
                  <span className="ts-t">·</span>
                  <span className="vc-skel" style={{ maxWidth: `${w}%` }} />
                  <span className="ts-r" />
                </div>
              ))}
            </div>
          </>
        ) : (
          <>
            <div className="ts-track">
              {lines.map((l, i) => (
                <span
                  key={i}
                  className="ts-s"
                  style={{ flex: Math.max(1, l.text.length) }}
                  data-now={i === made.done || undefined}
                >
                  {i < made.done ? <u style={{ width: '100%' }} /> : null}
                  <em>{i + 1}</em>
                </span>
              ))}
            </div>
            <p className="ts-fine">
              {waking
                ? 'Our voices rest when no one is using them, so the first reading after a quiet spell can take up to 3 minutes. You can leave this page: it keeps going.'
                : `${made.held ? `${made.held} credits held. ` : ''}Stop any time and nothing is charged.`}
            </p>
          </>
        )}
        <div className="ts-lines">
          {lines.map((l, i) => {
            const state = i < made.done ? 'done' : i === made.done ? 'now' : 'wait'
            const take = l.takes[l.take]
            return (
              <div key={i} className="ts-ln" data-state={state}>
                <span className="ts-t">
                  {state === 'done' ? (
                    <span className="ts-tick">
                      <IconTick />
                    </span>
                  ) : state === 'now' ? (
                    <span className="tts-spin" />
                  ) : (
                    i + 1
                  )}
                </span>
                <span className={`ts-tx${state === 'now' ? ' ts-shim' : ''}`} lang={made.language}>
                  {l.text}
                </span>
                <span className="ts-r">
                  {state === 'done' && take ? (
                    formatLength(take.ms)
                  ) : state === 'now' ? (
                    <Ev tone="gold">{changing ? 'Saying' : 'Reading'}</Ev>
                  ) : (
                    'Waiting'
                  )}
                </span>
              </div>
            )
          })}
        </div>
      </section>
    )
  }

  if (made.status === 'failed') {
    return (
      <section className="ts-board ts-panel" aria-label="Reading">
        <div className="ts-bh">
          <h2>
            {voiceName} · {languageName}
          </h2>
          <span className="ts-sp" />
          <button type="button" className="ts-chip" onClick={() => drop.mutate(made.id)}>
            Remove
          </button>
        </div>
        <p className="vx-problem">
          {made.error || 'This could not be read just now. Try again.'} Nothing was charged.
        </p>
      </section>
    )
  }

  return (
    <Ready
      made={made}
      voiceName={voiceName}
      languageName={languageName}
      perMinute={perMinute}
      fresh={fresh}
      unit={unit}
      next={next}
      onRemove={() => drop.mutate(made.id)}
    />
  )
}
/** The Voice Changer's name for the same board. */
export const Reading = Board

function Ready({
  made,
  voiceName,
  languageName,
  perMinute,
  fresh,
  unit,
  next,
  onRemove,
}: {
  made: Made
  voiceName: string
  languageName: string
  perMinute: number
  fresh: boolean
  unit: string
  next?: ReactNode
  onRemove: () => void
}) {
  const { playing, at, toggle, seek } = usePlayer()
  //: A changed voice can be heard as it was recorded, to compare.
  const [original, setOriginal] = useState(false)
  const asset = original && made.source_asset_id ? made.source_asset_id : made.asset_id
  const id = `speech:${asset}`
  const on = playing === id
  const length = original ? made.source_ms || made.duration_ms : made.duration_ms
  const t = on ? at * length : 0
  const starts = startsOf(made)
  const ends = made.lines.map((l, i) => {
    const take = l.takes[l.take] ?? l.takes[0]
    return l.end_ms ?? starts[i]! + (take?.ms ?? 0)
  })
  let now = -1
  if (on) for (let i = 0; i < starts.length; i++) if (t >= starts[i]!) now = i
  const name = `${made.kind === 'change' ? 'voice' : 'speech'}-${made.created_at.slice(0, 10)}`

  /** Play the whole reading from `ms`: started first when it is not playing. */
  const from = (ms: number) => {
    const to = Math.max(0, Math.min(0.999, ms / Math.max(1, length)))
    if (on) return seek(to)
    toggle(id, assetUrl(asset))
    window.setTimeout(() => seek(to), 250)
  }

  return (
    <section className="ts-board ts-panel" aria-label="Reading">
      <div className="ts-bh">
        <h2>
          {made.kind === 'change'
            ? `In ${voiceName} · ${made.source_name}`
            : `${voiceName} · ${made.lines.length || 1} ${made.lines.length === 1 ? 'sentence' : unit}`}
        </h2>
        {fresh ? <Ev tone="blue">New</Ev> : null}
        <span className="ts-sp" />
        {made.source_asset_id ? (
          <div className="ts-seg ts-seg-sm" role="group" aria-label="Hear">
            <button type="button" aria-pressed={original} onClick={() => setOriginal(true)}>
              Original
            </button>
            <button type="button" aria-pressed={!original} onClick={() => setOriginal(false)}>
              In {voiceName}
            </button>
          </div>
        ) : null}
        {made.mp3_asset_id ? (
          <a className="ts-chip" href={downloadUrl(made.mp3_asset_id, name)}>
            <IconDown />
            MP3
          </a>
        ) : null}
        <a className="ts-chip" href={downloadUrl(made.asset_id, name)}>
          <IconDown />
          WAV
        </a>
      </div>
      <div
        className="ts-track"
        role="slider"
        tabIndex={0}
        aria-label="Where in the reading"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round((t / Math.max(1, length)) * 100)}
        onClick={(e) => {
          const r = e.currentTarget.getBoundingClientRect()
          from(((e.clientX - r.left) / r.width) * length)
        }}
      >
        {made.lines.map((_, i) => {
          const w = Math.max(1, (ends[i] ?? 0) - (starts[i] ?? 0))
          const filled =
            t >= (ends[i] ?? 0) ? 100 : t > (starts[i] ?? 0) ? ((t - starts[i]!) / w) * 100 : 0
          return (
            <span
              key={i}
              className="ts-s"
              style={{ flex: w }}
              data-now={(on && i === now) || undefined}
            >
              <u style={{ width: `${filled}%` }} />
              <em>{i + 1}</em>
            </span>
          )
        })}
        {on ? <span className="ts-now" style={{ left: `${at * 100}%` }} /> : null}
      </div>
      <div className="ts-ctl">
        <button
          type="button"
          className="ts-play"
          aria-label={on ? 'Pause' : 'Play'}
          onClick={() => toggle(id, assetUrl(asset))}
        >
          {on ? <IconPause /> : <IconPlay />}
        </button>
        <span className="ts-time">
          {formatLength(t)} / {formatLength(length)}
        </span>
        <span className="ts-sp" />
        <span className="ts-fine">Click a line or the track to jump there</span>
      </div>
      {made.lines.length ? (
        <div className="ts-lines">
          {made.lines.map((_, n) => (
            <Line
              key={n}
              made={made}
              n={n}
              start={starts[n] ?? 0}
              playing={on && n === now}
              perMinute={perMinute}
              onHear={() => from(starts[n] ?? 0)}
            />
          ))}
        </div>
      ) : (
        <p className="ts-old" lang={made.language}>
          {made.text}
        </p>
      )}
      <span className="ts-grow" />
      {next}
      <div className="ts-foot">
        <small>
          {made.credits ? `${made.credits} credits` : 'No charge'} ·{' '}
          {formatLength(made.duration_ms)} · {languageName}
        </small>
        <span className="ts-sp" />
        <button type="button" className="ts-link" onClick={onRemove}>
          Remove
        </button>
      </div>
    </section>
  )
}

/** One line of a finished reading: heard from its place, read again, changed, or put back. */
function Line({
  made,
  n,
  start,
  playing,
  perMinute,
  onHear,
}: {
  made: Made
  n: number
  start: number
  playing: boolean
  perMinute: number
  onHear: () => void
}) {
  const line = made.lines[n]!
  const takes = line.takes
  const at = Math.min(line.take, Math.max(0, takes.length - 1))
  const take = takes[at]
  const again = useReadLineAgain(keptAs(made))
  const choose = useChooseTake(keptAs(made))
  const [editing, setEditing] = useState(false)
  const [words, setWords] = useState(line.text)
  const cost = linePrice(take?.ms ?? 4000, perMinute)
  const busy = again.isPending || choose.isPending
  const readAgain = (text?: string) =>
    again.mutate({ id: made.id, n, text }, { onSuccess: () => setEditing(false) })

  if (editing)
    return (
      <div className="ts-ln" data-busy>
        <span className="ts-t">{formatLength(start)}</span>
        <div className="ts-ed">
          <textarea
            value={words}
            lang={made.language}
            rows={2}
            aria-label={`Line ${n + 1}`}
            onChange={(e) => setWords(e.target.value)}
          />
          <div className="ts-edrow">
            <button
              type="button"
              className="ts-go ts-go-sm"
              disabled={busy || !words.trim()}
              onClick={() => readAgain(words.trim())}
            >
              {again.isPending ? 'Reading…' : 'Read this line again'}
              {cost ? <em>{cost} credits</em> : null}
            </button>
            <button type="button" className="ts-link" onClick={() => setEditing(false)}>
              Cancel
            </button>
            <span className="ts-fine">Only this line is read again · charged by the second</span>
          </div>
          {again.isError ? (
            <p className="vx-problem" role="alert">
              {messageOf(again.error, 'That line could not be read just now. Try again.')}
            </p>
          ) : null}
        </div>
      </div>
    )

  return (
    <div className="ts-ln" data-playing={playing || undefined} data-busy={busy || undefined}>
      <span className="ts-t">{formatLength(start)}</span>
      <button
        type="button"
        className={`ts-tx${busy ? ' ts-shim' : ''}`}
        lang={made.language}
        onClick={onHear}
      >
        {line.text}
      </button>
      <span className="ts-r">
        {takes.length > 1 ? (
          <span className="ts-takes">
            <button
              type="button"
              aria-label="Earlier take"
              disabled={busy || at === 0}
              onClick={() => choose.mutate({ id: made.id, n, take: at - 1 })}
            >
              ‹
            </button>
            Take {at + 1} of {takes.length}
            <button
              type="button"
              aria-label="Later take"
              disabled={busy || at === takes.length - 1}
              onClick={() => choose.mutate({ id: made.id, n, take: at + 1 })}
            >
              ›
            </button>
          </span>
        ) : null}
        {again.isPending ? <Ev tone="gold">New take</Ev> : take ? formatLength(take.ms) : null}
        <span className="ts-acts">
          <button type="button" className="ts-ib" aria-label="Play this line" onClick={onHear}>
            <IconPlay />
          </button>
          <button
            type="button"
            className="ts-ib"
            aria-label={`New take${cost ? ` · ${cost} credits` : ''}`}
            title={`New take${cost ? ` · ${cost} credits` : ''}`}
            disabled={busy}
            onClick={() => readAgain()}
          >
            {again.isPending ? <span className="tts-spin" /> : <IconRetake />}
          </button>
          <button
            type="button"
            className="ts-ib"
            aria-label="Change this line"
            title="Change this line"
            disabled={busy}
            onClick={() => {
              setWords(line.text)
              setEditing(true)
            }}
          >
            <IconPen />
          </button>
        </span>
      </span>
      {again.isError && !editing ? (
        <p className="vx-problem ts-ln-err" role="alert">
          {messageOf(again.error, 'That line could not be read just now. Try again.')}
        </p>
      ) : null}
    </div>
  )
}

/** Beside the board, as Home's side card: the voice, the pause, how words are said, and what
 *  it costs — kept to the card's height. */
function Inspector({
  voice,
  language,
  text,
  pause,
  onPause,
  price,
  onSettings,
}: {
  voice: VoiceOut | null
  language: string
  text: string
  pause: Pause
  onPause: (p: Pause) => void
  price: number | null
  onSettings: () => void
}) {
  const words = useWords()
  const mine = (words.data?.mine ?? []).filter((w) => w.language === language)
  const lumina = words.data?.lumina[language] ?? []
  //: The ones in this script first: those are the ones that matter now.
  const shown = [...mine, ...lumina]
    .sort((a, b) => Number(text.includes(b.written)) - Number(text.includes(a.written)))
    .slice(0, 2)
  const more = mine.length + lumina.length - shown.length
  const [group, tone] = groupOf(voice ?? undefined)
  return (
    <aside className="ts-insp ts-panel" aria-label="Voice and settings">
      <section>
        <span className="ts-kick">Voice</span>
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
          <p className="ts-fine">No voice speaks this language here yet.</p>
        )}
      </section>
      <section>
        <span className="ts-kick">Pause between sentences</span>
        <div className="ts-seg" role="group" aria-label="Pause between sentences">
          {PAUSES.map(([k, label]) => (
            <button key={k} type="button" aria-pressed={pause === k} onClick={() => onPause(k)}>
              {label}
            </button>
          ))}
        </div>
      </section>
      <section>
        <span className="ts-kick ts-kick-row">
          How words are said
          <button type="button" className="ts-link" onClick={onSettings}>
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
              <span className="ts-sp" />
              {text.includes(w.written) ? <Ev tone="gold">In script</Ev> : null}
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

/** The settings button's sheet: the pause between sentences, and how words are said. The
 *  Voice Changer keeps its recording's timing, so it shows only the words. */
export function Settings({
  language,
  text,
  voice,
  pause,
  onPause,
  onClose,
}: {
  language: string
  text: string
  voice: VoiceOut | null
  pause?: Pause
  onPause?: (p: Pause) => void
  onClose: () => void
}) {
  const words = useWords()
  const save = useSetWords()
  const [written, setWritten] = useState('')
  const [say, setSay] = useState('')
  const box = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const away = (e: MouseEvent) => {
      const el = e.target as HTMLElement
      if (!box.current?.contains(el) && !el.closest('.ts-gear, .tts-gear, [data-words]')) onClose()
    }
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    document.addEventListener('mousedown', away)
    document.addEventListener('keydown', esc)
    return () => {
      document.removeEventListener('mousedown', away)
      document.removeEventListener('keydown', esc)
    }
  }, [onClose])

  const all = words.data?.mine ?? []
  const mine = all.filter((w) => w.language === language)
  const lumina = words.data?.lumina[language] ?? []
  //: Heard in the chosen voice where it can be tried for free: the creator's own, and Lumina's.
  const hearable = voice && (voice.mine || voice.house) ? voice : null
  const hear =
    (w: string): (() => Promise<string>) =>
    async () =>
      (await tryMyVoice(language, w, hearable!.id)).url
  const put = (next: WordIn[]) => save.mutate(next)
  const add = () => {
    if (!written.trim() || !say.trim()) return
    put([
      ...all.filter(
        (w) =>
          !(w.language === language && w.written.toLowerCase() === written.trim().toLowerCase()),
      ),
      { written: written.trim(), say: say.trim(), language },
    ])
    setWritten('')
    setSay('')
  }

  return (
    <div className="tts-pop" ref={box} role="dialog" aria-label="Pause and how words are said">
      {pause && onPause ? (
        <div className="tts-ps">
          <h4>Pause between sentences</h4>
          <div className="vx-seg" role="group" aria-label="Pause between sentences">
            {PAUSES.map(([k, label]) => (
              <button key={k} type="button" aria-pressed={pause === k} onClick={() => onPause(k)}>
                {label}
              </button>
            ))}
          </div>
        </div>
      ) : null}
      <div className="tts-ps">
        <h4>How words are said</h4>
        <p className="tts-note">
          Only the voice hears these. Your script, captions and downloads keep your spelling.
        </p>
        <form
          className="tts-addf"
          onSubmit={(e) => {
            e.preventDefault()
            add()
          }}
        >
          <input
            value={written}
            placeholder="Written"
            aria-label="As written"
            lang={language}
            onChange={(e) => setWritten(e.target.value)}
          />
          <span aria-hidden="true">→</span>
          <input
            value={say}
            placeholder="Say it as"
            aria-label="Say it as"
            lang={language}
            onChange={(e) => setSay(e.target.value)}
          />
          {hearable && say.trim() ? (
            <Play id={`word:${say.trim()}`} src={hear(say.trim())} label={say.trim()} size="line" />
          ) : null}
          <button
            type="submit"
            className="ui-go tts-small"
            disabled={!written.trim() || !say.trim() || save.isPending}
          >
            Add
          </button>
        </form>
        {save.isError ? (
          <p className="vx-problem" role="alert">
            {messageOf(save.error, 'That could not be saved. Try again.')}
          </p>
        ) : null}
        {mine.length ? (
          <>
            <span className="tts-grp">Your words</span>
            {mine.map((w) => (
              <Rule key={w.written} word={w} inScript={text.includes(w.written)}>
                {hearable ? (
                  <Play id={`word:${w.say}`} src={hear(w.say)} label={w.say} size="line" />
                ) : null}
                <button
                  type="button"
                  className="tts-x"
                  aria-label={`Remove ${w.written}`}
                  onClick={() => put(all.filter((x) => x !== w))}
                >
                  ×
                </button>
              </Rule>
            ))}
          </>
        ) : null}
        {lumina.length ? (
          <>
            <span className="tts-grp">Lumina's list · our voices say these for everyone</span>
            {lumina.map((w) => (
              <Rule key={w.written} word={w} inScript={text.includes(w.written)}>
                {hearable?.house ? (
                  <Play id={`word:${w.say}`} src={hear(w.written)} label={w.say} size="line" />
                ) : null}
              </Rule>
            ))}
          </>
        ) : null}
      </div>
    </div>
  )
}

function Rule({
  word,
  inScript,
  children,
}: {
  word: WordIn
  inScript: boolean
  children?: ReactNode
}) {
  return (
    <div className="tts-r">
      <span lang={word.language}>{word.written}</span>
      <span className="tts-ar" aria-hidden="true">
        →
      </span>
      <span className="tts-say" lang={word.language}>
        {word.say}
      </span>
      <span className="tts-sp" />
      {inScript ? <span className="tts-here">In this script</span> : null}
      {children}
    </div>
  )
}

/** Minutes and seconds since `since`, ticking. */
function Clock({ since }: { since: string }) {
  const [, tick] = useState(0)
  useEffect(() => {
    const t = window.setInterval(() => tick((x) => x + 1), 1000)
    return () => window.clearInterval(t)
  }, [])
  return <>{formatLength(Math.max(0, Date.now() - Date.parse(since)))}</>
}

const icon = (d: ReactNode) => (
  <svg
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.8"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    {d}
  </svg>
)
export const IconDown = () => icon(<path d="M12 4v11m-5-5 5 5 5-5M5 20h14" />)
const IconSliders = () =>
  icon(
    <>
      <path d="M4 7h10M18 7h2M4 17h4M12 17h8" />
      <circle cx="16" cy="7" r="2" />
      <circle cx="10" cy="17" r="2" />
    </>,
  )
const IconRetake = () => icon(<path d="M4 12a8 8 0 1 0 3-6.2M4 4v4h4" />)
const IconPen = () => icon(<path d="M4 20h4L19 9l-4-4L4 16z" />)
export const IconTick = () => icon(<path d="m5 12 5 5 9-10" />)
export const IconPlay = () => (
  <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <path d="M8 5.5v13l11-6.5z" />
  </svg>
)
export const IconPause = () => (
  <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <rect x="6.5" y="5" width="4" height="14" rx="1.2" />
    <rect x="13.5" y="5" width="4" height="14" rx="1.2" />
  </svg>
)
