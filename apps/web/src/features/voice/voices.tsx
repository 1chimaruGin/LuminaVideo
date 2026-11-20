/**
 * Voices as the studio shows them: a face, a name, what kind of voice it is — and the picker
 * that chooses one, every voice playable before it is chosen.
 */
import { useEffect, useMemo, useRef, useState } from 'react'

import type { LanguageOut, VoiceOut } from '@lumina/client'

import { tryMyVoice, voiceSampleUrl } from '../../api/client'
import type { Choice, ChoiceGroup } from '../../ui/Select'
import { IconDown } from '../../ui/icons'
import { Play } from './audio'

/** How a voice sounds as a sample: the library's from a public address, the creator's own
 *  through their session — each is a real person's voice, heard only by the accounts allowed. */
export function sampleOf(v: VoiceOut, language: string): string | (() => Promise<string>) {
  return v.mine || v.house
    ? async () => (await tryMyVoice(language, '', v.id)).url
    : voiceSampleUrl(v.id, language)
}

/** What a voice is called on a row: its own name, or what it sounds like. */
export const nameOf = (v: VoiceOut) => v.name || v.character

/** A voice's mark where it has no picture: its initial, in the same grey circle as the
 *  account's own. */
export function Face({ name, size = 'md' }: { id?: string; name: string; size?: 'xs' | 'md' }) {
  return (
    <span className={`vx-face vx-face-${size}`} aria-hidden="true">
      {(name.trim()[0] ?? '·').toUpperCase()}
    </span>
  )
}

const QUALITY: Record<string, string> = {
  free: 'Free',
  basic: 'Basic',
  standard: 'Standard',
  premium: 'Premium',
}

/** The voice's kind on one line: "Female · Premium · 20 credits a minute" — without the
 *  quality where a heading already says it. */
export function voiceLine(v: VoiceOut, quality = true): string {
  return [
    v.mine
      ? v.character || 'Your voice'
      : v.gender === 'female'
        ? 'Female'
        : v.gender === 'male'
          ? 'Male'
          : null,
    quality ? QUALITY[v.quality ?? 'basic'] : null,
    v.per_minute ? `${v.per_minute} credits a minute` : 'no charge',
  ]
    .filter(Boolean)
    .join(' · ')
}

/** Groups in the order a creator looks: their own, Lumina's, then the library by quality,
 *  best first. */
export function grouped(voices: VoiceOut[]): [string, VoiceOut[]][] {
  const usable = voices.filter((v) => !v.unavailable)
  const library = usable.filter((v) => !v.mine && !v.house)
  const groups: [string, VoiceOut[]][] = [
    ['Your voices', usable.filter((v) => v.mine)],
    ['Lumina voices', usable.filter((v) => v.house)],
    ['Premium voices', library.filter((v) => v.quality === 'premium')],
    ['Standard', library.filter((v) => v.quality === 'standard')],
    ['Basic', library.filter((v) => (v.quality ?? 'basic') === 'basic')],
    ['Free', library.filter((v) => v.quality === 'free')],
  ]
  return groups.filter(([, vs]) => vs.length)
}

/** What kind of voice, in a few words: "Man · Narrator", "Woman · Warm, proud". */
export function kindOf(v: VoiceOut): string {
  if (v.mine) return v.character || 'Your voice'
  const who = v.gender === 'female' ? 'Woman' : v.gender === 'male' ? 'Man' : null
  return [who, v.character || null].filter(Boolean).join(' · ')
}

/** A group's price, when every voice in it costs the same. */
function groupPrice(vs: VoiceOut[]): string | null {
  const rates = new Set(vs.map((v) => v.per_minute ?? 0))
  if (rates.size !== 1) return null
  const [rate] = [...rates]
  return rate ? `${rate} credits a minute` : 'No charge'
}

type Who = 'all' | 'male' | 'female'

/** The voice pill, and the list it opens: searchable and split by man and woman once there
 *  are more than a handful to look through. */
export function VoicePick({
  voices,
  value,
  language,
  onPick,
  detail = false,
}: {
  voices: VoiceOut[]
  value: string | null
  language: string
  onPick: (id: string) => void
  /** Show what kind of voice the chosen one is, beside its name. */
  detail?: boolean
}) {
  const [open, setOpen] = useState(false)
  const [find, setFind] = useState('')
  const [who, setWho] = useState<Who>('all')
  const box = useRef<HTMLDivElement>(null)
  const current = voices.find((v) => v.id === value) ?? null
  const many = voices.length > 8
  const shown = useMemo(() => {
    const q = find.trim().toLowerCase()
    return voices.filter(
      (v) =>
        (who === 'all' || v.gender === who) &&
        (!q || `${nameOf(v)} ${v.character}`.toLowerCase().includes(q)),
    )
  }, [voices, find, who])
  const groups = useMemo(() => grouped(shown), [shown])

  useEffect(() => {
    if (!open) return
    const away = (e: MouseEvent) => {
      if (!box.current?.contains(e.target as Node)) setOpen(false)
    }
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', away)
    document.addEventListener('keydown', esc)
    return () => {
      document.removeEventListener('mousedown', away)
      document.removeEventListener('keydown', esc)
    }
  }, [open])

  return (
    <div className="vx-pick" ref={box}>
      <button
        type="button"
        className="vx-pill"
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        {current ? <Face id={current.id} name={nameOf(current)} size="xs" /> : null}
        <span>{current ? nameOf(current) : 'Choose a voice'}</span>
        {detail && current && kindOf(current) ? (
          <span className="vx-pill-k">{kindOf(current)}</span>
        ) : null}
        <IconDown />
      </button>
      {open ? (
        <div className="vx-menu" role="listbox" aria-label="Voices">
          {many ? (
            <div className="vx-menu-find">
              <input
                type="search"
                value={find}
                placeholder="Search voices"
                aria-label="Search voices"
                onChange={(e) => setFind(e.target.value)}
              />
              <div className="vx-seg" role="group" aria-label="Who">
                {(
                  [
                    ['all', 'All'],
                    ['male', 'Man'],
                    ['female', 'Woman'],
                  ] as const
                ).map(([k, label]) => (
                  <button key={k} type="button" aria-pressed={who === k} onClick={() => setWho(k)}>
                    {label}
                  </button>
                ))}
              </div>
            </div>
          ) : null}
          {groups.length ? (
            groups.map(([heading, vs]) => (
              <div key={heading} className="vx-menu-group">
                <small>
                  {heading}
                  {groupPrice(vs) ? <span>{groupPrice(vs)}</span> : null}
                </small>
                {vs.map((v) => (
                  <div key={v.id} className="vx-menu-row" data-on={v.id === value || undefined}>
                    <Play
                      id={`sample:${v.id}:${language}`}
                      src={sampleOf(v, language)}
                      label={nameOf(v)}
                      size="line"
                    />
                    <button
                      type="button"
                      role="option"
                      aria-selected={v.id === value}
                      onClick={() => {
                        onPick(v.id)
                        setOpen(false)
                      }}
                    >
                      <b>{nameOf(v)}</b>
                      <small>{groupPrice(vs) ? kindOf(v) : voiceLine(v)}</small>
                    </button>
                  </div>
                ))}
              </div>
            ))
          ) : (
            <p className="vx-menu-none">
              {voices.length ? 'No voice matches.' : 'No voice speaks this language here yet.'}
            </p>
          )}
        </div>
      ) : null}
    </div>
  )
}

/** A voice's name from its id alone, for a voice no longer in the list shown: `house:m1` → M1. */
export const bareName = (id: string) => {
  const [prefix, rest] = id.includes(':') ? id.split(/:(.*)/) : ['', id]
  return prefix === 'house' ? (rest ?? id).toUpperCase() : (rest ?? id)
}

/** Languages as a dropdown's groups: the ones most made in first, each in its own script with
 *  its English name under it. */
export function languageGroups(languages: LanguageOut[]): ChoiceGroup[] {
  const choice = (l: LanguageOut): Choice => ({
    value: l.code,
    label: l.name,
    hint: l.english !== l.name ? l.english : undefined,
    lang: l.code,
  })
  const top = languages.filter((l) => l.common_target)
  const rest = languages.filter((l) => !l.common_target)
  return top.length && rest.length
    ? [
        { label: 'Most used', choices: top.map(choice) },
        { label: 'All languages', choices: rest.map(choice) },
      ]
    : [{ choices: languages.map(choice) }]
}
