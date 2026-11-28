/**
 * Series kits: each of the creator's series, as the Library sees it (`research/ui/library/`).
 *
 * A rail lists Everything, every series and the ready-made ones (`Ready`); a series opens as its kit: who is in it, standing
 * together over its latest episode, how it is told (its pictures, voice, language and line
 * under it), the music its episodes were scored with, and the episodes themselves. Nothing here
 * is new data: a kit is only what the series already is and what its episodes already used.
 */
import { useMemo, useState } from 'react'

import type { EpisodeOut, FormatOut, LibraryItemOut, ShowOut } from '@lumina/client'

import { assetUrl } from '../../api/client'
import { messageOf } from '../../api/errors'
import { useEditShow } from '../../api/queries'
import type { Studio } from '../../app/live'
import { openAt } from '../../app/steps'
import { ago } from '../../app/time'
import { Still } from '../../ui/Still'
import { PILOT } from '../series/pilots'
import { stateLine } from '../series/state'
import { ToldFields, useTold, type ToldState } from '../series/told'
import { nameOfLook, whoName, whoOf, WHO } from '../series/who'
import { Play, Wave } from '../voice/audio'
import { Grid, Invite, Shelf } from './parts'
import { ReadyRailItem } from './Ready'
import '../make/make.css'
import '../series/series.css'

/** Someone in a series: its "you" or one of its roles, with the picture they are drawn from. */
export type Member = { key: string; name: string; pic: string | null; item: LibraryItemOut | null }

/** Who is in a series, each once: its roles with their pictures, or who "you" are. */
export function castOf(show: ShowOut, items: LibraryItemOut[]): Member[] {
  const byId = (id: unknown) => items.find((x) => x.id === id) ?? null
  const view = (x: LibraryItemOut | null) => {
    const v = x?.views.find(Boolean)
    return v ? assetUrl(v) : null
  }
  const out: Member[] = []
  for (const r of (show.roles ?? []) as {
    id?: string
    title?: string
    sheet?: string
    ref?: string
    library_item_id?: string
  }[]) {
    const item = byId(r.library_item_id)
    const pic = r.sheet ? assetUrl(r.sheet) : r.ref ? assetUrl(r.ref) : view(item)
    if (!pic && !item) continue
    out.push({ key: `role:${r.id}`, name: item?.name ?? r.title ?? 'Cast', pic, item })
  }
  //: A series made like a sample is its roles; any other has a "you".
  if (!out.length && (show.character as { kind?: string })?.kind !== 'recipe') {
    const who = whoOf(show.character)
    if (who.kind === 'library') {
      const item = byId(who.item)
      if (item) out.push({ key: `item:${item.id}`, name: item.name, pic: view(item), item })
    } else if (who.kind !== 'custom') {
      const w = WHO.find((x) => x.id === who.kind)
      if (w?.pic)
        out.push({ key: `who:${w.id}`, name: w.name, pic: `/series/who/${w.pic}.webp`, item: null })
    }
  }
  const seen = new Set<string>()
  return out.filter((m) => {
    const k = m.item?.id ?? m.key
    if (seen.has(k)) return false
    seen.add(k)
    return true
  })
}

/** The series worked on last: its newest episode's change, or the series' own. */
export function lastUsed(shows: ShowOut[], episodes: EpisodeOut[]): string | null {
  const when = new Map(shows.map((x) => [x.id, x.updated_at]))
  for (const e of episodes) {
    if (!e.show_id || !when.has(e.show_id)) continue
    if (e.updated_at > when.get(e.show_id)!) when.set(e.show_id, e.updated_at)
  }
  let best: string | null = null
  for (const [id, at] of when) if (!best || at > when.get(best)!) best = id
  return best
}

/** A series' episodes, oldest first, so the number each one has is its episode number. */
function episodesOf(show: ShowOut, episodes: EpisodeOut[]): EpisodeOut[] {
  return episodes
    .filter((e) => e.show_id === show.id)
    .sort((a, b) => a.created_at.localeCompare(b.created_at))
}

const pilot = (format: string) => `/series/${PILOT[format] ?? 'survive'}.webp`
const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? '' : 's'}`

/** How a series' pictures are drawn, in a word or two. */
function drawnAs(show: ShowOut): string {
  return nameOfLook(show.look) ?? whoName(show.character)
}

/* -------------------------------------------------------------------- rail */

export function KitRail({
  shows,
  items,
  scope,
  last,
  onScope,
  ready,
  s,
}: {
  shows: ShowOut[]
  items: LibraryItemOut[]
  scope: string
  last: string | null
  onScope: (scope: string) => void
  /** The ready-made series the creator has not started. */
  ready: FormatOut[]
  s: Studio
}) {
  return (
    <nav className="lx-rail" aria-label="Library">
      <button
        type="button"
        className="lx-ri"
        aria-current={scope === 'all'}
        onClick={() => onScope('all')}
      >
        <span className="lx-ri-st">
          <span className="lx-ri-dot">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9">
              <rect x="4" y="4" width="6.5" height="6.5" rx="1.6" />
              <rect x="13.5" y="4" width="6.5" height="6.5" rx="1.6" />
              <rect x="4" y="13.5" width="6.5" height="6.5" rx="1.6" />
              <rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.6" />
            </svg>
          </span>
        </span>
        <span className="lx-ri-t">
          <b>Everything</b>
          <small>All cast, places and sounds</small>
        </span>
      </button>
      {shows.length ? <span className="lx-kick lx-rail-kick">Your series</span> : null}
      {shows.map((x) => {
        const pics = castOf(x, items)
          .map((m) => m.pic)
          .filter((p): p is string => Boolean(p))
          .slice(0, 3)
        return (
          <button
            key={x.id}
            type="button"
            className="lx-ri"
            aria-current={scope === x.id}
            onClick={() => onScope(x.id)}
          >
            <span className="lx-ri-st">
              {(pics.length ? pics : [pilot(x.format)]).map((p) => (
                <img key={p} src={p} alt="" />
              ))}
            </span>
            <span className="lx-ri-t">
              <b>{x.name}</b>
              <small>
                {plural(x.episodes, 'episode')}
                {x.id === last ? ' · last used' : ''}
              </small>
            </span>
          </button>
        )
      })}
      {ready.length ? <span className="lx-kick lx-rail-kick">Ready to start</span> : null}
      {ready.map((f) => (
        <ReadyRailItem
          key={f.id}
          f={f}
          on={scope === `ready:${f.id}`}
          onPick={() => onScope(`ready:${f.id}`)}
        />
      ))}
      <button type="button" className="lx-ri" onClick={() => s.go('series')}>
        <span className="lx-ri-st">
          <span className="lx-ri-dot">
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
            >
              <path d="M12 5v14M5 12h14" />
            </svg>
          </span>
        </span>
        <span className="lx-ri-t">
          <b>New series</b>
          <small>Pick a format in Create</small>
        </span>
      </button>
    </nav>
  )
}

/* --------------------------------------------------------------------- kit */

export function Kit({
  show,
  episodes,
  items,
  formats,
  s,
  onOpen,
}: {
  show: ShowOut
  episodes: EpisodeOut[]
  items: LibraryItemOut[]
  formats: FormatOut[]
  s: Studio
  onOpen: (x: LibraryItemOut) => void
}) {
  const cast = castOf(show, items)
  const eps = useMemo(() => episodesOf(show, episodes), [show, episodes])
  const latest = [...eps].reverse().find((e) => e.video_asset_id)
  const format = formats.find((f) => f.id === show.format)?.name ?? show.format
  const music = eps
    .map((e, i) => ({ e, n: i + 1, asset: (e.files as { music?: string } | undefined)?.music }))
    .filter((m): m is { e: EpisodeOut; n: number; asset: string } => typeof m.asset === 'string')
  const shown = cast.slice(0, 4)
  //: Each said once: a series named after its format is not named again, and how it is told
  //: is the panel under it.
  const kick = format === show.name ? 'Series kit' : `Series kit · ${format}`
  const newest = eps.at(-1)
  //: How many is on the rail beside it: here, only how fresh the series is.
  const meta = newest ? `Newest episode · ${ago(newest.updated_at)}` : 'Ready for episode 1'
  const next = () => openAt(s, 'series', `#/create?new=${show.id}`)
  const open = (e: EpisodeOut) => openAt(s, 'series', `#/create?e=${e.id}`)

  return (
    <>
      <section className="lx-kit" aria-label={show.name}>
        {latest?.video_asset_id ? (
          <Still className="lx-kit-bg" src={assetUrl(latest.video_asset_id)} at={2} />
        ) : (
          <img className="lx-kit-bg" src={pilot(show.format)} alt="" />
        )}
        {shown.length ? (
          <div className="lx-kit-line">
            {shown.map((m) => (
              <button
                key={m.key}
                type="button"
                className="lx-fig"
                disabled={!m.item}
                onClick={() => m.item && onOpen(m.item)}
                aria-label={m.item ? `Open ${m.name}` : m.name}
              >
                <span className="lx-fig-pic">{m.pic ? <img src={m.pic} alt="" /> : null}</span>
                <span className="lx-fig-name">{m.name}</span>
              </button>
            ))}
          </div>
        ) : null}
        <div className="lx-kit-x" data-alone={!shown.length || undefined}>
          <span className="lx-kick">{kick}</span>
          <h2>{show.name}</h2>
          <p>{meta}</p>
          <div className="lx-kit-acts">
            <button type="button" className="ui-go" onClick={next}>
              {show.episodes ? 'Make the next episode' : 'Make episode 1'}
            </button>
            <button
              type="button"
              className="ui-chip"
              onClick={() => openAt(s, 'series', `#/create?edit=${show.id}`)}
            >
              Settings
            </button>
          </div>
        </div>
      </section>

      {cast.length > shown.length ? (
        <Shelf title="Also in the cast" note={`${cast.length - shown.length}`}>
          <Grid>
            {cast.slice(shown.length).map((m) => (
              <button
                key={m.key}
                type="button"
                className="lx-card"
                disabled={!m.item}
                onClick={() => m.item && onOpen(m.item)}
              >
                <span className="lx-fr">
                  {m.pic ? <img src={m.pic} alt="" loading="lazy" /> : null}
                </span>
                <span className="lx-t">
                  <b>{m.name}</b>
                </span>
              </button>
            ))}
          </Grid>
        </Shelf>
      ) : null}

      <Shelf title="How it is told" note="Its next episodes start from this">
        <KitLook key={`${show.id}:${show.updated_at}`} show={show} format={format} />
      </Shelf>

      {music.length ? (
        <Shelf title="Music" note="What its episodes were scored with">
          <div className="vx-tracks lx-tracks">
            {music.map(({ e, n, asset }) => (
              <div key={e.id} className="vx-row vx-track">
                <span className="vx-tile" aria-hidden="true">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeLinecap="round">
                    <path d="M9 18V6l11-2v12" />
                    <circle cx="6" cy="18" r="3" />
                    <circle cx="17" cy="16" r="3" />
                  </svg>
                </span>
                <span className="vx-ht">
                  <b>{e.title || e.topic}</b>
                  <small>
                    Ep. {n} · {ago(e.updated_at)}
                  </small>
                </span>
                <Wave id={`ep-music:${e.id}`} />
                <Play
                  id={`ep-music:${e.id}`}
                  src={assetUrl(asset)}
                  label={`the music of episode ${n}`}
                />
              </div>
            ))}
          </div>
        </Shelf>
      ) : null}

      <Shelf title="Episodes" note={eps.some((e) => e.video_asset_id) ? 'Hover to play' : ''}>
        {eps.length ? (
          <Grid>
            {[...eps].reverse().map((e) => (
              <EpisodeCard
                key={e.id}
                e={e}
                n={eps.indexOf(e) + 1}
                fallback={pilot(show.format)}
                onOpen={() => open(e)}
              />
            ))}
          </Grid>
        ) : (
          <Invite
            title="No episode yet"
            line="Make the first one and it shows here, with everything it used."
          />
        )}
      </Shelf>
    </>
  )
}

/** An episode: its video's still, and on hover the video, silent. Opens its workspace. */
function EpisodeCard({
  e,
  n,
  fallback,
  onOpen,
}: {
  e: EpisodeOut
  n: number
  fallback: string
  onOpen: () => void
}) {
  const [playing, setPlaying] = useState(false)
  const video = e.video_asset_id
  return (
    <button
      type="button"
      className="lx-card"
      onClick={onOpen}
      onPointerEnter={() => setPlaying(Boolean(video))}
      onPointerLeave={() => setPlaying(false)}
    >
      <span className="lx-fr">
        {video ? (
          <Still src={assetUrl(video)} at={2} />
        ) : (
          <img className="lx-dim" src={fallback} alt="" loading="lazy" />
        )}
        {playing && video ? <video src={assetUrl(video)} muted autoPlay loop playsInline /> : null}
        <span className="lx-len">Ep. {n}</span>
      </span>
      <span className="lx-t">
        <b>{e.title || e.topic}</b>
        <small>{e.state === 'ready' ? ago(e.updated_at) : stateLine(e)}</small>
      </span>
    </button>
  )
}

/**
 * How a series is told, changed here for its next episodes: the pictures stay as they are (an
 * episode drawn another way would not match the ones before it); the voice, the language and
 * the line under it can change.
 */
function KitLook({ show, format }: { show: ShowOut; format: string }) {
  const drawn = drawnAs(show)
  const base = useTold({ language: show.language, voice: show.voice, subtitles: show.subtitles })
  const [touched, setTouched] = useState(false)
  const [saved, setSaved] = useState(false)
  const edit = useEditShow(show.id)
  const touch =
    <T,>(f: (x: T) => void) =>
    (x: T) => {
      setTouched(true)
      setSaved(false)
      f(x)
    }
  const t: ToldState = {
    ...base,
    setLanguage: touch(base.setLanguage),
    setVoice: touch(base.setVoice),
    setSubtitles: touch(base.setSubtitles),
  }
  const save = () => {
    const { language, voice, subtitles } = t.told
    edit.mutate(
      { language, voice: voice ?? '', subtitles, no_subtitles: !subtitles },
      {
        onSuccess: () => {
          setTouched(false)
          setSaved(true)
        },
      },
    )
  }
  return (
    <div className="lx-told">
      <div className="lx-told-row">
        <span className="tk-l">Pictures</span>
        <span className="lx-told-v">
          {/* A format's own look shares its name: not said a second time. */}
          <b>{drawn === show.name || drawn === format ? 'The format’s own look' : drawn}</b>
          <small>Kept the same in every episode, so they match.</small>
        </span>
      </div>
      <ToldFields t={t} />
      <div className="lx-told-foot">
        {edit.error ? (
          <span className="lx-problem" role="alert">
            {messageOf(edit.error)}
          </span>
        ) : (
          <small>
            {saved
              ? 'Saved. The next episode starts from this.'
              : 'Episodes already made keep how they were told.'}
          </small>
        )}
        {touched ? (
          <button type="button" className="ui-go" disabled={edit.isPending} onClick={save}>
            {edit.isPending ? 'Saving…' : 'Save'}
          </button>
        ) : null}
      </div>
    </div>
  )
}

/** A series found by the search: its latest episode, or who is in it. Opens its kit. */
export function KitCard({
  show,
  items,
  onOpen,
}: {
  show: ShowOut
  items: LibraryItemOut[]
  onOpen: () => void
}) {
  const pic = castOf(show, items).find((m) => m.pic)?.pic
  return (
    <button type="button" className="lx-card" onClick={onOpen}>
      <span className="lx-fr">
        {show.latest_video_asset_id ? (
          <Still src={assetUrl(show.latest_video_asset_id)} at={2} />
        ) : (
          <img src={pic ?? pilot(show.format)} alt="" loading="lazy" />
        )}
      </span>
      <span className="lx-t">
        <b>{show.name}</b>
        <small>Series · {plural(show.episodes, 'episode')}</small>
      </span>
    </button>
  )
}
