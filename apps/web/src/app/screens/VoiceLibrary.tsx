/**
 * Voices — every voice Lumina can speak in, heard before it is chosen.
 *
 * The picker in the editor is a list of names, and a name says nothing about how a voice
 * sounds. Here each one is a card that plays the same line in the language being dubbed into,
 * so two voices can be compared by ear; filters narrow the library by who is speaking and how
 * natural (and how dear) it is. Your own voice is pinned first — or, before it is made, a card
 * that goes to make it.
 *
 * Opened from a video, "Use this voice" sets that video's voice and goes back to it.
 */
import { useEffect, useMemo, useRef, useState } from 'react'

import { tryMyVoice, voiceSampleUrl } from '../../api/client'
import { useChooseVoice, useLanguages, useMyVoice, useVoices } from '../../api/queries'
import type { Studio } from '../live'
import { View } from '../Shell'
import { Ribbon } from './Voice'

type Who = 'all' | 'female' | 'male'
type Tier = 'all' | 'free' | 'basic' | 'standard' | 'premium'

const VOICED = new Set(['dub', 'recap', 'narrate'])

export function VoiceLibrary({ s }: { s: Studio }) {
  const forVideo = Boolean(s.projectId && VOICED.has(s.recipe))
  const [language, setLanguage] = useState(forVideo ? s.planLanguage : s.language || 'en')
  const [who, setWho] = useState<Who>('all')
  const [tier, setTier] = useState<Tier>('all')
  const [chosen, setChosen] = useState<string | null>(forVideo ? s.voiceId : null)
  const [playing, setPlaying] = useState<string | null>(null)
  const audio = useRef<HTMLAudioElement | null>(null)
  const voices = useVoices(language)
  const langs = useLanguages()
  const myVoice = useMyVoice()
  const choose = useChooseVoice(s.projectId ?? '')

  useEffect(() => () => audio.current?.pause(), [])

  const all = voices.data ?? []
  const mine = all.find((v) => v.mine) ?? null
  const shown = useMemo(
    () =>
      all
        .filter((v) => !v.unavailable && !v.mine)
        .filter((v) => who === 'all' || v.gender === who)
        .filter((v) => tier === 'all' || v.quality === tier),
    [all, who, tier],
  )
  const picked = all.find((v) => v.id === chosen) ?? null
  const languageName = (langs.data ?? []).find((l) => l.code === language)?.english ?? language
  //: Your voice is Premium; its price is whatever a Premium voice costs here.
  const premium = mine?.per_minute ?? all.find((v) => v.quality === 'premium')?.per_minute
  const showMine = tier === 'all' || tier === 'premium'

  const play = async (id: string, isMine: boolean) => {
    audio.current?.pause()
    if (playing === id) {
      setPlaying(null)
      return
    }
    setPlaying(id)
    let src = voiceSampleUrl(id, language)
    if (isMine) {
      try {
        src = (await tryMyVoice(language, '', id)).url
      } catch {
        setPlaying(null)
        return
      }
    }
    const el = new Audio(src)
    audio.current = el
    el.onended = () => setPlaying(null)
    el.onerror = () => setPlaying(null)
    void el.play().catch(() => setPlaying(null))
  }

  return (
    <View wide>
      <div className="vs" data-bar={picked ? true : undefined}>
        <header className="vs-head">
          <div className="vs-title">
            <h1 className="big">Find the voice</h1>
            <p className="vs-body">
              Every sample reads the same line in {languageName}, so you can compare.
            </p>
          </div>
          <div className="vs-filters">
            <select
              className="vs-lang"
              aria-label="Language"
              value={language}
              onChange={(e) => setLanguage(e.target.value)}
            >
              {(langs.data ?? [])
                .filter((l) => l.can_render)
                .map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.english}
                  </option>
                ))}
            </select>
            <span className="vs-seg" role="radiogroup" aria-label="Who">
              {(['all', 'female', 'male'] as const).map((w) => (
                <button
                  key={w}
                  type="button"
                  role="radio"
                  aria-checked={who === w}
                  onClick={() => setWho(w)}
                >
                  {w === 'all' ? 'All' : w === 'female' ? 'Female' : 'Male'}
                </button>
              ))}
            </span>
            <span className="vs-seg" role="radiogroup" aria-label="Quality">
              {/* Free only where the server offers it: a filter that always comes up empty
                  reads as something broken. */}
              {(['all', 'free', 'basic', 'standard', 'premium'] as const)
                .filter((t) => t !== 'free' || all.some((v) => v.quality === 'free'))
                .map((t) => (
                <button
                  key={t}
                  type="button"
                  role="radio"
                  aria-checked={tier === t}
                  onClick={() => setTier(t)}
                >
                  {t === 'all' ? 'All' : tierName(t)}
                </button>
              ))}
            </span>
          </div>
        </header>

        {voices.isLoading ? (
          <div className="vs-grid">
            {Array.from({ length: 8 }, (_, i) => (
              <span key={i} className="vs-card vs-skel" />
            ))}
          </div>
        ) : (
          <div className="vs-grid">
            {showMine ? (
              mine ? (
                <button
                  type="button"
                  className="vs-card vs-mine"
                  aria-pressed={chosen === mine.id}
                  onClick={() => setChosen(mine.id)}
                >
                  <span className="vs-top">
                    <span className="vs-avatar" aria-hidden="true">
                      {(mine.name || 'Y').trim()[0]!.toUpperCase()}
                    </span>
                    <span className="vs-name">
                      <b>Your voice</b>
                      <small>Speaks every language here</small>
                    </span>
                  </span>
                  <span className="vs-note">
                    {mine.name ? `${mine.name} — your` : 'Your'} own voice, in Burmese, English and
                    more.
                  </span>
                  <span className="vs-tier" data-q="premium">
                    Premium · {mine.per_minute} a minute
                  </span>
                </button>
              ) : !myVoice.data ? (
                <button type="button" className="vs-card vs-mine" onClick={() => s.go('voice')}>
                  <span className="vs-top">
                    <span className="vs-avatar" aria-hidden="true">
                      +
                    </span>
                    <span className="vs-name">
                      <b>Your voice</b>
                      <small>Make it in about a minute</small>
                    </span>
                  </span>
                  <span className="vs-note">Your own voice, in Burmese, English and more.</span>
                  {premium ? (
                    <span className="vs-tier" data-q="premium">
                      Premium · {premium} a minute
                    </span>
                  ) : null}
                </button>
              ) : null
            ) : null}
            {shown.map((v, i) => (
              <button
                key={v.id}
                type="button"
                className="vs-card"
                aria-pressed={chosen === v.id}
                onClick={() => setChosen(v.id)}
              >
                <span className="vs-top">
                  <span
                    className="vs-play"
                    role="button"
                    tabIndex={0}
                    aria-label={`Hear ${v.name || v.character}`}
                    data-on={playing === v.id || undefined}
                    onClick={(e) => {
                      e.stopPropagation()
                      void play(v.id, Boolean(v.house))
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault()
                        e.stopPropagation()
                        void play(v.id, Boolean(v.house))
                      }
                    }}
                  >
                    <Glyph on={playing === v.id} />
                  </span>
                  <span className="vs-name">
                    <b>{v.name || v.character}</b>
                    <small>{whoOf(v)}</small>
                  </span>
                </span>
                <Ribbon
                  seed={i * 0.9 + 1}
                  width={240}
                  height={26}
                  quiet={chosen !== v.id && playing !== v.id}
                />
                <span className="vs-tier" data-q={v.quality}>
                  {tierName(v.quality)} · {priceOf(v.per_minute, 'a minute')}
                </span>
              </button>
            ))}
            {!shown.length ? (
              <p className="vs-empty">No voices match those filters in {languageName}.</p>
            ) : null}
          </div>
        )}
      </div>

      {picked ? (
        <div className="vs-bar" role="region" aria-label="Chosen voice">
          <button
            type="button"
            className="vs-play"
            data-on
            aria-label={playing === picked.id ? 'Stop' : `Hear ${picked.name || picked.character}`}
            onClick={() => void play(picked.id, Boolean(picked.mine || picked.house))}
          >
            <Glyph on={playing === picked.id} />
          </button>
          <span className="vs-bar-t">
            <b>
              {picked.mine ? 'Your voice' : picked.name || picked.character}
              {whoOf(picked) ? ` · ${whoOf(picked)}` : ''}
            </b>
            <small>
              {playing === picked.id
                ? `Reading the ${languageName} sample line…`
                : `Plays the ${languageName} sample line`}
            </small>
          </span>
          <span className="vs-bar-price">
            {tierName(picked.quality)} · {priceOf(picked.per_minute, 'credits a minute')}
          </span>
          {forVideo ? (
            <button
              type="button"
              className="btn primary sm"
              disabled={choose.isPending}
              onClick={() => choose.mutate(picked.id, { onSuccess: () => s.go('captions') })}
            >
              {choose.isPending ? 'Choosing…' : 'Use this voice'}
            </button>
          ) : (
            <small className="vs-bar-note">Open a video’s Voice panel to use it.</small>
          )}
        </div>
      ) : null}
    </View>
  )
}

const tierName = (q: string | undefined) => (q ? q[0]!.toUpperCase() + q.slice(1) : 'Basic')

/** A voice's rate, or "no charge" for a Free voice rather than "0 a minute". */
const priceOf = (perMinute: number | undefined, unit: string) =>
  perMinute ? `${perMinute} ${unit}` : 'no charge'

/** "Female · Warm, proud": who is speaking, then how — for a named voice, its character. */
function whoOf(v: { mine?: boolean; gender?: string | null; name?: string; character: string }) {
  if (v.mine) return v.name || ''
  const g = v.gender === 'female' ? 'Female' : v.gender === 'male' ? 'Male' : ''
  return [g, v.name ? v.character : ''].filter(Boolean).join(' · ')
}

function Glyph({ on }: { on: boolean }) {
  return on ? (
    <svg width="10" height="10" viewBox="0 0 12 12" aria-hidden="true">
      <rect x="2.5" y="2" width="2.5" height="8" rx="1" fill="currentColor" />
      <rect x="7" y="2" width="2.5" height="8" rx="1" fill="currentColor" />
    </svg>
  ) : (
    <svg width="10" height="10" viewBox="0 0 12 12" aria-hidden="true">
      <path d="M3 2l7 4-7 4z" fill="currentColor" />
    </svg>
  )
}
