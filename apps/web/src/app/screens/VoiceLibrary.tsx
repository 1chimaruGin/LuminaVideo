/**
 * Voices — every voice Lumina can speak in, heard before it is chosen.
 *
 * The picker in the editor is a list of names, and a name says nothing about how a voice
 * sounds. Here each one is a card that plays the same line in the language being dubbed into,
 * so two voices can be compared by ear; filters narrow the library by who is speaking and how
 * natural (and how dear) it is. Your own voice, once made, is pinned first.
 *
 * Opened from a video, "Use this voice" sets that video's voice and goes back to it.
 */
import { useEffect, useMemo, useRef, useState } from 'react'

import { tryMyVoice, voiceSampleUrl } from '../../api/client'
import { useChooseVoice, useLanguages, useVoices } from '../../api/queries'
import type { Studio } from '../live'
import { View } from '../Shell'

type Who = 'all' | 'female' | 'male'
type Tier = 'all' | 'basic' | 'standard' | 'premium'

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
  const choose = useChooseVoice(s.projectId ?? '')

  useEffect(() => () => audio.current?.pause(), [])

  const shown = useMemo(
    () =>
      (voices.data ?? [])
        .filter((v) => !v.unavailable || v.mine)
        .filter((v) => who === 'all' || v.gender === who || v.mine)
        .filter((v) => tier === 'all' || v.quality === tier)
        .sort((a, b) => Number(b.mine) - Number(a.mine)),
    [voices.data, who, tier],
  )
  const picked = (voices.data ?? []).find((v) => v.id === chosen) ?? null

  const play = async (id: string, mine: boolean) => {
    audio.current?.pause()
    if (playing === id) {
      setPlaying(null)
      return
    }
    setPlaying(id)
    let src = voiceSampleUrl(id, language)
    if (mine) {
      try {
        src = (await tryMyVoice(language, '')).url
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
      <div className="vl">
        <header className="vl-head">
          <div>
            <h1 className="big">Find the voice</h1>
            <p className="lede">Every sample reads the same line, so you can compare by ear.</p>
          </div>
          <div className="vl-filters">
            <label className="field vl-lang">
              <span>Language</span>
              <select value={language} onChange={(e) => setLanguage(e.target.value)}>
                {(langs.data ?? [])
                  .filter((l) => l.can_render)
                  .map((l) => (
                    <option key={l.code} value={l.code}>
                      {l.name}
                    </option>
                  ))}
              </select>
            </label>
            <span className="vl-seg" role="radiogroup" aria-label="Who">
              {(['all', 'female', 'male'] as const).map((w) => (
                <button key={w} type="button" role="radio" aria-checked={who === w} onClick={() => setWho(w)}>
                  {w === 'all' ? 'All' : w === 'female' ? 'Female' : 'Male'}
                </button>
              ))}
            </span>
            <span className="vl-seg" role="radiogroup" aria-label="Quality">
              {(['all', 'basic', 'standard', 'premium'] as const).map((t) => (
                <button key={t} type="button" role="radio" aria-checked={tier === t} onClick={() => setTier(t)}>
                  {t === 'all' ? 'All' : t[0]!.toUpperCase() + t.slice(1)}
                </button>
              ))}
            </span>
          </div>
        </header>

        {voices.isLoading ? (
          <div className="vl-grid">
            {Array.from({ length: 8 }, (_, i) => (
              <span key={i} className="vl-card vl-skel" />
            ))}
          </div>
        ) : shown.length ? (
          <div className="vl-grid">
            {shown.map((v, i) => (
              <button
                key={v.id}
                type="button"
                className="tile vl-card"
                aria-pressed={chosen === v.id}
                onClick={() => setChosen(v.id)}
              >
                <span className="vl-top">
                  <span
                    className="vl-play"
                    role="button"
                    tabIndex={0}
                    aria-label={`Hear ${v.name || v.character}`}
                    data-on={playing === v.id || undefined}
                    onClick={(e) => {
                      e.stopPropagation()
                      void play(v.id, Boolean(v.mine))
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault()
                        e.stopPropagation()
                        void play(v.id, Boolean(v.mine))
                      }
                    }}
                  >
                    {playing === v.id ? '■' : '▶'}
                  </span>
                  <span className="vl-name">
                    <b>{v.mine ? v.name || 'Your voice' : v.name || v.character}</b>
                    <small>
                      {v.mine
                        ? 'Your voice'
                        : `${v.gender === 'female' ? 'Female' : v.gender === 'male' ? 'Male' : ''}${v.name ? ` · ${v.character}` : ''}`}
                    </small>
                  </span>
                </span>
                <Wave seed={i * 0.9 + 1} on={chosen === v.id || playing === v.id} />
                <span className="vl-foot">
                  <span className="vl-q" data-q={v.quality}>
                    {tierName(v.quality)}
                  </span>
                  <small>{v.per_minute} credits a minute</small>
                </span>
              </button>
            ))}
          </div>
        ) : (
          <p className="lede">No voices match those filters in this language.</p>
        )}
      </div>

      {picked ? (
        <div className="vl-bar" role="region" aria-label="Chosen voice">
          <span className="vl-bar-t">
            <b>{picked.mine ? picked.name || 'Your voice' : picked.name || picked.character}</b>
            <small>
              {tierName(picked.quality)} · {picked.per_minute} credits a minute
            </small>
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
            <small className="vl-bar-note">Open a video’s Voice panel to use it.</small>
          )}
        </div>
      ) : null}
    </View>
  )
}

const tierName = (q: string | undefined) => (q ? q[0]!.toUpperCase() + q.slice(1) : 'Basic')

/** A short ribbon of sound for a card, in the voice's colours when it is the one in play. */
function Wave({ seed, on }: { seed: number; on: boolean }) {
  const d = useMemo(() => {
    const n = 48
    const W = 240
    const mid = 13
    let top = ''
    const bot: string[] = []
    for (let i = 0; i <= n; i++) {
      const v =
        Math.pow(Math.sin((Math.PI * i) / n), 1.1) *
        (0.5 + 0.5 * Math.abs(Math.sin(i * 0.43 + seed) * Math.cos(i * 0.17 + seed * 2)))
      const x = ((i / n) * W).toFixed(1)
      top += `${i ? ' L' : 'M'}${x} ${(mid - v * 11).toFixed(1)}`
      bot.unshift(` L${x} ${(mid + v * 8).toFixed(1)}`)
    }
    return `${top}${bot.join('')} Z`
  }, [seed])
  return (
    <svg className="vl-wave" viewBox="0 0 240 26" preserveAspectRatio="none" aria-hidden="true">
      <defs>
        <linearGradient id={`vl-g-${seed}`} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#3ee6ff" />
          <stop offset=".5" stopColor="#8b7bff" />
          <stop offset="1" stopColor="#ff5fd2" />
        </linearGradient>
      </defs>
      <path d={d} fill={on ? `url(#vl-g-${seed})` : 'rgba(134,140,161,.35)'} />
    </svg>
  )
}
