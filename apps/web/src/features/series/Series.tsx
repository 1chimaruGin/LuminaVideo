/**
 * Series (`research/ui/app` #series, #setup, #episode): shows a faceless channel makes episode
 * after episode.
 *
 * The creator's shows first — each set up once, with its format, who "you" is, its look, voice
 * and languages — then their episodes, then the formats, each shown by the pilot made for it.
 * A show is set up on its own page (`Setup`); a new episode is given only its topic
 * (`NewEpisode`); an episode is then made in its workspace (`Episode`), in checked steps.
 *
 * Anything already made — a pilot, a sample, one of the creator's episodes — can be the start of
 * another: "Make one like this" copies everything but the topic.
 *
 * Where it is lives in the address, so a reload or the back button returns there:
 *   #/create                                 the six cards (`Create`); `#/series` too
 *   #/create?setup=<format>[&who=…][&like=…] a show set up (from a look, or like an episode)
 *   #/create?edit=<show>                     a show changed
 *   #/create?new=<show>|own[&like=<episode>][&format=<format>] a new episode, in a show or on its own
 *   #/create?e=<episode>                     an episode's workspace
 *   #/create?clip=<project>                  a talking avatar's clip (`Clip`)
 *   #/create?story=new[&kind=<genre>][&look=<look>][&topic=…] a Story (`StoryNew`)
 *   #/create?explainer=new[&ex=<example>][&topic=…] an Explainer, made like a Home example (`ExplainerNew`)
 *   #/create?ads=new                         an ad from a product photo (`AdsNew`)
 */
import { useEffect, useRef, useState } from 'react'

import type { EpisodeOut, FormatOut, ShowOut } from '@lumina/client'

import { assetUrl } from '../../api/client'
import { useEpisodes, useSeriesFormats, useShows, WORKING } from '../../api/queries'
import type { Studio } from '../../app/live'
import { ago } from '../../app/time'
import { Skeleton } from '../../ui/Img'
import { Still } from '../../ui/Still'
import { IconBack, IconClose } from '../../ui/icons'
import { Create, madeAs } from './Create'
import { PlayerProvider } from '../voice/audio'
import { Episode } from './Episode'
import { Clip } from './Clip'
import { LikeNew } from './LikeNew'
import { NewEpisode } from './NewEpisode'
import { PILOT } from './pilots'
import { Setup } from './Setup'
import { AdsNew } from './AdsNew'
import { ExplainerNew } from './ExplainerNew'
import { StoryNew } from './StoryNew'
import { languageName } from './told'
import { whoName, whoOf, WHO } from './who'
import '../make/make.css'
import '../voice/voice.css'
import './series.css'

/** What an episode is waiting on, in a few words. */
export function stateLine(e: EpisodeOut): string {
  if (e.state === 'waiting') return 'Next in line · Autopilot starts it after the one before'
  if (e.problem && !WORKING.has(e.state)) return 'Stopped · open to try again'
  switch (e.state) {
    case 'researching':
      return 'Looking up the facts…'
    case 'facts':
      return 'Facts ready for your check'
    case 'writing':
      return 'Writing the script…'
    case 'script':
      return 'Script ready for your check'
    case 'making':
      return 'Drawing, voicing, scoring…'
    case 'rendering':
      return 'Putting the video together…'
    case 'ready':
      return 'Ready to watch'
    default:
      return 'Stopped · open to try again'
  }
}

export type Place = Record<string, string>

/** The formats the old Explain shelf offered: not Story, and not The Long Con, which is a
 *  ready-made series on the Explainer page (9 Nov 2026). */
const explained = (f: { id: string; listed?: boolean }) =>
  f.listed !== false && f.id !== 'story' && f.id !== 'long_con'

function readPlace(): Place {
  return Object.fromEntries(new URLSearchParams(window.location.hash.split('?')[1] ?? ''))
}
function writePlace(p: Place) {
  const base = window.location.hash.split('?')[0] || '#/create'
  const q = new URLSearchParams(p).toString()
  window.history.pushState(null, '', q ? `${base}?${q}` : base)
}

export function Series({ s }: { s: Studio }) {
  //: Home's start bar with a topic typed: a new episode, the topic filled in. (Its Series task
  //: with nothing typed sends no seed, so it opens the shows, as the Series tab does.)
  const [seed] = useState(() => s.seed)
  const [place, setPlace] = useState<Place>(() => {
    const p = readPlace()
    //: A video dropped on Home: read it as a sample. A topic typed there: a new episode.
    return Object.keys(p).length ? p : seed?.file ? { sample: 'new' } : seed ? { new: 'pick' } : {}
  })
  const { setSeed } = s
  useEffect(() => {
    if (seed) setSeed(null)
  }, [seed, setSeed])
  //: The address changed by a link or the browser's back button: follow it.
  useEffect(() => {
    const follow = () => setPlace(readPlace())
    window.addEventListener('hashchange', follow)
    window.addEventListener('popstate', follow)
    return () => {
      window.removeEventListener('hashchange', follow)
      window.removeEventListener('popstate', follow)
    }
  }, [])
  const go = (p: Place) => {
    setPlace(p)
    writePlace(p)
    window.scrollTo({ top: 0 })
  }
  const home = () => go({})
  const like = (e: EpisodeOut) => {
    //: One made like a sample on its own: its sample again, for a new topic.
    const sample = (e.character as { sample_id?: string } | null)?.sample_id
    if (!e.show_id && e.format === 'recipe' && sample) return go({ sample })
    go(e.show_id ? { new: e.show_id } : { new: 'own', like: e.id })
  }

  let page
  if (place.e) page = <Episode id={place.e} onBack={home} onLike={like} />
  else if (place.sample || place.recipe)
    //: Make one like this, on one page (design A, 9 Nov 2026): the video sent and read, its
    //: recipe beside what yours will be. An old link to a sample's recipe opens it too.
    page = (
      <LikeNew
        sample={place.recipe ?? (place.sample === 'new' ? null : place.sample!)}
        file={place.sample === 'new' ? (seed?.file ?? null) : null}
        onBack={home}
        onSent={(id) => go({ sample: id })}
        onOpen={(id) => go({ e: id })}
      />
    )
  else if (place.setup || place.edit)
    page = (
      <Setup
        s={s}
        format={place.setup ?? 'survive'}
        edit={place.edit ?? null}
        like={place.like ?? null}
        who={place.who ?? null}
        onBack={home}
        onCreated={(show) => go(place.edit ? {} : { new: show.id })}
      />
    )
  else if (place.new)
    page = (
      <NewEpisode
        //: "pick": none named (from Home) — the newest show, or on its own.
        show={place.new === 'pick' ? null : place.new}
        like={place.like ?? null}
        format={place.format ?? null}
        topic={place.topic ?? seed?.text ?? ''}
        onBack={home}
        onOpen={(id) => go({ e: id })}
        onEditShow={(id) => go({ edit: id })}
      />
    )
  else if (place.story && place.kind !== 'long_con')
    page = (
      <StoryNew
        onBack={home}
        onOpen={(id) => go({ e: id })}
        kind={place.kind}
        topic={place.topic}
        look={place.look}
      />
    )
  else if (place.ads) page = <AdsNew onBack={home} onOpen={(id) => go({ e: id })} />
  else if (place.clip) page = <Clip id={place.clip} onBack={home} />
  //: An old link to The Long Con under Story opens it under Explainer, where it is now.
  else if (place.explainer || place.explain || (place.story && place.kind === 'long_con'))
    //: One Explainer page now (9 Nov 2026): the old shelf of formats opens it too.
    page = (
      <ExplainerNew
        onBack={home}
        onOpen={(id) => go({ e: id })}
        go={go}
        ready={place.ready ?? (place.kind === 'long_con' ? 'long_con' : undefined)}
        angle={place.angle}
        topic={place.topic ?? ''}
        example={place.ex}
      />
    )
  else if (place.mine) page = <Shelf part="mine" go={go} onLike={like} onBack={home} />
  else page = <Create go={go} />
  return <PlayerProvider>{page}</PlayerProvider>
}

/**
 * Explain (the formats, each shown by its pilot, to make one video or start a series), or the
 * creator's own series and videos, all of them — the two pages behind Create's cards.
 */
function Shelf({
  part,
  go,
  onLike,
  onBack,
}: {
  part: 'explain' | 'mine'
  go: (p: Place) => void
  onLike: (e: EpisodeOut) => void
  onBack: () => void
}) {
  const formats = useSeriesFormats()
  const shows = useShows()
  const episodes = useEpisodes()
  const [watching, setWatching] = useState<FormatOut | null>(null)
  const [only, setOnly] = useState<string | null>(null)
  const mine = episodes.data ?? []
  const named = new Map((shows.data ?? []).map((x) => [x.id, x.name]))
  const listed = only ? mine.filter((e) => (e.show_id ?? 'own') === only) : mine
  const ready = formats.data?.find((f) => f.ready)
  const start = () => go({ setup: ready?.id ?? 'survive' })

  return (
    <div className="sr">
      <button type="button" className="sr-back" onClick={onBack}>
        <IconBack />
        Create
      </button>
      <div className="sr-head">
        <span className="sr-eyebrow">{part === 'explain' ? 'Explainer' : 'Yours'}</span>
        {part === 'explain' ? (
          <>
            <h1>Facts and history, told simply.</h1>
            <p>
              Pick a format and give it a topic. Lumina checks the facts first, and you read the
              script before anything is made. Make one video, or a series that keeps its look and
              voice every episode.
            </p>
          </>
        ) : (
          <>
            <h1>Your series and videos.</h1>
            <p>A series keeps its cast, voice and look the same in every episode.</p>
          </>
        )}
      </div>

      {part === 'mine' ? (
        <section className="sr-sec" aria-label="Your series">
          <div className="sr-sub">
            <h2>Your series</h2>
            <span>{shows.data?.length || ''}</span>
          </div>
          <div className="sr-mine">
            {shows.isLoading ? <Skeleton className="sr-show sr-skel" /> : null}
            {(shows.data ?? []).map((x) => (
              <ShowCard
                key={x.id}
                x={x}
                format={formats.data?.find((f) => f.id === x.format)}
                listed={only === x.id}
                onNew={() => go({ new: x.id })}
                onList={() => setOnly(only === x.id ? null : x.id)}
                onEdit={() => go({ edit: x.id })}
              />
            ))}
            <button type="button" className="sr-newtile" onClick={start}>
              <span className="sr-plus" aria-hidden="true">
                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                >
                  <path d="M12 5v14M5 12h14" />
                </svg>
              </span>
              <b>Start a new series</b>
              <small>
                Name your show, pick who &ldquo;you&rdquo; are and its voice. Every episode after
                keeps them.
              </small>
            </button>
          </div>
          <button type="button" className="lk-band" onClick={() => go({ sample: 'new' })}>
            <span className="lk-bt">
              <span className="sr-eyebrow">New</span>
              <b>Have a video you love? Make your own series like it.</b>
              <small>
                Upload it. Lumina writes down how it’s made, then makes episodes that way, with your
                topic and your characters.
              </small>
              <span className="ui-go">Upload a video</span>
            </span>
            <span className="lk-bpics" aria-hidden="true">
              <img src="/series/looks/water.jpg" alt="" />
              <i>→</i>
              <img src="/series/looks/clay.jpg" alt="" />
            </span>
          </button>
        </section>
      ) : null}

      {part === 'mine' && mine.length ? (
        <section className="sr-sec" aria-label="Your episodes">
          <div className="sr-sub">
            <h2>
              {only ? `Episodes of ${named.get(only) ?? 'your explainers'}` : 'Your episodes'}
            </h2>
            <span>{listed.length}</span>
            {only ? (
              <button type="button" className="sr-linkish" onClick={() => setOnly(null)}>
                Show all
              </button>
            ) : null}
          </div>
          <div className="sr-rows">
            {listed.map((e) => (
              <div key={e.id} className="sr-row">
                <button type="button" className="sr-row-open" onClick={() => go({ e: e.id })}>
                  <span className="sr-th">
                    {e.video_asset_id ? (
                      <Still src={assetUrl(e.video_asset_id)} at={2} />
                    ) : (
                      <img src={`/series/${PILOT[e.format] ?? 'survive'}.webp`} alt="" />
                    )}
                  </span>
                  <span className="sr-t">
                    <b>{e.title || e.topic}</b>
                    <small>
                      {WORKING.has(e.state) ? <i className="sr-dot" aria-hidden="true" /> : null}
                      {stateLine(e)} · {ago(e.updated_at)}
                    </small>
                    {/* Named as on Create: "Story · Comedy", "Explainer · Origins", a series. */}
                    <small className="sr-in">
                      {madeAs(e, e.show_id ? (named.get(e.show_id) ?? 'A series') : undefined)}
                    </small>
                  </span>
                </button>
                <button
                  type="button"
                  className="ui-chip sr-like"
                  title="A new episode with everything the same but the topic"
                  onClick={() => onLike(e)}
                >
                  Make one like this
                </button>
              </div>
            ))}
          </div>
        </section>
      ) : null}

      {part === 'explain' ? (
        <section className="sr-sec" aria-label="Formats">
          <div className="sr-sub">
            <h2>Formats</h2>
            <span>{(formats.data ?? []).filter(explained).length || ''}</span>
          </div>
          <div className="sr-grid">
            {formats.isLoading
              ? [0, 1, 2, 3].map((i) => <Skeleton key={i} className="sr-skel" />)
              : (formats.data ?? [])
                  .filter(explained)
                  .map((f) => (
                    <Format
                      key={f.id}
                      f={f}
                      onStart={() => go({ setup: f.id })}
                      onOne={() => go({ new: 'own', format: f.id })}
                      onWatch={() => setWatching(f)}
                    />
                  ))}
          </div>
          <p className="sr-note">
            Every pilot here was made with Lumina. More formats arrive as each one is ready.
          </p>
        </section>
      ) : null}

      {watching ? (
        <Pilot
          f={watching}
          onClose={() => setWatching(null)}
          onLike={watching.ready ? () => go({ setup: watching.id }) : undefined}
        />
      ) : null}
    </div>
  )
}

/** A show: who "you" are in it, its latest episode, and a new one. */
function ShowCard({
  x,
  format,
  listed,
  onNew,
  onList,
  onEdit,
}: {
  x: ShowOut
  format?: FormatOut
  listed: boolean
  onNew: () => void
  onList: () => void
  onEdit: () => void
}) {
  const who = whoOf(x.character)
  const pic = WHO.find((w) => w.id === who.kind)?.pic
  const sheet = (x.roles ?? []).map((r) => (r as { sheet?: string }).sheet).find(Boolean)
  return (
    <article className="sr-show">
      <span className="sr-show-pic" aria-hidden="true">
        {x.latest_video_asset_id ? (
          <Still src={assetUrl(x.latest_video_asset_id)} at={2} />
        ) : sheet ? (
          <img src={assetUrl(sheet)} alt="" />
        ) : (
          <img
            src={pic ? `/series/who/${pic}.webp` : `/series/${PILOT[x.format] ?? 'survive'}.webp`}
            alt=""
          />
        )}
      </span>
      <div className="sr-show-body">
        <span className="sr-eyebrow">Your series</span>
        <h3>{x.name}</h3>
        <div className="sr-meta">
          <span>{format?.name ?? x.format}</span>
          {/* A series made like a sample has no look of its own to name: said once, not twice. */}
          {whoName(x.character) !== (format?.name ?? x.format) ? (
            <span>{whoName(x.character)}</span>
          ) : null}
          <span>
            {languageName(x.language)}
            {x.subtitles ? ` + ${languageName(x.subtitles)}` : ''}
          </span>
          <span>
            {x.episodes} episode{x.episodes === 1 ? '' : 's'}
          </span>
        </div>
        {x.latest ? (
          <div className="sr-next">
            <small>Latest · Ep. {x.episodes}</small>
            <b>{x.latest}</b>
          </div>
        ) : (
          <div className="sr-next">
            <small>Ready for</small>
            <b>Episode 1</b>
          </div>
        )}
        <div className="sr-acts">
          <button type="button" className="ui-go" onClick={onNew}>
            {x.episodes ? `New episode` : 'Make episode 1'}
          </button>
          {x.episodes ? (
            <button type="button" className="ui-chip" aria-pressed={listed} onClick={onList}>
              Its episodes
            </button>
          ) : null}
          <button type="button" className="ui-chip" onClick={onEdit}>
            Settings
          </button>
        </div>
      </div>
    </article>
  )
}

/** A format, shown by its pilot playing silently while it is on screen. */
function Format({
  f,
  onStart,
  onOne,
  onWatch,
}: {
  f: FormatOut
  onStart: () => void
  onOne: () => void
  onWatch: () => void
}) {
  const video = useRef<HTMLVideoElement>(null)
  //: A format without its pilot yet ("Your own story") shows a still of its look.
  const pilot = PILOT[f.id]
  useEffect(() => {
    const v = video.current
    if (!v) return
    const seen = new IntersectionObserver(([e]) => {
      if (e?.isIntersecting) void v.play().catch(() => {})
      else v.pause()
    })
    seen.observe(v)
    return () => seen.disconnect()
  }, [])
  return (
    <article className="sr-card" data-ready={f.ready || undefined}>
      {!pilot ? (
        <div className="sr-pic">
          <img src="/series/who/cozy.webp" alt="" />
          <span className="sr-badge">New</span>
        </div>
      ) : (
        <button
          type="button"
          className="sr-pic"
          onClick={onWatch}
          aria-label={`Watch the ${f.name} pilot`}
        >
          <video
            ref={video}
            src={`/series/${pilot}.mp4?v=2`}
            poster={`/series/${pilot}.webp`}
            muted
            loop
            playsInline
            preload="metadata"
            aria-hidden="true"
          />
          <span className="sr-badge">{f.ready ? 'Made with Lumina' : 'Pilot'}</span>
          <span className="sr-watch" aria-hidden="true">
            <svg viewBox="0 0 24 24" fill="currentColor">
              <path d="M8 5.5v13l11-6.5z" />
            </svg>
          </span>
        </button>
      )}
      <div className="sr-ct">
        <b>{f.name}</b>
        <small>{f.line}</small>
        <span className="sr-look">{f.look}</span>
      </div>
      <div className="sr-acts">
        {f.ready ? (
          <>
            <button type="button" className="ui-go" onClick={onStart}>
              Start a series
            </button>
            <button type="button" className="ui-chip" onClick={onOne}>
              One episode
            </button>
          </>
        ) : (
          <span className="ui-soon">Soon</span>
        )}
      </div>
    </article>
  )
}

/** The pilot with its sound, over the page — and, for a format that is open, its start. */
function Pilot({ f, onClose, onLike }: { f: FormatOut; onClose: () => void; onLike?: () => void }) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose])
  return (
    <div className="sr-lb" role="dialog" aria-label={`${f.name} pilot`} onClick={onClose}>
      <div className="sr-lb-box" onClick={(e) => e.stopPropagation()}>
        <video src={`/series/${PILOT[f.id] ?? 'survive'}.mp4?v=2`} controls autoPlay playsInline />
        <div className="sr-lb-t">
          <b>{f.name}</b>
          <small>{f.look}</small>
          {onLike ? (
            <button type="button" className="ui-go" onClick={onLike}>
              Make one like this
            </button>
          ) : (
            <span className="ui-soon">Soon</span>
          )}
        </div>
        <button type="button" className="ui-round sr-lb-x" aria-label="Close" onClick={onClose}>
          <IconClose />
        </button>
      </div>
    </div>
  )
}
