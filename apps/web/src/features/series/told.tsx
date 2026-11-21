/**
 * How an episode is told: the language it is spoken in, its voice, and the line under it.
 * Chosen once for a show (`Setup`) and started from in each of its episodes; chosen again at the
 * script, or for another version of a finished one (`Episode`).
 */
import { useEffect, useMemo, useState } from 'react'

import type { LanguageOut } from '@lumina/client'

import { useLanguages, useVoices } from '../../api/queries'
import { Select, type ChoiceGroup } from '../../ui/Select'
import { VoicePick } from '../voice/voices'

export type Told = { language: string; voice: string | null; subtitles: string | null }

export function languageName(code: string): string {
  try {
    return new Intl.DisplayNames(['en'], { type: 'language' }).of(code) ?? code
  } catch {
    return code
  }
}

/** The languages a voice can speak, as choices. */
export function spoken(languages: LanguageOut[]): ChoiceGroup[] {
  const can = languages.filter((l) => l.can_speak)
  return [
    { choices: can.map((l) => ({ value: l.code, label: l.name, hint: l.english, lang: l.code })) },
  ]
}

/**
 * The choice, started from `from` (a show's, an episode's). With no subtitles chosen yet, the
 * Studio's own language goes under an English one. A voice that is not offered for the language
 * becomes the creator's own voice, or the first offered.
 */
export function useTold(from: Partial<Told>, studioLanguage?: string | null) {
  const [language, setLanguage] = useState(from.language || 'en')
  const [subtitles, setSubtitles] = useState<string | null>(
    from.subtitles !== undefined
      ? from.subtitles
      : studioLanguage && studioLanguage !== (from.language || 'en')
        ? studioLanguage
        : null,
  )
  const voices = useVoices(language)
  const all = useMemo(() => (voices.data ?? []).filter((v) => !v.unavailable), [voices.data])
  const [voice, setVoice] = useState<string | null>(from.voice || null)
  useEffect(() => {
    if (!all.length) return
    if (!voice || !all.some((v) => v.id === voice))
      setVoice((all.find((v) => v.mine) ?? all.find((v) => v.house) ?? all[0]!).id)
  }, [all, voice])
  return {
    told: { language, voice, subtitles: subtitles === language ? null : subtitles } as Told,
    voices: all,
    setLanguage,
    setVoice,
    setSubtitles,
  }
}

export type ToldState = ReturnType<typeof useTold>

export function ToldFields({ t }: { t: ToldState }) {
  const languages = useLanguages()
  const { language, voice, subtitles } = t.told
  const under: ChoiceGroup[] = [
    { choices: [{ value: 'none', label: 'No subtitles' }] },
    {
      label: 'Under it',
      choices: (languages.data ?? [])
        .filter((l) => l.can_render && l.code !== language)
        .map((l) => ({ value: l.code, label: l.name, hint: l.english, lang: l.code })),
    },
  ]
  return (
    <div className="sr-told">
      <div className="tk-f">
        <span className="tk-l">Spoken in</span>
        <Select
          className="tk-selbtn"
          label="Spoken in"
          value={language}
          groups={spoken(languages.data ?? [])}
          onChange={t.setLanguage}
        />
      </div>
      <div className="tk-f">
        <span className="tk-l">Voice</span>
        <VoicePick voices={t.voices} value={voice} language={language} onPick={t.setVoice} />
      </div>
      <div className="tk-f">
        <span className="tk-l">Subtitles</span>
        <Select
          className="tk-selbtn"
          label="Subtitles"
          value={subtitles ?? 'none'}
          groups={under}
          onChange={(x) => t.setSubtitles(x === 'none' ? null : x)}
        />
      </div>
    </div>
  )
}
