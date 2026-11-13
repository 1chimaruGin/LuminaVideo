/**
 * Create → Make one like this (`research/ui/like3` design A, "side by side", picked 9 Nov 2026).
 *
 * One page. On the left, the video the creator loves: dropped, read (about a minute, each part
 * ticking off), then shown with its recipe — what kind of video it is, its beats along its
 * length, a frame of each shot — and the whole recipe, with what Lumina keeps and never copies,
 * in a drawer. It stays in view while the right side is filled in: the topic or the creator's
 * own script, the look (the video's own, or one of ours), who is in it (Lumina casts it, or
 * the creator fills a role), More options, and the plan. One video by default; a series if asked.
 *
 * After that it is made in the same steps as Story and Explainer (`EpisodeHead`).
 */
import { useEffect, useRef, useState, type DragEvent } from 'react'
import { createPortal } from 'react-dom'

import type { RoleIn, SampleOut, ShowIn } from '@lumina/client'

import { assetUrl } from '../../api/client'
import { messageOf, shortfallOf } from '../../api/errors'
import {
  useCredits,
  useLanguages,
  useLibrary,
  useNewSample,
  useNewShow,
  useSample,
  useSeriesPrices,
  useStartEpisode,
} from '../../api/queries'
import { uploadFile } from '../../api/upload'
import { Select, type ChoiceGroup } from '../../ui/Select'
import { IconBack, IconClose, IconUpload } from '../../ui/icons'
import { VoicePick, bareName } from '../voice/voices'
import { Pick } from './StoryNew'
import { languageName, spoken, useTold } from './told'
import { lookName } from './who'

type Beat = { name: string; share: number; does: string }
type Role = { id: string; title: string; line: string; when: 'every' | 'topic' }
type Recipe = {
  format: string
  summary: string
  language: string
  length_s: number
  shots: number
  seconds_per_shot: number
  beats: Beat[]
  roles: Role[]
  ideas: string[]
  avoid: string[]
  hook?: string
  narration?: string
  on_screen_text?: string
  motion?: string
  sound?: string
  ending?: string
}
type Frame = { asset_id: string; at: number }
type Source = 'topic' | 'script'
type Motion = 'stills' | 'some' | 'all'
/** Who fills a role: Lumina, for the topic; or the creator, in words, from the Library, or from
 *  a picture — and then the same character every episode of a series. */
type Fill = {
  how: 'auto' | 'describe' | 'library' | 'upload'
  description: string
  item: string | null
  asset: string | null
  preview: string | null
}
const AUTO: Fill = { how: 'auto', description: '', item: null, asset: null, preview: null }

/** The video's own look first, then six of ours (as design A has them), by the server's key. */
type Look = NonNullable<ShowIn['look']>
const LOOKS: { id: Look; pic: string | null }[] = [
  { id: 'sample', pic: null },
  { id: 'cozy', pic: '/series/who/cozy.webp' },
  { id: 'cave', pic: '/series/who/caveman.webp' },
  { id: 'painted', pic: '/series/oneday.webp' },
  { id: 'anime', pic: '/generate/anime_market.jpg' },
  { id: 'clay', pic: '/series/looks/clay.jpg' },
  { id: 'water', pic: '/series/looks/water.jpg' },
]
const LENGTHS = [30, 60, 90, 120]
/** When only some shots move, about this share of the length does (`like.SOME_AT_MOST`). */
const MIX_SHARE = 0.45
/** One colour for each beat, along the bar and under the frames. */
const BEAT_COLOURS = [
  '#e6c58a',
  '#a99bff',
  '#7fd8ff',
  '#ff9d7a',
  '#8fe0a8',
  '#f4a7c8',
  '#c9b28a',
  '#9ab5ff',
  '#ffffff',
]

const FEED: [string, string][] = [
  ['Hearing the narration', 'Who speaks, and what they say'],
  ['Finding the shots', 'Where each one starts, how long they last'],
  ['Reading the pictures', 'The look, the cast, the motion, the words on screen'],
  ['Writing the recipe', 'What it is, its beats, and what not to copy'],
]

export function LikeNew({
  sample,
  file,
  onBack,
  onSent,
  onOpen,
}: {
  /** The video being read, once it has been sent. */
  sample: string | null
  /** A video dropped on Home, sent as soon as the page opens. */
  file?: File | null
  onBack: () => void
  /** Sent: its id, to follow it in the address. */
  onSent: (id: string) => void
  onOpen: (episode: string) => void
}) {
  const prices = useSeriesPrices()
  const credits = useCredits()
  const languages = useLanguages()
  const library = useLibrary()
  const send = useNewSample()
  const read = useSample(sample)
  const begin = useStartEpisode()
  const newShow = useNewShow()
  const t = useTold({})
  const x = read.data
  const ready = x?.state === 'ready'
  const recipe = ready ? (x.recipe as unknown as Recipe) : null
  const strip = (ready ? (x.strip as Frame[]) : []) ?? []
  const drawn = (library.data ?? []).filter((c) => c.kind === 'person' && c.views.some(Boolean))

  const [source, setSource] = useState<Source>('topic')
  const [text, setText] = useState('')
  const [title, setTitle] = useState('')
  const [look, setLook] = useState<Look>('sample')
  const [fills, setFills] = useState<Record<string, Fill>>({})
  const [open, setOpen] = useState<string | null>(null)
  const [motion, setMotion] = useState<Motion>('stills')
  const [seconds, setSeconds] = useState(60)
  const [also, setAlso] = useState<string[]>([])
  const [series, setSeries] = useState(false)
  const [seriesName, setSeriesName] = useState('')
  const [more, setMore] = useState(false)
  const [drawer, setDrawer] = useState(false)

  //: Once it is read: told in its language, about its length.
  const settled = useRef(false)
  useEffect(() => {
    if (!recipe || settled.current) return
    settled.current = true
    if (recipe.language && languages.data?.some((l) => l.code === recipe.language && l.can_speak))
      t.setLanguage(recipe.language)
    const near = LENGTHS.reduce((a, b) =>
      Math.abs(b - recipe.length_s) < Math.abs(a - recipe.length_s) ? b : a,
    )
    setSeconds(near)
  }, [recipe, languages.data, t])

  const roles = recipe?.roles ?? []
  const fillOf = (id: string) => fills[id] ?? AUTO
  const setFill = (id: string, f: Fill) => setFills((all) => ({ ...all, [id]: f }))
  const allAuto = roles.every((r) => fillOf(r.id).how === 'auto')
  const wrongRole = roles.find((r) => {
    const f = fillOf(r.id)
    if (f.how === 'describe') return f.description.trim().length < 3
    if (f.how === 'library') return !f.item
    if (f.how === 'upload') return !f.asset
    return false
  })

  const words = text.trim().split(/\s+/).filter(Boolean).length
  const own = source === 'script'
  const topic = own
    ? (title.trim() || text.trim().split(/\s+/).slice(0, 8).join(' ')).slice(0, 120)
    : text.trim()
  const missing = !sample
    ? 'Bring a video first'
    : x?.state === 'failed'
      ? 'Bring another video'
      : !ready
        ? 'Lumina is still reading your video'
        : !own && text.trim().length < 3
          ? 'Type your topic'
          : own && words < 5
            ? 'Paste your script'
            : wrongRole
              ? `Say who ${wrongRole.title.toLowerCase()} is`
              : !t.told.voice
                ? 'Pick a voice'
                : series && !seriesName.trim()
                  ? 'Name your series'
                  : null

  const rolesIn: RoleIn[] = roles.map((r) => {
    const f = fillOf(r.id)
    return {
      id: r.id,
      title: r.title,
      line: r.line,
      //: Lumina casts it for the topic; a role the creator fills stays the same.
      when: f.how === 'auto' ? 'topic' : 'every',
      description: f.how === 'describe' ? f.description.trim() : '',
      library_item_id: f.how === 'library' ? f.item : null,
      asset_id: f.how === 'upload' ? f.asset : null,
    }
  })
  const plan = {
    sample_id: sample,
    look,
    roles: rolesIn,
    also,
    motion,
    seconds,
    language: t.told.language,
    voice: t.told.voice ?? '',
    subtitles: t.told.subtitles,
  }
  const start = (showId: string | null) =>
    begin.mutate(
      {
        format: 'recipe',
        topic,
        script: own ? text : '',
        show_id: showId,
        ...(showId ? {} : plan),
      },
      { onSuccess: (made) => onOpen(made.id) },
    )
  const go = () => {
    if (missing || begin.isPending || newShow.isPending) return
    if (!series) return start(null)
    //: A series keeps the recipe, the look and the cast for every episode.
    newShow.mutate(
      { name: seriesName.trim(), format: 'recipe', ...plan },
      { onSuccess: (show) => start(show.id) },
    )
  }

  //: The video sent, from the page or from Home (once).
  const pickVideo = (f: File | undefined) => {
    if (!f || send.isPending) return
    const video = asVideo(f)
    if (video) send.mutate(video, { onSuccess: (made) => onSent(made.id) })
  }
  const sent = useRef(false)
  useEffect(() => {
    if (file && !sample && !sent.current) {
      sent.current = true
      pickVideo(file)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [file, sample])

  const p = prices.data
  const moving =
    motion === 'all' ? seconds : motion === 'some' ? Math.round(seconds * MIX_SHARE) : 0
  const movingCost = moving * (p?.animate_per_s ?? 0)
  const total = p
    ? (own ? 0 : p.research) +
      p.write +
      p.board +
      movingCost +
      p.finish +
      also.length * p.language +
      (series ? p.cast : 0)
    : null
  const first = p ? (own ? p.write : p.research) + (series ? p.cast : 0) : null
  const have = credits.data?.available
  const voice = t.voices.find((v) => v.id === t.told.voice)
  const voiceName = voice ? voice.name || bareName(voice.id) : 'a voice'
  const subs = t.told.subtitles ? languageName(t.told.subtitles) : null
  const summary = [
    voiceName.charAt(0).toUpperCase() + voiceName.slice(1),
    `${languageName(t.told.language)}${subs ? `, ${subs} subs` : ''}`,
    { stills: 'Stills', some: 'Mix', all: 'Every shot moves' }[motion],
    `${seconds} s`,
    series ? 'a series' : 'one video',
  ].join(' · ')
  const under: ChoiceGroup[] = [
    { choices: [{ value: 'none', label: 'No subtitles' }] },
    {
      label: 'Under it',
      choices: (languages.data ?? [])
        .filter((l) => l.can_render && l.code !== t.told.language)
        .map((l) => ({ value: l.code, label: l.name, hint: l.english, lang: l.code })),
    },
  ]
  const otherSpoken = (languages.data ?? []).filter(
    (l) => l.can_speak && l.code !== t.told.language,
  )
  const problem = begin.error || newShow.error
  const short = shortfallOf(problem)
  const problemLine = problem ? (
    <p className="tk-problem" role="alert">
      {short
        ? `This needs ${short.needed} credits and you have ${short.available}.`
        : messageOf(problem)}
    </p>
  ) : null
  const button = (
    <button
      type="button"
      className="ui-go sx-go"
      disabled={Boolean(missing) || begin.isPending || newShow.isPending}
      title={missing ?? undefined}
      onClick={go}
    >
      {begin.isPending || newShow.isPending
        ? 'Starting…'
        : own
          ? 'Use my script'
          : 'Find the facts'}
      {first !== null ? <em>{first}</em> : null}
    </button>
  )
  const frameOf = strip[Math.min(strip.length - 1, Math.floor(strip.length / 3))]
  const editing = open ? roles.find((r) => r.id === open) : undefined

  return (
    <div className="sr sx lk2">
      <button type="button" className="sr-back" onClick={onBack}>
        <IconBack />
        Create
      </button>
      <h1 className="sr-h1">Make one like your video</h1>

      <div className="lk2-side">
        <div className="lk2-left" data-ready={ready || undefined}>
          <Sample
            x={x ?? null}
            sending={send.isPending}
            sendError={send.error}
            study={p?.study}
            onPick={pickVideo}
            onAgain={onBack}
          />
          {recipe ? (
            <section className="ex-card lk2-recipe" aria-label="Its recipe">
              <div className="ex-ch">
                <h2>Its recipe</h2>
                <button type="button" className="sr-linkish" onClick={() => setDrawer(true)}>
                  See all of it ›
                </button>
              </div>
              <p className="lk2-sum">{recipe.summary}</p>
              <small className="lk2-meta">
                {clock(recipe.length_s)} · {recipe.beats.length} beats · a new shot every{' '}
                {recipe.seconds_per_shot.toFixed(1)} s
              </small>
              <Beats beats={recipe.beats} />
              <div className="lk2-strip" aria-hidden="true">
                {strip.map((f) => (
                  <span key={f.asset_id}>
                    <img src={assetUrl(f.asset_id)} alt="" />
                    <i style={{ background: colourAt(recipe, f.at) }} />
                  </span>
                ))}
              </div>
            </section>
          ) : (
            <Takes />
          )}
        </div>

        <div className="lk2-right">
          <form className="sx-box" aria-label="Your version" onSubmit={(e) => e.preventDefault()}>
            <Pick
              tabs
              label="What yours is about"
              value={source}
              options={[
                ['topic', 'Your topic'],
                ['script', 'My script'],
              ]}
              onPick={setSource}
            />
            {own ? (
              <input
                className="sx-title"
                value={title}
                maxLength={120}
                placeholder="Its title (optional)"
                aria-label="Title"
                onChange={(e) => setTitle(e.target.value)}
              />
            ) : null}
            <textarea
              className="sx-text"
              data-long={own || undefined}
              value={text}
              maxLength={own ? 6000 : 200}
              rows={own ? 6 : 2}
              aria-label={own ? 'Your script' : 'Your topic'}
              placeholder={
                own
                  ? 'One line for each picture. Lumina keeps your words and plans the pictures.'
                  : (recipe?.ideas[0] ?? 'What yours is about')
              }
              onChange={(e) => {
                setText(e.target.value)
                e.target.style.height = 'auto'
                e.target.style.height = `${Math.min(e.target.scrollHeight, 420)}px`
              }}
            />
            <small className="sx-any">
              Same recipe, your subject. Write in any language — Lumina makes it in the language you
              pick.
            </small>
          </form>

          {!own && recipe?.ideas.length ? (
            <div className="sx-try" aria-label="Ideas">
              <span>Try:</span>
              <div className="sx-fade">
                {recipe.ideas.slice(0, 4).map((idea) => (
                  <button key={idea} type="button" onClick={() => setText(idea)}>
                    {idea}
                  </button>
                ))}
              </div>
            </div>
          ) : null}

          <div className="sx-lab">
            <h2>Look</h2>
            <span>like your video, or any of ours</span>
          </div>
          <div className="sx-looks sx-fade" role="radiogroup" aria-label="Look">
            {LOOKS.map((l) => {
              const pic = l.pic ?? (frameOf ? assetUrl(frameOf.asset_id) : null)
              return (
                <button
                  key={l.id}
                  type="button"
                  role="radio"
                  aria-checked={look === l.id}
                  onClick={() => setLook(l.id)}
                >
                  {pic ? <img src={pic} alt="" /> : <span className="lk2-nopic" />}
                  {lookName({ look: l.id })}
                </button>
              )
            })}
          </div>

          <div className="sx-lab">
            <h2>Who is in it</h2>
            <span>
              {roles.length
                ? 'the roles in your video, with new characters for yours'
                : 'the roles appear once your video is read'}
            </span>
          </div>
          <div className="sx-cast" role="group" aria-label="Who is in it">
            <button
              type="button"
              className="sx-who sx-host"
              aria-checked={allAuto}
              role="switch"
              onClick={() => {
                setFills({})
                setOpen(null)
              }}
            >
              <span className="sx-av sx-ic" aria-hidden="true">
                ✦
              </span>
              <span className="sx-t">
                <b>Lumina casts it</b>
                <small>new characters, from your topic</small>
              </span>
            </button>
            {roles.map((r) => {
              const f = fillOf(r.id)
              const pic =
                f.how === 'upload'
                  ? f.preview
                  : f.how === 'library'
                    ? (() => {
                        const v = drawn.find((c) => c.id === f.item)?.views.find(Boolean)
                        return v ? assetUrl(v) : null
                      })()
                    : null
              return (
                <button
                  key={r.id}
                  type="button"
                  className="sx-who sx-host"
                  aria-expanded={open === r.id}
                  aria-checked={f.how !== 'auto'}
                  data-open={open === r.id || undefined}
                  onClick={() => setOpen(open === r.id ? null : r.id)}
                >
                  {pic ? (
                    <img className="sx-av" src={pic} alt="" />
                  ) : (
                    <span className="sx-av sx-ic" aria-hidden="true">
                      {r.title
                        .replace(/^the\s+/i, '')
                        .charAt(0)
                        .toUpperCase()}
                    </span>
                  )}
                  <span className="sx-t">
                    <b>{r.title}</b>
                    <small>{f.how === 'auto' ? r.line || 'Lumina casts them' : fillLine(f)}</small>
                  </span>
                </button>
              )
            })}
          </div>
          {editing ? (
            <RoleFill
              key={editing.id}
              role={editing}
              fill={fillOf(editing.id)}
              drawn={drawn}
              onFill={(f) => setFill(editing.id, f)}
              onDone={() => setOpen(null)}
            />
          ) : null}

          <button
            type="button"
            className="sx-more"
            aria-expanded={more}
            onClick={() => setMore(!more)}
          >
            <span>
              More options
              <small>{more ? 'voice, language, pictures, length, series' : summary}</small>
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
                      language={t.told.language}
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
                        value={t.told.language}
                        groups={spoken(languages.data ?? [])}
                        onChange={(v) => {
                          t.setLanguage(v)
                          setAlso((a) => a.filter((y) => y !== v))
                        }}
                      />
                      <Select
                        className="tk-selbtn"
                        label="Subtitles"
                        value={t.told.subtitles ?? 'none'}
                        groups={under}
                        onChange={(v) => t.setSubtitles(v === 'none' ? null : v)}
                      />
                    </div>
                  </div>
                  <div className="sx-grp">
                    <div className="sx-h">
                      <b>Pictures and length</b>
                    </div>
                    <Pick
                      label="Pictures"
                      value={motion}
                      options={[
                        ['stills', 'Stills'],
                        ['some', 'Mix'],
                        ['all', 'All move'],
                      ]}
                      onPick={setMotion}
                    />
                    <Pick
                      label="Length"
                      value={String(seconds)}
                      options={LENGTHS.map((n) => [String(n), `${n} s`] as [string, string])}
                      onPick={(v) => setSeconds(Number(v))}
                    />
                  </div>
                </div>

                <div className="sx-grp sx-sep">
                  <div className="sx-h">
                    <b>Also make it in</b>
                    <small>
                      the same pictures, voiced again
                      {p ? ` · ${p.language} credits a language` : ''}
                    </small>
                  </div>
                  <div className="sx-fade lk2-also">
                    {otherSpoken.slice(0, 10).map((l) => (
                      <button
                        key={l.code}
                        type="button"
                        className="sx-g"
                        role="switch"
                        aria-checked={also.includes(l.code)}
                        disabled={!also.includes(l.code) && also.length >= 6}
                        onClick={() =>
                          setAlso((a) =>
                            a.includes(l.code) ? a.filter((y) => y !== l.code) : [...a, l.code],
                          )
                        }
                      >
                        <span lang={l.code}>{l.name}</span>
                      </button>
                    ))}
                  </div>
                </div>

                <div className="sx-foot">
                  <div className="sx-h">
                    <b>Series</b>
                    <small>
                      the same recipe and look every episode; a role you fill stays the same
                    </small>
                  </div>
                  <Pick
                    label="Series"
                    value={series ? 'series' : 'one'}
                    options={[
                      ['one', 'One video'],
                      ['series', 'Make a series'],
                    ]}
                    onPick={(v) => setSeries(v === 'series')}
                  />
                  {series ? (
                    <input
                      className="sx-in sx-name"
                      value={seriesName}
                      maxLength={80}
                      placeholder="Name your series"
                      aria-label="Series name"
                      onChange={(e) => setSeriesName(e.target.value)}
                    />
                  ) : null}
                </div>
              </section>

              <aside className="sx-plan" aria-label="Your plan">
                <span className="sx-plab">Your plan</span>
                <div className="sx-big">
                  <b>{total === null ? '…' : `~${total}`}</b>
                  <span>credits from here</span>
                </div>
                <div className="sx-lines">
                  <div>
                    <span>
                      Reading your video <small>· {ready ? 'paid' : 'now'}</small>
                    </span>
                    <b>{p?.study ?? '…'}</b>
                  </div>
                  {series ? (
                    <div>
                      <span>
                        The series’ cast <small>· drawn once, now</small>
                      </span>
                      <b>{p?.cast ?? '…'}</b>
                    </div>
                  ) : null}
                  {own ? null : (
                    <div>
                      <span>
                        Facts <small>· now, with their sources</small>
                      </span>
                      <b>{p?.research ?? '…'}</b>
                    </div>
                  )}
                  <div>
                    <span>
                      Script <small>· {own ? 'now, your words kept' : 'you read it first'}</small>
                    </span>
                    <b>{p?.write ?? '…'}</b>
                  </div>
                  <div>
                    <span>Storyboard</span>
                    <b>{p?.board ?? '…'}</b>
                  </div>
                  <div>
                    <span>
                      Moving shots{' '}
                      <small>· {moving ? `about ${moving} s` : 'none, all stills'}</small>
                    </span>
                    <b>{movingCost}</b>
                  </div>
                  <div>
                    <span>Video</span>
                    <b>{p?.finish ?? '…'}</b>
                  </div>
                  {also.length ? (
                    <div>
                      <span>
                        Other languages <small>· {also.map(languageName).join(', ')}</small>
                      </span>
                      <b>{p ? also.length * p.language : '…'}</b>
                    </div>
                  ) : null}
                </div>
                <div className="sx-bal">
                  <span>Paid step by step, as you go</span>
                  {have !== undefined ? (
                    <span>
                      You have <b>{have}</b>
                    </span>
                  ) : null}
                </div>
                {problemLine}
                {missing ? <small className="sx-miss">{missing}</small> : null}
                {button}
              </aside>
            </div>
          ) : (
            <div className="sx-end">
              {problemLine}
              <span className="sx-cost">
                {missing ??
                  (total !== null && first !== null
                    ? `${own ? 'Script' : 'Facts'} ${first} credits now · about ${total} in all`
                    : '')}
              </span>
              {button}
            </div>
          )}
        </div>
      </div>

      {drawer && recipe ? <Drawer recipe={recipe} onClose={() => setDrawer(false)} /> : null}
    </div>
  )
}

/** The video: a place to drop it, then it being read, then it playing. */
function Sample({
  x,
  sending,
  sendError,
  study,
  onPick,
  onAgain,
}: {
  x: SampleOut | null
  sending: boolean
  sendError: unknown
  study?: number
  onPick: (f: File | undefined) => void
  onAgain: () => void
}) {
  const [over, setOver] = useState(false)
  if (!x) {
    const short = shortfallOf(sendError)
    const drop = (e: DragEvent) => {
      e.preventDefault()
      setOver(false)
      onPick(e.dataTransfer.files[0])
    }
    return (
      <label
        className="lk2-drop"
        data-over={over || undefined}
        onDragOver={(e) => {
          e.preventDefault()
          setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={drop}
      >
        <input type="file" accept="video/*" hidden onChange={(e) => onPick(e.target.files?.[0])} />
        <span className="lk-up-ico" aria-hidden="true">
          <IconUpload />
        </span>
        <b>{sending ? 'Sending it…' : 'Drop a video you love'}</b>
        <small>
          Or choose one · up to 6 minutes
          {study !== undefined ? ` · reading it is ${study} credits` : ''}
        </small>
        {sendError ? (
          <p className="tk-problem" role="alert">
            {short
              ? `This needs ${short.needed} credits and you have ${short.available}.`
              : messageOf(sendError)}
          </p>
        ) : null}
      </label>
    )
  }
  const length = (x.recipe as { length_s?: number }).length_s
  return (
    <div className="lk2-vid" data-state={x.state}>
      <div className="lk2-play">
        {x.video_asset_id ? (
          <video
            src={assetUrl(x.video_asset_id)}
            muted
            loop
            playsInline
            autoPlay
            controls={x.state === 'ready'}
          />
        ) : (
          <span className="lk-file-wait" />
        )}
        <span className="lk2-tag">Your video{length ? ` · ${clock(length)}` : ''}</span>
      </div>
      {x.state === 'ready' ? null : x.state === 'failed' ? (
        <div className="lk2-failed">
          <p className="tk-problem" role="alert">
            {x.problem ?? 'It could not be read.'} Nothing was charged for it.
          </p>
          <button type="button" className="ui-chip" onClick={onAgain}>
            Try another video
          </button>
        </div>
      ) : (
        <Watching since={x.created_at} />
      )}
    </div>
  )
}

/** The four things Lumina does while it reads a video, ticking off as the usual time passes. */
function Watching({ since }: { since?: string }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(t)
  }, [])
  const elapsed = since ? Math.max(0, (now - Date.parse(since)) / 1000) : 0
  //: Where each part usually ends, in seconds; the last waits for the answer.
  const ends = [12, 22, 35, Infinity]
  return (
    <div className="lk-watch">
      <span className="lk-l">Reading it · about a minute</span>
      <div className="lk-prog">
        <i style={{ width: `${Math.min(92, (elapsed / 60) * 100)}%` }} />
      </div>
      <ol className="lk-feed">
        {FEED.map(([b, s], k) => {
          const at = elapsed > ends[k]! ? 'ok' : k === 0 || elapsed > ends[k - 1]! ? 'now' : 'wait'
          return (
            <li key={b} data-s={at}>
              <span className="lk-mark" />
              <span>
                <b>{b}</b>
                <small>{s}</small>
              </span>
            </li>
          )
        })}
      </ol>
      <small className="lk2-meanwhile">Fill in yours meanwhile.</small>
    </div>
  )
}

/** Before a video is read: what Lumina takes from it, and what never. */
function Takes() {
  return (
    <section className="ex-card lk2-takes" aria-label="What Lumina takes">
      <div>
        <b>Lumina takes</b>
        <ul>
          <li>The kind of story, and its beats in order</li>
          <li>The pace: how often it cuts, how long it runs</li>
          <li>How it’s told: narrator, tone, words on screen</li>
          <li>Who’s in it: the roles, not the characters</li>
        </ul>
      </div>
      <div>
        <b>Never</b>
        <ul>
          <li>Its characters, words, pictures or channel</li>
        </ul>
      </div>
    </section>
  )
}

function Beats({ beats }: { beats: Beat[] }) {
  return (
    <div className="lk2-beats" aria-hidden="true">
      {beats.map((b, k) => (
        <i
          key={k}
          title={b.name}
          style={{
            flex: Math.max(1, b.share || 1),
            background: BEAT_COLOURS[k % BEAT_COLOURS.length],
          }}
        />
      ))}
    </div>
  )
}

/** A role filled by the creator: in words, from the Library, or from a picture. */
function RoleFill({
  role,
  fill,
  drawn,
  onFill,
  onDone,
}: {
  role: Role
  fill: Fill
  drawn: { id: string; name: string; views: (string | null)[] }[]
  onFill: (f: Fill) => void
  onDone: () => void
}) {
  const [sending, setSending] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const upload = async (file: File | undefined) => {
    if (!file || !file.type.startsWith('image/')) return
    setSending(true)
    setProblem(null)
    try {
      const up = await uploadFile(file)
      onFill({ ...fill, how: 'upload', asset: up.asset_id, preview: URL.createObjectURL(file) })
    } catch (e) {
      setProblem(messageOf(e))
    } finally {
      setSending(false)
    }
  }
  const ways: [Fill['how'], string][] = [
    ['auto', 'Lumina casts it'],
    ['describe', 'Describe'],
    ...(drawn.length ? ([['library', 'Your Library']] as [Fill['how'], string][]) : []),
    ['upload', 'A picture'],
  ]
  return (
    <section className="sx-panel lk2-fill" aria-label={role.title}>
      <div className="sx-h">
        <b>{role.title}</b>
        <small>{role.line}</small>
        <button type="button" className="ex-ib" aria-label="Done" onClick={onDone}>
          <IconClose />
        </button>
      </div>
      <Pick
        label={`Who is ${role.title.toLowerCase()}`}
        value={fill.how}
        options={ways}
        onPick={(how) => onFill({ ...fill, how })}
      />
      {fill.how === 'auto' ? (
        <small className="lk2-note">
          Lumina writes a new character for this role from your topic, drawn in your look.
        </small>
      ) : fill.how === 'describe' ? (
        <textarea
          className="sx-in lk2-desc"
          rows={2}
          maxLength={500}
          value={fill.description}
          aria-label={`Describe ${role.title}`}
          placeholder="Who they are: age, clothes, colours, what they carry"
          onChange={(e) => onFill({ ...fill, description: e.target.value })}
        />
      ) : fill.how === 'library' ? (
        <div className="sx-lib">
          {drawn.map((c) => (
            <button
              key={c.id}
              type="button"
              aria-pressed={fill.item === c.id}
              onClick={() => onFill({ ...fill, item: c.id })}
            >
              {c.views[0] ? <img src={assetUrl(c.views[0])} alt="" /> : null}
              <small>{c.name}</small>
            </button>
          ))}
        </div>
      ) : (
        <label className="lk-dropsm">
          <input
            type="file"
            accept="image/*"
            hidden
            onChange={(e) => void upload(e.target.files?.[0])}
          />
          <IconUpload />
          <b>
            {sending
              ? 'Sending it…'
              : fill.asset
                ? 'Choose another picture'
                : 'Drop or choose a picture'}
          </b>
          <small>A drawing, a mascot or a photo. Lumina redraws it in your look.</small>
          {problem ? <small className="tk-problem">{problem}</small> : null}
        </label>
      )}
    </section>
  )
}

/** The whole recipe: its beats, what Lumina keeps, and what it never copies. */
function Drawer({ recipe, onClose }: { recipe: Recipe; onClose: () => void }) {
  useEffect(() => {
    const key = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [onClose])
  const shares = recipe.beats.map((b) => Math.max(1, b.share || 1))
  const all = shares.reduce((a, b) => a + b, 0) || 1
  const keeps: [string, string | undefined][] = [
    ['The opening', recipe.hook],
    ['How it’s told', recipe.narration],
    ['Words on screen', recipe.on_screen_text],
    ['Movement', recipe.motion],
    ['Sound', recipe.sound],
    ['The ending', recipe.ending],
  ]
  //: On the body, in the Studio's colours: the page slides in with a transform, and a fixed
  //: drawer inside it would be held to the page instead of the window's edge.
  return createPortal(
    <div className="lv">
      <div className="lk2-veil" onClick={onClose}>
        <aside
          className="lk2-drawer"
          role="dialog"
          aria-modal="true"
          aria-label="Its recipe"
          onClick={(e) => e.stopPropagation()}
        >
          <div className="ex-ch">
            <h2>Its recipe</h2>
            <button type="button" className="ex-ib" aria-label="Close" onClick={onClose}>
              <IconClose />
            </button>
          </div>
          <p className="lk2-sum">{recipe.format}</p>
          <small className="lk2-meta">
            {clock(recipe.length_s)} · {recipe.shots} shots · a new shot every{' '}
            {recipe.seconds_per_shot.toFixed(1)} s
          </small>
          <Beats beats={recipe.beats} />
          <ol className="lk2-blist">
            {recipe.beats.map((b, k) => (
              <li key={k}>
                <i style={{ background: BEAT_COLOURS[k % BEAT_COLOURS.length] }} />
                <span>
                  <b>{b.name}</b>
                  <small>{b.does}</small>
                </span>
                <em>{Math.round((shares[k]! / all) * 100)}%</em>
              </li>
            ))}
          </ol>
          <div className="lk2-keep">
            <div>
              <b>Lumina keeps</b>
              <ul>
                {keeps
                  .filter(([, v]) => v && v.trim())
                  .map(([k, v]) => (
                    <li key={k}>
                      <span>{k}</span>
                      {v}
                    </li>
                  ))}
                {recipe.roles.length ? (
                  <li>
                    <span>The roles</span>
                    {recipe.roles.map((r) => r.title).join(', ')} — roles, never its people
                  </li>
                ) : null}
              </ul>
            </div>
            <div>
              <b>Never copied</b>
              <ul>
                {recipe.avoid.map((a) => (
                  <li key={a}>{a}</li>
                ))}
              </ul>
            </div>
          </div>
        </aside>
      </div>
    </div>,
    document.body,
  )
}

function fillLine(f: Fill): string {
  if (f.how === 'describe') return f.description.trim() || 'say who they are'
  if (f.how === 'library') return f.item ? 'from your Library' : 'pick one'
  return f.asset ? 'from your picture' : 'add a picture'
}

/** The colour of the beat a moment of the video falls in. */
function colourAt(recipe: Recipe, at: number): string {
  const shares = recipe.beats.map((b) => Math.max(1, b.share || 1))
  const all = shares.reduce((a, b) => a + b, 0) || 1
  const share = (at / Math.max(1, recipe.length_s)) * all
  let sum = 0
  for (let k = 0; k < shares.length; k++) {
    sum += shares[k]!
    if (share < sum) return BEAT_COLOURS[k % BEAT_COLOURS.length]!
  }
  return BEAT_COLOURS[(shares.length - 1) % BEAT_COLOURS.length]!
}

function clock(s: number): string {
  const n = Math.round(s)
  return `${Math.floor(n / 60)}:${String(n % 60).padStart(2, '0')}`
}

/** The file as a video, or null when it is not one. A .mov often arrives with no type at all
 *  (and the server takes a file by its type), so the name decides when the type does not. */
const KINDS: Record<string, string> = {
  mov: 'video/quicktime',
  mp4: 'video/mp4',
  m4v: 'video/mp4',
  webm: 'video/webm',
  mkv: 'video/x-matroska',
}
function asVideo(file: File): File | null {
  if (file.type.startsWith('video/')) return file
  const type = KINDS[file.name.split('.').pop()?.toLowerCase() ?? '']
  return type ? new File([file], file.name, { type }) : null
}
