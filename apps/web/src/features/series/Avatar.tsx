/**
 * Create → Talking avatar: a photo says the creator's words, in the voice they pick
 * (`lumina.api.routers.avatar`).
 *
 * One photo of a face, up to about thirty seconds of words, the language they are spoken in and
 * the voice — the creator's own first, when they have one. The words are spoken, the photo is
 * lip-synced to them, and the clip is shown here to watch and download.
 */
import { useEffect, useRef, useState } from 'react'

import { assetUrl, downloadUrl } from '../../api/client'
import { messageOf, shortfallOf } from '../../api/errors'
import {
  useAvatarQuote,
  useLanguages,
  useMakeAvatar,
  useOneClip,
  useUpload,
} from '../../api/queries'
import { Select } from '../../ui/Select'
import { IconBack } from '../../ui/icons'
import { VoicePick } from '../voice/voices'
import { spoken, useTold } from './told'

/** Words wait this long after the last key before they are priced. */
const SETTLE_MS = 600

export function Avatar({
  onBack,
  studioLanguage,
}: {
  onBack: () => void
  studioLanguage?: string | null
}) {
  const upload = useUpload()
  const make = useMakeAvatar()
  const languages = useLanguages()
  const t = useTold({ language: studioLanguage || 'en' })
  const { language, voice } = t.told
  const [photo, setPhoto] = useState<{ id: string; url: string } | null>(null)
  const [words, setWords] = useState('')
  const [settled, setSettled] = useState('')
  const [consent, setConsent] = useState(false)
  const [project, setProject] = useState<string | null>(null)
  useEffect(() => {
    const later = window.setTimeout(() => setSettled(words.trim()), SETTLE_MS)
    return () => window.clearTimeout(later)
  }, [words])
  const quote = useAvatarQuote(
    settled ? { words: settled, voice_id: voice ?? undefined, language } : null,
  )
  const clip = useOneClip(project)
  const scene = clip.data?.scenes?.[0]
  const done = scene?.final_asset_id ?? null
  const failed = scene?.state === 'failed'
  const result = useRef<HTMLElement>(null)
  useEffect(() => {
    if (project) result.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }, [project])

  const pick = (file: File | undefined) => {
    if (!file) return
    const url = URL.createObjectURL(file)
    upload.mutate(file, {
      onSuccess: (up) => setPhoto({ id: (up as { asset_id: string }).asset_id, url }),
    })
  }
  const tooLong = quote.isError
  const missing = !photo
    ? 'Add a photo of a face'
    : !words.trim()
      ? 'Write what they say'
      : !voice
        ? 'Choose a voice'
        : !consent
          ? 'Confirm the face is yours to use'
          : tooLong
            ? messageOf(quote.error)
            : null
  const go = () =>
    photo &&
    voice &&
    make.mutate(
      {
        portrait_asset_id: photo.id,
        words: words.trim(),
        voice_id: voice,
        language,
        consent,
      },
      { onSuccess: (made) => setProject(String(made.project_id)) },
    )
  const short = shortfallOf(make.error)
  const cost = quote.data
    ? `${quote.data.price} credits · about ${quote.data.seconds} seconds`
    : 'Priced as you write'

  return (
    <div className="sr tr">
      <button type="button" className="sr-back" onClick={onBack}>
        <IconBack />
        Create
      </button>
      <span className="sr-eyebrow">Talking avatar</span>
      <h1 className="sr-h1">Your photo says your words</h1>
      <p className="sr-lede">
        One photo of a face and up to thirty seconds of words. They are spoken in the voice you pick
        — your own, if you have made one — and the lips move with them.
      </p>

      {project ? (
        <section ref={result} className="tr-make" aria-live="polite">
          <h2>Your talking avatar</h2>
          {done ? (
            <div className="tr-done">
              <video src={assetUrl(done)} controls autoPlay playsInline />
              <div className="sr-acts">
                <a className="ui-go" href={downloadUrl(done, 'Talking avatar.mp4')}>
                  Download
                </a>
                <button type="button" className="ui-chip" onClick={() => setProject(null)}>
                  Make another
                </button>
              </div>
            </div>
          ) : failed ? (
            <p className="tk-problem">
              {scene?.error || 'It could not be made this time. Your credits are back.'}
            </p>
          ) : (
            <p className="tr-wait">
              <i aria-hidden="true" />
              Making it, a minute or two. You can leave this page; it waits in Projects.
            </p>
          )}
        </section>
      ) : (
        <section className="tr-make">
          <div className="tr-form">
            <label className="tr-photo" data-has={photo ? true : undefined}>
              {photo ? <img src={photo.url} alt="" /> : <b>+</b>}
              <span>
                {upload.isPending
                  ? 'Uploading…'
                  : photo
                    ? 'Change the photo'
                    : 'A photo of one face, looking at the camera'}
              </span>
              <input
                type="file"
                accept="image/*"
                onChange={(ev) => pick(ev.target.files?.[0])}
                aria-label="Photo"
              />
            </label>
            <div className="tr-fields">
              <label className="sr-field av-words">
                <textarea
                  value={words}
                  maxLength={600}
                  rows={5}
                  placeholder="What they say — up to about thirty seconds"
                  aria-label="What they say"
                  onChange={(ev) => setWords(ev.target.value)}
                />
              </label>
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
                  <VoicePick
                    voices={t.voices}
                    value={voice}
                    language={language}
                    onPick={t.setVoice}
                  />
                </div>
              </div>
              <label className="tr-consent">
                <input
                  type="checkbox"
                  checked={consent}
                  onChange={(ev) => setConsent(ev.target.checked)}
                />
                This face is mine, or I have the person’s permission to make them speak.
              </label>
              {upload.error ? <p className="tk-problem">{messageOf(upload.error)}</p> : null}
              {make.error ? (
                <p className="tk-problem" role="alert">
                  {short
                    ? `This needs ${short.needed} credits and you have ${short.available}.`
                    : messageOf(make.error)}
                </p>
              ) : null}
              <small className="sr-cost">{missing ?? cost}</small>
              <button
                type="button"
                className="ui-go"
                disabled={Boolean(missing) || make.isPending}
                onClick={go}
              >
                {make.isPending ? 'Starting…' : 'Make it'}
              </button>
            </div>
          </div>
        </section>
      )}
    </div>
  )
}
