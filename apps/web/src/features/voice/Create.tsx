/**
 * Voice Creation: clone your own voice, (soon) design one from words, or pick from the
 * library — and every voice that is yours, playable, below.
 */
import { useState } from 'react'

import type { LanguageOut, VoiceOut } from '@lumina/client'

import { messageOf } from '../../api/errors'
import { useDeleteVoice, useMyVoice, useTraining, useVoices } from '../../api/queries'
import { Skeleton } from '../../ui/Img'
import { Select } from '../../ui/Select'
import { Play } from './audio'
import { Clone } from './Clone'
import { Train } from './Train'
import { Face, grouped, languageGroups, nameOf, sampleOf, voiceLine } from './voices'

/** One of the creator's voices, and a language it speaks — the one its sample is read in. */
type Own = { v: VoiceOut; language: string }

export function Create({
  language,
  languages,
  onLanguage,
}: {
  language: string
  languages: LanguageOut[]
  onLanguage: (code: string) => void
}) {
  const mine = useMyVoice()
  const voices = useVoices(language)
  const [cloning, setCloning] = useState<'record' | 'upload' | null>(null)
  const [browsing, setBrowsing] = useState(false)
  const [trainingOpen, setTrainingOpen] = useState(false)
  const trained = useTraining()
  const all = voices.data ?? []
  const own: Own[] = all.filter((v) => v.mine).map((v) => ({ v, language }))
  const library = all.filter((v) => !v.mine && !v.unavailable)
  const nameOfLanguage = (code: string) => languages.find((l) => l.code === code)?.name ?? code

  if (cloning) {
    return (
      <Clone start={cloning} onDone={() => setCloning(null)} onCancel={() => setCloning(null)} />
    )
  }
  if (trainingOpen) return <Train onClose={() => setTrainingOpen(false)} />

  return (
    <>
      <div className="vx-cards">
        <article className="vx-opt">
          <span className="vx-opt-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeLinecap="round">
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

        <article className="vx-opt vx-opt-key">
          <span className="vx-opt-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeLinecap="round">
              <path d="M5 7h9M5 12h6M5 17h4" />
              <path d="M17 9.5a3.5 3.5 0 0 1 0 5M19.5 7a7 7 0 0 1 0 10" />
            </svg>
          </span>
          <b>Train your Burmese voice</b>
          <small>{trainLine(trained.data?.status, trained.data?.chosen)}</small>
          <span className="vx-acts">
            <button type="button" className="ui-go" onClick={() => setTrainingOpen(true)}>
              {trainButton(trained.data?.status, Object.keys(trained.data?.takes ?? {}).length)}
            </button>
          </span>
        </article>

        <article className="vx-opt" aria-disabled="true">
          <span className="vx-opt-icon" aria-hidden="true">
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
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
          <small>Describe the voice you want, and choose from three made for you.</small>
        </article>

        <article className="vx-opt">
          <span className="vx-opt-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeLinecap="round">
              <path d="M4 19V5M9 19V5M14 19l-1-14M18 19l2-14" />
            </svg>
          </span>
          <b>Pick from the library</b>
          <small>
            {library.length
              ? `${library.length} narrators and characters in ${nameOfLanguage(language)}, ready to use.`
              : 'Narrators and characters, ready in every language we speak.'}
          </small>
          <span className="vx-acts">
            <button type="button" className="ui-chip" onClick={() => setBrowsing(true)}>
              Browse voices
            </button>
          </span>
        </article>
      </div>

      <div className="vx-subhead">
        <div className="vx-tabs" role="tablist" aria-label="Voices">
          <button
            type="button"
            role="tab"
            aria-selected={!browsing}
            onClick={() => setBrowsing(false)}
          >
            Your voices <b>{own.length}</b>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={browsing}
            onClick={() => setBrowsing(true)}
          >
            Library <b>{library.length}</b>
          </button>
        </div>
        <Select
          className="vx-langbtn"
          label="Language"
          value={language}
          groups={languageGroups(languages)}
          onChange={onLanguage}
        />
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

/** What the training card says, by where the creator's trained voice is. */
function trainLine(status?: string, chosen?: string): string {
  if (status === 'queued' || status === 'training')
    return 'Training on our machines now. Each version appears as it is ready.'
  if (status === 'ready')
    return chosen
      ? 'Your trained voice is in every task, as "My Burmese voice".'
      : 'Versions are ready. Choose one by ear.'
  return 'Read 244 short lines. We train a voice from them on our own machines — the best Burmese.'
}

function trainButton(status: string | undefined, takes: number): string {
  if (status === 'queued' || status === 'training') return 'See progress'
  if (status === 'ready') return 'Choose a version'
  return takes ? 'Go on recording' : 'Start'
}

/** The creator's own voice: the one they made. */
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
          <div key={v.id} className="vx-row">
            <Face id={v.id} name={nameOf(v)} />
            <span className="vx-ht">
              <b>{nameOf(v)}</b>
              <small>
                {v.unavailable ? <i className="vx-dot-wait" /> : null}
                {v.unavailable ?? voiceLine(v)}
              </small>
            </span>
            <span className="vx-tag" lang={clone ? undefined : language}>
              {clone ? 'Every language' : languageName(language)}
            </span>
            {v.unavailable ? (
              <span />
            ) : (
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
