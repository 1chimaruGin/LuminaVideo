/**
 * Library: everything a creator makes once and reuses (`research/ui/library/`).
 *
 * One page, searched as one: characters and places (drawn once, the same in every video), the
 * channel's look (which every new video starts with; it was the old "Identity kit" screen),
 * the music made in Voice, and the videos already uploaded. A shelf of each, or one kind on
 * its own; anything opens in a panel at the side, where it is renamed, drawn again or deleted,
 * and where a new character or place is made.
 *
 * A rail at the side lists Everything, each series and the ready-made series not started yet,
 * and the Library opens on the series worked on last, as its kit (`Kits`). The ready-made
 * characters stand on the Cast shelf after the creator's own (`Ready`), so no Library is empty.
 *
 * Each character has an @name (typed in a story, it puts them in), the words that stay the same
 * in every video, and a voice of their own, heard when a story gives each character theirs.
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

import type { FormatOut, LibraryItemOut, ProjectOut, ShowOut } from '@lumina/client'

import { assetUrl } from '../../api/client'
import { messageOf, shortfallOf } from '../../api/errors'
import {
  useCreateLibraryItem,
  useDeleteLibraryItem,
  useEditLibraryItem,
  useFonts,
  useLanguages,
  useLibrary,
  useLibraryPrice,
  useEpisodes,
  useProjects,
  useSeriesFormats,
  useShows,
  useStudioTracks,
  useTextStyles,
  useUpload,
  useVoices,
} from '../../api/queries'
import type { Studio } from '../../app/live'
import { laneOfProject, openProject } from '../../app/steps'
import { ago, formatLength } from '../../app/time'
import markUrl from '../../assets/lumina-disc-320.webp'
import { Skeleton } from '../../ui/Img'
import { Kit, KitCard, KitRail, lastUsed } from './Kits'
import { Grid, Invite, Loading, Shelf, useCols } from './parts'
import {
  READY_CAST,
  ReadyCard,
  ReadyKit,
  ReadySeriesCard,
  readySeries,
  type ReadyOne,
} from './Ready'
import { Select } from '../../ui/Select'
import { Still } from '../../ui/Still'
import { IconClose, IconUpload } from '../../ui/icons'
import { PlayerProvider } from '../voice/audio'
import { Track } from '../voice/Music'
import { VoicePick, languageGroups } from '../voice/voices'
import { spoken } from '../series/told'
import '../voice/voice.css'
import './library.css'

type Show = 'all' | 'person' | 'place' | 'look' | 'sound' | 'video'
const SHOWS: [Show, string][] = [
  ['all', 'All'],
  ['person', 'Cast'],
  ['place', 'Places'],
  ['look', 'Look'],
  ['sound', 'Sounds'],
  ['video', 'Videos'],
]
const REMEMBERED = 'lumina-library-show'

function remembered(screen: string): Show {
  if (screen === 'identity') return 'look'
  try {
    const t = localStorage.getItem(REMEMBERED)
    if (t && SHOWS.some(([k]) => k === t)) return t as Show
  } catch {
    //: Storage refused: start on everything.
  }
  return 'all'
}

/** What the side panel holds: one item, or a new one being made. */
type Opened = { item: string } | { make: Kind }

export function Library({ s }: { s: Studio }) {
  const [show, setShow] = useState<Show>(() => remembered(s.screen))
  const [find, setFind] = useState('')
  const [opened, setOpened] = useState<Opened | null>(null)
  //: Everything, or a series by its id; until one is picked, the series worked on last.
  const [picked, setPicked] = useState<string | null>(() =>
    s.screen === 'identity' ? 'all' : null,
  )
  const library = useLibrary()
  const projects = useProjects()
  const tracks = useStudioTracks()
  const shows = useShows()
  const episodes = useEpisodes()
  const formats = useSeriesFormats()
  const cols = useCols()
  const search = useRef<HTMLInputElement>(null)

  //: The old brand address opens the look.
  useEffect(() => {
    if (s.screen !== 'identity') return
    setShow('look')
    setPicked('all')
  }, [s.screen])
  useEffect(() => {
    try {
      localStorage.setItem(REMEMBERED, show)
    } catch {
      //: Not kept; nothing else depends on it.
    }
  }, [show])
  //: Ctrl K (⌘K) finds anything, from anywhere on the page.
  useEffect(() => {
    const keys = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        search.current?.focus()
        search.current?.select()
      }
    }
    addEventListener('keydown', keys)
    return () => removeEventListener('keydown', keys)
  }, [])

  const items = library.data ?? []
  const people = items.filter((x) => x.kind === 'person')
  const places = items.filter((x) => x.kind === 'place')
  const music = tracks.data ?? []
  const media = useMemo(() => sources(projects.data ?? []), [projects.data])
  const count: Partial<Record<Show, number>> = {
    person: people.length,
    place: places.length,
    sound: music.length,
    video: media.length,
  }
  const kits = shows.data ?? []
  const last = useMemo(() => lastUsed(kits, episodes.data ?? []), [kits, episodes.data])
  const kit = kits.find((x) => x.id === (picked ?? last)) ?? null
  const ready = readySeries(
    formats.data ?? [],
    kits.map((x) => x.format),
  )
  const sample = kit ? null : (ready.find((f) => `ready:${f.id}` === picked) ?? null)
  const scope = kit ? kit.id : sample ? `ready:${sample.id}` : 'all'
  //: The series are still coming: not Everything for a moment, then the kit.
  const waiting = picked === null && shows.isLoading
  const q = find.trim()
  const rail = (kits.length > 0 || ready.length > 0) && !q
  //: The creator's own cast first, then the ready-made ones: a Cast shelf is never empty.
  const cast: (LibraryItemOut | ReadyOne)[] = [...people, ...READY_CAST]
  const open = (x: LibraryItemOut) => setOpened({ item: x.id })
  const pick = (to: string) => {
    setPicked(to)
    setFind('')
    window.scrollTo({ top: 0 })
  }
  const make = (kind: Kind) => setOpened({ make: kind })

  const hello = [
    [people.length, 'character'],
    [places.length, 'place'],
    [media.length, 'video'],
    [music.length, 'track'],
  ]
    .filter(([n]) => n)
    .map(([n, w]) => `${n} ${w}${n === 1 ? '' : 's'}`)
    .join(', ')

  return (
    <PlayerProvider>
      <div className="lx">
        <p className="lx-hello">{hello ? `Library · ${hello}` : 'Library'}</p>
        <h1 className="lx-h1">Your cast, places and look</h1>

        <div className="lx-find">
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.9"
            strokeLinecap="round"
            aria-hidden="true"
          >
            <circle cx="11" cy="11" r="6.5" />
            <path d="m16 16 4.5 4.5" />
          </svg>
          <input
            ref={search}
            value={find}
            onChange={(e) => setFind(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Escape') setFind('')
            }}
            placeholder="Search everything: a name, a place, a series, a track…"
            aria-label="Search your library"
          />
          {find ? (
            <button
              type="button"
              className="lx-clear"
              aria-label="Clear the search"
              onClick={() => {
                setFind('')
                search.current?.focus()
              }}
            >
              <IconClose />
            </button>
          ) : (
            <kbd className="lx-kbd">Ctrl K</kbd>
          )}
          <NewMenu s={s} onMake={make} />
        </div>

        {/* Searching, the rail steps aside: a series it lists is among what is found. */}
        <div className={rail ? 'lx-kb' : undefined}>
          {rail ? (
            <KitRail
              shows={kits}
              items={items}
              scope={scope}
              last={last}
              onScope={pick}
              ready={ready}
              s={s}
            />
          ) : null}
          <div className="lx-main">
            {q || kit || sample || waiting ? null : (
              <div className="lx-shows" role="group" aria-label="Show">
                {SHOWS.map(([k, name]) => (
                  <button
                    key={k}
                    type="button"
                    aria-pressed={show === k}
                    onClick={() => setShow(k)}
                  >
                    {name}
                    {count[k] ? <small>{count[k]}</small> : null}
                  </button>
                ))}
              </div>
            )}

            {library.error ? (
              <p className="lx-problem" role="alert">
                {messageOf(library.error)}
              </p>
            ) : null}

            {q ? (
              <Found
                q={q}
                s={s}
                people={people}
                places={places}
                media={media}
                music={music}
                shows={kits}
                ready={ready}
                onOpen={open}
                onKit={pick}
              />
            ) : waiting ? (
              <Skeleton className="lx-kit-skel" />
            ) : kit ? (
              <Kit
                show={kit}
                episodes={episodes.data ?? []}
                items={items}
                formats={formats.data ?? []}
                s={s}
                onOpen={open}
              />
            ) : sample ? (
              <ReadyKit f={sample} s={s} />
            ) : (
              <>
                {show === 'all' || show === 'person' ? (
                  <Shelf
                    title="Cast"
                    note={
                      people.length
                        ? `${people.length} yours, then the ready-made ones`
                        : 'Ready-made: pick one to start a series with them'
                    }
                    act={
                      <button type="button" className="lx-more" onClick={() => make('person')}>
                        Draw a character
                      </button>
                    }
                    more={
                      show === 'all' && cast.length > cols ? () => setShow('person') : undefined
                    }
                  >
                    {library.isLoading ? (
                      <Loading cols={cols} />
                    ) : (
                      <Grid>
                        {(show === 'all' ? cast.slice(0, cols) : cast).map((x) =>
                          'kind' in x && x.kind === 'person' ? (
                            <CastCard key={x.id} item={x} onOpen={() => open(x)} />
                          ) : (
                            <ReadyCard key={x.id} w={x as ReadyOne} s={s} />
                          ),
                        )}
                      </Grid>
                    )}
                  </Shelf>
                ) : null}

                {show === 'all' || show === 'place' ? (
                  <Shelf
                    title="Places"
                    note={places.length ? `${places.length}` : ''}
                    more={
                      show === 'all' && places.length > cols ? () => setShow('place') : undefined
                    }
                  >
                    {library.isLoading ? (
                      <Loading cols={cols} wide />
                    ) : places.length ? (
                      <Grid>
                        {(show === 'all' ? places.slice(0, cols) : places).map((x) => (
                          <PlaceCard key={x.id} item={x} onOpen={() => open(x)} />
                        ))}
                      </Grid>
                    ) : (
                      <Invite
                        title="Draw a place"
                        line="A room, a street, a landscape: every scene set there looks like the same place."
                        act="New place"
                        onAct={() => make('place')}
                      />
                    )}
                  </Shelf>
                ) : null}

                {show === 'all' || show === 'look' ? (
                  <Shelf title="Your look" note="Every new video starts with it">
                    <Look s={s} />
                  </Shelf>
                ) : null}

                {show === 'all' || show === 'sound' ? (
                  <Shelf
                    title="Sounds"
                    note={music.length ? 'Music made in Voice' : ''}
                    act={
                      <button type="button" className="lx-more" onClick={() => s.go('voice')}>
                        Make music
                      </button>
                    }
                  >
                    <Sounds tracks={music} loading={tracks.isLoading} />
                  </Shelf>
                ) : null}

                {show === 'all' || show === 'video' ? (
                  <Shelf
                    title="Videos"
                    note={media.length ? 'Uploaded for your tasks · hover to play' : ''}
                    more={
                      show === 'all' && media.length > cols ? () => setShow('video') : undefined
                    }
                  >
                    {projects.isLoading ? (
                      <Loading cols={cols} />
                    ) : media.length ? (
                      <Grid>
                        {(show === 'all' ? media.slice(0, cols) : media).map((m) => (
                          <VideoCard key={m.asset} m={m} s={s} />
                        ))}
                      </Grid>
                    ) : (
                      <Invite
                        title="No uploads yet"
                        line="Every video you upload for a task is kept here, ready to use again."
                        act="Start a video"
                        onAct={() => s.go('home')}
                      />
                    )}
                  </Shelf>
                ) : null}
              </>
            )}
          </div>
        </div>
      </div>

      <Side
        opened={opened}
        items={items}
        language={s.language || 'en'}
        onClose={() => setOpened(null)}
        onOpen={setOpened}
      />
    </PlayerProvider>
  )
}

/** The one "New": a character or a place here; music and videos where they are made. */
function NewMenu({ s, onMake }: { s: Studio; onMake: (kind: Kind) => void }) {
  const [on, setOn] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!on) return
    const away = (e: PointerEvent) => {
      if (!box.current?.contains(e.target as Node)) setOn(false)
    }
    const keys = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOn(false)
    }
    addEventListener('pointerdown', away)
    addEventListener('keydown', keys)
    return () => {
      removeEventListener('pointerdown', away)
      removeEventListener('keydown', keys)
    }
  }, [on])
  const ITEMS: [string, string, () => void][] = [
    ['Character', 'From words or your photo, drawn in 3 views', () => onMake('person')],
    ['Place', 'A room, a street, a landscape', () => onMake('place')],
    ['Series', 'A format, its cast and voice, for every episode', () => s.go('series')],
    ['Music', 'Made in Voice, kept here', () => s.go('voice')],
    ['A video', 'Upload one to subtitle, dub or clip', () => s.go('home')],
  ]
  return (
    <div className="lx-new" ref={box}>
      <button
        type="button"
        className="ui-go lx-newbtn"
        aria-haspopup="menu"
        aria-expanded={on}
        onClick={() => setOn((v) => !v)}
      >
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2.2"
          strokeLinecap="round"
          aria-hidden="true"
        >
          <path d="M12 5v14M5 12h14" />
        </svg>
        New
      </button>
      {on ? (
        <div className="lx-menu" role="menu">
          {ITEMS.map(([name, line, go]) => (
            <button
              key={name}
              type="button"
              role="menuitem"
              onClick={() => {
                setOn(false)
                go()
              }}
            >
              <b>{name}</b>
              <small>{line}</small>
            </button>
          ))}
        </div>
      ) : null}
    </div>
  )
}

/* ------------------------------------------------- characters and places */

type Kind = 'person' | 'place'
type Look = 'photo' | 'anime' | 'manga' | 'watercolour'
const LOOKS: [Look, string][] = [
  ['photo', 'Real photo'],
  ['anime', 'Anime'],
  ['manga', 'Manga'],
  ['watercolour', 'Watercolour'],
]
const VIEW_NAMES: Record<Kind, string[]> = {
  person: ['Face', 'Side', 'Full body'],
  place: ['The place'],
}
const NOUN: Record<Kind, string> = { person: 'character', place: 'place' }
/** What one-tap "Use this" fills in, so nobody faces an empty box. */
const EXAMPLE = {
  person: {
    name: 'Grandma Daw Hla',
    description:
      'A kind grandmother in her seventies, white hair in a neat bun, gold earrings, warm smile, a red sarong and a cream blouse',
  },
  place: {
    name: 'The teak house',
    description:
      'An old teak house on stilts in a river village, wooden steps, a clay water pot by the door, palm trees behind',
  },
} as const

const used = (n: number) => (n ? `In ${n} ${n === 1 ? 'video' : 'videos'}` : 'Not used yet')
const lookName = (x: LibraryItemOut) => LOOKS.find(([k]) => k === x.look)?.[1] ?? 'Drawn'

function lineOf(x: LibraryItemOut): string {
  if (x.state === 'drawing') return 'Drawing…'
  if (x.state === 'failed') return 'Did not finish · draw again'
  return `${x.handle ? `@${x.handle}` : lookName(x)} · ${used(x.uses ?? 0)}`
}

const matches = (q: string, ...words: (string | null | undefined)[]) =>
  words.join(' ').toLowerCase().includes(q.toLowerCase())

/**
 * A character: their face, and on hover their side and full body in turn. The card itself
 * never moves; only the picture changes.
 */
function CastCard({ item, onOpen }: { item: LibraryItemOut; onOpen: () => void }) {
  const views = item.views.filter((v): v is string => Boolean(v))
  const [at, setAt] = useState(0)
  const turn = useRef<number | undefined>(undefined)
  const stop = () => {
    clearInterval(turn.current)
    setAt(0)
  }
  useEffect(() => () => clearInterval(turn.current), [])
  return (
    <button
      type="button"
      className="lx-card"
      data-drawing={item.state === 'drawing' || undefined}
      onClick={onOpen}
      onPointerEnter={() => {
        if (views.length < 2) return
        clearInterval(turn.current)
        turn.current = window.setInterval(() => setAt((i) => (i + 1) % views.length), 700)
      }}
      onPointerLeave={stop}
    >
      <span className="lx-fr">
        {views.length ? <img src={assetUrl(views[at] ?? views[0]!)} alt="" loading="lazy" /> : null}
      </span>
      <span className="lx-t">
        <b>{item.name}</b>
        <small>{lineOf(item)}</small>
      </span>
    </button>
  )
}

function PlaceCard({ item, onOpen }: { item: LibraryItemOut; onOpen: () => void }) {
  return (
    <button
      type="button"
      className="lx-card"
      data-drawing={item.state === 'drawing' || undefined}
      onClick={onOpen}
    >
      <span className="lx-fr wide">
        {item.views[0] ? <img src={assetUrl(item.views[0])} alt="" loading="lazy" /> : null}
      </span>
      <span className="lx-t">
        <b>{item.name}</b>
        <small>{lineOf(item)}</small>
      </span>
    </button>
  )
}

/** The side panel: one character or place, or a new one being made. */
function Side({
  opened,
  items,
  language,
  onClose,
  onOpen,
}: {
  opened: Opened | null
  items: LibraryItemOut[]
  /** The Studio's language: the voices a character is offered first. */
  language: string
  onClose: () => void
  onOpen: (o: Opened) => void
}) {
  const [redraw, setRedraw] = useState(false)
  const id = opened && 'item' in opened ? opened.item : null
  const item = id ? (items.find((x) => x.id === id) ?? null) : null
  useEffect(() => setRedraw(false), [id])
  useEffect(() => {
    if (!opened) return
    const keys = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    addEventListener('keydown', keys)
    return () => removeEventListener('keydown', keys)
  }, [opened, onClose])
  if (!opened) return null
  const making = 'make' in opened
  if (!making && !item) return null
  const kind: Kind = making ? opened.make : (item!.kind as Kind)
  const title = making
    ? `New ${NOUN[kind]}`
    : redraw
      ? `Draw ${item!.name} again`
      : kind === 'person'
        ? 'Character'
        : 'Place'

  return createPortal(
    <div className="lv">
      <div className="lx-veil" onClick={onClose} />
      <aside className="lx-side" role="dialog" aria-modal="true" aria-label={title}>
        <header>
          <span className="lx-kick">{title}</span>
          <button type="button" className="ui-round" aria-label="Close" onClick={onClose}>
            <IconClose />
          </button>
        </header>
        {making || redraw ? (
          <Maker
            key={making ? `new-${kind}` : `again-${item!.id}`}
            kind={kind}
            item={redraw ? (item ?? undefined) : undefined}
            onMade={(made) => {
              setRedraw(false)
              onOpen({ item: made })
            }}
            onCancel={redraw ? () => setRedraw(false) : onClose}
          />
        ) : (
          <Picked
            key={item!.id}
            item={item!}
            language={language}
            onRedraw={() => setRedraw(true)}
            onGone={onClose}
          />
        )}
      </aside>
    </div>,
    document.body,
  )
}

/**
 * One character or place: its pictures, its name, and what can be done with it. A character's
 * @name, the words that stay the same and their voice are changed here, saved as they are left;
 * none of them draws anything again.
 */
function Picked({
  item,
  language,
  onRedraw,
  onGone,
}: {
  item: LibraryItemOut
  language: string
  onRedraw: () => void
  onGone: () => void
}) {
  const kind = item.kind as Kind
  const edit = useEditLibraryItem()
  const remove = useDeleteLibraryItem()
  const [name, setName] = useState(item.name)
  const [handle, setHandle] = useState(item.handle ?? '')
  const [keep, setKeep] = useState(item.description)
  const [at, setAt] = useState(0)
  const [sure, setSure] = useState(false)
  const names = VIEW_NAMES[kind]
  const big = item.views[at] ?? item.views[0]
  const uses = item.uses ?? 0
  const saveName = () => {
    const n = name.trim()
    if (n && n !== item.name) edit.mutate({ id: item.id, body: { name: n } })
    else setName(item.name)
  }
  const saveHandle = () => {
    const h = handle.trim().replace(/^@+/, '')
    if (!h || h === item.handle) return setHandle(item.handle ?? '')
    edit.mutate(
      { id: item.id, body: { handle: h } },
      {
        onSuccess: (out) => setHandle(out.handle ?? ''),
        onError: () => setHandle(item.handle ?? ''),
      },
    )
  }
  const saveKeep = () => {
    const k = keep.trim()
    if (k !== item.description) edit.mutate({ id: item.id, body: { description: k } })
  }
  const ready = item.state === 'ready' && item.views.some(Boolean)
  return (
    <>
      <div className="lx-body">
        <div
          className={`lx-big${kind === 'place' ? ' wide' : ''}`}
          data-drawing={(!big && item.state === 'drawing') || undefined}
        >
          {big ? <img src={assetUrl(big)} alt={`${item.name} · ${names[at] ?? ''}`} /> : null}
        </div>
        {names.length > 1 ? (
          <div className="lx-views" role="group" aria-label="Views">
            {names.map((label, i) => {
              const v = item.views[i]
              return (
                <button
                  key={label}
                  type="button"
                  aria-pressed={at === i}
                  disabled={!v}
                  onClick={() => setAt(i)}
                >
                  <span data-drawing={(!v && item.state === 'drawing') || undefined}>
                    {v ? <img src={assetUrl(v)} alt="" /> : null}
                  </span>
                  {label}
                </button>
              )
            })}
          </div>
        ) : null}

        <div className="lx-idn">
          <input
            className="lx-name"
            value={name}
            maxLength={60}
            aria-label="Name"
            title="Rename"
            onChange={(e) => setName(e.target.value)}
            onBlur={saveName}
            onKeyDown={(e) => {
              if (e.key === 'Enter') e.currentTarget.blur()
              if (e.key === 'Escape') {
                setName(item.name)
                e.currentTarget.blur()
              }
            }}
          />
          <div className="lx-tags">
            {kind === 'person' ? (
              <label className="lx-at" title="Type it in a story to put them in">
                @
                <input
                  value={handle}
                  maxLength={31}
                  size={Math.max(4, handle.length + 1)}
                  aria-label="@name"
                  spellCheck={false}
                  onChange={(e) => setHandle(e.target.value.replace(/\s/g, ''))}
                  onBlur={saveHandle}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') e.currentTarget.blur()
                    if (e.key === 'Escape') {
                      setHandle(item.handle ?? '')
                      e.currentTarget.blur()
                    }
                  }}
                />
              </label>
            ) : null}
            <span>{lookName(item)}</span>
            <span>{item.state === 'drawing' ? 'Drawing…' : used(uses)}</span>
          </div>
        </div>

        <label className="lx-blk">
          <span className="lx-lbl">Stays the same</span>
          <textarea
            className="lx-desc lx-keep"
            rows={3}
            maxLength={600}
            value={keep}
            placeholder={
              kind === 'person'
                ? 'What never changes: face, hair, clothes, how they carry themselves'
                : 'What never changes about this place'
            }
            onChange={(e) => setKeep(e.target.value)}
            onBlur={saveKeep}
          />
          <small className="lx-hint">
            {kind === 'person'
              ? 'Lumina keeps these words and their face, side and full body with them in every video. New words don’t redraw the pictures; Draw again does.'
              : 'Lumina keeps these words and this picture for every scene set here. New words don’t redraw the picture; Draw again does.'}
          </small>
        </label>

        {kind === 'person' ? (
          <CharacterVoice
            voice={item.voice ?? null}
            language={language}
            onPick={(v) => edit.mutate({ id: item.id, body: { voice: v } })}
          />
        ) : null}
        {edit.error || remove.error ? (
          <p className="lx-problem" role="alert">
            {messageOf(edit.error ?? remove.error)}
          </p>
        ) : null}
      </div>

      <footer className="lx-foot">
        {sure ? (
          <div className="lx-warn">
            <span>
              {uses
                ? `${item.name} is in ${used(uses).slice(3).toLowerCase()}. Those videos keep their pictures; new ones can't use ${kind === 'person' ? 'them' : 'it'}.`
                : `Delete ${item.name}? This can't be undone.`}
            </span>
            <button type="button" className="ui-chip" onClick={() => setSure(false)}>
              Keep
            </button>
            <button
              type="button"
              className="lx-del"
              disabled={remove.isPending}
              onClick={() => remove.mutate(item.id, { onSuccess: onGone })}
            >
              {remove.isPending ? 'Deleting…' : 'Delete'}
            </button>
          </div>
        ) : (
          <>
            {kind === 'person' && ready ? (
              <a className="ui-go" href={`#/create?story=new&cast=${item.id}`}>
                Use in a story
              </a>
            ) : null}
            <button
              type="button"
              className={kind === 'person' && ready ? 'ui-chip' : 'ui-go'}
              onClick={onRedraw}
            >
              Draw again
            </button>
            <button type="button" className="ui-chip" onClick={() => setSure(true)}>
              Delete
            </button>
          </>
        )}
      </footer>
    </>
  )
}

/**
 * The voice a character speaks in when a story gives each character their own. Offered in a
 * language's voices, the Studio's first; kept as the voice, whatever language it was found in.
 */
function CharacterVoice({
  voice,
  language: first,
  onPick,
}: {
  voice: string | null
  language: string
  onPick: (voice: string) => void
}) {
  const languages = useLanguages()
  const [language, setLanguage] = useState(first)
  const voices = useVoices(language)
  const offered = (voices.data ?? []).filter((v) => !v.unavailable)
  return (
    <div className="lx-blk">
      <span className="lx-lbl">Their voice</span>
      <div className="lx-voice">
        <Select
          className="tk-selbtn"
          label="Speaks"
          value={language}
          groups={spoken(languages.data ?? [])}
          onChange={setLanguage}
        />
        <VoicePick voices={offered} value={voice} language={language} onPick={onPick} />
        {voice ? (
          <button type="button" className="ui-chip" onClick={() => onPick('')}>
            Remove
          </button>
        ) : null}
      </div>
      <small className="lx-hint">
        {voice
          ? 'Heard when a story gives each character their own voice. Otherwise one voice tells it all.'
          : 'None yet. Pick one to hear it whenever a story gives each character their own voice.'}
      </small>
    </div>
  )
}

/** A new character or place, or a redraw of one — from words or from the creator's photo. */
function Maker({
  kind,
  item,
  onMade,
  onCancel,
}: {
  kind: Kind
  item?: LibraryItemOut
  onMade: (id: string) => void
  onCancel: () => void
}) {
  const create = useCreateLibraryItem()
  const edit = useEditLibraryItem()
  const upload = useUpload()
  const [mode, setMode] = useState<'words' | 'photo'>('words')
  const [name, setName] = useState(item?.name ?? '')
  const [description, setDescription] = useState(item?.description ?? '')
  const [look, setLook] = useState<Look>((item?.look as Look) ?? 'photo')
  const [photo, setPhoto] = useState<{ id: string; url: string } | null>(null)
  const price = useLibraryPrice(kind, mode === 'photo')
  const busy = create.isPending || edit.isPending
  const error = create.error ?? edit.error ?? upload.error
  const short = shortfallOf(error)
  const named = name.trim() || (kind === 'person' ? 'My character' : 'My place')
  const missing =
    mode === 'photo'
      ? photo
        ? null
        : 'Add a photo first'
      : description.trim()
        ? null
        : kind === 'person'
          ? 'Say who they are first'
          : 'Say what the place is first'
  const cost = price.data ? (price.data.price ? `${price.data.price} credits` : 'Free') : null

  const addPhoto = async (file: File | undefined) => {
    if (!file) return
    const url = URL.createObjectURL(file)
    try {
      const out = await upload.mutateAsync(file)
      setPhoto({ id: out.asset_id, url })
    } catch {
      URL.revokeObjectURL(url)
    }
  }
  const go = () => {
    const body = {
      name: named,
      description: description.trim(),
      look,
      photo_asset_id: mode === 'photo' ? (photo?.id ?? null) : null,
    }
    if (item) {
      edit.mutate(
        { id: item.id, body: { ...body, redraw: mode === 'words' } },
        { onSuccess: () => onMade(item.id) },
      )
    } else {
      create.mutate({ kind, ...body }, { onSuccess: (made) => onMade(made.id) })
    }
  }

  return (
    <>
      <div className="lx-body lx-make">
        <p className="lx-note">
          {kind === 'person'
            ? 'Drawn once, face, side and full body, and the same in every video you put them in.'
            : 'Drawn once, and the same in every video you set there.'}
        </p>
        <div className="lx-seg" role="group" aria-label="Start from">
          <button type="button" aria-pressed={mode === 'words'} onClick={() => setMode('words')}>
            From words
          </button>
          <button type="button" aria-pressed={mode === 'photo'} onClick={() => setMode('photo')}>
            From my photo
          </button>
        </div>

        {mode === 'words' ? (
          <>
            <textarea
              className="lx-well"
              rows={4}
              maxLength={600}
              value={description}
              autoFocus={!item}
              onChange={(e) => setDescription(e.target.value)}
              placeholder={
                kind === 'person'
                  ? 'Describe them: age, face, hair, clothes…'
                  : 'Describe the place: what it is, what it looks like…'
              }
              aria-label={kind === 'person' ? 'Who they are' : 'What the place is'}
            />
            {!description.trim() ? (
              <button
                type="button"
                className="lx-example"
                onClick={() => {
                  setDescription(EXAMPLE[kind].description)
                  if (!name.trim()) setName(EXAMPLE[kind].name)
                }}
              >
                <span>
                  <i>For example</i> {EXAMPLE[kind].description}
                </span>
                <b>Use this</b>
              </button>
            ) : null}
          </>
        ) : (
          <label className="lx-drop">
            {photo ? <img src={photo.url} alt="" /> : <IconUpload />}
            <span>
              <b>{upload.isPending ? 'Adding…' : photo ? 'Replace the photo' : 'Add a photo'}</b>
              <small>
                {kind === 'person'
                  ? 'One person, face clearly seen. Their side and full body are drawn from it.'
                  : 'The place as you want it seen.'}
              </small>
            </span>
            <input
              type="file"
              accept="image/*"
              hidden
              onChange={(e) => void addPhoto(e.target.files?.[0])}
            />
          </label>
        )}

        <label className="lx-f">
          <span>Name</span>
          <input
            className="lx-well lx-input"
            value={name}
            maxLength={60}
            placeholder={kind === 'person' ? 'My character' : 'My place'}
            onChange={(e) => setName(e.target.value)}
          />
        </label>
        <div className="lx-f">
          <span>Look</span>
          <div className="lx-seg" role="group" aria-label="Look">
            {LOOKS.map(([k, label]) => (
              <button key={k} type="button" aria-pressed={look === k} onClick={() => setLook(k)}>
                {label}
              </button>
            ))}
          </div>
        </div>

        {error ? (
          <p className="lx-problem" role="alert">
            {short
              ? `That needs ${short.needed} credits and you have ${short.available}.`
              : messageOf(error)}
          </p>
        ) : null}
      </div>

      <footer className="lx-foot">
        <button type="button" className="ui-go" disabled={busy || Boolean(missing)} onClick={go}>
          {busy ? 'Starting…' : mode === 'photo' ? 'Use my photo' : item ? 'Draw again' : 'Draw'}
        </button>
        <button type="button" className="ui-chip" onClick={onCancel}>
          Cancel
        </button>
        <span className="lx-cost">{missing ?? (cost ? `Costs ${cost}` : '')}</span>
      </footer>
    </>
  )
}

/* ------------------------------------------------------------------ videos */

type Source = {
  id: string
  asset: string
  title: string
  ms: number | null
  at: string
  p: ProjectOut
}

/** Each uploaded video once: the same file used by two tasks is one file. */
function sources(projects: ProjectOut[]): Source[] {
  const seen = new Set<string>()
  const out: Source[] = []
  for (const p of [...projects].sort((a, b) => b.created_at.localeCompare(a.created_at))) {
    const asset = p.source_asset_id
    if (!asset || seen.has(asset)) continue
    seen.add(asset)
    out.push({
      id: p.id,
      asset,
      title: p.title || 'Untitled',
      ms: p.source_duration_ms ?? null,
      at: p.created_at,
      p,
    })
  }
  return out
}

/** An uploaded video: a still, and on hover the video itself, silent. Opens what was made. */
function VideoCard({ m, s }: { m: Source; s: Studio }) {
  const [playing, setPlaying] = useState(false)
  return (
    <button
      type="button"
      className="lx-card"
      onClick={() => openProject(s, m.p.id, laneOfProject(m.p), Boolean(m.p.exported?.length))}
      onPointerEnter={() => setPlaying(true)}
      onPointerLeave={() => setPlaying(false)}
    >
      <span className="lx-fr">
        <Still src={assetUrl(m.asset)} />
        {playing ? <video src={assetUrl(m.asset)} muted autoPlay loop playsInline /> : null}
        {m.ms ? <span className="lx-len">{formatLength(m.ms)}</span> : null}
      </span>
      <span className="lx-t">
        <b>{m.title}</b>
        <small>Uploaded · {ago(m.at)}</small>
      </span>
    </button>
  )
}

/* ------------------------------------------------------------------ sounds */

type Tracks = NonNullable<ReturnType<typeof useStudioTracks>['data']>

function Sounds({ tracks, loading }: { tracks: Tracks; loading: boolean }) {
  if (loading) {
    return (
      <div className="vx-rows">
        <Skeleton className="vx-skel-row" />
        <Skeleton className="vx-skel-row" />
      </div>
    )
  }
  if (!tracks.length) {
    return (
      <div className="lx-invite">
        <span>
          <b>No music yet</b>
          <small>Describe a feeling in Voice → Music, and the track lands here.</small>
        </span>
      </div>
    )
  }
  return (
    <div className="vx-tracks lx-tracks">
      {tracks.map((t) => (
        <Track key={`${t.asset_id}:${t.created_at}`} t={t} />
      ))}
    </div>
  )
}

/* ------------------------------------------------------------------ search */

/** Everything that answers the search, kind by kind; only the kinds with something in them. */
function Found({
  q,
  s,
  people,
  places,
  media,
  music,
  shows,
  ready,
  onOpen,
  onKit,
}: {
  q: string
  s: Studio
  people: LibraryItemOut[]
  places: LibraryItemOut[]
  media: Source[]
  music: Tracks
  shows: ShowOut[]
  ready: FormatOut[]
  onOpen: (x: LibraryItemOut) => void
  onKit: (id: string) => void
}) {
  const hit = (x: LibraryItemOut) =>
    matches(q, x.name, x.handle && `@${x.handle}`, x.description, lookName(x))
  const p = people.filter(hit)
  const pl = places.filter(hit)
  const v = media.filter((m) => matches(q, m.title))
  const t = music.filter((m) => matches(q, m.prompt))
  const k = shows.filter((x) => matches(q, x.name, x.latest))
  const rk = ready.filter((f) => matches(q, f.name, f.line))
  const rc = READY_CAST.filter((w) => matches(q, w.name, w.line))
  const n = p.length + pl.length + v.length + t.length + k.length + rk.length + rc.length
  if (!n) {
    return (
      <div className="lx-invite lx-found">
        <span>
          <b>Nothing called “{q}”</b>
          <small>
            Names, @names, what stays the same, looks, series, video titles and music are all
            searched.
          </small>
        </span>
      </div>
    )
  }
  return (
    <>
      <p className="lx-count">
        <b>{n}</b> found for “{q}”
      </p>
      {k.length + rk.length ? (
        <Shelf title="Series" note={`${k.length + rk.length}`}>
          <Grid>
            {k.map((x) => (
              <KitCard
                key={x.id}
                show={x}
                items={[...people, ...places]}
                onOpen={() => onKit(x.id)}
              />
            ))}
            {rk.map((f) => (
              <ReadySeriesCard key={f.id} f={f} onOpen={() => onKit(`ready:${f.id}`)} />
            ))}
          </Grid>
        </Shelf>
      ) : null}
      {p.length + rc.length ? (
        <Shelf title="Cast" note={`${p.length + rc.length}`}>
          <Grid>
            {p.map((x) => (
              <CastCard key={x.id} item={x} onOpen={() => onOpen(x)} />
            ))}
            {rc.map((w) => (
              <ReadyCard key={w.id} w={w} s={s} />
            ))}
          </Grid>
        </Shelf>
      ) : null}
      {pl.length ? (
        <Shelf title="Places" note={`${pl.length}`}>
          <Grid>
            {pl.map((x) => (
              <PlaceCard key={x.id} item={x} onOpen={() => onOpen(x)} />
            ))}
          </Grid>
        </Shelf>
      ) : null}
      {t.length ? (
        <Shelf title="Sounds" note={`${t.length}`}>
          <Sounds tracks={t} loading={false} />
        </Shelf>
      ) : null}
      {v.length ? (
        <Shelf title="Videos" note={`${v.length}`}>
          <Grid>
            {v.map((m) => (
              <VideoCard key={m.asset} m={m} s={s} />
            ))}
          </Grid>
        </Shelf>
      ) : null}
    </>
  )
}

/* -------------------------------------------------------------- the look */

/** The spoken word's colour: gold first, as the editor offers it. */
const HIGHLIGHTS = ['#f2b65a', '#6e8bff', '#5fd3a0', '#ff7a9c', '#f4f5f8']
const MARKS: { id: 'lumina' | 'own' | 'none'; name: string }[] = [
  { id: 'lumina', name: 'Lumina' },
  { id: 'own', name: 'Your logo' },
  { id: 'none', name: 'None' },
]

/** Caption samples carry literal CSS so they preview as the real caption styles. */
function cssToObject(css: string): Record<string, string> {
  return Object.fromEntries(
    css
      .split(';')
      .map((d) => d.split(/:(.+)/))
      .filter((p) => p.length > 1)
      .map(([k, v]) => [
        k!.trim().replace(/-([a-z])/g, (_, c: string) => c.toUpperCase()),
        v!.trim(),
      ]),
  )
}

/** The channel's look, beside a live frame of how the next video starts. */
function Look({ s }: { s: Studio }) {
  const styles = useTextStyles()
  const fonts = useFonts()
  const languages = useLanguages()
  const logo = useRef<HTMLInputElement>(null)
  const caption = styles.data?.find((c) => c.id === s.captionStyle) ?? styles.data?.[0]
  const highlight = s.captionHighlight?.toLowerCase() ?? null
  const ownLogo = s.watermark === 'own' && s.logoAssetId
  const typefaces = fonts.data?.typefaces ?? [{ id: s.captionTypeface, name: 'Sans' }]

  return (
    <div className="lx-look">
      <div className="lx-frame" aria-label="How your next video starts">
        {/* A real frame from one of our own episodes, so the look is judged on a picture. */}
        <img className="lx-frame-bg" src="/examples/noodles.webp" alt="" />
        {caption ? (
          <span className="lx-frame-cap">
            <span style={cssToObject(caption.css)}>Light is fast</span>
          </span>
        ) : null}
        {s.watermark === 'none' ? null : (
          <span className="lx-frame-mark">
            {ownLogo ? (
              <img className="own" src={assetUrl(s.logoAssetId!)} alt="" />
            ) : (
              <>
                <img src={markUrl} alt="" />
                Lumina
              </>
            )}
          </span>
        )}
      </div>

      <div className="lx-rows">
        <div className="lx-row">
          <span>Captions</span>
          <div className="lx-styles">
            {(styles.data ?? []).map((c) => (
              <button
                key={c.id}
                type="button"
                className="lx-style"
                aria-pressed={s.captionStyle === c.id}
                aria-label={c.name}
                title={c.name}
                onClick={() => s.setCaptionStyle(c.id)}
              >
                <span style={cssToObject(c.css)}>Aa</span>
              </button>
            ))}
            {styles.isLoading
              ? [0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="lx-style lx-skel-style" />)
              : null}
          </div>
        </div>
        <div className="lx-row">
          <span>Spoken word</span>
          <div className="lx-swatches" role="group" aria-label="Spoken word colour">
            {HIGHLIGHTS.map((c) => (
              <button
                key={c}
                type="button"
                className="lx-swatch"
                style={{ background: c }}
                aria-pressed={highlight === c}
                aria-label={c}
                title={
                  highlight === c
                    ? 'The style’s own colour again'
                    : 'The colour of the word being spoken'
                }
                onClick={() => s.setCaptionFormat({ highlight: highlight === c ? null : c })}
              />
            ))}
          </div>
        </div>
        <div className="lx-row">
          <span>Typeface</span>
          <Select
            className="lx-selbtn"
            label="Typeface"
            value={s.captionTypeface}
            groups={[{ choices: typefaces.map((f) => ({ value: f.id, label: f.name })) }]}
            onChange={s.setCaptionTypeface}
          />
        </div>
        <div className="lx-row">
          <span>Mark on videos</span>
          <div>
            <div className="lx-seg" role="group" aria-label="Mark">
              {MARKS.map((m) => (
                <button
                  key={m.id}
                  type="button"
                  aria-pressed={s.watermark === m.id}
                  onClick={() => {
                    //: "Your logo" with nothing uploaded opens the picker rather than choosing ours.
                    if (m.id === 'own' && !s.logoAssetId) logo.current?.click()
                    else s.setWatermark(m.id)
                  }}
                >
                  {m.name}
                </button>
              ))}
            </div>
            {s.watermark === 'own' ? (
              <div className="lx-logo">
                {s.logoAssetId ? <img src={assetUrl(s.logoAssetId)} alt="Your logo" /> : null}
                <button type="button" className="ui-chip" onClick={() => logo.current?.click()}>
                  <IconUpload />
                  {s.logoAssetId ? 'Replace logo' : 'Upload your logo'}
                </button>
              </div>
            ) : null}
            {s.watermark !== 'lumina' ? (
              <p className="lx-note">
                Kept for later: during the beta every export carries the Lumina mark.
              </p>
            ) : null}
            <input
              ref={logo}
              type="file"
              accept="image/png,image/svg+xml,image/webp"
              hidden
              onChange={(e) => {
                const file = e.target.files?.[0]
                e.target.value = ''
                if (file) void s.setLogo(file)
              }}
            />
          </div>
        </div>
        <div className="lx-row">
          <span>Your channel speaks</span>
          <Select
            className="lx-selbtn"
            label="Your channel speaks"
            value={s.language}
            groups={languageGroups(languages.data ?? [])}
            onChange={s.setLanguage}
          />
        </div>
        <Names terms={s.glossary} onSave={s.setGlossary} />
      </div>
    </div>
  )
}

/**
 * The words every translation keeps exactly as written, as one comma-separated line. Saved
 * when the box is left: a half-typed name saved mid-word would go into the next translation.
 */
function Names({ terms, onSave }: { terms: string[]; onSave: (terms: string[]) => void }) {
  const joined = terms.join(', ')
  const [draft, setDraft] = useState(joined)
  const editing = useRef(false)
  useEffect(() => {
    if (!editing.current) setDraft(joined)
  }, [joined])
  const save = () => {
    editing.current = false
    const next = draft
      .split(',')
      .map((t) => t.trim())
      .filter(Boolean)
    if (next.join(', ') !== joined) onSave(next)
  }
  return (
    <label className="lx-row">
      <span>Always spell</span>
      <input
        className="lx-well lx-input"
        value={draft}
        placeholder="Names, places, brands, separated by commas"
        onFocus={() => (editing.current = true)}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={save}
        onKeyDown={(e) => {
          if (e.key === 'Enter') e.currentTarget.blur()
        }}
      />
    </label>
  )
}
