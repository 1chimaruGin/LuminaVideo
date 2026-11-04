/**
 * Voice Creation: clone your own voice, (soon) design one from words, or pick from the
 * library — and every voice that is yours, playable, below.
 */
import { useState } from 'react'

import type { VoiceOut } from '@lumina/client'

import { messageOf } from '../../api/errors'
import { useDeleteVoice, useMyVoice, useVoices } from '../../api/queries'
import { Skeleton } from '../../ui/Img'
import { Play, Wave } from './audio'
import { Clone } from './Clone'
import { Face, grouped, nameOf, sampleOf, voiceLine } from './voices'

/** Where the trained voices were trained: the language they are found in, whatever is picked
 *  (`ai.vendors.house.SPEAKERS`). */
const TRAINED_IN = 'my'

/** One of the creator's voices, and a language it speaks — the one its sample is read in. */
type Own = { v: VoiceOut; language: string }

export function Create({
  language,
  languages,
  onLanguage,
}: {
  language: string
  languages: { code: string; name: string }[]
  onLanguage: (code: string) => void
}) {
  const mine = useMyVoice()
  const voices = useVoices(language)
  //: The trained voices speak only the languages they were trained in, so they are also
  //: looked for there: "Your voices" lists every voice that is yours, whatever is picked.
  const trained = useVoices(TRAINED_IN === language ? null : TRAINED_IN)
  const [cloning, setCloning] = useState<'record' | 'upload' | null>(null)
  const [browsing, setBrowsing] = useState(false)
  const all = voices.data ?? []
  const own: Own[] = [
    ...all.filter((v) => v.mine).map((v) => ({ v, language })),
    ...(trained.data ?? [])
      .filter((v) => v.mine && !all.some((x) => x.id === v.id))
      .map((v) => ({ v, language: TRAINED_IN })),
  ]
  const library = all.filter((v) => !v.mine && !v.unavailable)
  const nameOfLanguage = (code: string) => languages.find((l) => l.code === code)?.name ?? code

  if (cloning) {
    return (
      <Clone start={cloning} onDone={() => setCloning(null)} onCancel={() => setCloning(null)} />
    )
  }

  return (
    <>
      <div className="vx-cards">
        <article className="vx-opt vx-rim" style={{ '--c': '#ff9fd8' } as React.CSSProperties}>
          <span className="vx-orb" aria-hidden="true">
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
            >
              <rect x="9" y="3" width="6" height="11" rx="3" />
              <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
            </svg>
          </span>
          <b>{mine.data ? 'Clone your voice again' : 'Clone your voice'}</b>
          <small>
            Read aloud for about a minute, or upload a clean recording. Only you can use it
            {mine.data ? ', and it replaces the one you have' : ''}.
          </small>
          <span className="vx-acts">
            <button type="button" className="ui-go" onClick={() => setCloning('record')}>
              Record
            </button>
            <button type="button" className="ui-chip" onClick={() => setCloning('upload')}>
              Upload
            </button>
          </span>
        </article>

        <article
          className="vx-opt vx-rim"
          style={{ '--c': '#a99bff' } as React.CSSProperties}
          aria-disabled="true"
        >
          <span className="vx-ico" aria-hidden="true">
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="M12 3l1.8 4.6L18 9l-4.2 1.4L12 15l-1.8-4.6L6 9l4.2-1.4z" />
              <path d="M19 15l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8z" />
            </svg>
          </span>
          <b>
            Design a voice <span className="ui-soon">Soon</span>
          </b>
          <small>Describe it and get three to choose from.</small>
          <label className="vx-field">
            <input
              disabled
              placeholder="A warm, calm older storyteller"
              aria-label="Describe the voice"
            />
          </label>
          <button type="button" className="ui-go" disabled>
            Make 3 voices
          </button>
        </article>

        <article className="vx-opt vx-rim" style={{ '--c': '#7fd8ff' } as React.CSSProperties}>
          <span className="vx-ico" aria-hidden="true">
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
            >
              <path d="M4 19V5M9 19V5M14 19l-1-14M18 19l2-14" />
            </svg>
          </span>
          <b>Pick from the library</b>
          <small>
            {library.length
              ? `${library.length} narrators and characters for ${languages.find((l) => l.code === language)?.name ?? language}, ready to use.`
              : 'Narrators and characters, ready in every language we speak.'}
          </small>
          <span className="vx-faces" aria-hidden="true">
            {library.slice(0, 5).map((v) => (
              <Face key={v.id} id={v.id} name={nameOf(v)} size="xs" />
            ))}
          </span>
          <button
            type="button"
            className="ui-chip"
            aria-expanded={browsing}
            onClick={() => setBrowsing((b) => !b)}
          >
            {browsing ? 'Hide the library' : 'Browse voices'}
          </button>
        </article>
      </div>

      <div className="vx-subhead">
        <h3>{browsing ? 'The library' : 'Your voices'}</h3>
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
      </div>

      {voices.isLoading ? (
        <div className="vx-rows">
          <Skeleton className="vx-skel-row" />
          <Skeleton className="vx-skel-row" />
        </div>
      ) : browsing ? (
        <Library voices={all} language={language} />
      ) : (
        <Mine
          voices={own}
          languageName={nameOfLanguage}
          made={Boolean(mine.data)}
          onClone={() => setCloning('record')}
        />
      )}
    </>
  )
}

/** The creator's own voices: the one they made, and the trained voices their account has. */
function Mine({
  voices,
  languageName,
  made,
  onClone,
}: {
  voices: Own[]
  languageName: (code: string) => string
  made: boolean
  onClone: () => void
}) {
  const remove = useDeleteVoice()
  const [asking, setAsking] = useState(false)
  if (!voices.length) {
    return (
      <div className="vx-empty">
        <b>No voice of your own yet</b>
        <small>
          {made
            ? 'Your voice does not speak this language here yet.'
            : 'Clone yours once, and every video can be in your voice — in any language.'}
        </small>
        {made ? null : (
          <button type="button" className="ui-chip" onClick={onClone}>
            Record your voice
          </button>
        )}
      </div>
    )
  }
  return (
    <div className="vx-rows">
      {voices.map(({ v, language }) => {
        const clone = v.id.startsWith('eleven')
        return (
          <div
            key={v.id}
            className="vx-vrow vx-rim"
            style={{ '--c': clone ? '#ff9fd8' : '#a99bff' } as React.CSSProperties}
          >
            <Face id={v.id} name={nameOf(v)} />
            <span className="vx-ht">
              <b>{nameOf(v)}</b>
              <small>
                <i className={v.unavailable ? 'vx-dot-wait' : 'vx-dot-ok'} />
                {v.unavailable ??
                  `${clone ? 'Every language' : languageName(language)} · ${voiceLine(v)}`}
              </small>
            </span>
            <Wave id={`sample:${v.id}:${language}`} bars={48} height={30} />
            {v.unavailable ? null : (
              <Play
                id={`sample:${v.id}:${language}`}
                src={sampleOf(v, language)}
                label={nameOf(v)}
              />
            )}
            {clone ? (
              asking ? (
                <span className="vx-confirm">
                  <button
                    type="button"
                    className="ui-chip vx-bad"
                    disabled={remove.isPending}
                    onClick={() => remove.mutate(undefined, { onSettled: () => setAsking(false) })}
                  >
                    {remove.isPending ? 'Deleting…' : 'Delete for good'}
                  </button>
                  <button type="button" className="ui-chip" onClick={() => setAsking(false)}>
                    Keep
                  </button>
                </span>
              ) : (
                <button type="button" className="ui-chip" onClick={() => setAsking(true)}>
                  Delete
                </button>
              )
            ) : (
              <span />
            )}
          </div>
        )
      })}
      {remove.isError ? (
        <p className="vx-problem" role="alert">
          {messageOf(remove.error, 'Your voice could not be deleted. Try again.')}
        </p>
      ) : null}
    </div>
  )
}

/** Every voice for this language, grouped as the picker groups them, each playable. */
function Library({ voices, language }: { voices: VoiceOut[]; language: string }) {
  const groups = grouped(voices)
  if (!groups.length) {
    return (
      <div className="vx-empty">
        <b>No voices for this language yet</b>
        <small>Pick another language above.</small>
      </div>
    )
  }
  return (
    <div className="vx-lib">
      {groups.map(([heading, vs]) => (
        <section key={heading}>
          <h4>{heading}</h4>
          <div className="vx-lib-grid">
            {vs.map((v) => (
              <div key={v.id} className="vx-lib-card">
                <Face id={v.id} name={nameOf(v)} />
                <span className="vx-ht">
                  <b>{nameOf(v)}</b>
                  <small>{voiceLine(v)}</small>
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
