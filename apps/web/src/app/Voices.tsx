/**
 * Choosing how a dub sounds, and hearing it before committing to it.
 *
 * This lives on the preview screen rather than on the brief, and the reason is the whole
 * point of the control: a voice cannot be judged in the abstract. It was asked for up front,
 * beside the target language, which put the question before the creator had anything to judge
 * it against — no transcript, no footage, no sense of the pace. Here they can hear it over
 * their own video, change it, and hear it again.
 *
 * It was a row of seven cards, and that was wrong twice over. It took the width of the whole
 * editor for a single choice, pushing the caption controls down; and seven equal buttons read
 * as seven things to do rather than as one question with seven answers. A select says "pick
 * one" in a shape everybody already knows, sits in the same row as the controls it belongs
 * with, and matches the language pickers one screen back — which are the same kind of
 * decision. The play button beside it is separate on purpose: auditioning a voice and
 * committing to it must not be the same click.
 *
 * Above it, how good the voice is — Basic, Standard or Premium — with what this video's voice
 * costs at each. The quality is the first choice because it decides the price and which
 * voices there are; Standard and Premium are the same people on two models, so moving between
 * them keeps who is speaking.
 */
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from 'react'

import type { VoiceOut } from '@lumina/client'

import { tryMyVoice, voiceSampleUrl } from '../api/client'
import { useChooseVoice, useVoicePrice, useVoices } from '../api/queries'
import { Select } from '../ui/Select'

type Quality = NonNullable<VoiceOut['quality']>

/** The qualities, cheapest first, with what each one is in a few words. Free is offered only
 * where the server has free voices turned on (`EDGE_TTS_ENABLED`). */
const QUALITIES: readonly { id: Quality; label: string; hint: string }[] = [
  //: How each sounds, not what it costs: the card's own price line says that.
  { id: 'free', label: 'Free', hint: 'Clear' },
  { id: 'basic', label: 'Basic', hint: 'Clear' },
  { id: 'standard', label: 'Standard', hint: 'Natural' },
  { id: 'premium', label: 'Premium', hint: 'Most natural' },
]

/** A voice's quality, read from its name the way the server reads it (`domain.voice`). */
function qualityOf(id: string | null): Quality {
  if (id?.startsWith('eleven-turbo:')) return 'standard'
  if (id?.startsWith('eleven:')) return 'premium'
  if (id?.startsWith('edge:')) return 'free'
  return 'basic'
}

/** The groups the voices are listed under, in order. */
const GENDERS = [
  ['female', 'Female voices'],
  ['male', 'Male voices'],
] as const

export function Voices({
  projectId,
  language,
  picked,
  priceKey,
  speaksAs = null,
  children,
}: {
  projectId: string
  /** The language being dubbed *into* — what the sample should read. */
  language: string
  picked: string | null
  /** Changes when the lines do — when this video's voice price can change. */
  priceKey: string
  /**
   * Who the lines say "I" as, in a first-person recap: that gender's voices are listed first,
   * and a voice of the other is named as a mismatch. Warned, not refused — a creator may want
   * it — but never silent: a man's voice saying a woman's "I" is wrong in every line.
   */
  speaksAs?: 'female' | 'male' | null
  /** More controls on the same row, after the sample button — the dub's Generate button. */
  children?: ReactNode
}) {
  const voices = useVoices(language)
  const choose = useChooseVoice(projectId)
  const prices = useVoicePrice(projectId || null, priceKey)
  //: The quality being looked at: the picked voice's, or — before one is picked — what the
  //: creator last pressed, starting from Standard where natural voices exist.
  const [looking, setLooking] = useState<Quality | null>(null)
  const [playing, setPlaying] = useState(false)
  const audio = useRef<HTMLAudioElement | null>(null)

  //: Stop the sample if this screen goes away mid-play. Without it the voice keeps talking
  //: over the next screen, which is a startling way to leave a page.
  useEffect(() => () => audio.current?.pause(), [])

  const play = useCallback(async () => {
    if (!picked) return
    audio.current?.pause()
    //: The creator's own voice is private: its sample is fetched with the session rather than
    //: linked like the library's.
    const own = (voices.data ?? []).some((v) => (v.mine || v.house) && v.id === picked)
    let src = voiceSampleUrl(picked, language)
    if (own) {
      setPlaying(true)
      try {
        //: Which one: the voice they made, or one of the trained voices their account has.
        src = (await tryMyVoice(language, '', picked)).url
      } catch {
        setPlaying(false)
        return
      }
    }
    const el = new Audio(src)
    audio.current = el
    el.onended = () => setPlaying(false)
    el.onerror = () => setPlaying(false)
    setPlaying(true)
    void el.play().catch(() => setPlaying(false))
  }, [picked, language, voices.data])

  const all = useMemo(() => voices.data ?? [], [voices.data])
  const offered = (q: Quality) => all.some((v) => v.quality === q && !v.mine)
  const open = (q: Quality) => all.some((v) => v.quality === q && !v.mine && !v.unavailable)
  //: The picked voice's own quality, as the server lists it; read from its name only for a
  //: voice not in the list (one saved before its engine was turned off).
  const pickedQuality = picked
    ? (all.find((v) => v.id === picked)?.quality ?? qualityOf(picked))
    : null
  const quality: Quality = pickedQuality ?? looking ?? (open('standard') ? 'standard' : 'basic')

  if (!all.length) return null

  /** Move to another quality, keeping the speaker when there is one to keep. */
  const switchTo = (q: Quality) => {
    setLooking(q)
    if (!picked || q === quality) return
    const bare = picked.split(':').pop()
    const current = all.find((v) => v.id === picked)
    const these = all.filter((v) => v.quality === q && !v.mine && !v.house && !v.unavailable)
    const same = these.find((v) => v.id.split(':').pop() === bare)
    const alike = these.find((v) => v.gender === current?.gender)
    const next = same ?? alike ?? these[0]
    if (next) choose.mutate(next.id)
  }

  //: The creator's own and Lumina's voices whichever quality is looked at: they are their own.
  const shown = all.filter((v) => v.mine || v.house || v.quality === quality)
  const usable = shown.filter((v) => !v.unavailable)
  const blocked = shown.filter((v) => v.unavailable)
  const rate = (q: Quality) => all.find((v) => v.quality === q)?.per_minute ?? 0
  //: The narrator's own gender first, when the lines are told as one person.
  const genders = speaksAs === 'male' ? [GENDERS[1], GENDERS[0]] : GENDERS
  const pickedGender = all.find((v) => v.id === picked)?.gender ?? null
  const mismatch = speaksAs !== null && pickedGender !== null && pickedGender !== speaksAs

  return (
    <div className="voices-wrap">
      {offered('free') || offered('standard') || offered('premium') ? (
        <div className="voice-quality" role="radiogroup" aria-label="Voice quality">
          {QUALITIES.filter((q) => offered(q.id)).map((q) => (
            <button
              key={q.id}
              type="button"
              role="radio"
              aria-checked={q.id === quality}
              disabled={choose.isPending || !open(q.id)}
              title={
                open(q.id)
                  ? `${rate(q.id)} credits a minute of voice`
                  : (all.find((v) => v.quality === q.id)?.unavailable ?? '')
              }
              onClick={() => switchTo(q.id)}
            >
              <b>{q.label}</b>
              <small>{q.hint}</small>
              {/* This video's price at that quality, once known; the rate until then. */}
              <em>
                {q.id === 'free'
                  ? 'No charge'
                  : prices.data
                    ? `${prices.data[q.id]} credits`
                    : `${rate(q.id)} credits / min`}
              </em>
            </button>
          ))}
        </div>
      ) : null}
      <div className="lang voices">
        <span>Spoken by</span>
        <span className="voices-pick">
          <Select
            className="ed-sel"
            label="Spoken by"
            value={picked ?? ''}
            groups={[
              ...(usable.some((v) => v.mine)
                ? [
                    {
                      label: usable.filter((v) => v.mine).length > 1 ? 'Your voices' : 'Your voice',
                      choices: usable
                        .filter((v) => v.mine)
                        .map((v) => ({
                          value: v.id,
                          label: v.name || 'My voice',
                          hint: v.character || 'Your voice',
                        })),
                    },
                  ]
                : []),
              //: Lumina's own voices, native speakers trained here: a group of their own.
              ...(usable.some((v) => v.house)
                ? [
                    {
                      label: 'Lumina voices',
                      choices: usable
                        .filter((v) => v.house)
                        .map((v) => ({
                          value: v.id,
                          label: v.name || v.character,
                          hint: [v.gender === 'female' ? 'Female' : 'Male', v.character]
                            .filter(Boolean)
                            .join(' · '),
                        })),
                    },
                  ]
                : []),
              //: Grouped by whether it is a female or a male voice — the first thing a dub has
              //: to match is the person on screen.
              ...genders.flatMap(([gender, heading]) => {
                //: Not the creator's own or Lumina's: those are listed above — once, not twice.
                const these = usable.filter((v) => v.gender === gender && !v.mine && !v.house)
                return these.length
                  ? [
                      {
                        label: heading,
                        choices: these.map((v) => ({
                          value: v.id,
                          label: v.name || v.character,
                          hint: `${v.name ? `${v.character} · ` : ''}${gender === 'female' ? 'Female' : 'Male'}`,
                        })),
                      },
                    ]
                  : []
              }),
              ...(usable.some((v) => !v.gender && !v.mine)
                ? [
                    {
                      label: 'Other voices',
                      choices: usable
                        .filter((v) => !v.gender && !v.mine)
                        .map((v) => ({ value: v.id, label: v.character })),
                    },
                  ]
                : []),
              //: Listed as unpickable, with the reason: absent reads as a bug, this as a roadmap.
              ...(blocked.length
                ? [
                    {
                      label: 'Not available yet',
                      choices: blocked.map((v) => ({
                        value: v.id,
                        label: v.character,
                        hint: v.unavailable ?? undefined,
                        disabled: true,
                      })),
                    },
                  ]
                : []),
            ]}
            onChange={(id) => {
              if (!choose.isPending) choose.mutate(id || null)
            }}
          />
          <button
            type="button"
            className="voice-play"
            disabled={!picked}
            aria-label="Hear a sample of this voice"
            title={picked ? 'Hear this voice read a line' : 'Choose a voice first'}
            data-on={playing}
            onClick={() => void play()}
          >
            {playing ? '■' : '▶'}
          </button>
          {children}
        </span>
      </div>
      {mismatch ? (
        <p className="voice-mismatch" role="note">
          This recap is told by its lead, a {speaksAs === 'female' ? 'woman' : 'man'}, as “I”. A{' '}
          {speaksAs === 'female' ? 'female' : 'male'} voice will sound like them.
        </p>
      ) : null}
    </div>
  )
}
