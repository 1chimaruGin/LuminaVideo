/**
 * Library: everything a creator makes once and reuses (`research/ui/app/library.*`).
 *
 * Characters and places are drawn once and look the same in every video; Media is the videos
 * already uploaded; Images, the backgrounds and side-panel images put in them; the Brand kit is the channel's look, which every new video starts with
 * (it was the old "Identity kit" screen); Sounds & music holds the tracks made in Voice.
 */
import { useEffect, useMemo, useRef, useState } from 'react'

import type { LibraryItemOut, ProjectOut } from '@lumina/client'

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
  useProjects,
  useStudioTracks,
  useTextStyles,
  useUpload,
} from '../../api/queries'
import { usedImages, type UsedImage } from '../../app/images'
import type { Studio } from '../../app/live'
import { laneOfProject, openProject } from '../../app/steps'
import { ago, formatLength } from '../../app/time'
import markUrl from '../../assets/lumina-disc-320.webp'
import { Skeleton } from '../../ui/Img'
import { Select } from '../../ui/Select'
import { Still } from '../../ui/Still'
import { IconCheck, IconClose, IconUpload } from '../../ui/icons'
import { PlayerProvider } from '../voice/audio'
import { Track } from '../voice/Music'
import { languageGroups } from '../voice/voices'
import '../voice/voice.css'
import './library.css'

type Tab = 'person' | 'place' | 'media' | 'images' | 'brand' | 'sounds'
const TABS: [Tab, string][] = [
  ['person', 'Characters'],
  ['place', 'Places'],
  ['media', 'Media'],
  ['images', 'Images'],
  ['brand', 'Brand kit'],
  ['sounds', 'Sounds & music'],
]
const REMEMBERED = 'lumina-library-tab'

function remembered(screen: string): Tab {
  if (screen === 'identity') return 'brand'
  try {
    const t = localStorage.getItem(REMEMBERED)
    if (t && TABS.some(([k]) => k === t)) return t as Tab
  } catch {
    //: Storage refused: start on the first tab.
  }
  return 'person'
}

export function Library({ s }: { s: Studio }) {
  const [tab, setTab] = useState<Tab>(() => remembered(s.screen))
  const [find, setFind] = useState('')
  const library = useLibrary()
  const projects = useProjects()
  const tracks = useStudioTracks()

  //: The old brand address opens its tab.
  useEffect(() => {
    if (s.screen === 'identity') setTab('brand')
  }, [s.screen])
  useEffect(() => {
    try {
      localStorage.setItem(REMEMBERED, tab)
    } catch {
      //: Not kept; nothing else depends on it.
    }
  }, [tab])

  const items = library.data ?? []
  const media = useMemo(() => sources(projects.data ?? []), [projects.data])
  const images = useMemo(() => usedImages(projects.data ?? []), [projects.data])
  const count: Partial<Record<Tab, number>> = {
    person: items.filter((x) => x.kind === 'person').length,
    place: items.filter((x) => x.kind === 'place').length,
    media: media.length,
    images: images.length,
    sounds: tracks.data?.length ?? 0,
  }
  const searchable = tab !== 'brand'

  return (
    <PlayerProvider>
      <div className="lx">
        <div className="lx-head">
          <span className="lx-eyebrow">Library</span>
          <h1>Everything you reuse</h1>
          <p>
            Characters, places, your uploads, your brand and your sounds. Make them once, use them
            in every video.
          </p>
        </div>

        <div className="lx-bar">
          <div className="lx-tabs" role="tablist" aria-label="Library">
            {TABS.map(([k, name]) => (
              <button
                key={k}
                type="button"
                role="tab"
                aria-selected={tab === k}
                onClick={() => setTab(k)}
              >
                {name}
                {count[k] ? <b>{count[k]}</b> : null}
              </button>
            ))}
          </div>
          {searchable ? (
            <label className="lx-search">
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinecap="round"
                aria-hidden="true"
              >
                <circle cx="11" cy="11" r="7" />
                <path d="m20 20-3.5-3.5" />
              </svg>
              <input
                value={find}
                onChange={(e) => setFind(e.target.value)}
                placeholder="Search the library"
                aria-label="Search the library"
              />
            </label>
          ) : null}
        </div>

        <article className="lx-ws" role="tabpanel">
          {tab === 'person' || tab === 'place' ? (
            <Cast
              key={tab}
              kind={tab}
              items={items.filter((x) => x.kind === tab)}
              loading={library.isLoading}
              error={library.error}
              find={find}
            />
          ) : tab === 'media' ? (
            <Media s={s} media={media} loading={projects.isLoading} find={find} />
          ) : tab === 'images' ? (
            <Images s={s} images={images} projects={projects.data ?? []} loading={projects.isLoading} find={find} />
          ) : tab === 'brand' ? (
            <Brand s={s} />
          ) : (
            <Sounds s={s} find={find} loading={tracks.isLoading} />
          )}
        </article>
      </div>
    </PlayerProvider>
  )
}

const matches = (find: string, ...words: (string | null | undefined)[]) => {
  const q = find.trim().toLowerCase()
  return !q || words.join(' ').toLowerCase().includes(q)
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

function lineOf(x: LibraryItemOut): string {
  if (x.state === 'drawing') return 'Drawing…'
  if (x.state === 'failed') return 'Did not finish · draw again'
  return `${LOOKS.find(([k]) => k === x.look)?.[1] ?? 'Drawn'} · ${used(x.uses ?? 0)}`
}

function Cast({
  kind,
  items,
  loading,
  error,
  find,
}: {
  kind: Kind
  items: LibraryItemOut[]
  loading: boolean
  error: unknown
  find: string
}) {
  const [picked, setPicked] = useState<string | 'new' | null>(null)
  const shown = items.filter((x) => matches(find, x.name, x.description))
  const current = picked === 'new' ? null : (items.find((x) => x.id === picked) ?? items[0] ?? null)
  const making = picked === 'new' || (!loading && !items.length)
  const top = useRef<HTMLDivElement>(null)
  const pick = (id: string | 'new') => {
    setPicked(id)
    top.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }

  if (loading) {
    return (
      <div className="lx-grid">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="lx-skel-card" />
        ))}
      </div>
    )
  }
  return (
    <>
      <div ref={top} />
      {making ? (
        <Maker
          kind={kind}
          onMade={(id) => setPicked(id)}
          onCancel={items.length ? () => setPicked(null) : undefined}
        />
      ) : current ? (
        <Picked key={current.id} item={current} onGone={() => setPicked(null)} />
      ) : null}

      {items.length ? (
        <>
          <div className="lx-sub">
            <h2>{kind === 'person' ? 'Your characters' : 'Your places'}</h2>
            <span>{items.length}</span>
          </div>
          <div className={`lx-grid${kind === 'place' ? ' lx-grid-wide' : ''}`}>
            {shown.map((x) => (
              <button
                key={x.id}
                type="button"
                className="lx-card"
                aria-pressed={!making && current?.id === x.id}
                data-drawing={x.state === 'drawing' || undefined}
                onClick={() => pick(x.id)}
              >
                <span className={`lx-pic${kind === 'place' ? ' lx-pic-wide' : ''}`}>
                  {x.views[0] ? <img src={assetUrl(x.views[0])} alt="" loading="lazy" /> : null}
                </span>
                <span className="lx-t">
                  <b>{x.name}</b>
                  <small>{lineOf(x)}</small>
                </span>
              </button>
            ))}
            <button
              type="button"
              className="lx-card lx-add"
              aria-pressed={making}
              onClick={() => pick('new')}
            >
              <span className={`lx-pic${kind === 'place' ? ' lx-pic-wide' : ''}`}>
                <span className="lx-plus" aria-hidden="true">
                  +
                </span>
              </span>
              <span className="lx-t">
                <b>New {NOUN[kind]}</b>
                <small>From words or a photo</small>
              </span>
            </button>
          </div>
          {!shown.length ? <p className="lx-none">Nothing called “{find.trim()}”.</p> : null}
        </>
      ) : null}
      {error ? (
        <p className="lx-problem" role="alert">
          {messageOf(error)}
        </p>
      ) : null}
    </>
  )
}

/** One character or place: its pictures, and what can be done with it. */
function Picked({ item, onGone }: { item: LibraryItemOut; onGone: () => void }) {
  const kind = item.kind as Kind
  const edit = useEditLibraryItem()
  const remove = useDeleteLibraryItem()
  const [name, setName] = useState(item.name)
  const [redrawing, setRedrawing] = useState(false)
  const [sure, setSure] = useState(false)
  const names = VIEW_NAMES[kind]
  const saveName = () => {
    const n = name.trim()
    if (n && n !== item.name) edit.mutate({ id: item.id, body: { name: n } })
    else setName(item.name)
  }
  if (redrawing) {
    return (
      <Maker
        kind={kind}
        item={item}
        onMade={() => setRedrawing(false)}
        onCancel={() => setRedrawing(false)}
      />
    )
  }
  return (
    <section className="lx-pick" aria-label={item.name}>
      <div className={`lx-views${kind === 'place' ? ' lx-views-one' : ''}`}>
        {names.map((label, i) => {
          const id = item.views[i]
          return (
            <figure key={label}>
              <span
                className="lx-view"
                data-drawing={(!id && item.state === 'drawing') || undefined}
              >
                {id ? <img src={assetUrl(id)} alt={`${item.name} · ${label}`} /> : null}
              </span>
              {names.length > 1 ? <figcaption>{label}</figcaption> : null}
            </figure>
          )
        })}
      </div>
      <div className="lx-info">
        <span className="lx-eyebrow">{kind === 'person' ? 'Character' : 'Place'}</span>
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
        <small className="lx-line">{lineOf(item)}</small>
        {item.description ? <p className="lx-desc">{item.description}</p> : null}
        <p className="lx-note">
          {kind === 'person'
            ? 'Drawn once — face, side and full body — so every shot keeps the same face, clothes and colours.'
            : 'Drawn once, so every scene set here looks like the same place.'}
        </p>
        <div className="lx-acts">
          <button type="button" className="ui-chip" onClick={() => setRedrawing(true)}>
            Draw again
          </button>
          {sure ? (
            <>
              <button
                type="button"
                className="lx-del"
                disabled={remove.isPending}
                onClick={() => remove.mutate(item.id, { onSuccess: onGone })}
              >
                {remove.isPending ? 'Deleting…' : 'Delete for good'}
              </button>
              <button type="button" className="ui-chip" onClick={() => setSure(false)}>
                Keep
              </button>
            </>
          ) : (
            <button type="button" className="ui-chip" onClick={() => setSure(true)}>
              Delete
            </button>
          )}
        </div>
        {edit.error || remove.error ? (
          <p className="lx-problem" role="alert">
            {messageOf(edit.error ?? remove.error)}
          </p>
        ) : null}
      </div>
    </section>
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
  onCancel?: () => void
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
    <section
      className="lx-make"
      aria-label={item ? `Draw ${item.name} again` : `New ${NOUN[kind]}`}
    >
      <header>
        <div>
          <h2>{item ? `Draw ${item.name} again` : `New ${NOUN[kind]}`}</h2>
          <p>
            {kind === 'person'
              ? 'Drawn once — face, side and full body — and the same in every video you put them in.'
              : 'Drawn once, and the same in every video you set there.'}
          </p>
        </div>
        {onCancel ? (
          <button type="button" className="ui-round" aria-label="Close" onClick={onCancel}>
            <IconClose />
          </button>
        ) : null}
      </header>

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
            rows={3}
            maxLength={600}
            value={description}
            autoFocus={!item}
            onChange={(e) => setDescription(e.target.value)}
            placeholder={
              kind === 'person'
                ? 'Describe them — age, face, hair, clothes…'
                : 'Describe the place — what it is, what it looks like…'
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

      <div className="lx-fields">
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
          <div className="lx-looks" role="group" aria-label="Look">
            {LOOKS.map(([k, label]) => (
              <button key={k} type="button" aria-pressed={look === k} onClick={() => setLook(k)}>
                {label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {error ? (
        <p className="lx-problem" role="alert">
          {short
            ? `That needs ${short.needed} credits and you have ${short.available}.`
            : messageOf(error)}
        </p>
      ) : null}

      <footer>
        <span className="lx-cost">{missing ?? (cost ? `Costs ${cost}` : '')}</span>
        <button type="button" className="ui-go" disabled={busy || Boolean(missing)} onClick={go}>
          {busy ? 'Starting…' : mode === 'photo' ? 'Use my photo' : item ? 'Draw again' : 'Draw'}
        </button>
      </footer>
    </section>
  )
}

/* ------------------------------------------------------------------ media */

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

function Media({
  s,
  media,
  loading,
  find,
}: {
  s: Studio
  media: Source[]
  loading: boolean
  find: string
}) {
  const shown = media.filter((m) => matches(find, m.title))
  if (loading) {
    return (
      <div className="lx-grid lx-grid-media">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="lx-skel-card" />
        ))}
      </div>
    )
  }
  if (!media.length) {
    return (
      <div className="lx-empty">
        <b>No uploads yet</b>
        <small>Every video you upload for a task is kept here, ready to use again.</small>
        <button type="button" className="ui-chip" onClick={() => s.go('home')}>
          Start a video
        </button>
      </div>
    )
  }
  return (
    <>
      <p className="lx-lede">
        Videos you have uploaded. Open one to see what you made from it, or pick it again from “From
        your videos” on any task.
      </p>
      <div className="lx-grid lx-grid-media">
        {shown.map((m) => (
          <button
            key={m.asset}
            type="button"
            className="lx-card lx-file"
            onClick={() =>
              openProject(s, m.p.id, laneOfProject(m.p), Boolean(m.p.exported?.length))
            }
          >
            <span className="lx-pic lx-pic-sq">
              <Still src={assetUrl(m.asset)} />
              {m.ms ? <span className="lx-cap">{formatLength(m.ms)}</span> : null}
            </span>
            <span className="lx-t">
              <b>{m.title}</b>
              <small>Video · {ago(m.at)}</small>
            </span>
          </button>
        ))}
      </div>
      {!shown.length ? <p className="lx-none">Nothing called “{find.trim()}”.</p> : null}
    </>
  )
}

/* ----------------------------------------------------------------- images */

/**
 * The images put in videos — backgrounds and side panels — each once, with the videos it is
 * in. Opening one goes to the newest video that uses it; in any video's Background, "Your
 * images" puts it there again.
 */
function Images({
  s,
  images,
  projects,
  loading,
  find,
}: {
  s: Studio
  images: UsedImage[]
  projects: ProjectOut[]
  loading: boolean
  find: string
}) {
  const shown = images.filter((m) => m.projects.some((p) => matches(find, p.title)))
  if (loading) {
    return (
      <div className="lx-grid lx-grid-media">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="lx-skel-card" />
        ))}
      </div>
    )
  }
  if (!images.length) {
    return (
      <div className="lx-empty">
        <b>No images yet</b>
        <small>
          An image you put behind a video, or in one of its side panels, is kept here — ready to use again from
          “Your images” in any video’s Background.
        </small>
      </div>
    )
  }
  const open = (id: string) => {
    const p = projects.find((x) => x.id === id)
    if (p) openProject(s, p.id, laneOfProject(p), Boolean(p.exported?.length))
  }
  return (
    <>
      <p className="lx-lede">
        Images in your videos. Open one to go to the video it is in, or use it again from “Your images” in any
        video’s Background.
      </p>
      <div className="lx-grid lx-grid-media">
        {shown.map((m) => (
          <button
            key={m.asset}
            type="button"
            className="lx-card lx-file"
            title={`In ${m.projects.map((p) => p.title).join(', ')}`}
            onClick={() => open(m.projects[0]!.id)}
          >
            <span className="lx-pic lx-pic-sq">
              <img className="lx-image" src={assetUrl(m.asset)} alt="" loading="lazy" draggable={false} />
            </span>
            <span className="lx-t">
              <b>{m.projects[0]!.title}</b>
              <small>
                {m.projects.length > 1 ? `Image · in ${m.projects.length} videos` : 'Image'} · {ago(m.at)}
              </small>
            </span>
          </button>
        ))}
      </div>
      {!shown.length ? <p className="lx-none">Nothing called “{find.trim()}”.</p> : null}
    </>
  )
}

/* -------------------------------------------------------------- brand kit */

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

function Brand({ s }: { s: Studio }) {
  const styles = useTextStyles()
  const fonts = useFonts()
  const languages = useLanguages()
  const logo = useRef<HTMLInputElement>(null)
  const caption = styles.data?.find((c) => c.id === s.captionStyle) ?? styles.data?.[0]
  const highlight = s.captionHighlight?.toLowerCase() ?? null
  const ownLogo = s.watermark === 'own' && s.logoAssetId
  const typefaces = fonts.data?.typefaces ?? [{ id: s.captionTypeface, name: 'Sans' }]

  return (
    <div className="lx-brand">
      <div className="lx-brand-main">
        <section className="lx-box">
          <h3>Captions</h3>
          <small>How the words look on every new video.</small>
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
          <div className="lx-tune">
            <div className="lx-f">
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
            <div className="lx-f">
              <span>Typeface</span>
              <Select
                className="lx-selbtn"
                label="Typeface"
                value={s.captionTypeface}
                groups={[{ choices: typefaces.map((f) => ({ value: f.id, label: f.name })) }]}
                onChange={s.setCaptionTypeface}
              />
            </div>
          </div>
        </section>

        <section className="lx-box">
          <h3>Your mark</h3>
          <small>Whose mark goes on the finished video.</small>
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
        </section>

        <section className="lx-box">
          <h3>Words</h3>
          <small>
            What your channel speaks, and the names every translation keeps as you spell them.
          </small>
          <div className="lx-fields">
            <div className="lx-f">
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
        </section>

        <section className="lx-box lx-box-soon">
          <h3>
            Intro and outro <span className="ui-soon">Soon</span>
          </h3>
          <small>A few seconds of your own at the start and end of every video.</small>
        </section>
      </div>

      <aside className="lx-preview" aria-label="Preview">
        <div className="lx-frame">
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
        <small>
          <IconCheck /> How your next video starts
        </small>
      </aside>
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
    <label className="lx-f">
      <span>Names to always spell your way</span>
      <input
        className="lx-well lx-input"
        value={draft}
        placeholder="Names, places, brands — separated by commas"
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

/* -------------------------------------------------------- sounds & music */

function Sounds({ s, find, loading }: { s: Studio; find: string; loading: boolean }) {
  const tracks = useStudioTracks().data ?? []
  const shown = tracks.filter((t) => matches(find, t.prompt))
  return (
    <>
      <div className="lx-sub">
        <h2>Your music</h2>
        <span>{tracks.length || ''}</span>
        <button type="button" className="ui-chip lx-sub-act" onClick={() => s.go('voice')}>
          Make music
        </button>
      </div>
      {loading ? (
        <div className="vx-rows">
          <Skeleton className="vx-skel-row" />
          <Skeleton className="vx-skel-row" />
        </div>
      ) : !tracks.length ? (
        <div className="lx-empty">
          <b>No music yet</b>
          <small>Describe a feeling in Voice → Music, and the track lands here.</small>
        </div>
      ) : (
        <div className="vx-tracks">
          {shown.map((t) => (
            <Track key={`${t.asset_id}:${t.created_at}`} t={t} />
          ))}
          {!shown.length ? <p className="lx-none">Nothing called “{find.trim()}”.</p> : null}
        </div>
      )}
      <div className="lx-sub">
        <h2>
          Sound effects <span className="ui-soon">Soon</span>
        </h2>
      </div>
      <p className="lx-note">
        Stamps, coins, whooshes and the hum of a room, ready to drop under any line.
      </p>
    </>
  )
}
