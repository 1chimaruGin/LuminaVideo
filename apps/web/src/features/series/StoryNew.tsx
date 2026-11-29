/**
 * Create → Story (`research/ui/story3`, design E "calm", picked 9 Nov 2026): a story whose
 * characters talk, drawn in a look the creator picks — never real-looking people.
 *
 * Easy first: one box (where the story comes from — Lumina writes it, my script, or a joke I
 * paste — what happens, and the genre), then the look, then Write. Everything else is set for
 * the creator and folded under "More options", which stays open for whoever opens it: the cast
 * (each with their face once drawn, a person until then — or Lumina casts it), one voice for
 * every line or each their own, the language and subtitles, a narrator, stills or a mix, the
 * length, and a series — beside the plan of what each step costs.
 *
 * Funny and Joke are one genre to the creator, Comedy: a joke pasted is told as the joke
 * (`kind` "joke", every step kept), anything else as a comic story (`kind` "funny").
 *
 * A Library character is put in by typing their @name in the box (`@kichi`), with a list to
 * pick from as it is typed; the writer is sent their name. Each comes with the voice kept for
 * them in the Library, heard only when the story gives each character their own.
 */
import { useEffect, useLayoutEffect, useRef, useState } from 'react'

import type { LibraryItemOut } from '@lumina/client'

import { assetUrl } from '../../api/client'
import { messageOf, shortfallOf } from '../../api/errors'
import {
  useCredits,
  useLanguages,
  useLibrary,
  useNewShow,
  useSeriesPrices,
  useStartEpisode,
} from '../../api/queries'
import { Select, type ChoiceGroup } from '../../ui/Select'
import { IconBack } from '../../ui/icons'
import { VoicePick, bareName } from '../voice/voices'
import { mentioned, typing, withNames } from './mentions'
import { languageName, spoken, useTold } from './told'

/** The genres the creator picks from; Comedy is the funny story or the joke, by its source. */
const GENRES: [string, string][] = [
  ['comedy', 'Comedy'],
  ['drama', 'Drama'],
  ['love', 'Love'],
  ['horror', 'Horror'],
  ['mystery', 'Mystery'],
  ['lesson', 'Life lesson'],
  ['folk', 'Folk & faith'],
  ['bedtime', 'Bedtime'],
]

type Source = 'topic' | 'script' | 'joke'
const SOURCES: [Source, string][] = [
  ['topic', 'Lumina writes it'],
  ['script', 'My script'],
  ['joke', 'Paste a joke'],
]

/** Drawn looks only (the creator's ruling on the first sketch). */
const LOOKS: { id: string; name: string; pic: string }[] = [
  { id: 'cozy', name: 'Cozy cartoon', pic: '/series/who/cozy.webp' },
  { id: 'caveman', name: 'Caveman', pic: '/series/who/caveman.webp' },
  { id: 'painted', name: 'Painted', pic: '/series/oneday.webp' },
  { id: 'anime', name: 'Anime', pic: '/generate/anime_market.jpg' },
  { id: 'clay', name: '3D clay', pic: '/series/looks/clay.jpg' },
  { id: 'water', name: 'Watercolour', pic: '/series/looks/water.jpg' },
  { id: 'beanie', name: 'Red Beanie', pic: '/series/who/beanie.webp' },
]

const IDEAS: Record<string, string> = {
  drama: 'A son forgets his mother’s birthday — she pretends she forgot it too',
  comedy: 'A caveman tries to impress the girl he likes with fire — she already has a lighter',
  love: 'Two strangers keep taking the same last seat on the morning bus',
  horror:
    'The new flat is perfect, except the neighbour knocks at 3 a.m. — and there is no neighbour',
  mystery: 'Every morning one shoe is missing from the doorstep, never the same one',
  lesson: 'A boy spends his whole first salary in one night, and his grandmother says nothing',
  folk: 'A monkey and a crocodile make a deal at the river',
  bedtime: 'A little cloud is afraid of raining on anyone',
}

/** When only some shots move, about this share of the length does (`like.SOME_AT_MOST`). */
const MIX_SHARE = 0.45
/** "More options" left open, remembered for the creator who opens it. */
const MORE_KEY = 'lumina.story.more'

type Character = {
  name: string
  description: string
  sex: 'male' | 'female' | 'other'
  voice: string
  /** A character of the creator's Library, drawn from its own picture. */
  item: string | null
}
const BLANK: Character = { name: '', description: '', sex: 'other', voice: '', item: null }
const SEX: [Character['sex'], string][] = [
  ['male', 'Man'],
  ['female', 'Woman'],
  ['other', 'Other'],
]

/** A Library character in the cast: their picture, their words, their own voice. */
const fromLibrary = (x: LibraryItemOut): Character => ({
  ...BLANK,
  item: x.id,
  name: x.name,
  description: x.description,
  voice: x.voice ?? '',
})

function remembered(): boolean {
  try {
    return localStorage.getItem(MORE_KEY) === '1'
  } catch {
    return false
  }
}

/** One choice of a few, as one row of pills. */
export function Pick<T extends string>({
  label,
  value,
  options,
  onPick,
  tabs,
}: {
  label: string
  value: T
  options: [T, string][]
  onPick: (v: T) => void
  /** Quiet words with a line under the chosen one, rather than a row of pills. */
  tabs?: boolean
}) {
  return (
    <div className={tabs ? 'sx-tabs' : 'sx-pick'} role="radiogroup" aria-label={label}>
      {options.map(([id, name]) => (
        <button
          key={id}
          type="button"
          role="radio"
          aria-checked={value === id}
          onClick={() => onPick(id)}
        >
          {name}
        </button>
      ))}
    </div>
  )
}

const IconPerson = () => (
  <svg
    width="18"
    height="18"
    viewBox="0 0 18 18"
    aria-hidden="true"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.5"
  >
    <circle cx="9" cy="6.5" r="3" />
    <path d="M3.5 15.5c.8-2.8 3-4.3 5.5-4.3s4.7 1.5 5.5 4.3" />
  </svg>
)
const IconPen = () => (
  <svg
    width="14"
    height="14"
    viewBox="0 0 14 14"
    aria-hidden="true"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.4"
  >
    <path d="M9.5 2.5l2 2-6.5 6.5-2.7.7.7-2.7z" />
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

export function StoryNew({
  onBack,
  onOpen,
  kind: startKind,
  topic: startTopic,
  look: startLook,
  cast: startCast,
}: {
  onBack: () => void
  onOpen: (id: string) => void
  /** The genre picked on Create, if one was ("funny" and "joke" are Comedy). */
  kind?: string
  /** What happens, typed before the page opened (the landing's topic box). */
  topic?: string
  /** The look picked before the page opened ("Make one like this" on an example). */
  look?: string
  /** A Library character to start the cast with ("Use in a story" in the Library). */
  cast?: string
}) {
  const prices = useSeriesPrices()
  const credits = useCredits()
  const languages = useLanguages()
  const begin = useStartEpisode()
  const newShow = useNewShow()
  const library = useLibrary()
  //: Library characters that are drawn, to pick from.
  const drawn = (library.data ?? []).filter((x) => x.kind === 'person' && x.views.some(Boolean))
  const t = useTold({})
  const [genre, setGenre] = useState(
    startKind === 'funny' || startKind === 'joke'
      ? 'comedy'
      : GENRES.some(([id]) => id === startKind)
        ? startKind!
        : 'comedy',
  )
  const [source, setSource] = useState<Source>(startKind === 'joke' ? 'joke' : 'topic')
  const [title, setTitle] = useState('')
  const [text, setText] = useState(startTopic ?? '')
  const [cast, setCast] = useState<Character[]>([])
  const [editing, setEditing] = useState<number | null>(null)
  const [picking, setPicking] = useState(false)
  const [narrator, setNarrator] = useState(true)
  const [look, setLook] = useState(
    startLook && LOOKS.some((l) => l.id === startLook) ? startLook : 'cozy',
  )
  const [motion, setMotion] = useState<'stills' | 'some'>('stills')
  //: One voice tells it all, characters too, unless the creator asks for each their own.
  const [ownVoices, setOwnVoices] = useState(false)
  const [seconds, setSeconds] = useState(60)
  const [series, setSeries] = useState(false)
  const [seriesName, setSeriesName] = useState('')
  const [more, setMore] = useState(remembered)
  //: The @name being typed, and which of the characters it could be is lit.
  const [at, setAt] = useState<{ from: number; q: string } | null>(null)
  const [lit, setLit] = useState(0)
  const box = useRef<HTMLTextAreaElement>(null)
  //: Where the caret goes once a picked @name is written in: put there before the next key.
  const caretTo = useRef<number | null>(null)
  useLayoutEffect(() => {
    const at = caretTo.current
    if (at === null || !box.current) return
    caretTo.current = null
    box.current.focus()
    box.current.setSelectionRange(at, at)
  }, [text])
  //: "Use in a story": that character starts the cast, once they are loaded.
  const [seeded, setSeeded] = useState(!startCast)
  useEffect(() => {
    if (seeded || !library.data) return
    setSeeded(true)
    const x = drawn.find((d) => d.id === startCast)
    if (x) setCast((c) => (c.some((y) => y.item === x.id) ? c : [...c, fromLibrary(x)]))
  }, [seeded, library.data, drawn, startCast])
  useEffect(() => {
    try {
      localStorage.setItem(MORE_KEY, more ? '1' : '0')
    } catch {
      // Not remembered: it opens closed next time.
    }
  }, [more])

  const kind = genre === 'comedy' ? (source === 'joke' ? 'joke' : 'funny') : genre
  const words = text.trim().split(/\s+/).filter(Boolean).length
  //: Characters @named in the box and not yet in the cast join it as it is written.
  const called = mentioned(text, drawn).filter((x) => !cast.some((c) => c.item === x.id))
  const whole = [...cast, ...called.slice(0, Math.max(0, 4 - cast.length)).map(fromLibrary)]
  const named = whole.filter((c) => c.name.trim())
  const said = withNames(text, drawn)
  //: A pasted script or joke is named by its first words when the creator gives no title.
  const topic =
    source === 'topic'
      ? said.trim()
      : title.trim() || said.trim().split(/\s+/).slice(0, 7).join(' ').slice(0, 120)
  const missing =
    source === 'script' && words < 5
      ? 'Paste your script'
      : source === 'joke' && words < 8
        ? 'Paste the joke'
        : source === 'topic' && text.trim().length < 3
          ? 'Say what happens'
          : !t.told.voice
            ? 'Pick a voice'
            : series && !seriesName.trim()
              ? 'Name your series'
              : null
  const characters = named.map((c) => ({
    name: c.name.trim(),
    description: c.description.trim(),
    sex: c.sex,
    voice: ownVoices ? c.voice : '',
    library_item_id: c.item,
  }))
  const told = { language: t.told.language, voice: t.told.voice ?? '', subtitles: t.told.subtitles }
  const start = (showId: string | null) =>
    begin.mutate(
      {
        format: 'story',
        topic,
        script: source === 'script' ? said : '',
        kind,
        joke: source === 'joke' ? said.trim() : '',
        characters: showId ? [] : characters,
        narrator: narrator || source === 'script',
        look,
        seconds,
        motion,
        own_voices: ownVoices,
        show_id: showId,
        ...told,
      },
      { onSuccess: (made) => onOpen(made.id) },
    )
  const write = () => {
    if (missing || begin.isPending || newShow.isPending) return
    if (!series) return start(null)
    //: Made a series: the characters, voices and look are the series', the same every episode.
    newShow.mutate(
      {
        name: seriesName.trim(),
        format: 'story',
        kind,
        characters,
        narrator: narrator || source === 'script',
        story_look: look,
        seconds,
        motion,
        own_voices: ownVoices,
        ...told,
      },
      { onSuccess: (show) => start(show.id) },
    )
  }
  const short = shortfallOf(begin.error ?? newShow.error)
  const problem = begin.error || newShow.error

  //: What each step holds, as the series prices say; a mix moves about MIX_SHARE of the length.
  const p = prices.data
  const moving = motion === 'some' ? Math.round(seconds * MIX_SHARE) * (p?.animate_per_s ?? 0) : 0
  const total = p ? p.write + p.board + moving + p.finish : null
  const have = credits.data?.available

  const voiceName = t.voices.find((v) => v.id === t.told.voice)
  const voiceRaw = voiceName ? voiceName.name || bareName(voiceName.id) : 'a voice'
  const voiceLabel = voiceRaw.charAt(0).toUpperCase() + voiceRaw.slice(1)
  const subs = t.told.subtitles ? languageName(t.told.subtitles) : null
  const summary = [
    named.length ? named.map((c) => c.name.trim()).join(', ') : 'Lumina casts it',
    ownVoices ? 'each their own voice' : voiceLabel,
    `${languageName(t.told.language)}${subs ? `, ${subs} subs` : ''}`,
    motion === 'some' ? 'Mix' : 'Stills',
    `${seconds} s`,
  ].join(' · ')

  const set = (k: number, c: Partial<Character>) =>
    setCast(cast.map((x, j) => (j === k ? { ...x, ...c } : x)))
  //: The characters an @name being typed could be: by @name or name, those not in it yet.
  const options = at
    ? drawn
        .filter((x) => !cast.some((c) => c.item === x.id))
        .filter((x) => {
          const q = at.q.toLowerCase()
          return !q || x.handle?.toLowerCase().startsWith(q) || x.name.toLowerCase().startsWith(q)
        })
        .slice(0, 6)
    : []
  const follow = (el: HTMLTextAreaElement) => {
    const t = drawn.length ? typing(el.value, el.selectionStart ?? el.value.length) : null
    setAt(t)
    if (!t || t.q !== at?.q) setLit(0)
    //: Every @name written whole — not the one still being typed — puts that character in.
    const done = t ? el.value.slice(0, t.from) + el.value.slice(t.from + 1 + t.q.length) : el.value
    const fresh = mentioned(done, drawn).filter((x) => !cast.some((c) => c.item === x.id))
    if (fresh.length && cast.length < 4)
      setCast([...cast, ...fresh.slice(0, 4 - cast.length).map(fromLibrary)])
  }
  //: A character picked from the list: their @name written whole, and they join the cast.
  const call = (x: LibraryItemOut) => {
    if (!at || !x.handle) return
    const end = at.from + 1 + at.q.length
    const next = `${text.slice(0, at.from)}@${x.handle} ${text.slice(end).replace(/^ /, '')}`
    setText(next)
    setAt(null)
    if (cast.length < 4 && !cast.some((c) => c.item === x.id)) setCast([...cast, fromLibrary(x)])
    caretTo.current = at.from + x.handle.length + 2
  }
  const add = (c: Character) => {
    if (cast.length >= 4) return
    setCast([...cast, c])
    setEditing(c.item ? null : cast.length)
    setPicking(false)
  }
  const remove = (k: number) => {
    setCast(cast.filter((_, j) => j !== k))
    setEditing(null)
  }
  const face = (c: Character) => {
    const pic = c.item ? drawn.find((x) => x.id === c.item)?.views.find(Boolean) : null
    return pic ? assetUrl(pic) : null
  }

  const under: ChoiceGroup[] = [
    { choices: [{ value: 'none', label: 'No subtitles' }] },
    {
      label: 'Under it',
      choices: (languages.data ?? [])
        .filter((l) => l.can_render && l.code !== t.told.language)
        .map((l) => ({ value: l.code, label: l.name, hint: l.english, lang: l.code })),
    },
  ]

  const writeButton = (
    <button
      type="button"
      className="ui-go sx-go"
      disabled={Boolean(missing) || begin.isPending || newShow.isPending}
      onClick={write}
      title={missing ?? undefined}
    >
      {begin.isPending || newShow.isPending ? 'Starting…' : 'Write the story'}
      {p ? <em>{p.write}</em> : null}
    </button>
  )
  const problemLine = problem ? (
    <p className="tk-problem" role="alert">
      {short
        ? `This needs ${short.needed} credits and you have ${short.available}.`
        : messageOf(problem)}
    </p>
  ) : null

  return (
    <div className="sr sx">
      <button type="button" className="sr-back" onClick={onBack}>
        <IconBack />
        Create
      </button>
      <h1 className="sr-h1">What happens in your story?</h1>

      <>
        <form className="sx-box" aria-label="Your story" onSubmit={(e) => e.preventDefault()}>
          <Pick
            tabs
            label="Where the story comes from"
            value={source}
            options={SOURCES}
            onPick={(s) => {
              setSource(s)
              if (s === 'joke') setGenre('comedy')
            }}
          />
          {source !== 'topic' ? (
            <input
              className="sx-title"
              value={title}
              maxLength={120}
              placeholder="Its title (optional)"
              aria-label="Title"
              onChange={(e) => setTitle(e.target.value)}
            />
          ) : null}
          <div className="sx-tw">
            <textarea
              ref={box}
              className="sx-text"
              data-long={source !== 'topic' || undefined}
              value={text}
              maxLength={source === 'script' ? 6000 : source === 'joke' ? 3000 : 200}
              rows={source === 'topic' ? 2 : 8}
              aria-label={
                source === 'script'
                  ? 'Your script'
                  : source === 'joke'
                    ? 'The joke'
                    : 'What happens'
              }
              placeholder={
                source === 'script'
                  ? 'Grug: Ula. Look. I made… fire.\nUla: That’s nice. I made it last week.'
                  : source === 'joke'
                    ? 'Paste the joke as you’d tell it. Lumina tells it whole, the punchline last.'
                    : IDEAS[genre]
              }
              aria-autocomplete={drawn.length ? 'list' : undefined}
              aria-controls={options.length ? 'sx-at' : undefined}
              aria-expanded={drawn.length ? options.length > 0 : undefined}
              onChange={(e) => {
                setText(e.target.value)
                follow(e.target)
                //: Grows with what is written, up to a point: no grip to drag.
                e.target.style.height = 'auto'
                e.target.style.height = `${Math.min(e.target.scrollHeight, 420)}px`
              }}
              onClick={(e) => follow(e.currentTarget)}
              onBlur={(e) => {
                follow(e.currentTarget)
                setAt(null)
              }}
              onKeyDown={(e) => {
                if (!options.length) return
                if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
                  e.preventDefault()
                  const step = e.key === 'ArrowDown' ? 1 : options.length - 1
                  setLit((lit + step) % options.length)
                } else if (e.key === 'Enter' || e.key === 'Tab') {
                  e.preventDefault()
                  call(options[lit] ?? options[0]!)
                } else if (e.key === 'Escape') {
                  setAt(null)
                }
              }}
            />
            {options.length ? (
              <div className="sx-at" id="sx-at" role="listbox" aria-label="Your characters">
                {options.map((x, i) => (
                  <button
                    key={x.id}
                    type="button"
                    role="option"
                    aria-selected={i === lit}
                    //: Picked before the box loses focus, so the list is still there to pick from.
                    onMouseDown={(e) => {
                      e.preventDefault()
                      call(x)
                    }}
                    onMouseEnter={() => setLit(i)}
                  >
                    {x.views[0] ? <img src={assetUrl(x.views[0])} alt="" /> : <IconPerson />}
                    <b>{x.name}</b>
                    <small>@{x.handle}</small>
                  </button>
                ))}
              </div>
            ) : null}
          </div>
          <small className="sx-any">
            Write in any language — Lumina understands it and makes the video in the language you
            pick.
            {drawn.length ? ' Type @ to put in one of your characters.' : ''}
          </small>
          <div className="sx-genres">
            <div className="sx-fade" role="radiogroup" aria-label="Genre">
              {GENRES.map(([id, name]) => (
                <button
                  key={id}
                  type="button"
                  className="sx-g"
                  role="radio"
                  aria-checked={genre === id}
                  aria-pressed={genre === id}
                  onClick={() => {
                    setGenre(id)
                    if (id !== 'comedy' && source === 'joke') setSource('topic')
                  }}
                >
                  {name}
                </button>
              ))}
            </div>
          </div>
        </form>

        <div className="sx-lab">
          <h2>Look</h2>
          <span>drawn looks only</span>
        </div>
        <div className="sx-looks sx-fade" role="radiogroup" aria-label="Look">
          {LOOKS.map((l) => (
            <button
              key={l.id}
              type="button"
              role="radio"
              aria-checked={look === l.id}
              onClick={() => setLook(l.id)}
            >
              <img src={l.pic} alt="" />
              {l.name}
            </button>
          ))}
        </div>

        <button
          type="button"
          className="sx-more"
          aria-expanded={more}
          onClick={() => setMore(!more)}
        >
          <span>
            More options
            <small>{more ? 'open, and it stays open next time' : summary}</small>
          </span>
          <i>{more ? 'Fewer ▴' : '▾'}</i>
        </button>

        {more ? (
          <div className="sx-adv">
            <section className="sx-panel" aria-label="More options">
              <div className="sx-grp">
                <div className="sx-h">
                  <b>Characters</b>
                  <small>
                    optional · up to 4 ·{' '}
                    {cast.length ? 'a face once drawn' : 'Lumina casts it if you add no one'}
                  </small>
                </div>
                {cast.length ? (
                  <div className="sx-cast">
                    {cast.map((c, k) => {
                      const pic = face(c)
                      return (
                        <span key={k} className="sx-who" data-on={editing === k || undefined}>
                          {pic ? (
                            <img className="sx-av" src={pic} alt="" />
                          ) : (
                            <span className="sx-av sx-ic">
                              <IconPerson />
                            </span>
                          )}
                          <span className="sx-t">
                            <b>{c.name.trim() || 'New character'}</b>
                            <small>
                              {SEX.find(([s]) => s === c.sex)?.[1].toLowerCase()}
                              {' · '}
                              {pic ? (
                                c.description || 'from your Library'
                              ) : (
                                <em>drawn at the storyboard</em>
                              )}
                            </small>
                          </span>
                          <button
                            type="button"
                            aria-label={`Edit ${c.name || 'character'}`}
                            onClick={() => setEditing(editing === k ? null : k)}
                          >
                            <IconPen />
                          </button>
                          <button
                            type="button"
                            aria-label={`Remove ${c.name || 'character'}`}
                            onClick={() => remove(k)}
                          >
                            <IconX />
                          </button>
                        </span>
                      )
                    })}
                  </div>
                ) : null}
                {editing !== null && cast[editing] ? (
                  <div className="sx-edit">
                    <input
                      className="sx-in"
                      value={cast[editing]!.name}
                      maxLength={40}
                      autoFocus
                      placeholder="Name, e.g. Grug"
                      aria-label="Name"
                      onChange={(e) => set(editing, { name: e.target.value })}
                    />
                    <input
                      className="sx-in"
                      value={cast[editing]!.description}
                      maxLength={300}
                      placeholder="Who they are, e.g. proud caveman, a little slow"
                      aria-label="Who they are"
                      onChange={(e) => set(editing, { description: e.target.value })}
                    />
                    <Pick
                      label="They are"
                      value={cast[editing]!.sex}
                      options={SEX}
                      onPick={(s) => set(editing, { sex: s, voice: '' })}
                    />
                    {ownVoices ? (
                      <VoicePick
                        voices={t.voices.filter(
                          (v) => cast[editing]!.sex === 'other' || v.gender === cast[editing]!.sex,
                        )}
                        value={cast[editing]!.voice || null}
                        language={t.told.language}
                        onPick={(id) => set(editing, { voice: id })}
                      />
                    ) : null}
                    <button type="button" className="ui-chip" onClick={() => setEditing(null)}>
                      Done
                    </button>
                  </div>
                ) : null}
                {cast.length < 4 ? (
                  <div className="sx-adds">
                    <button type="button" className="sx-add" onClick={() => add({ ...BLANK })}>
                      + Add a character
                    </button>
                    {drawn.length ? (
                      <button
                        type="button"
                        className="sx-add"
                        aria-expanded={picking}
                        onClick={() => setPicking(!picking)}
                      >
                        From your Library
                      </button>
                    ) : null}
                  </div>
                ) : null}
                {picking ? (
                  <div className="sx-lib">
                    {drawn.map((x) => (
                      <button
                        key={x.id}
                        type="button"
                        onClick={() =>
                          add({ ...BLANK, item: x.id, name: x.name, description: x.description })
                        }
                      >
                        {x.views[0] ? <img src={assetUrl(x.views[0])} alt="" /> : null}
                        <small>{x.name}</small>
                      </button>
                    ))}
                  </div>
                ) : null}
              </div>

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
                  <Pick
                    label="Voices"
                    value={ownVoices ? 'own' : 'one'}
                    options={[
                      ['one', 'One voice'],
                      ['own', 'Each their own'],
                    ]}
                    onPick={(v) => setOwnVoices(v === 'own')}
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
                      onChange={t.setLanguage}
                    />
                    <Select
                      className="tk-selbtn"
                      label="Subtitles"
                      value={t.told.subtitles ?? 'none'}
                      groups={under}
                      onChange={(x) => t.setSubtitles(x === 'none' ? null : x)}
                    />
                  </div>
                  <Pick
                    label="Narrator"
                    value={narrator ? 'on' : 'off'}
                    options={[
                      ['on', 'Narrator on'],
                      ['off', 'No narrator'],
                    ]}
                    onPick={(v) => setNarrator(v === 'on')}
                  />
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
                    ]}
                    onPick={setMotion}
                  />
                  <Pick
                    label="Length"
                    value={String(seconds)}
                    options={[
                      ['30', '30 s'],
                      ['60', '60 s'],
                      ['90', '90 s'],
                    ]}
                    onPick={(v) => setSeconds(Number(v))}
                  />
                </div>
              </div>

              <div className="sx-foot">
                <div className="sx-h">
                  <b>Series</b>
                  <small>the same cast, voice and look in every episode</small>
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
                <span>credits in all</span>
              </div>
              {p ? (
                <div className="sx-bar" aria-hidden="true">
                  <i style={{ flex: p.write, background: '#fff' }} />
                  <i style={{ flex: p.board, background: 'rgba(255,255,255,0.42)' }} />
                  {moving ? (
                    <i style={{ flex: moving, background: 'rgba(255,255,255,0.3)' }} />
                  ) : null}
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
                  <span>Storyboard</span>
                  <b>{p?.board ?? '…'}</b>
                </div>
                <div>
                  <span>
                    Voice{' '}
                    <small>
                      ·{' '}
                      {motion === 'some' ? 'and the moving shots, about' : 'Stills, nothing moves'}
                    </small>
                  </span>
                  <b>{moving}</b>
                </div>
                <div>
                  <span>Video</span>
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
                (p && total !== null
                  ? `Script ${p.write} credits now · about ${total} in all`
                  : '')}
            </span>
            {writeButton}
          </div>
        )}
      </>
    </div>
  )
}
