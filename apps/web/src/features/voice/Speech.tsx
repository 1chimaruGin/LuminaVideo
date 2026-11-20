/**
 * Text to Speech: one box for the script, the language and the voice under it, and each
 * reading stacked below — read sentence by sentence, then played, downloaded, and fixed one
 * sentence at a time.
 *
 * Every language: Burmese in Lumina's own voices and the Premium voices, every other language
 * in the Premium voices, and the creator's own voice everywhere. The price is said before
 * pressing — per started minute at the voice's rate, the length estimated from the language's
 * reading speed — and what is charged is the real length.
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
import { bareName, languageGroups, nameOf, VoicePick } from './voices'
import './tts.css'

const MAX = 5000
/** Characters a second when a language does not say: a middling reading pace. */
const CPS = 14
/** A reading this new is marked as just made. */
const NEW_MS = 3 * 60_000
/** A Lumina voice that has said nothing after this long is waking up. */
const WAKING_AFTER_MS = 8_000

type Pause = 'short' | 'normal' | 'long'
const PAUSES: [Pause, string][] = [
  ['short', 'Short'],
  ['normal', 'Normal'],
  ['long', 'Long'],
]

/** The voices Text to Speech offers: the creator's own, Lumina's, and the Premium voices. */
function offered(voices: VoiceOut[]): VoiceOut[] {
  return voices.filter((v) => !v.unavailable && (v.mine || v.house || v.quality === 'premium'))
}

/** One sentence read again: by the second at the voice's rate a minute, at least one credit
 *  (the server's `reading.line_price`). */
function linePrice(ms: number, perMinute: number): number {
  return perMinute ? Math.max(1, Math.ceil((ms * perMinute) / 60_000)) : 0
}

export function Speech({
  language,
  languages,
  onLanguage,
}: {
  language: string
  languages: LanguageOut[]
  onLanguage: (code: string) => void
}) {
  const voices = useVoices(language)
  const spoken = useSpoken()
  const speak = useSpeak()
  const [text, setText] = useState('')
  const [voice, setVoice] = useState<string | null>(null)
  const [pause, setPause] = useState<Pause>('normal')
  const [settings, setSettings] = useState(false)
  const [open, setOpen] = useState<string | null>(null)
  const all = useMemo(() => offered(voices.data ?? []), [voices.data])
  const everyVoice = useMemo(() => voices.data ?? [], [voices.data])
  const chosen = all.find((v) => v.id === voice) ?? null
  const pack = languages.find((l) => l.code === language)

  //: A voice that does not speak the new language is let go: the creator's own, then
  //: Lumina's, then the first Premium voice is offered instead.
  useEffect(() => {
    if (!all.length) return
    if (!voice || !all.some((v) => v.id === voice))
      setVoice((all.find((v) => v.mine) ?? all.find((v) => v.house) ?? all[0]!).id)
  }, [all, voice])

  const seconds = text.trim().length / (pack?.cps || CPS)
  const minutes = Math.max(1, Math.ceil(seconds / 60))
  const price = chosen ? minutes * (chosen.per_minute ?? 0) : null
  const names = new Map(everyVoice.map((v) => [v.id, nameOf(v)]))
  const nameFor = (id: string) => names.get(id) ?? bareName(id)
  const languageName = (code: string) => languages.find((l) => l.code === code)?.name ?? code

  const go = () => {
    if (!voice || !text.trim() || speak.isPending) return
    speak.mutate(
      { text: text.trim(), language, voice, pause },
      { onSuccess: (made) => setOpen(made.id) },
    )
  }

  const list = spoken.data ?? []
  const shown = list.find((x) => x.id === open) ?? list[0] ?? null
  const rest = list.filter((x) => x !== shown)

  return (
    <div className="tts">
      <section className="tts-comp" aria-label="Your script">
        <textarea
          value={text}
          maxLength={MAX}
          lang={language}
          placeholder="Type or paste what you want said."
          aria-label="Your script"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) go()
          }}
        />
        <div className="tts-ctl">
          <Select
            className="vx-langbtn tts-lang"
            label="Language"
            value={language}
            groups={languageGroups(languages)}
            onChange={onLanguage}
          >
            <IconGlobe />
          </Select>
          <VoicePick voices={all} value={voice} language={language} onPick={setVoice} detail />
          <div className="tts-set">
            <button
              type="button"
              className="tts-gear"
              aria-label="Pause and how words are said"
              aria-expanded={settings}
              onClick={() => setSettings((o) => !o)}
            >
              <IconSliders />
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
          <span className="tts-sp" />
          <span className="tts-count">
            {text.length.toLocaleString()} / {MAX.toLocaleString()}
          </span>
          <button
            type="button"
            className="ui-go tts-go"
            disabled={!voice || !text.trim() || speak.isPending}
            onClick={go}
          >
            {speak.isPending ? 'Starting…' : 'Read it'}
            {price ? <em>{price} credits</em> : null}
          </button>
        </div>
      </section>
      {speak.isError ? (
        <p className="vx-problem" role="alert">
          {messageOf(speak.error, 'That could not be read just now. Try again.')}
        </p>
      ) : null}
      {!all.length && voices.isSuccess ? (
        <p className="vx-quiet">No voice speaks {pack?.name ?? language} here yet.</p>
      ) : null}

      {shown ? (
        <Reading
          key={shown.id}
          made={shown}
          voiceName={nameFor(shown.voice)}
          languageName={languageName(shown.language)}
          perMinute={everyVoice.find((v) => v.id === shown.voice)?.per_minute ?? 0}
          fresh={shown === list[0] && Date.now() - Date.parse(shown.created_at) < NEW_MS}
        />
      ) : spoken.isSuccess ? (
        <p className="vx-quiet tts-empty">
          What you have read appears here, to play again, fix a sentence or download.
        </p>
      ) : null}

      {rest.length ? (
        <div className="tts-rest">
          {rest.map((x) => (
            <div key={x.id} className="tts-row">
              {x.status === 'ready' && x.asset_id ? (
                <Play
                  id={`speech:${x.asset_id}`}
                  src={assetUrl(x.asset_id)}
                  label="this reading"
                  size="line"
                />
              ) : (
                <span className="tts-dot" aria-hidden="true" />
              )}
              <button type="button" className="tts-row-t" onClick={() => setOpen(x.id)}>
                <b lang={x.language}>{x.text}</b>
                <small>
                  {nameFor(x.voice)} ·{' '}
                  {x.status === 'reading'
                    ? 'Reading…'
                    : x.status === 'failed'
                      ? 'Could not be read'
                      : formatLength(x.duration_ms)}{' '}
                  · {ago(x.created_at)}
                </small>
              </button>
              {x.status === 'ready' && x.asset_id ? (
                <a
                  className="vx-iconbtn"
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
          ))}
        </div>
      ) : null}
    </div>
  )
}

/** A sentence's number, or where a part was said in the recording it came from. */
const mark = (line: { start_ms?: number | null }, n: number) =>
  line.start_ms != null ? formatLength(line.start_ms) : String(n + 1)

/** Where a reading is kept: scripts read aloud, or recordings said in another voice. */
const kindOf = (made: Made): Kind => (made.kind === 'change' ? 'changed' : 'speech')

/** One reading, opened: how far it has got while it is read, then the player and its
 *  sentences. Also a recording said again in another voice (the Voice Changer), whose parts
 *  keep the times they were said at. */
export function Reading({
  made,
  voiceName,
  languageName,
  perMinute,
  fresh,
}: {
  made: Made
  voiceName: string
  languageName: string
  perMinute: number
  fresh: boolean
}) {
  const changing = made.kind === 'change'
  const drop = useDropReading(kindOf(made))
  const lines = made.lines ?? []
  const count = lines.length || 1
  const unit = changing ? 'parts' : 'sentences'

  if (made.status === 'reading') {
    const waited = Date.now() - Date.parse(made.created_at)
    const hearing = changing && !lines.length
    const waking =
      !hearing && made.voice.startsWith('house:') && made.done === 0 && waited > WAKING_AFTER_MS
    return (
      <section className="tts-card" aria-label="Reading now" aria-live="polite">
        <div className="tts-ch">
          <span className="tts-spin" aria-hidden="true" />
          <h3>
            {hearing ? (
              <>
                Listening to {made.source_name} <Clock since={made.created_at} />
              </>
            ) : waking ? (
              <>
                Waking {voiceName} <Clock since={made.created_at} /> · up to 3 min
              </>
            ) : (
              `${changing ? 'Saying it in' : 'Reading with'} ${voiceName} · ${Math.min(made.done + 1, count)} of ${count} ${unit}`
            )}
          </h3>
          <span className="tts-sp" />
          <button
            type="button"
            className="tts-ghost"
            disabled={drop.isPending}
            onClick={() => drop.mutate(made.id)}
          >
            Stop
          </button>
        </div>
        <span className="tts-prog">
          <i style={{ width: `${Math.round((made.done / count) * 100)}%` }} />
        </span>
        {waking ? (
          <p className="tts-note">
            Our voices rest when no one is using them, so the first reading after a quiet spell can
            take up to 3 minutes. Then it reads at full speed. You can leave this page: your reading
            keeps going and waits here.
          </p>
        ) : null}
        <div className="tts-lines">
          {lines.map((line, n) => {
            const take = line.takes?.[line.take ?? 0]
            const state = n < made.done ? 'done' : n === made.done ? 'now' : 'wait'
            return (
              <div key={n} className={`tts-l tts-l-${state}`}>
                {take ? (
                  <Play
                    id={`take:${take.asset_id}`}
                    src={assetUrl(take.asset_id)}
                    label={`sentence ${n + 1}`}
                    size="line"
                  />
                ) : state === 'now' ? (
                  <span className="tts-spin" aria-hidden="true" />
                ) : (
                  <span className="tts-n">{mark(line, n)}</span>
                )}
                <span className="tts-tx" lang={made.language}>
                  {line.text}
                </span>
                <span className="tts-st">
                  {take ? formatLength(take.ms) : state === 'now' ? 'Reading…' : 'Waiting'}
                </span>
              </div>
            )
          })}
        </div>
        <p className="tts-note">
          {made.held ? `${made.held} credits held now. ` : ''}Stop it and nothing is charged.
        </p>
      </section>
    )
  }

  if (made.status === 'failed') {
    return (
      <section className="tts-card" aria-label="Reading">
        <div className="tts-ch">
          <h3>
            {voiceName} · {languageName}
          </h3>
          <span className="tts-sp" />
          <button type="button" className="tts-ghost" onClick={() => drop.mutate(made.id)}>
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
    <section className="tts-card" aria-label="Reading">
      <div className="tts-ch">
        {fresh ? <span className="tts-new">New</span> : null}
        <h3>
          {changing
            ? `In ${voiceName} · ${made.source_name}`
            : `${voiceName} · ${languageName} · ${lines.length || 1} ${lines.length === 1 ? 'sentence' : 'sentences'}`}
        </h3>
        <span className="tts-sp" />
        <small>{ago(made.created_at)}</small>
      </div>
      <Player made={made} voiceName={voiceName} />
      {lines.length ? (
        <>
          <div className="tts-sub">
            <h4>{changing ? 'What was said' : 'Sentences'}</h4>
            <small>
              {changing
                ? 'Each part keeps its place. Fix a word and say that part again.'
                : 'Fix one without reading the rest again'}
            </small>
          </div>
          <div className="tts-lines">
            {lines.map((_, n) => (
              <Sentence key={n} made={made} n={n} perMinute={perMinute} />
            ))}
          </div>
        </>
      ) : (
        <p className="tts-old" lang={made.language}>
          {made.text}
        </p>
      )}
      <div className="tts-foot">
        <small>
          {made.credits ? `${made.credits} credits` : 'No charge'} ·{' '}
          {formatLength(made.duration_ms)}
        </small>
        <span className="tts-sp" />
        <button
          type="button"
          className="tts-link"
          disabled={drop.isPending}
          onClick={() => drop.mutate(made.id)}
        >
          Remove
        </button>
      </div>
    </section>
  )
}

/** The whole reading: play, how far, how long, and the two files. */
function Player({ made, voiceName }: { made: Made; voiceName: string }) {
  const { playing, at, seek } = usePlayer()
  //: A changed voice can be heard as it was recorded, to compare.
  const [original, setOriginal] = useState(false)
  const asset = original && made.source_asset_id ? made.source_asset_id : made.asset_id
  const id = `speech:${asset}`
  const on = playing === id
  const heard = on ? at : 0
  const length = original ? made.source_ms || made.duration_ms : made.duration_ms
  const name = `${made.kind === 'change' ? 'voice' : 'speech'}-${made.created_at.slice(0, 10)}`
  return (
    <div className="tts-pl">
      {made.source_asset_id ? (
        <div className="vx-seg tts-ab" role="group" aria-label="Hear">
          <button type="button" aria-pressed={original} onClick={() => setOriginal(true)}>
            Original
          </button>
          <button type="button" aria-pressed={!original} onClick={() => setOriginal(false)}>
            In {voiceName}
          </button>
        </div>
      ) : null}
      <Play id={id} src={assetUrl(asset)} label="this reading" size="md" />
      <div
        className="tts-track"
        role="slider"
        tabIndex={0}
        aria-label="Where in the reading"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(heard * 100)}
        onClick={(e) => {
          const r = e.currentTarget.getBoundingClientRect()
          if (on) seek((e.clientX - r.left) / r.width)
        }}
      >
        <span className="tts-rail">
          <i style={{ width: `${heard * 100}%` }} />
        </span>
        <span className="tts-knob" style={{ left: `${heard * 100}%` }} />
      </div>
      <span className="tts-tm">
        {formatLength(heard * length)} / {formatLength(length)}
      </span>
      <div className="tts-fmts">
        {made.mp3_asset_id ? (
          <a className="tts-fmt" href={downloadUrl(made.mp3_asset_id, name)}>
            <IconDown />
            MP3
          </a>
        ) : null}
        <a className="tts-fmt" href={downloadUrl(made.asset_id, name)}>
          <IconDown />
          WAV
        </a>
      </div>
    </div>
  )
}

/** One sentence of a finished reading: hear it, read it again, change its words, or go back
 *  to an earlier take. */
function Sentence({ made, n, perMinute }: { made: Made; n: number; perMinute: number }) {
  const line = made.lines![n]!
  const takes = line.takes ?? []
  const at = Math.min(line.take ?? 0, Math.max(0, takes.length - 1))
  const take = takes[at]
  const again = useReadLineAgain(kindOf(made))
  const choose = useChooseTake(kindOf(made))
  const [editing, setEditing] = useState(false)
  const [words, setWords] = useState(line.text)
  const cost = linePrice(take?.ms ?? 4000, perMinute)
  const busy = again.isPending || choose.isPending

  const readAgain = (text?: string) =>
    again.mutate({ id: made.id, n, text }, { onSuccess: () => setEditing(false) })

  if (editing) {
    return (
      <div className="tts-l tts-l-ed">
        <span className="tts-n">{mark(line, n)}</span>
        <div className="tts-edit">
          <textarea
            value={words}
            lang={made.language}
            aria-label={`Sentence ${n + 1}`}
            rows={2}
            onChange={(e) => setWords(e.target.value)}
          />
          <div className="tts-edrow">
            <button
              type="button"
              className="ui-go tts-small"
              disabled={busy || !words.trim()}
              onClick={() => readAgain(words.trim())}
            >
              {again.isPending ? 'Reading…' : 'Read this line again'}
              {cost ? <em>{cost} credits</em> : null}
            </button>
            <button type="button" className="tts-link" onClick={() => setEditing(false)}>
              Cancel
            </button>
            <small>Only this line is read again</small>
          </div>
          {again.isError ? (
            <p className="vx-problem" role="alert">
              {messageOf(again.error, 'That line could not be read just now. Try again.')}
            </p>
          ) : null}
        </div>
      </div>
    )
  }

  return (
    <div className="tts-l">
      <span className="tts-n">{mark(line, n)}</span>
      <span className="tts-tx" lang={made.language}>
        {line.text}
      </span>
      <span className="tts-st">
        {takes.length > 1 ? (
          <span className="tts-tk">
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
        {take ? formatLength(take.ms) : null}
        {take ? (
          <Play
            id={`take:${take.asset_id}`}
            src={assetUrl(take.asset_id)}
            label={`sentence ${n + 1}`}
            size="line"
          />
        ) : null}
        <button
          type="button"
          className="tts-mini"
          aria-label={`New take${cost ? ` · ${cost} credits` : ''}`}
          title={`New take${cost ? ` · ${cost} credits` : ''}`}
          disabled={busy}
          onClick={() => readAgain()}
        >
          {again.isPending ? <span className="tts-spin" /> : <IconRetake />}
        </button>
        <button
          type="button"
          className="tts-mini"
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
      {again.isError && !editing ? (
        <p className="vx-problem tts-l-err" role="alert">
          {messageOf(again.error, 'That line could not be read just now. Try again.')}
        </p>
      ) : null}
    </div>
  )
}

/** The settings button's sheet: the pause between sentences, and how words are said. */
function Settings({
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
  pause: Pause
  onPause: (p: Pause) => void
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
      if (!box.current?.contains(el) && !el.closest('.tts-gear')) onClose()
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
const IconDown = () => icon(<path d="M12 4v11m-5-5 5 5 5-5M5 20h14" />)
const IconGlobe = () =>
  icon(
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M3 12h18M12 3c2.5 3 2.5 15 0 18M12 3c-2.5 3-2.5 15 0 18" />
    </>,
  )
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
