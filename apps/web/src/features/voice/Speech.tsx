/**
 * Text to Speech: a script, a voice, a language — spoken, kept, and downloadable.
 *
 * The price is said before pressing: per started minute at the voice's rate, the minutes
 * estimated from the language's own reading speed. What is charged is the real length.
 */
import { useEffect, useMemo, useState } from 'react'

import type { LanguageOut } from '@lumina/client'

import { assetUrl, downloadUrl } from '../../api/client'
import { messageOf } from '../../api/errors'
import { useSpeak, useSpoken, useVoices } from '../../api/queries'
import { ago, formatLength } from '../../app/time'
import { Play, Wave } from './audio'
import { nameOf, VoicePick, voiceLine } from './voices'

const MAX = 5000
/** Characters a second when a language does not say: a middling reading pace. */
const CPS = 14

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
  const all = useMemo(() => (voices.data ?? []).filter((v) => !v.unavailable), [voices.data])
  const chosen = all.find((v) => v.id === voice) ?? null
  const pack = languages.find((l) => l.code === language)

  //: A voice that does not speak the new language is let go; the first of the creator's own,
  //: or the library's first, is offered instead.
  useEffect(() => {
    if (!all.length) return
    if (!voice || !all.some((v) => v.id === voice))
      setVoice((all.find((v) => v.mine) ?? all[0]!).id)
  }, [all, voice])

  const seconds = text.trim().length / (pack?.cps || CPS)
  const minutes = Math.max(1, Math.ceil(seconds / 60))
  const price = chosen ? minutes * (chosen.per_minute ?? 0) : null
  const names = new Map(all.map((v) => [v.id, nameOf(v)]))

  const go = () => {
    if (!voice || !text.trim()) return
    speak.mutate({ text: text.trim(), language, voice })
  }

  return (
    <div className="vx-split">
      <div className="vx-main">
        <div className="vx-script">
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
          <div className="vx-sbar">
            <VoicePick voices={all} value={voice} language={language} onPick={setVoice} />
            <label className="vx-lang">
              <span className="sr-only">Language</span>
              <select value={language} onChange={(e) => onLanguage(e.target.value)}>
                {languages.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.name}
                  </option>
                ))}
              </select>
            </label>
            <span className="vx-count">
              {text.length.toLocaleString()} / {MAX.toLocaleString()}
            </span>
            <button
              type="button"
              className="ui-go"
              disabled={!voice || !text.trim() || speak.isPending}
              onClick={go}
            >
              {speak.isPending ? 'Speaking…' : 'Generate speech'}
            </button>
          </div>
        </div>
        {speak.isError ? (
          <p className="vx-problem" role="alert">
            {messageOf(speak.error, 'That could not be spoken just now. Try again.')}
          </p>
        ) : null}

        <h3 className="vx-sub">Recent</h3>
        {spoken.data?.length ? (
          <div className="vx-hist">
            {spoken.data.map((x) => (
              <div key={`${x.asset_id}:${x.created_at}`} className="vx-hrow">
                <Play id={`speech:${x.asset_id}`} src={assetUrl(x.asset_id)} label="this speech" />
                <span className="vx-ht">
                  <b lang={x.language}>{x.text}</b>
                  <small>
                    {names.get(x.voice) ?? x.voice.replace(/^[a-z-]+:/, '')} ·{' '}
                    {formatLength(x.duration_ms)} · {ago(x.created_at)}
                  </small>
                </span>
                <Wave id={`speech:${x.asset_id}`} bars={40} height={26} />
                <a
                  className="vx-iconbtn"
                  href={downloadUrl(x.asset_id, `speech-${x.created_at.slice(0, 10)}`)}
                  aria-label="Download"
                >
                  <svg
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  >
                    <path d="M12 4v11m-5-5 5 5 5-5M5 20h14" />
                  </svg>
                </a>
              </div>
            ))}
          </div>
        ) : (
          <p className="vx-quiet">What you have spoken appears here, to play again or download.</p>
        )}
      </div>

      <aside className="vx-side">
        <h3 className="vx-sub">This voice</h3>
        {chosen ? (
          <p className="vx-side-line">
            <b>{nameOf(chosen)}</b>
            <small>{voiceLine(chosen)}</small>
          </p>
        ) : (
          <p className="vx-quiet">No voice speaks {pack?.name ?? language} here yet.</p>
        )}
        <h3 className="vx-sub">Cost</h3>
        <p className="vx-side-line">
          <b>
            {price === null
              ? '—'
              : price === 0
                ? 'No charge'
                : `About ${price} ${price === 1 ? 'credit' : 'credits'}`}
          </b>
          <small>Per started minute of speech, charged on its real length once it is said.</small>
        </p>
        <h3 className="vx-sub">
          Settings <span className="ui-soon">Soon</span>
        </h3>
        {(
          [
            ['Steadiness', 'More feeling', 'More even'],
            ['Sounds like the voice', 'Looser', 'Closer'],
            ['Expression', 'Plain', 'Big'],
          ] as const
        ).map(([n, l, r]) => (
          <label key={n} className="vx-slider" aria-disabled="true">
            <b>{n}</b>
            <input type="range" disabled defaultValue={50} />
            <span>
              <small>{l}</small>
              <small>{r}</small>
            </span>
          </label>
        ))}
      </aside>
    </div>
  )
}
