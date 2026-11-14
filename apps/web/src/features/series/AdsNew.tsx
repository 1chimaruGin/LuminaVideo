/**
 * Create → Ads (`research/ads/design`, canvas "Ads — every screen", approved 14 Nov 2026): a
 * shop's product photo in, a short spoken ad out.
 *
 * One box first — the photos (one to four; a phone photo is fine), what it is, the price and the
 * old one, the offer, how to order — then how it sells (a showcase, a problem and its fix, a sale,
 * three reasons) and where the product is shown. Everything else is set for the creator and folded
 * under "More options": the voice, the language, 15 or 30 seconds, and the two fonts the words
 * on screen are drawn in (the price tag and end card, and the captions), each shown in itself.
 *
 * Made on the Series engine (`intelligence.ads`): Lumina writes the lines, redraws the photo
 * into each shot keeping its label, and draws the price tag and end card over the pictures.
 */
import { useEffect, useMemo, useState } from 'react'

import type { FontsOut } from '@lumina/client'

import { messageOf, shortfallOf } from '../../api/errors'
import {
  useCredits,
  useFonts,
  useLanguages,
  useSeriesPrices,
  useStartEpisode,
} from '../../api/queries'
import { uploadFile } from '../../api/upload'
import { registerFonts } from '../../app/fonts'
import { Select, type ChoiceGroup } from '../../ui/Select'
import { IconBack } from '../../ui/icons'
import { VoicePick, bareName } from '../voice/voices'
import { Pick } from './StoryNew'
import { languageName, spoken, useTold } from './told'

type Kind = 'showcase' | 'problem' | 'sale' | 'reasons'
type Scene = 'auto' | 'studio' | 'in_hand' | 'home' | 'outdoors' | 'table'

/** How it sells, each shown by a shot of the sample ad (`research/ads/sample`). */
const KINDS: { id: Kind; name: string; line: string }[] = [
  { id: 'showcase', name: 'Showcase', line: 'Your product at its best, then the price' },
  { id: 'problem', name: 'Problem → fix', line: 'An everyday problem, then your product' },
  { id: 'sale', name: 'Sale / promo', line: 'The offer first: price, today only' },
  { id: 'reasons', name: '3 reasons to buy', line: '1, 2, 3, each with its own shot' },
]
export const AD_KIND_NAME: Record<string, string> = Object.fromEntries(
  KINDS.map((k) => [k.id, k.name]),
)
const SCENES: [Scene, string][] = [
  ['auto', 'Lumina picks'],
  ['studio', 'Studio'],
  ['in_hand', 'In hand'],
  ['home', 'At home'],
  ['outdoors', 'Outdoors'],
  ['table', 'On a table'],
]
const MAX_PHOTOS = 4
/** "More options" left open, remembered for the creator who opens it. */
const MORE_KEY = 'lumina.ads.more'
/** The faces an ad is drawn in when the creator does not pick (`ads.DEFAULT_*`). */
const DEFAULT_TITLE = 'fraunces'
const DEFAULT_CAPTION: Record<string, string> = { my: 'sagar' }
const DEFAULT_CAPTION_ANY = 'instrument_sans'
/** A line to show each caption face in, in the ad's language. */
const SAMPLE: Record<string, string> = {
  my: 'အရည်အသွေး ကောင်းပြီး စျေးနှုန်း သင့်တင့်ပါတယ်။',
  en: 'Soft, fresh, every single morning.',
}

type Photo = { asset: string; preview: string }

function remembered(): boolean {
  try {
    return localStorage.getItem(MORE_KEY) === '1'
  } catch {
    return false
  }
}

/** A typeface's CSS family list for a language, as the renderer will draw it. */
function familyCss(data: FontsOut | undefined, language: string, typeface: string): string {
  const stack = data?.languages.find((l) => l.code === language)?.stacks[typeface] ?? []
  return stack.length
    ? stack.map((f) => (f === 'serif' || f === 'sans-serif' ? f : `"${f}"`)).join(', ')
    : 'inherit'
}

const IconPlus = () => (
  <svg
    width="18"
    height="18"
    viewBox="0 0 18 18"
    aria-hidden="true"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.5"
  >
    <path d="M9 3.5v11M3.5 9h11" />
  </svg>
)
const IconX = () => (
  <svg
    width="12"
    height="12"
    viewBox="0 0 12 12"
    aria-hidden="true"
    stroke="currentColor"
    strokeWidth="1.4"
  >
    <path d="M3 3l6 6M9 3l-6 6" />
  </svg>
)

export function AdsNew({ onBack, onOpen }: { onBack: () => void; onOpen: (id: string) => void }) {
  const prices = useSeriesPrices()
  const credits = useCredits()
  const languages = useLanguages()
  const fonts = useFonts()
  const begin = useStartEpisode()
  const t = useTold({})
  const [photos, setPhotos] = useState<Photo[]>([])
  const [sending, setSending] = useState(0)
  const [upProblem, setUpProblem] = useState<string | null>(null)
  const [product, setProduct] = useState('')
  const [price, setPrice] = useState('')
  const [was, setWas] = useState('')
  const [offer, setOffer] = useState('')
  const [order, setOrder] = useState('')
  const [kind, setKind] = useState<Kind>('showcase')
  const [scene, setScene] = useState<Scene>('auto')
  const [seconds, setSeconds] = useState<15 | 30>(15)
  const [titleFont, setTitleFont] = useState(DEFAULT_TITLE)
  const [captionFont, setCaptionFont] = useState<string | null>(null)
  const [more, setMore] = useState(remembered)
  useEffect(() => {
    try {
      localStorage.setItem(MORE_KEY, more ? '1' : '0')
    } catch {
      // Not remembered: it opens closed next time.
    }
  }, [more])
  //: The faces, in the browser, so every font is shown in itself.
  useEffect(() => {
    if (fonts.data) registerFonts(fonts.data)
  }, [fonts.data])

  const language = t.told.language
  const caption = captionFont ?? DEFAULT_CAPTION[language] ?? DEFAULT_CAPTION_ANY
  const typefaces = fonts.data?.typefaces ?? []
  //: Captions: the faces drawn for the ad's own language first, then Sans and Serif.
  const captionFaces = useMemo(
    () => [
      ...typefaces.filter((f) => f.language === language),
      ...typefaces.filter((f) => !f.language),
    ],
    [typefaces, language],
  )
  //: The price tag and end card: the display faces, Latin first (prices are Latin digits).
  const titleFaces = useMemo(
    () => [
      ...typefaces.filter((f) => f.language === 'en'),
      ...(language !== 'en' ? typefaces.filter((f) => f.language === language) : []),
      ...typefaces.filter((f) => !f.language),
    ],
    [typefaces, language],
  )

  const upload = async (files: FileList | null) => {
    const picked = Array.from(files ?? [])
      .filter((f) => f.type.startsWith('image/'))
      .slice(0, MAX_PHOTOS - photos.length)
    if (!picked.length) return
    setUpProblem(null)
    setSending((n) => n + picked.length)
    for (const file of picked) {
      try {
        const up = await uploadFile(file)
        setPhotos((had) =>
          had.length >= MAX_PHOTOS
            ? had
            : [...had, { asset: up.asset_id, preview: URL.createObjectURL(file) }],
        )
      } catch (e) {
        setUpProblem(messageOf(e))
      } finally {
        setSending((n) => n - 1)
      }
    }
  }

  const missing = !photos.length
    ? 'Add a photo of your product'
    : !product.trim()
      ? 'Say what the product is'
      : !t.told.voice
        ? 'Pick a voice'
        : sending
          ? 'Your photo is still uploading'
          : null
  const write = () => {
    if (missing || begin.isPending) return
    begin.mutate(
      {
        format: 'ad',
        topic: product.trim(),
        ad: {
          photo_asset_ids: photos.map((p) => p.asset),
          product: product.trim(),
          price: price.trim(),
          was: was.trim(),
          offer: offer.trim(),
          order: order.trim(),
          kind,
          scene,
          seconds,
          title_font: titleFont,
          caption_font: caption,
        },
        motion: 'stills',
        language: t.told.language,
        voice: t.told.voice ?? '',
        subtitles: t.told.subtitles,
      },
      { onSuccess: (made) => onOpen(made.id) },
    )
  }
  const short = shortfallOf(begin.error)

  const p = prices.data
  const shots = p?.ad_board ?? null
  const total = p && shots !== null ? p.write + shots + p.finish : null
  const have = credits.data?.available

  const voiceName = t.voices.find((v) => v.id === t.told.voice)
  const voiceRaw = voiceName ? voiceName.name || bareName(voiceName.id) : 'a voice'
  const voiceLabel = voiceRaw.charAt(0).toUpperCase() + voiceRaw.slice(1)
  const faceName = (id: string) => typefaces.find((f) => f.id === id)?.name ?? id
  const summary = [
    voiceLabel,
    `${languageName(language)}${t.told.subtitles ? `, ${languageName(t.told.subtitles)} captions` : ' captions'}`,
    `about ${seconds} s`,
    '9:16',
    `${faceName(titleFont)} and ${faceName(caption)}`,
  ].join(' · ')

  const under: ChoiceGroup[] = [
    { choices: [{ value: 'none', label: 'In the same language' }] },
    {
      label: 'In another language',
      choices: (languages.data ?? [])
        .filter((l) => l.can_render && l.code !== language)
        .map((l) => ({ value: l.code, label: l.name, hint: l.english, lang: l.code })),
    },
  ]

  const writeButton = (
    <button
      type="button"
      className="ui-go sx-go"
      disabled={Boolean(missing) || begin.isPending}
      onClick={write}
      title={missing ?? undefined}
    >
      {begin.isPending ? 'Starting…' : 'Write the ad'}
      {p ? <em>{p.write}</em> : null}
    </button>
  )
  const problemLine = begin.error ? (
    <p className="tk-problem" role="alert">
      {short
        ? `This needs ${short.needed} credits and you have ${short.available}.`
        : messageOf(begin.error)}
    </p>
  ) : null
  const sample = SAMPLE[language] ?? SAMPLE.en!
  const priceSample = price.trim() || '12,900'

  return (
    <div className="sr sx ad">
      <button type="button" className="sr-back" onClick={onBack}>
        <IconBack />
        Create
      </button>
      <h1 className="sr-h1">What are you selling?</h1>

      <form
        className="sx-box"
        aria-label="What you are selling"
        onSubmit={(e) => e.preventDefault()}
      >
        <div className="ad-photos">
          {photos.map((ph, k) => (
            <span key={ph.asset} className="ad-ph">
              <img src={ph.preview} alt={`Your photo ${k + 1}`} />
              {k === 0 ? <small>Your photo</small> : null}
              <button
                type="button"
                aria-label={`Remove photo ${k + 1}`}
                onClick={() => setPhotos(photos.filter((_, j) => j !== k))}
              >
                <IconX />
              </button>
            </span>
          ))}
          {Array.from({ length: sending }, (_, k) => (
            <span key={`up${k}`} className="ad-ph ad-up" aria-busy="true">
              Uploading…
            </span>
          ))}
          {photos.length + sending < MAX_PHOTOS ? (
            <label className="ad-add">
              <IconPlus />
              Add a photo
              <input
                type="file"
                accept="image/*"
                multiple
                onChange={(e) => {
                  void upload(e.target.files)
                  e.target.value = ''
                }}
              />
            </label>
          ) : null}
          <div className="ad-note">
            <b>1 to 4 photos</b>A phone photo is fine. Lumina redraws it into each shot and keeps
            your label, shape and colours exactly.
          </div>
        </div>
        {upProblem ? (
          <p className="tk-problem" role="alert">
            {upProblem}
          </p>
        ) : null}
        <div className="ad-fields">
          <label className="ad-fld ad-wide">
            <span>Product</span>
            <input
              value={product}
              maxLength={80}
              placeholder="e.g. HANA Rice Water Toner"
              onChange={(e) => setProduct(e.target.value)}
            />
          </label>
          <label className="ad-fld">
            <span>Price</span>
            <input
              value={price}
              maxLength={40}
              placeholder="e.g. 12,900 Ks"
              onChange={(e) => setPrice(e.target.value)}
            />
          </label>
          <label className="ad-fld">
            <span>
              Old price <small>optional, shown struck through</small>
            </span>
            <input
              value={was}
              maxLength={40}
              placeholder="e.g. 16,500 Ks"
              onChange={(e) => setWas(e.target.value)}
            />
          </label>
          <label className="ad-fld">
            <span>
              Offer <small>optional</small>
            </span>
            <input
              value={offer}
              maxLength={80}
              placeholder="e.g. This week only · free delivery"
              onChange={(e) => setOffer(e.target.value)}
            />
          </label>
          <label className="ad-fld ad-wide">
            <span>How to order</span>
            <input
              value={order}
              maxLength={80}
              placeholder="e.g. Message us on Facebook · m.me/yourshop"
              onChange={(e) => setOrder(e.target.value)}
            />
          </label>
        </div>
        <small className="sx-any">
          Write in any language. Your price, offer and way to order are shown exactly as you type
          them, and Lumina never adds a price or a claim you did not give.
        </small>
      </form>

      <div className="sx-lab">
        <h2>How it sells</h2>
        <span>each one works with any product</span>
      </div>
      <div className="ad-kinds" role="radiogroup" aria-label="How it sells">
        {KINDS.map((k) => (
          <button
            key={k.id}
            type="button"
            role="radio"
            aria-checked={kind === k.id}
            className="ad-kind"
            onClick={() => setKind(k.id)}
          >
            <img src={`/ads/${k.id}.webp`} alt="" />
            <span>
              {k.name}
              <small>{k.line}</small>
            </span>
          </button>
        ))}
      </div>

      <div className="sx-lab">
        <h2>Scene</h2>
        <span>where your product appears · people and places follow the ad’s language</span>
      </div>
      <Pick label="Scene" value={scene} options={SCENES} onPick={setScene} />

      <button type="button" className="sx-more" aria-expanded={more} onClick={() => setMore(!more)}>
        <span>
          More options
          <small>{more ? 'open, and it stays open next time' : summary}</small>
        </span>
        <i>{more ? 'Fewer ▴' : '▾'}</i>
      </button>

      {more ? (
        <div className="sx-adv">
          <section className="sx-panel" aria-label="More options">
            <div className="sx-three">
              <div className="sx-grp">
                <div className="sx-h">
                  <b>Voice</b>
                </div>
                <VoicePick
                  voices={t.voices}
                  value={t.told.voice}
                  language={language}
                  onPick={t.setVoice}
                />
              </div>
              <div className="sx-grp">
                <div className="sx-h">
                  <b>Language</b>
                </div>
                <div className="sx-line">
                  <Select
                    className="tk-selbtn"
                    label="Spoken in"
                    value={language}
                    groups={spoken(languages.data ?? [])}
                    onChange={(code) => {
                      t.setLanguage(code)
                      setCaptionFont(null)
                    }}
                  />
                  <Select
                    className="tk-selbtn"
                    label="Captions"
                    value={t.told.subtitles ?? 'none'}
                    groups={under}
                    onChange={(x) => t.setSubtitles(x === 'none' ? null : x)}
                  />
                </div>
              </div>
              <div className="sx-grp">
                <div className="sx-h">
                  <b>Length</b>
                  <small>9:16, for TikTok and Reels</small>
                </div>
                <Pick
                  label="Length"
                  value={String(seconds) as '15' | '30'}
                  options={[
                    ['15', 'About 15 s'],
                    ['30', 'About 30 s'],
                  ]}
                  onPick={(v) => setSeconds(Number(v) as 15 | 30)}
                />
              </div>
            </div>

            <div className="sx-grp ad-fontgrp">
              <div className="sx-h">
                <b>Price tag and end card</b>
                <small>the font your price and product name are drawn in</small>
              </div>
              <div className="ad-fonts" role="radiogroup" aria-label="Price tag and end card font">
                {titleFaces.map((f) => (
                  <button
                    key={f.id}
                    type="button"
                    role="radio"
                    aria-checked={titleFont === f.id}
                    className="ad-font"
                    onClick={() => setTitleFont(f.id)}
                  >
                    <b style={{ fontFamily: familyCss(fonts.data, language, f.id) }}>
                      {priceSample}
                    </b>
                    <small>{f.name}</small>
                  </button>
                ))}
              </div>
            </div>
            <div className="sx-grp ad-fontgrp">
              <div className="sx-h">
                <b>Captions</b>
                <small>free fonts that spell {languageName(language)} correctly</small>
              </div>
              <div className="ad-fonts ad-capfonts" role="radiogroup" aria-label="Caption font">
                {captionFaces.map((f) => (
                  <button
                    key={f.id}
                    type="button"
                    role="radio"
                    aria-checked={caption === f.id}
                    className="ad-font"
                    onClick={() => setCaptionFont(f.id)}
                  >
                    <b
                      lang={language}
                      style={{ fontFamily: familyCss(fonts.data, language, f.id) }}
                    >
                      {sample}
                    </b>
                    <small>{f.name}</small>
                  </button>
                ))}
              </div>
            </div>
          </section>

          <aside className="sx-plan" aria-label="Your plan">
            <span className="sx-plab">Your plan</span>
            <div className="sx-big">
              <b>{total === null ? '…' : `~${total}`}</b>
              <span>credits in all</span>
            </div>
            {p && shots !== null ? (
              <div className="sx-bar" aria-hidden="true">
                <i style={{ flex: p.write, background: '#fff' }} />
                <i style={{ flex: shots, background: 'rgba(255,255,255,0.42)' }} />
                <i style={{ flex: p.finish, background: 'rgba(255,255,255,0.18)' }} />
              </div>
            ) : null}
            <div className="sx-lines">
              <div>
                <span>
                  Script <small>· now, you read it first</small>
                </span>
                <b>{p?.write ?? '…'}</b>
              </div>
              <div>
                <span>
                  Shots <small>· your photo, redrawn, label kept</small>
                </span>
                <b>{shots ?? '…'}</b>
              </div>
              <div>
                <span>
                  Video <small>· voice, music, price tag, end card</small>
                </span>
                <b>{p?.finish ?? '…'}</b>
              </div>
            </div>
            <div className="sx-bal">
              <span>Each step is paid only when you start it</span>
              {have !== undefined ? (
                <span>
                  You have <b>{have}</b>
                </span>
              ) : null}
            </div>
            {problemLine}
            {missing ? <small className="sx-miss">{missing}</small> : null}
            {writeButton}
          </aside>
        </div>
      ) : (
        <div className="sx-end">
          {problemLine}
          <span className="sx-cost">
            {missing ??
              (p && total !== null ? `Script ${p.write} credits now · about ${total} in all` : '')}
          </span>
          {writeButton}
        </div>
      )}
    </div>
  )
}
