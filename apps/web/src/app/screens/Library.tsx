/**
 * The library: the creator's characters and places, drawn once and used in any video.
 *
 * A person is three pictures — face, side, full body — drawn from words or from their own
 * photo; a place is one. Picked when a video is made, they are what its scenes are drawn
 * from, so the grandmother in scene two is the grandmother in scene ten, and in next week's
 * video too. The shelf is reached from the Generate home; there is no menu for it.
 */
import { useEffect, useRef, useState } from 'react'

import { assetUrl } from '../../api/client'
import { messageOf, shortfallOf } from '../../api/errors'
import {
  useCreateLibraryItem,
  useDeleteLibraryItem,
  useEditLibraryItem,
  useLibrary,
  useLibraryPrice,
  useUpload,
} from '../../api/queries'
import type { LibraryItemOut } from '@lumina/client'
import type { Studio } from '../live'
import { IconPlus } from '../icons'
import { View } from '../Shell'
import { Foot, Seg, Step, ToolPage } from './Generate'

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

const used = (n: number) => (n ? `In ${n} ${n === 1 ? 'video' : 'videos'}` : 'Not used yet')

/** The first picture of an item, as a URL, once it is drawn. */
function face(item: LibraryItemOut): string | null {
  const id = item.views[0]
  return id ? assetUrl(id) : null
}

// ------------------------------------------------------------------ the home's card

/** On the Generate home, beside "Your own video": the faces of the library, and the way in. */
export function LibraryCard({ onOpen, onNew }: { onOpen: () => void; onNew: () => void }) {
  const items = useLibrary().data ?? []
  const shown = [
    ...items.filter((x) => x.kind === 'person'),
    ...items.filter((x) => x.kind === 'place'),
  ]
    .filter((x) => face(x))
    .slice(0, 4)
  return (
    <div className="mk-lib">
      <button type="button" className="mk-lib-faces" onClick={onOpen} aria-label="Your library">
        {shown.length ? (
          shown.map((x, i) => (
            <span
              key={x.id}
              className={x.kind === 'place' ? 'place' : ''}
              style={{ left: i * 30, zIndex: 4 - i }}
            >
              <img src={face(x)!} alt="" />
            </span>
          ))
        ) : (
          <span className="empty">
            <IconPlus size={18} />
          </span>
        )}
      </button>
      <span className="mk-lib-text">
        <b>Your library</b>
        <small>Characters and places — the same in every video</small>
      </span>
      <span className="mk-lib-acts">
        <button type="button" className="btn sm" onClick={onNew}>
          <IconPlus size={13} /> New
        </button>
        <button type="button" className="btn primary sm" onClick={onOpen}>
          Open
        </button>
      </span>
    </div>
  )
}

// ------------------------------------------------------------------ the shelf

export function LibraryShelf({
  onHome,
  onNew,
  onOpen,
}: {
  onHome: () => void
  onNew: (kind: Kind) => void
  onOpen: (id: string) => void
}) {
  const library = useLibrary()
  const items = library.data ?? []
  const people = items.filter((x) => x.kind === 'person')
  const places = items.filter((x) => x.kind === 'place')
  return (
    <View wide>
      <div className="lb">
        <nav className="mk-crumb" aria-label="Breadcrumb">
          <button onClick={onHome}>Generate</button>
          <span aria-hidden="true">/</span>
          <b>Library</b>
        </nav>
        <div className="lb-head">
          <div>
            <h1>Library</h1>
            <p>
              Your characters and places. Use them in any video — they look the same every time.
            </p>
          </div>
          <div className="lb-acts">
            <button type="button" className="btn" onClick={() => onNew('place')}>
              <IconPlus size={14} /> New place
            </button>
            <button type="button" className="btn primary" onClick={() => onNew('person')}>
              <IconPlus size={14} /> New character
            </button>
          </div>
        </div>

        <h2 className="lb-sec">
          Characters <small>{people.length}</small>
        </h2>
        <div className="lb-grid">
          <button type="button" className="lb-new" onClick={() => onNew('person')}>
            <i>
              <IconPlus size={18} />
            </i>
            <span>
              New character
              <small>From words or a photo</small>
            </span>
          </button>
          {people.map((x) => (
            <Card key={x.id} item={x} onOpen={() => onOpen(x.id)} />
          ))}
        </div>

        <h2 className="lb-sec">
          Places <small>{places.length}</small>
        </h2>
        <div className="lb-grid">
          <button type="button" className="lb-new place" onClick={() => onNew('place')}>
            <i>
              <IconPlus size={18} />
            </i>
            <span>New place</span>
          </button>
          {places.map((x) => (
            <Card key={x.id} item={x} onOpen={() => onOpen(x.id)} />
          ))}
        </div>
        {library.error ? <p className="mk-err">{messageOf(library.error)}</p> : null}
      </div>
    </View>
  )
}

function Card({ item, onOpen }: { item: LibraryItemOut; onOpen: () => void }) {
  const pic = face(item)
  return (
    <button
      type="button"
      className={`lb-card${item.kind === 'place' ? ' place' : ''}`}
      data-drawing={item.state === 'drawing' || undefined}
      onClick={onOpen}
    >
      {pic ? <img src={pic} alt="" /> : null}
      <span>
        <b>{item.name}</b>
        <small>
          {item.state === 'drawing'
            ? 'Drawing…'
            : item.state === 'failed'
              ? 'Did not finish — open to try again'
              : used(item.uses ?? 0)}
        </small>
      </span>
    </button>
  )
}

// ------------------------------------------------------------------ one item

type Picked = { id: string; url: string }

/**
 * A new character or place (`which` is `person` or `place`), or one already made (its id).
 *
 * New, it is drawn and saved in one press — the price on the button — and the page turns
 * into that item, its pictures arriving as they are drawn. Made, it can be renamed for free,
 * drawn again from new words or a new look, or given the creator's own photo.
 */
/** What one-tap "Use this" fills in, so nobody faces an empty box. */
const EXAMPLE = {
  person: {
    name: 'Grandma Daw Hla',
    description:
      'A kind Burmese grandmother in her seventies, white hair in a neat bun, gold earrings, warm smile, red longyi and a cream blouse',
  },
  place: {
    name: 'The teak house',
    description:
      'An old teak house on stilts in a Mandalay village, wooden steps, a clay water pot by the door, palm trees behind',
  },
} as const

export function LibraryItemPage({
  s,
  which,
  onHome,
  onShelf,
  onMade,
}: {
  s: Studio
  which: string
  onHome: () => void
  onShelf: () => void
  onMade: (id: string) => void
}) {
  const library = useLibrary()
  const item = library.data?.find((x) => x.id === which) ?? null
  const kind: Kind = item ? (item.kind as Kind) : which === 'place' ? 'place' : 'person'
  const fresh = !item
  const create = useCreateLibraryItem()
  const edit = useEditLibraryItem()
  const remove = useDeleteLibraryItem()
  const upload = useUpload()
  const [mode, setMode] = useState<'words' | 'photo'>('words')
  const [name, setName] = useState(item?.name ?? '')
  const [description, setDescription] = useState(item?.description ?? '')
  const [look, setLook] = useState<Look>((item?.look as Look) ?? 'photo')
  const [photo, setPhoto] = useState<Picked | null>(null)
  const [sure, setSure] = useState(false)
  //: Filled from the item once it arrives — it may not have, on the first draw of the page.
  const filled = useRef(false)
  useEffect(() => {
    if (!item || filled.current) return
    filled.current = true
    setName(item.name)
    setDescription(item.description)
    setLook(item.look as Look)
  }, [item])
  const price = useLibraryPrice(kind, mode === 'photo')
  const busy = create.isPending || edit.isPending
  const error = create.error ?? edit.error
  const short = shortfallOf(error)

  if (!fresh && library.isLoading) return <View mid>Loading…</View>
  if (!fresh && !item) return <View mid>That one is not in your library.</View>

  const changed =
    item && (description.trim() !== item.description || look !== item.look || photo !== null)
  //: A name is not needed to start: one is given, and can be changed once they are drawn.
  const named = name.trim() || (kind === 'person' ? 'My character' : 'My place')
  const missing =
    mode === 'photo'
      ? photo
        ? null
        : 'Add a photo'
      : description.trim()
        ? null
        : kind === 'person'
          ? 'Say who they are'
          : 'Say what the place is'

  const go = () => {
    if (fresh) {
      create.mutate(
        {
          kind,
          name: named,
          description: description.trim(),
          look,
          photo_asset_id: mode === 'photo' ? (photo?.id ?? null) : null,
        },
        { onSuccess: (made) => onMade(made.id) },
      )
      return
    }
    edit.mutate({
      id: item!.id,
      body: {
        name: named,
        description: description.trim(),
        look,
        photo_asset_id: mode === 'photo' ? (photo?.id ?? null) : null,
        redraw: mode === 'words',
      },
    })
  }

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

  const noun = kind === 'person' ? 'character' : 'place'
  const cost = price.data ? (price.data.price ? `${price.data.price} credits` : 'Free') : '…'
  const label = fresh
    ? mode === 'photo'
      ? 'Use my photo'
      : 'Draw'
    : mode === 'photo'
      ? 'Use this photo'
      : 'Draw again'

  return (
    <ToolPage
      title={fresh ? `New ${noun}` : item!.name}
      line={
        kind === 'person'
          ? 'Drawn once — face, side and full body — and the same in every video you put them in.'
          : 'Drawn once, and the same in every video you set there.'
      }
      onHome={onHome}
      crumb={{ name: 'Library', onClick: onShelf }}
      steps={
        <>
          <Step n={1} title="Start from" done>
            <Seg
              label="Start from"
              value={mode}
              onChange={setMode}
              options={
                [
                  ['words', 'Words'],
                  ['photo', 'My photo'],
                ] as const
              }
            />
            {mode === 'words' ? (
              <textarea
                className="mk-input mk-text"
                rows={3}
                maxLength={600}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder={
                  kind === 'person'
                    ? 'Describe them — age, face, hair, clothes…'
                    : 'Describe the place — what it is, what it looks like…'
                }
                aria-label={kind === 'person' ? 'Who they are' : 'What the place is'}
              />
            ) : null}
            {mode === 'words' && !description.trim() ? (
              <button
                type="button"
                className="lb-example"
                onClick={() => {
                  setDescription(EXAMPLE[kind].description)
                  if (!name.trim()) setName(EXAMPLE[kind].name)
                }}
              >
                <span>e.g.</span> {EXAMPLE[kind].description}
                <b>Use this</b>
              </button>
            ) : null}
            {mode === 'words' ? null : (
              <label className="mk-drop">
                {photo ? (
                  <img className="lb-photo" src={photo.url} alt="" />
                ) : (
                  <IconPlus size={18} />
                )}
                <span>{upload.isPending ? 'Adding…' : photo ? 'Replace' : 'Add a photo'}</span>
                <small>
                  {kind === 'person'
                    ? 'One person, face clearly seen. Their side and full body are drawn from it.'
                    : 'The place as you want it seen.'}
                </small>
                <input
                  type="file"
                  accept="image/*"
                  hidden
                  onChange={(e) => void addPhoto(e.target.files?.[0])}
                />
              </label>
            )}
          </Step>
          <Step n={2} title="Name" done>
            <input
              className="mk-input"
              value={name}
              maxLength={60}
              onChange={(e) => setName(e.target.value)}
              placeholder={
                kind === 'person'
                  ? 'Optional — e.g. Grandma Daw Hla'
                  : 'Optional — e.g. The teak house'
              }
              aria-label="Name"
            />
          </Step>
          {mode === 'words' ? (
            <Step n={3} title="Drawn as" done>
              <Seg label="Drawn as" value={look} onChange={setLook} options={LOOKS} />
            </Step>
          ) : null}
          {!fresh ? (
            <li className="lb-danger">
              {sure ? (
                <>
                  <span>Take it out of the library? Videos made with it keep their pictures.</span>
                  <button type="button" className="btn sm" onClick={() => setSure(false)}>
                    Keep it
                  </button>
                  <button
                    type="button"
                    className="btn sm"
                    onClick={() => remove.mutate(item!.id, { onSuccess: onShelf })}
                  >
                    Delete
                  </button>
                </>
              ) : (
                <button type="button" className="mk-link" onClick={() => setSure(true)}>
                  Delete from the library
                </button>
              )}
            </li>
          ) : null}
        </>
      }
      foot={
        !fresh && !changed ? (
          <>
            <span className="mk-cost">
              <b>Saved</b>
              <small>
                {name.trim() !== item!.name
                  ? 'Renaming is free.'
                  : 'Change the words, the look or the photo to draw again.'}
              </small>
            </span>
            <span className="mk-acts">
              {name.trim() !== item!.name ? (
                <button
                  className="btn"
                  disabled={!name.trim() || edit.isPending}
                  onClick={() => edit.mutate({ id: item!.id, body: { name: name.trim() } })}
                >
                  Rename
                </button>
              ) : null}
              <button className="btn primary" onClick={onShelf}>
                Done
              </button>
            </span>
          </>
        ) : (
          <Foot
            s={s}
            price={cost}
            note={
              fresh
                ? 'Saved to your library as soon as it is drawn.'
                : 'Its pictures are drawn again; videos already made keep theirs.'
            }
            missing={missing}
            short={short}
            error={error}
            busy={busy}
            label={label}
            busyLabel="Starting…"
            onGo={go}
          />
        )
      }
      example={<Views kind={kind} item={item} photo={mode === 'photo' ? photo : null} />}
    />
  )
}

/** The item's pictures, large: drawn, being drawn, or where they will be. */
function Views({
  kind,
  item,
  photo,
}: {
  kind: Kind
  item: LibraryItemOut | null
  photo: Picked | null
}) {
  const names = VIEW_NAMES[kind]
  return (
    <div className={`lb-views ${kind}`}>
      {names.map((label, i) => {
        const id = item?.views[i]
        const url = id ? assetUrl(id) : i === 0 && photo ? photo.url : null
        const drawing = item?.state === 'drawing' && !id
        return (
          <div key={label} className="lb-view" data-drawing={drawing || undefined}>
            {url ? <img src={url} alt="" /> : null}
            <em>{label}</em>
            {!url ? <span>{drawing ? 'Drawing…' : 'Drawn here'}</span> : null}
          </div>
        )
      })}
    </div>
  )
}
