/**
 * Voices as the studio shows them: a face, a name, what kind of voice it is — and the picker
 * that chooses one, every voice playable before it is chosen.
 */
import { useEffect, useMemo, useRef, useState } from 'react'

import type { VoiceOut } from '@lumina/client'

import { tryMyVoice, voiceSampleUrl } from '../../api/client'
import { IconDown } from '../../ui/icons'
import { Play } from './audio'

/** How a voice sounds as a sample: the library's from a public address, the creator's own
 *  through their session — each is a real person's voice, heard only by the accounts allowed. */
export function sampleOf(v: VoiceOut, language: string): string | (() => Promise<string>) {
  return v.mine
    ? async () => (await tryMyVoice(language, '', v.id)).url
    : voiceSampleUrl(v.id, language)
}

/** What a voice is called on a row: its own name, or what it sounds like. */
export const nameOf = (v: VoiceOut) => v.name || v.character

/** A round face for a voice that has no picture: its initial on a colour all its own. */
export function Face({
  id,
  name,
  size = 'md',
}: {
  id: string
  name: string
  size?: 'xs' | 'md' | 'lg'
}) {
  let h = 0
  for (const ch of id) h = (h * 33 + ch.charCodeAt(0)) % 360
  return (
    <span
      className={`vx-face vx-face-${size}`}
      style={{ '--h': h } as React.CSSProperties}
      aria-hidden="true"
    >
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

/** The voice's kind on one line: "Female · Premium · 20 credits a minute". */
export function voiceLine(v: VoiceOut): string {
  return [
    v.mine
      ? v.character || 'Your voice'
      : v.gender === 'female'
        ? 'Female'
        : v.gender === 'male'
          ? 'Male'
          : null,
    QUALITY[v.quality ?? 'basic'],
    v.per_minute ? `${v.per_minute} credits a minute` : 'no charge',
  ]
    .filter(Boolean)
    .join(' · ')
}

/** Groups in the order a creator looks: their own, then the library by quality, best first. */
export function grouped(voices: VoiceOut[]): [string, VoiceOut[]][] {
  const usable = voices.filter((v) => !v.unavailable)
  const groups: [string, VoiceOut[]][] = [
    ['Your voices', usable.filter((v) => v.mine)],
    ['Premium', usable.filter((v) => !v.mine && v.quality === 'premium')],
    ['Standard', usable.filter((v) => !v.mine && v.quality === 'standard')],
    ['Basic', usable.filter((v) => !v.mine && (v.quality ?? 'basic') === 'basic')],
    ['Free', usable.filter((v) => !v.mine && v.quality === 'free')],
  ]
  return groups.filter(([, vs]) => vs.length)
}

/** The voice pill, and the list it opens. */
export function VoicePick({
  voices,
  value,
  language,
  onPick,
}: {
  voices: VoiceOut[]
  value: string | null
  language: string
  onPick: (id: string) => void
}) {
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const current = voices.find((v) => v.id === value) ?? null
  const groups = useMemo(() => grouped(voices), [voices])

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
        <IconDown />
      </button>
      {open ? (
        <div className="vx-menu" role="listbox" aria-label="Voices">
          {groups.length ? (
            groups.map(([heading, vs]) => (
              <div key={heading} className="vx-menu-group">
                <small>{heading}</small>
                {vs.map((v) => (
                  <div key={v.id} className="vx-menu-row" data-on={v.id === value || undefined}>
                    <Play
                      id={`sample:${v.id}:${language}`}
                      src={sampleOf(v, language)}
                      label={nameOf(v)}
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
                      <small>{voiceLine(v)}</small>
                    </button>
                  </div>
                ))}
              </div>
            ))
          ) : (
            <p className="vx-menu-none">No voice speaks this language here yet.</p>
          )}
        </div>
      ) : null}
    </div>
  )
}
