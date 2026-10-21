/**
 * Generate: make something new, rather than work on a video someone filmed.
 *
 * One screen, three faces: the Generate home (a question, the ask bar, six goals), a tool,
 * and what that tool is making. Which tool is in the address — `#/generate?tool=photo` — so a
 * reload, a link or the browser's back button lands on the same one.
 *
 * Every tool has the same shape on purpose: up to four numbered steps on the left, an example
 * of what you will get on the right, and the price on the one button that spends it. Someone
 * who has used one tool already knows how to use the next.
 */
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'

import { assetUrl, downloadUrl } from '../../api/client'
import { messageOf, shortfallOf, shortfallSentence } from '../../api/errors'
import {
  useAdPrice,
  useAiImage,
  useAsk,
  useChannel,
  useComicPrice,
  useComicVideo,
  useCreation,
  useGeneratePhoto,
  useGenerateScript,
  useImagePrice,
  usePictures,
  useScriptQuote,
  useShopAd,
  useTalkingAvatar,
  useTalkingQuote,
  useTariff,
  useUpload,
  useVoices,
} from '../../api/queries'
import { IconCheck, IconDownload, IconPlus, IconRefresh } from '../icons'
import type { ToolAsked as Asked } from '@lumina/client'
import type { Studio } from '../live'
import { View } from '../Shell'

type Tool = 'photo' | 'script' | 'ad' | 'talk' | 'comic' | 'image'

const PICS = '/generate'

/** The goals, in the order the home shows them. `ready` is false until the tool is built. */
const TOOLS: { id: Tool; name: string; line: string; pic: string; pos?: string; ready: boolean }[] =
  [
    {
      id: 'ad',
      name: 'Shop ad',
      line: 'A product photo becomes a 15-second ad.',
      pic: 'ad_tea',
      ready: true,
    },
    {
      id: 'script',
      name: 'Video from a script',
      line: 'Your script becomes a TikTok or YouTube video.',
      pic: 'inle',
      pos: '50% 30%',
      ready: false,
    },
    {
      id: 'talk',
      name: 'Talking avatar',
      line: 'A presenter reads your words in Burmese.',
      pic: 'presenter',
      pos: '50% 22%',
      ready: true,
    },
    {
      id: 'photo',
      name: 'Photo to video',
      line: 'Bring any photo to life.',
      pic: 'bagan',
      ready: true,
    },
    {
      id: 'comic',
      name: 'Comic to video',
      line: 'Manga and drawings, animated.',
      pic: 'anime_girl',
      pos: '50% 25%',
      ready: true,
    },
    {
      id: 'image',
      name: 'AI image',
      line: 'A picture from a sentence.',
      pic: 'ad_thanaka',
      ready: true,
    },
  ]

function toolFromHash(): Tool | null {
  const m = /[?&]tool=([a-z]+)/.exec(window.location.hash)
  const id = m?.[1] as Tool | undefined
  return id && TOOLS.some((t) => t.id === id) ? id : null
}

//: What Ask Lumina set up, read by the tool it opened: its starting words and its note.
const AskedCtx = createContext<Asked | null>(null)

export function Generate({ s }: { s: Studio }) {
  const [tool, setTool] = useState<Tool | null>(toolFromHash)
  const [asked, setAsked] = useState<Asked | null>(null)
  //: A picture made here, carried into Photo to video by "Make it move".
  const [handoff, setHandoff] = useState<Picked | null>(null)

  //: The browser's back from a tool returns to the Generate home, not out of Generate.
  useEffect(() => {
    const onPop = () => setTool(toolFromHash())
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  const open = (next: Tool | null, from: Asked | null = null) => {
    if (next === null) setHandoff(null)
    setAsked(from)
    setTool(next)
    const hash = next ? `#/generate?tool=${next}` : '#/generate'
    try {
      window.history.pushState({ screen: 'generate', projectId: null }, '', hash)
    } catch {
      /* a sandboxed frame can refuse; the screen still changes */
    }
  }

  const page = (() => {
    if (tool === 'photo') return <PhotoToVideo s={s} onHome={() => open(null)} initial={handoff} />
    if (tool === 'script') return <ScriptToVideo s={s} onHome={() => open(null)} />
    if (tool === 'ad') return <ShopAd s={s} onHome={() => open(null)} />
    if (tool === 'comic') return <ComicToVideo s={s} onHome={() => open(null)} />
    if (tool === 'talk') return <TalkingAvatar s={s} onHome={() => open(null)} />
    if (tool === 'image')
      return (
        <AiImage
          s={s}
          onHome={() => open(null)}
          onMove={(picked) => {
            setHandoff(picked)
            open('photo')
          }}
        />
      )
    return null
  })()
  if (page) return <AskedCtx.Provider value={asked}>{page}</AskedCtx.Provider>
  return <GenerateHome s={s} onOpen={open} />
}

// ------------------------------------------------------------------ home

/** Ask Lumina's mark: on the Ask bar, and beside what Ask set up. */
function Spark() {
  return (
    <svg
      className="mk-spark"
      width="18"
      height="18"
      viewBox="0 0 20 20"
      fill="none"
      aria-hidden="true"
    >
      <path
        d="M10 2.8l1.6 4.4 4.4 1.6-4.4 1.6L10 14.8l-1.6-4.4L4 8.8l4.4-1.6z"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
    </svg>
  )
}

function GenerateHome({
  s,
  onOpen,
}: {
  s: Studio
  onOpen: (t: Tool, from?: Asked | null) => void
}) {
  const [ask, setAsk] = useState('')
  const reading = useAsk()
  //: Ask reads the words and opens the one tool that makes them, filled in. Nothing is
  //: made or charged here: the tool shows its price, and the creator presses Generate.
  const go = async () => {
    const text = ask.trim()
    if (!text) return
    const asked = await reading.mutateAsync(text)
    onOpen(asked.tool as Tool, asked)
  }

  return (
    <View>
      <div className="mk-home">
        <h1 className="mk-q">What do you want to make?</h1>
        <form
          className="mk-ask"
          onSubmit={(e) => {
            e.preventDefault()
            void go()
          }}
        >
          <Spark />
          <input
            value={ask}
            onChange={(e) => setAsk(e.target.value)}
            placeholder="Or just describe it — “a 15-second ad for my tea shop”"
            aria-label="Describe what you want to make"
          />
          <button className="btn primary sm" type="submit" disabled={reading.isPending}>
            {reading.isPending ? 'Reading…' : 'Go'}
          </button>
        </form>
        {reading.error ? <p className="mk-err">{messageOf(reading.error)}</p> : null}

        <div className="mk-tiles">
          {TOOLS.map((t) => (
            <button
              key={t.id}
              className="mk-tile"
              onClick={() => (t.ready ? onOpen(t.id) : undefined)}
              aria-disabled={!t.ready}
            >
              <span className="mk-tile-pic">
                <img
                  src={`${PICS}/${t.pic}.jpg`}
                  alt=""
                  style={t.pos ? { objectPosition: t.pos } : undefined}
                />
                {t.ready ? null : <span className="mk-soon">Soon</span>}
              </span>
              <b>{t.name}</b>
              <small>{t.line}</small>
            </button>
          ))}
        </div>

        <nav className="mk-lib" aria-label="Your library">
          <button onClick={() => s.go('projects')}>Your videos</button>
          <button onClick={() => s.go('voices')}>Voices</button>
          <button onClick={() => s.go('credits')}>Credits</button>
        </nav>
      </div>
    </View>
  )
}

// ------------------------------------------------------------------ the shared tool shape

function ToolPage({
  title,
  line,
  onHome,
  steps,
  example,
  foot,
}: {
  title: string
  line: string
  onHome: () => void
  steps: ReactNode
  example: ReactNode
  foot: ReactNode
}) {
  const note = useContext(AskedCtx)?.note
  return (
    <View wide>
      <div className="mk-tool">
        <section className="mk-form">
          <nav className="mk-crumb" aria-label="Breadcrumb">
            <button onClick={onHome}>Generate</button>
            <span aria-hidden="true">/</span>
            <b>{title}</b>
          </nav>
          <h1 className="mk-title">{title}</h1>
          <p className="mk-line">{line}</p>
          {note ? (
            <p className="mk-note" role="status">
              <Spark />
              {note}
            </p>
          ) : null}
          <ol className="mk-steps">{steps}</ol>
          <div className="mk-foot">{foot}</div>
        </section>
        <section className="mk-example" aria-label="What you will get">
          {example}
        </section>
      </div>
    </View>
  )
}

function Step({
  n,
  title,
  done,
  aside,
  children,
}: {
  n: number
  title: string
  done?: boolean
  aside?: string
  children: ReactNode
}) {
  return (
    <li className={`mk-step${done ? ' done' : ''}`}>
      <span className="mk-n">{done ? <IconCheck size={13} /> : n}</span>
      <div className="mk-step-body">
        <span className="mk-step-title">
          {title}
          {aside ? <small>{aside}</small> : null}
        </span>
        {children}
      </div>
    </li>
  )
}

function Seg<T extends string>({
  value,
  options,
  onChange,
  label,
}: {
  value: T
  options: readonly (readonly [T, string, boolean?])[]
  onChange: (v: T) => void
  label: string
}) {
  return (
    <div className="mk-seg" role="radiogroup" aria-label={label}>
      {options.map(([v, name, disabled]) => (
        <button
          key={v}
          role="radio"
          aria-checked={v === value}
          className={v === value ? 'on' : ''}
          disabled={disabled}
          onClick={() => onChange(v)}
        >
          {name}
        </button>
      ))}
    </div>
  )
}

// ------------------------------------------------------------------ Photo to video

const MOVES = [
  ['push_in', 'Push in', 'Moves in slowly'],
  ['pull_back', 'Pull back', 'Opens out'],
  ['pan', 'Pan', 'Glides across'],
  ['orbit', 'Orbit', 'Circles a little'],
  ['rise', 'Rise', 'Lifts up'],
  ['handheld', 'Handheld', 'A slight, natural shake'],
] as const
type Move = (typeof MOVES)[number][0]
type Shape = '9:16' | '1:1' | '16:9'

type Picked = { id: string; url: string; name: string }

function PhotoToVideo({
  s,
  onHome,
  initial,
}: {
  s: Studio
  onHome: () => void
  initial?: Picked | null
}) {
  const upload = useUpload()
  const make = useGeneratePhoto()
  const tariff = useTariff()
  const [photo, setPhoto] = useState<Picked | null>(initial ?? null)
  const [move, setMove] = useState<Move>('push_in')
  const askedPrompt = useContext(AskedCtx)?.prompt ?? ''
  const [prompt, setPrompt] = useState(askedPrompt)
  const [quality, setQuality] = useState<'standard' | 'premium'>('standard')
  const [seconds, setSeconds] = useState<5 | 10>(5)
  const [aspect, setAspect] = useState<Shape>('9:16')
  const [made, setMade] = useState<{ projectId: string; sceneId: string } | null>(null)

  const price = quality === 'premium' ? 45 : (tariff.data?.scene_finish ?? 15)
  const moveLine = MOVES.find((m) => m[0] === move)?.[2] ?? ''

  const pick = async (file: File | undefined) => {
    if (!file) return
    const local = URL.createObjectURL(file)
    try {
      const out = await upload.mutateAsync(file)
      setPhoto({ id: out.asset_id, url: local, name: file.name })
    } catch {
      URL.revokeObjectURL(local)
    }
  }

  const start = async () => {
    if (!photo) return
    const out = await make.mutateAsync({
      photo_asset_id: photo.id,
      move,
      prompt,
      quality,
      seconds: quality === 'premium' ? seconds : 5,
      aspect,
    })
    if (out.scene_id) setMade({ projectId: out.project_id, sceneId: out.scene_id })
  }

  if (made && photo) {
    return (
      <Made
        s={s}
        projectId={made.projectId}
        sceneId={made.sceneId}
        still={photo.url}
        aspect={aspect}
        what={`Photo to video · ${MOVES.find((m) => m[0] === move)?.[1]} · ${quality === 'premium' ? seconds : 5} s`}
        onAgain={() => setMade(null)}
        onHome={onHome}
        tool="Photo to video"
      />
    )
  }

  const short = shortfallOf(make.error)

  return (
    <ToolPage
      title="Photo to video"
      line="Any photo comes to life with a camera move."
      onHome={onHome}
      steps={
        <>
          <Step n={1} title="Your photo" done={Boolean(photo)}>
            {photo ? (
              <div className="mk-picked">
                <img src={photo.url} alt="" />
                <span>
                  <b>{photo.name}</b>
                  <label className="mk-replace">
                    Replace
                    <input
                      type="file"
                      accept="image/*"
                      hidden
                      onChange={(e) => void pick(e.target.files?.[0])}
                    />
                  </label>
                </span>
              </div>
            ) : (
              <label className="mk-drop">
                <IconPlus size={18} />
                <span>{upload.isPending ? 'Adding your photo…' : 'Add a photo'}</span>
                <small>JPG or PNG · one clear subject works best</small>
                <input
                  type="file"
                  accept="image/*"
                  hidden
                  onChange={(e) => void pick(e.target.files?.[0])}
                />
              </label>
            )}
            {upload.error ? <p className="mk-err">{messageOf(upload.error)}</p> : null}
          </Step>
          <Step n={2} title="Camera move" aside={moveLine}>
            <div className="mk-moves" role="radiogroup" aria-label="Camera move">
              {MOVES.map(([id, name]) => (
                <button
                  key={id}
                  role="radio"
                  aria-checked={move === id}
                  className={move === id ? 'on' : ''}
                  onClick={() => setMove(id)}
                >
                  {/* Only the chosen move moves: six thumbnails in motion at once is noise. */}
                  <span className="mk-move-pic">
                    <img
                      className={move === id ? `mv-${id}` : undefined}
                      src={photo?.url ?? `${PICS}/bagan.jpg`}
                      alt=""
                    />
                  </span>
                  {name}
                </button>
              ))}
            </div>
          </Step>
          <Step n={3} title="Anything that should move?" aside="optional">
            <input
              className="mk-input"
              value={prompt}
              maxLength={400}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="e.g. balloons drift slowly, mist moves"
            />
          </Step>
          <Step n={4} title="Quality, length and shape">
            <div className="mk-row">
              <Seg
                label="Quality"
                value={quality}
                onChange={(q) => {
                  setQuality(q)
                  if (q === 'standard') setSeconds(5)
                }}
                options={
                  [
                    ['standard', 'Standard'],
                    ['premium', 'Premium'],
                  ] as const
                }
              />
              <Seg
                label="Length"
                value={String(seconds) as '5' | '10'}
                onChange={(v) => setSeconds(Number(v) as 5 | 10)}
                options={
                  [
                    ['5', '5 s'],
                    ['10', '10 s', quality !== 'premium'],
                  ] as const
                }
              />
              <Seg
                label="Shape"
                value={aspect}
                onChange={setAspect}
                options={
                  [
                    ['9:16', '9:16'],
                    ['1:1', '1:1'],
                    ['16:9', '16:9'],
                  ] as const
                }
              />
            </div>
          </Step>
        </>
      }
      foot={
        <>
          <span className="mk-cost">
            <b>
              <i aria-hidden="true" />
              {price} credits
            </b>
            <small>
              {short ? shortfallSentence(short) : 'About a minute · a failed one is refunded'}
            </small>
          </span>
          {short ? (
            <button className="btn" onClick={() => s.go('credits')}>
              Add credits
            </button>
          ) : null}
          <button
            className="btn primary"
            disabled={!photo || make.isPending || upload.isPending}
            onClick={() => void start()}
          >
            {make.isPending ? 'Starting…' : 'Generate'}
          </button>
          {make.error && !short ? <p className="mk-err">{messageOf(make.error)}</p> : null}
        </>
      }
      example={
        <>
          <span className="mk-tag">{photo ? 'Your photo, moving' : 'Example'}</span>
          <div className={`mk-phone shape-${aspect.replace(':', 'x')}`}>
            <img className={`mv-${move}`} src={photo?.url ?? `${PICS}/bagan.jpg`} alt="" />
          </div>
          <span className="mk-under">
            {MOVES.find((m) => m[0] === move)?.[1]} · slow and smooth
          </span>
        </>
      }
    />
  )
}

// ------------------------------------------------------------------ making it, then ready

function Made({
  s,
  projectId,
  sceneId,
  still,
  aspect,
  what,
  tool,
  sound = false,
  onAgain,
  onHome,
}: {
  s: Studio
  projectId: string
  sceneId: string
  still: string
  aspect: Shape
  what: string
  tool: string
  /** Its sound is the point (a talking head): shown ready to play with sound, not muted. */
  sound?: boolean
  onAgain: () => void
  onHome: () => void
}) {
  const creation = useCreation(projectId, sceneId)
  const scene = creation.data?.scene ?? null
  const state = scene?.state ?? 'preview_ready'
  const clip = state === 'final' ? scene?.final_asset_id : null
  const failed = state === 'failed'
  const title = useMemo(() => `${tool} ${new Date().toISOString().slice(0, 10)}`, [tool])

  return (
    <View wide>
      <div className="mk-made">
        <section className="mk-stage">
          <div
            className={`mk-phone big shape-${aspect.replace(':', 'x')}${clip ? '' : ' waiting'}`}
          >
            {clip ? (
              sound ? (
                <video src={assetUrl(clip)} poster={still} playsInline controls />
              ) : (
                <video src={assetUrl(clip)} autoPlay loop muted playsInline controls />
              )
            ) : (
              <>
                <img src={still} alt="" />
                {failed ? null : (
                  <span className="mk-wait" role="status">
                    <span className="mk-spin" aria-hidden="true" />
                    Making your video…
                    <small>About a minute. You can leave — it will be in Your videos.</small>
                  </span>
                )}
              </>
            )}
          </div>
        </section>
        <aside className="mk-side">
          <nav className="mk-crumb" aria-label="Breadcrumb">
            <button onClick={onHome}>Generate</button>
            <span aria-hidden="true">/</span>
            <button onClick={onAgain}>{tool}</button>
          </nav>
          {clip ? (
            <span className="mk-ready">
              <IconCheck size={14} /> Ready to post
            </span>
          ) : failed ? (
            <span className="mk-failed">That one did not work — your credits are back.</span>
          ) : (
            <span className="mk-making">Making it</span>
          )}
          <h1 className="mk-title">{what}</h1>
          {failed && scene?.error ? <p className="mk-line">{scene.error}</p> : null}

          {clip ? (
            <>
              <a className="btn primary block" href={downloadUrl(clip, title)}>
                <IconDownload size={16} /> Download
              </a>
              <div className="mk-two">
                <button
                  className="btn"
                  onClick={() => {
                    s.setProjectId(projectId)
                    s.go('board')
                  }}
                >
                  Edit in Studio
                </button>
                <button className="btn" onClick={onAgain}>
                  <IconRefresh size={15} /> Make another
                </button>
              </div>
            </>
          ) : failed ? (
            <button className="btn primary block" onClick={onAgain}>
              Try again
            </button>
          ) : (
            <p className="mk-line">The page updates by itself when it is ready.</p>
          )}
        </aside>
      </div>
    </View>
  )
}

// ------------------------------------------------------------------ Video from a script

const LOOKS = [
  ['cinematic', 'Cinematic', 'inle', '50% 30%'],
  ['anime', 'Anime', 'anime_inle', ''],
  ['documentary', 'Documentary', 'shwedagon', ''],
  ['old_film', 'Old film', 'old_family', ''],
] as const
type Look = (typeof LOOKS)[number][0]

/** Burmese by its letters; anything else is read as English until more languages are offered. */
function languageOf(text: string): string {
  return /[\u1000-\u109f]/.test(text) ? 'my' : 'en'
}

function ScriptToVideo({ s, onHome }: { s: Studio; onHome: () => void }) {
  const make = useGenerateScript()
  const asked = useContext(AskedCtx)
  const [script, setScript] = useState(asked?.script ?? '')
  const [look, setLook] = useState<Look>('cinematic')
  const [aspect, setAspect] = useState<'9:16' | '16:9'>('9:16')
  const [voice, setVoice] = useState<string | null>(null)
  const language = languageOf(script)
  const voices = useVoices(language)
  const choices = (voices.data ?? []).filter((v) => !v.unavailable).slice(0, 4)
  const chosen = voice ?? choices[0]?.id ?? null
  const quote = useScriptQuote(script, chosen)
  const ready = !!script.trim() && !!quote.data && !quote.isError
  const short = shortfallOf(make.error)

  const start = async () => {
    const out = await make.mutateAsync({
      script,
      look,
      aspect,
      voice_id: chosen,
    })
    s.setProjectId(out.project_id)
    s.go('board')
  }

  return (
    <ToolPage
      title="Video from a script"
      line="Paste your script. Lumina makes the scenes, the voice and the captions."
      onHome={onHome}
      steps={
        <>
          <Step
            n={1}
            title="Your script"
            done={ready}
            aside={
              ready && quote.data
                ? `${quote.data.lines} ${quote.data.lines === 1 ? 'scene' : 'scenes'} · about ${quote.data.seconds} s`
                : undefined
            }
          >
            <textarea
              className="mk-input mk-text"
              rows={6}
              value={script}
              onChange={(e) => setScript(e.target.value)}
              placeholder="Paste or write your script. Each sentence becomes a scene."
              aria-label="Your script"
            />
          </Step>
          <Step n={2} title="Look">
            <div className="mk-looks" role="radiogroup" aria-label="Look">
              {LOOKS.map(([id, name, pic, pos]) => (
                <button
                  key={id}
                  role="radio"
                  aria-checked={look === id}
                  className={look === id ? 'on' : ''}
                  onClick={() => setLook(id)}
                >
                  <span className="mk-look-pic">
                    <img
                      src={`${PICS}/${pic}.jpg`}
                      alt=""
                      style={pos ? { objectPosition: pos } : undefined}
                    />
                    {look === id ? (
                      <span className="mk-tick">
                        <IconCheck size={12} />
                      </span>
                    ) : null}
                  </span>
                  {name}
                </button>
              ))}
            </div>
          </Step>
          <Step n={3} title="Voice and format">
            <div className="mk-row">
              {choices.length ? (
                <Seg
                  label="Voice"
                  value={voice ?? choices[0]!.id}
                  onChange={setVoice}
                  options={choices.map((v) => [v.id, v.name || v.character] as const)}
                />
              ) : null}
              <Seg
                label="Format"
                value={aspect}
                onChange={setAspect}
                options={
                  [
                    ['9:16', 'TikTok 9:16'],
                    ['16:9', 'YouTube 16:9'],
                  ] as const
                }
              />
            </div>
          </Step>
        </>
      }
      foot={
        <>
          <span className="mk-cost">
            <b>
              <i aria-hidden="true" />
              {ready && quote.data ? `${quote.data.price} credits` : 'Priced as you write'}
            </b>
            <small>
              {short
                ? shortfallSentence(short)
                : 'The storyboard and its voice. Moving scenes are priced on the storyboard, before you pay.'}
            </small>
          </span>
          {short ? (
            <button className="btn" onClick={() => s.go('credits')}>
              Add credits
            </button>
          ) : null}
          <button
            className="btn primary"
            disabled={!ready || make.isPending}
            onClick={() => void start()}
          >
            {make.isPending ? 'Making the scenes…' : 'Make my video'}
          </button>
          {make.error && !short ? <p className="mk-err">{messageOf(make.error)}</p> : null}
        </>
      }
      example={
        <>
          <span className="mk-tag">Example</span>
          <div className={`mk-phone shape-${aspect.replace(':', 'x')}`}>
            <img src={`${PICS}/${LOOKS.find((l) => l[0] === look)![2]}.jpg`} alt="" />
            <span className="mk-cap">
              {script.split(/(?<=[.!?\u104b])/)[0]?.trim() || 'လွန်ခဲ့တဲ့ နှစ်ပေါင်းများစွာက…'}
            </span>
          </div>
          <div className="mk-scenes" aria-hidden="true">
            {['inle', 'ubein', 'market', 'shwedagon', 'bagan'].map((p, i) => (
              <span key={p}>
                <img src={`${PICS}/${p}.jpg`} alt="" />
                <b>{i + 1}</b>
              </span>
            ))}
          </div>
          <span className="mk-under">Your script becomes scenes like these</span>
        </>
      }
    />
  )
}

// ------------------------------------------------------------------------------ Shop ad

const AD_STYLES = [
  ['studio', 'Studio', 'ad_tea'],
  ['in_hand', 'In hand', 'ugc'],
  ['cinematic', 'Cinematic', 'ad_coffee'],
  ['food', 'Food', 'ad_mohinga'],
] as const
type AdStyle = (typeof AD_STYLES)[number][0]

function ShopAd({ s, onHome }: { s: Studio; onHome: () => void }) {
  const upload = useUpload()
  const make = useShopAd()
  const channel = useChannel()
  const language = channel.data?.language || 'my'
  const voices = useVoices(language)
  const [photos, setPhotos] = useState<{ id: string; url: string }[]>([])
  const asked = useContext(AskedCtx)
  const [product, setProduct] = useState(asked?.product ?? '')
  const [offer, setOffer] = useState(asked?.offer ?? '')
  const [style, setStyle] = useState<AdStyle>('studio')
  const [voice, setVoice] = useState<string | null>(null)
  const [seconds, setSeconds] = useState<15 | 30>(15)
  const choices = (voices.data ?? []).filter((v) => !v.unavailable).slice(0, 4)
  const chosen = voice ?? choices[0]?.id ?? null
  const price = useAdPrice(seconds, chosen)
  const short = shortfallOf(make.error)
  const ready = photos.length > 0 && product.trim().length > 0

  const add = async (files: FileList | null) => {
    for (const file of Array.from(files ?? []).slice(0, 4 - photos.length)) {
      const local = URL.createObjectURL(file)
      try {
        const out = await upload.mutateAsync(file)
        setPhotos((now) => [...now, { id: out.asset_id, url: local }].slice(0, 4))
      } catch {
        URL.revokeObjectURL(local)
      }
    }
  }

  const start = async () => {
    const out = await make.mutateAsync({
      photo_asset_ids: photos.map((p) => p.id),
      product: product.trim(),
      offer: offer.trim(),
      style,
      seconds,
      voice_id: chosen,
    })
    s.setProjectId(out.project_id)
    s.go('board')
  }

  const look = AD_STYLES.find((x) => x[0] === style)!
  return (
    <ToolPage
      title="Shop ad"
      line="Your product photos become an ad for TikTok and Facebook."
      onHome={onHome}
      steps={
        <>
          <Step n={1} title="Your product" done={photos.length > 0} aside="up to 4 photos">
            <div className="mk-thumbs">
              {photos.map((p) => (
                <span key={p.id + p.url} className="mk-thumb">
                  <img src={p.url} alt="" />
                  <button
                    aria-label="Remove this photo"
                    onClick={() => setPhotos((now) => now.filter((x) => x !== p))}
                  >
                    ×
                  </button>
                </span>
              ))}
              {photos.length < 4 ? (
                <label className="mk-thumb-add" aria-label="Add a photo">
                  {upload.isPending ? <span className="mk-spin" /> : <IconPlus size={18} />}
                  <input
                    type="file"
                    accept="image/*"
                    multiple
                    hidden
                    onChange={(e) => void add(e.target.files)}
                  />
                </label>
              ) : null}
              {photos.length === 0 ? (
                <small className="mk-hint">A clear photo of the product, on its own</small>
              ) : null}
            </div>
            {upload.error ? <p className="mk-err">{messageOf(upload.error)}</p> : null}
          </Step>
          <Step n={2} title="What to say" done={product.trim().length > 0}>
            <div className="mk-pair">
              <input
                className="mk-input"
                value={product}
                maxLength={120}
                onChange={(e) => setProduct(e.target.value)}
                placeholder="Product, e.g. Shwe Lahpet tea leaf salad"
                aria-label="Product"
              />
              <input
                className="mk-input"
                value={offer}
                maxLength={120}
                onChange={(e) => setOffer(e.target.value)}
                placeholder="Offer (optional)"
                aria-label="Offer"
              />
            </div>
            <small className="mk-hint">Lumina writes the words for you.</small>
          </Step>
          <Step n={3} title="Style">
            <div className="mk-looks" role="radiogroup" aria-label="Style">
              {AD_STYLES.map(([id, name, pic]) => (
                <button
                  key={id}
                  role="radio"
                  aria-checked={style === id}
                  className={style === id ? 'on' : ''}
                  onClick={() => setStyle(id)}
                >
                  <span className="mk-look-pic">
                    <img src={`${PICS}/${pic}.jpg`} alt="" />
                    {style === id ? (
                      <span className="mk-tick">
                        <IconCheck size={12} />
                      </span>
                    ) : null}
                  </span>
                  {name}
                </button>
              ))}
            </div>
          </Step>
          <Step n={4} title="Voice and length">
            <div className="mk-row">
              {choices.length ? (
                <Seg
                  label="Voice"
                  value={voice ?? choices[0]!.id}
                  onChange={setVoice}
                  options={choices.map((v) => [v.id, v.name || v.character] as const)}
                />
              ) : null}
              <Seg
                label="Length"
                value={String(seconds) as '15' | '30'}
                onChange={(v) => setSeconds(Number(v) as 15 | 30)}
                options={
                  [
                    ['15', '15 s'],
                    ['30', '30 s'],
                  ] as const
                }
              />
            </div>
          </Step>
        </>
      }
      foot={
        <>
          <span className="mk-cost">
            <b>
              <i aria-hidden="true" />
              {price.data ? `${price.data.price} credits` : '…'}
            </b>
            <small>
              {short
                ? shortfallSentence(short)
                : `${price.data?.shots ?? 5} shots of your product, the words and the voice. Motion is priced on the storyboard.`}
            </small>
          </span>
          {short ? (
            <button className="btn" onClick={() => s.go('credits')}>
              Add credits
            </button>
          ) : null}
          <button
            className="btn primary"
            disabled={!ready || make.isPending || upload.isPending}
            onClick={() => void start()}
          >
            {make.isPending ? 'Writing your ad…' : 'Make my ad'}
          </button>
          {make.error && !short ? <p className="mk-err">{messageOf(make.error)}</p> : null}
        </>
      }
      example={
        <>
          <span className="mk-tag">Example</span>
          <div className="mk-phone shape-9x16">
            <img className="mv-push_in" src={`${PICS}/${look[2]}.jpg`} alt="" />
            <span className="mk-cap">
              {product.trim() || 'ရွှေလက်ဖက်'}
              <br />
              <em>{offer.trim() || '၂၀% လျှော့ ဒီတစ်ပတ်ပဲ'}</em>
            </span>
          </div>
          <span className="mk-under">
            Your product, in the style you choose · 9:16, captions on
          </span>
        </>
      }
    />
  )
}

// ------------------------------------------------------------------------ Comic to video

const COMIC_STYLES = [
  ['keep', 'Keep my art', 'manga_bw', '50% 10%'],
  ['anime', 'Anime colour', 'anime_market', ''],
  ['ghibli', 'Ghibli warm', 'anime_inle', ''],
  ['watercolour', 'Watercolour', 'watercolour', ''],
] as const
type ComicStyle = (typeof COMIC_STYLES)[number][0]

function ComicToVideo({ s, onHome }: { s: Studio; onHome: () => void }) {
  const upload = useUpload()
  const make = useComicVideo()
  const channel = useChannel()
  const voices = useVoices(channel.data?.language || 'my')
  const [pages, setPages] = useState<{ id: string; url: string }[]>([])
  const [style, setStyle] = useState<ComicStyle>('keep')
  const [voice, setVoice] = useState<string | null>(null)
  const [aspect, setAspect] = useState<'9:16' | '16:9'>('9:16')
  const choices = (voices.data ?? []).filter((v) => !v.unavailable).slice(0, 4)
  const chosen = voice ?? choices[0]?.id ?? null
  const price = useComicPrice(pages.length, style, chosen)
  const short = shortfallOf(make.error)

  const add = async (files: FileList | null) => {
    for (const file of Array.from(files ?? []).slice(0, 10 - pages.length)) {
      const local = URL.createObjectURL(file)
      try {
        const out = await upload.mutateAsync(file)
        setPages((now) => [...now, { id: out.asset_id, url: local }].slice(0, 10))
      } catch {
        URL.revokeObjectURL(local)
      }
    }
  }

  const start = async () => {
    const out = await make.mutateAsync({
      page_asset_ids: pages.map((p) => p.id),
      style,
      aspect,
      voice_id: chosen,
    })
    s.setProjectId(out.project_id)
    s.go('board')
  }

  const look = COMIC_STYLES.find((x) => x[0] === style)!
  return (
    <ToolPage
      title="Comic to video"
      line="Manga pages, comics or drawings become narrated scenes."
      onHome={onHome}
      steps={
        <>
          <Step
            n={1}
            title="Your pages"
            done={pages.length > 0}
            aside={pages.length ? `${pages.length} of 10 · in reading order` : 'up to 10 pages'}
          >
            <div className="mk-thumbs">
              {pages.map((p, i) => (
                <span key={p.id + p.url} className="mk-thumb tall">
                  <img src={p.url} alt="" />
                  <b>{i + 1}</b>
                  <button
                    aria-label={`Remove page ${i + 1}`}
                    onClick={() => setPages((now) => now.filter((x) => x !== p))}
                  >
                    ×
                  </button>
                </span>
              ))}
              {pages.length < 10 ? (
                <label className="mk-thumb-add tall" aria-label="Add pages">
                  {upload.isPending ? <span className="mk-spin" /> : <IconPlus size={18} />}
                  <input
                    type="file"
                    accept="image/*"
                    multiple
                    hidden
                    onChange={(e) => void add(e.target.files)}
                  />
                </label>
              ) : null}
              {pages.length === 0 ? (
                <small className="mk-hint">Each page becomes a scene, read aloud</small>
              ) : null}
            </div>
            {upload.error ? <p className="mk-err">{messageOf(upload.error)}</p> : null}
          </Step>
          <Step n={2} title="Style">
            <div className="mk-looks" role="radiogroup" aria-label="Style">
              {COMIC_STYLES.map(([id, name, pic, pos]) => (
                <button
                  key={id}
                  role="radio"
                  aria-checked={style === id}
                  className={style === id ? 'on' : ''}
                  onClick={() => setStyle(id)}
                >
                  <span className="mk-look-pic">
                    <img
                      src={`${PICS}/${pic}.jpg`}
                      alt=""
                      style={pos ? { objectPosition: pos } : undefined}
                    />
                    {style === id ? (
                      <span className="mk-tick">
                        <IconCheck size={12} />
                      </span>
                    ) : null}
                  </span>
                  {name}
                </button>
              ))}
            </div>
          </Step>
          <Step n={3} title="Narrator and format">
            <div className="mk-row">
              {choices.length ? (
                <Seg
                  label="Narrator"
                  value={chosen ?? choices[0]!.id}
                  onChange={setVoice}
                  options={choices.map((v) => [v.id, v.name || v.character] as const)}
                />
              ) : null}
              <Seg
                label="Format"
                value={aspect}
                onChange={setAspect}
                options={
                  [
                    ['9:16', 'TikTok 9:16'],
                    ['16:9', 'YouTube 16:9'],
                  ] as const
                }
              />
            </div>
          </Step>
        </>
      }
      foot={
        <>
          <span className="mk-cost">
            <b>
              <i aria-hidden="true" />
              {pages.length && price.data ? `${price.data.price} credits` : 'Priced by the page'}
            </b>
            <small>
              {short
                ? shortfallSentence(short)
                : style === 'keep'
                  ? 'The narration. Your pages are the pictures; motion is priced on the storyboard.'
                  : 'Each page redrawn, and the narration. Motion is priced on the storyboard.'}
            </small>
          </span>
          {short ? (
            <button className="btn" onClick={() => s.go('credits')}>
              Add credits
            </button>
          ) : null}
          <button
            className="btn primary"
            disabled={!pages.length || make.isPending || upload.isPending}
            onClick={() => void start()}
          >
            {make.isPending ? 'Reading your pages…' : 'Make my video'}
          </button>
          {make.error && !short ? <p className="mk-err">{messageOf(make.error)}</p> : null}
        </>
      }
      example={
        <>
          <span className="mk-tag">Example</span>
          <div className="mk-comic">
            <span className="mk-page">
              <img src={pages[0]?.url ?? `${PICS}/manga_bw.jpg`} alt="" />
            </span>
            <span className="mk-arrow" aria-hidden="true">
              →
            </span>
            <div className={`mk-phone shape-${aspect.replace(':', 'x')}`}>
              <img
                className="mv-push_in"
                src={style === 'keep' && pages[0] ? pages[0].url : `${PICS}/${look[2]}.jpg`}
                style={look[3] ? { objectPosition: look[3] } : undefined}
                alt=""
              />
              <span className="mk-cap">ခဏနေဦး!</span>
            </div>
          </div>
          <span className="mk-under">Your page becomes a moving, narrated scene</span>
        </>
      }
    />
  )
}

// ------------------------------------------------------------------------------ AI image

const IMAGE_STYLES = [
  ['photo', 'Photo', 'market'],
  ['anime', 'Anime', 'anime_girl'],
  ['watercolour', 'Watercolour', 'watercolour'],
  ['old_film', 'Old film', 'old_family'],
] as const
type ImageStyle = (typeof IMAGE_STYLES)[number][0]

function AiImage({
  s,
  onHome,
  onMove,
}: {
  s: Studio
  onHome: () => void
  onMove: (picked: Picked) => void
}) {
  const make = useAiImage()
  const askedPrompt = useContext(AskedCtx)?.prompt ?? ''
  const [prompt, setPrompt] = useState(askedPrompt)
  const [style, setStyle] = useState<ImageStyle>('photo')
  const [aspect, setAspect] = useState<Shape>('9:16')
  const [count, setCount] = useState<1 | 2 | 4>(2)
  const [made, setMade] = useState<string | null>(null)
  const price = useImagePrice(count, aspect)
  const short = shortfallOf(make.error)

  const start = async () => {
    const out = await make.mutateAsync({ prompt: prompt.trim(), style, aspect, count })
    setMade(out.project_id)
  }

  if (made) {
    return (
      <Pictures
        projectId={made}
        aspect={aspect}
        prompt={prompt}
        onAgain={() => {
          setMade(null)
          void start()
        }}
        onEdit={() => setMade(null)}
        onMove={onMove}
        onHome={onHome}
      />
    )
  }

  const look = IMAGE_STYLES.find((x) => x[0] === style)!
  return (
    <ToolPage
      title="AI image"
      line="Describe a picture. Lumina draws it."
      onHome={onHome}
      steps={
        <>
          <Step n={1} title="Describe it" done={prompt.trim().length > 0}>
            <textarea
              className="mk-input mk-text"
              rows={4}
              value={prompt}
              maxLength={600}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="e.g. a tea shop in Yangon at dawn, steam rising from the cups"
              aria-label="Describe the picture"
            />
          </Step>
          <Step n={2} title="Style">
            <div className="mk-looks" role="radiogroup" aria-label="Style">
              {IMAGE_STYLES.map(([id, name, pic]) => (
                <button
                  key={id}
                  role="radio"
                  aria-checked={style === id}
                  className={style === id ? 'on' : ''}
                  onClick={() => setStyle(id)}
                >
                  <span className="mk-look-pic">
                    <img src={`${PICS}/${pic}.jpg`} alt="" />
                    {style === id ? (
                      <span className="mk-tick">
                        <IconCheck size={12} />
                      </span>
                    ) : null}
                  </span>
                  {name}
                </button>
              ))}
            </div>
          </Step>
          <Step n={3} title="Shape and how many">
            <div className="mk-row">
              <Seg
                label="Shape"
                value={aspect}
                onChange={setAspect}
                options={
                  [
                    ['9:16', '9:16'],
                    ['1:1', '1:1'],
                    ['16:9', '16:9'],
                  ] as const
                }
              />
              <Seg
                label="How many"
                value={String(count) as '1' | '2' | '4'}
                onChange={(v) => setCount(Number(v) as 1 | 2 | 4)}
                options={
                  [
                    ['1', '1'],
                    ['2', '2'],
                    ['4', '4'],
                  ] as const
                }
              />
            </div>
          </Step>
        </>
      }
      foot={
        <>
          <span className="mk-cost">
            <b>
              <i aria-hidden="true" />
              {price.data ? `${price.data.price} credits` : '…'}
            </b>
            <small>
              {short
                ? shortfallSentence(short)
                : `${count === 1 ? 'One picture' : `${count} pictures to choose from`} · a failed one is refunded`}
            </small>
          </span>
          {short ? (
            <button className="btn" onClick={() => s.go('credits')}>
              Add credits
            </button>
          ) : null}
          <button
            className="btn primary"
            disabled={!prompt.trim() || make.isPending}
            onClick={() => void start()}
          >
            {make.isPending ? 'Starting…' : 'Make images'}
          </button>
          {make.error && !short ? <p className="mk-err">{messageOf(make.error)}</p> : null}
        </>
      }
      example={
        <>
          <span className="mk-tag">Example</span>
          <div className={`mk-phone shape-${aspect.replace(':', 'x')}`}>
            <img src={`${PICS}/${look[2]}.jpg`} alt="" />
          </div>
          <span className="mk-under">A picture like this, in the shape you choose</span>
        </>
      }
    />
  )
}

function Pictures({
  projectId,
  aspect,
  prompt,
  onAgain,
  onEdit,
  onMove,
  onHome,
}: {
  projectId: string
  aspect: Shape
  prompt: string
  onAgain: () => void
  onEdit: () => void
  onMove: (picked: Picked) => void
  onHome: () => void
}) {
  const pictures = usePictures(projectId)
  const scenes = pictures.data ?? []
  const drawn = scenes.filter((x) => x.preview_asset_id).length
  const waiting =
    scenes.length === 0 || scenes.some((x) => !x.preview_asset_id && x.state !== 'failed')
  return (
    <View>
      <div className="mk-pics">
        <header className="mk-pics-head">
          <nav className="mk-crumb" aria-label="Breadcrumb">
            <button onClick={onHome}>Generate</button>
            <span>/</span>
            <button onClick={onEdit}>AI image</button>
          </nav>
          <h1 className="mk-title">{waiting ? 'Drawing your pictures…' : 'Your pictures'}</h1>
          <p className="mk-line">{prompt}</p>
        </header>
        <div className={`mk-grid n${scenes.length || 2}`}>
          {(scenes.length ? scenes : [null, null]).map((x, i) => (
            <figure key={x?.id ?? i} className={`mk-pic shape-${aspect.replace(':', 'x')}`}>
              {x?.preview_asset_id ? (
                <>
                  <img src={assetUrl(x.preview_asset_id)} alt={`Picture ${i + 1}`} />
                  <figcaption>
                    <a
                      className="btn sm mk-icon"
                      href={downloadUrl(x.preview_asset_id, `lumina-picture-${i + 1}`)}
                      aria-label={`Download picture ${i + 1}`}
                      title="Download"
                    >
                      <IconDownload size={15} />
                    </a>
                    <button
                      className="btn sm primary"
                      onClick={() =>
                        onMove({
                          id: x.preview_asset_id!,
                          url: assetUrl(x.preview_asset_id!),
                          name: `Picture ${i + 1}`,
                        })
                      }
                    >
                      Make it move
                    </button>
                  </figcaption>
                </>
              ) : x?.state === 'failed' ? (
                <span className="mk-wait">
                  <b>That one did not work</b>
                  <small>Its credits are back.</small>
                </span>
              ) : (
                <span className="mk-wait" role="status">
                  <span className="mk-spin" aria-hidden="true" />
                </span>
              )}
            </figure>
          ))}
        </div>
        <div className="mk-pics-foot">
          <span className="mk-hint">
            {waiting ? `${drawn} of ${scenes.length || '…'} drawn` : 'Kept in Your videos'}
          </span>
          <button className="btn" onClick={onEdit}>
            Change the words
          </button>
          <button className="btn" onClick={onAgain} disabled={waiting}>
            <IconRefresh size={14} /> Make more
          </button>
        </div>
      </div>
    </View>
  )
}

// ------------------------------------------------------------------------- Talking avatar

const PRESENTERS = [
  ['mya', 'Mya', 'presenter', '50% 18%'],
  ['susu', 'Su Su', 'ugc', '50% 22%'],
  ['kozaw', 'Ko Zaw', 'man', '50% 22%'],
] as const

function TalkingAvatar({ s, onHome }: { s: Studio; onHome: () => void }) {
  const upload = useUpload()
  const make = useTalkingAvatar()
  const channel = useChannel()
  const [who, setWho] = useState<string>('mya')
  const [own, setOwn] = useState<Picked | null>(null)
  const [consent, setConsent] = useState(false)
  const asked = useContext(AskedCtx)
  const [words, setWords] = useState(asked?.words ?? '')
  const [voice, setVoice] = useState<string | null>(null)
  const [aspect, setAspect] = useState<'9:16' | '16:9'>('9:16')
  const [made, setMade] = useState<{ projectId: string; sceneId: string } | null>(null)
  const voices = useVoices(/[\u1000-\u109f]/.test(words) ? 'my' : channel.data?.language || 'my')
  const choices = (voices.data ?? []).filter((v) => !v.unavailable).slice(0, 4)
  const chosen = voice ?? choices[0]?.id ?? null
  const quote = useTalkingQuote(words, chosen)
  const short = shortfallOf(make.error)
  const presenter = PRESENTERS.find((p) => p[0] === who)
  const face = who === 'you' ? own?.url : presenter ? `${PICS}/${presenter[2]}.jpg` : undefined
  const ready =
    !!words.trim() &&
    !!quote.data &&
    !quote.isError &&
    !!chosen &&
    (who !== 'you' || (!!own && consent))

  const pickOwn = async (file: File | undefined) => {
    if (!file) return
    const local = URL.createObjectURL(file)
    try {
      const out = await upload.mutateAsync(file)
      setOwn({ id: out.asset_id, url: local, name: file.name })
      setWho('you')
    } catch {
      URL.revokeObjectURL(local)
    }
  }

  const start = async () => {
    let portrait = own?.id
    if (who !== 'you' && presenter) {
      // Lumina's own presenters are pictures in the Studio; sent up like any photo, and
      // stored once however many times they are used.
      const blob = await (await fetch(`${PICS}/${presenter[2]}.jpg`)).blob()
      portrait = (
        await upload.mutateAsync(new File([blob], `${presenter[0]}.jpg`, { type: 'image/jpeg' }))
      ).asset_id
    }
    if (!portrait || !chosen) return
    const out = await make.mutateAsync({
      portrait_asset_id: portrait,
      words: words.trim(),
      voice_id: chosen,
      aspect,
      consent: who !== 'you' || consent,
    })
    setMade({ projectId: out.project_id, sceneId: out.scene_id! })
  }

  if (made && face) {
    return (
      <Made
        s={s}
        projectId={made.projectId}
        sceneId={made.sceneId}
        still={face}
        aspect={aspect}
        what={`Talking avatar · ${quote.data?.seconds ?? ''} s`}
        tool="Talking avatar"
        sound
        onAgain={() => setMade(null)}
        onHome={onHome}
      />
    )
  }

  return (
    <ToolPage
      title="Talking avatar"
      line="A presenter, or you, reads your words. Lips in sync."
      onHome={onHome}
      steps={
        <>
          <Step n={1} title="Who speaks" done={who !== 'you' || (!!own && consent)}>
            <div className="mk-faces" role="radiogroup" aria-label="Who speaks">
              {PRESENTERS.map(([id, name, pic, pos]) => (
                <button
                  key={id}
                  role="radio"
                  aria-checked={who === id}
                  className={who === id ? 'on' : ''}
                  onClick={() => setWho(id)}
                >
                  <span className="mk-face">
                    <img src={`${PICS}/${pic}.jpg`} alt="" style={{ objectPosition: pos }} />
                  </span>
                  {name}
                </button>
              ))}
              <label className={`mk-face-you${who === 'you' ? ' on' : ''}`}>
                <span className="mk-face">
                  {own ? (
                    <img src={own.url} alt="" />
                  ) : upload.isPending ? (
                    <span className="mk-spin" />
                  ) : (
                    <IconPlus size={18} />
                  )}
                </span>
                You
                <input
                  type="file"
                  accept="image/*"
                  hidden
                  onChange={(e) => void pickOwn(e.target.files?.[0])}
                  onClick={() => own && setWho('you')}
                />
              </label>
            </div>
            {who === 'you' ? (
              <label className="mk-consent">
                <input
                  type="checkbox"
                  checked={consent}
                  onChange={(e) => setConsent(e.target.checked)}
                />
                <span>This is me, or I have permission from the person in this photo.</span>
              </label>
            ) : null}
            {upload.error ? <p className="mk-err">{messageOf(upload.error)}</p> : null}
          </Step>
          <Step
            n={2}
            title="What they say"
            done={!!words.trim() && !!quote.data}
            aside={quote.data && words.trim() ? `about ${quote.data.seconds} s` : 'up to 30 s'}
          >
            <textarea
              className="mk-input mk-text"
              rows={3}
              value={words}
              maxLength={600}
              onChange={(e) => setWords(e.target.value)}
              placeholder="မင်္ဂလာပါ။ ဒီအပတ်မှာ ဆိုင်ကို ပစ္စည်းအသစ်တွေ ရောက်လာပါပြီ။"
              aria-label="What they say"
            />
            {quote.isError && words.trim() ? (
              <p className="mk-err">{messageOf(quote.error)}</p>
            ) : null}
          </Step>
          <Step n={3} title="Voice and format">
            <div className="mk-row">
              {choices.length ? (
                <Seg
                  label="Voice"
                  value={chosen ?? choices[0]!.id}
                  onChange={setVoice}
                  options={choices.map((v) => [v.id, v.name || v.character] as const)}
                />
              ) : null}
              <Seg
                label="Format"
                value={aspect}
                onChange={setAspect}
                options={
                  [
                    ['9:16', '9:16'],
                    ['16:9', '16:9'],
                  ] as const
                }
              />
            </div>
          </Step>
        </>
      }
      foot={
        <>
          <span className="mk-cost">
            <b>
              <i aria-hidden="true" />
              {quote.data && words.trim() ? `${quote.data.price} credits` : 'Priced by the second'}
            </b>
            <small>
              {short
                ? shortfallSentence(short)
                : 'The voice and the lip-sync · a failed one is refunded'}
            </small>
          </span>
          {short ? (
            <button className="btn" onClick={() => s.go('credits')}>
              Add credits
            </button>
          ) : null}
          <button
            className="btn primary"
            disabled={!ready || make.isPending || upload.isPending}
            onClick={() => void start()}
          >
            {make.isPending ? 'Starting…' : 'Generate'}
          </button>
          {make.error && !short ? <p className="mk-err">{messageOf(make.error)}</p> : null}
        </>
      }
      example={
        <>
          <span className="mk-tag">Example</span>
          <div className={`mk-phone shape-${aspect.replace(':', 'x')}`}>
            {face ? (
              <img
                src={face}
                alt=""
                style={presenter && who !== 'you' ? { objectPosition: presenter[3] } : undefined}
              />
            ) : null}
            <span className="mk-cap">{words.trim().slice(0, 60) || 'မင်္ဂလာပါ။ ဒီအပတ်မှာ…'}</span>
          </div>
          <span className="mk-under">Lips move with the words</span>
        </>
      }
    />
  )
}
