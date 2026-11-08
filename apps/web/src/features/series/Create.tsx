/**
 * Create (`research/ui/create3`, design 3 "Featured + list", picked 9 Nov 2026): one big panel for
 * the kind of video chosen — what it is, its options, a real example made with Lumina — beside the
 * list of every kind, then the creator's latest videos and their series.
 *
 * Story's panel lists the nine genres; the picture follows the genre picked, and only a genre with
 * a real example shows one ("No example yet" otherwise — never another genre's picture). The Long
 * Con is a ready-made series inside Story, not a genre. On a phone the list becomes a row of tabs
 * above the panel, and every sideways row fades at its edge rather than cutting a chip in half.
 */
import { useState } from 'react'

import type { EpisodeOut } from '@lumina/client'

import { assetUrl } from '../../api/client'
import { useEpisodes, useShows } from '../../api/queries'
import { Still } from '../../ui/Still'
import { PILOT } from './pilots'
import type { Place } from './Series'

/** One choice inside a kind (a genre, a format, a trend), with its example when there is one. */
type Option = {
  id: string
  name: string
  /** A real example's picture, its video and its title; none where nothing has been made yet. */
  pic?: string
  clip?: string
  title?: string
  /** Where this option starts. */
  go: Place
  /** Opens its page at once instead of showing an example: "+ 6 more" ways of telling. */
  jump?: boolean
}

type Kind = {
  id: string
  name: string
  /** The list's line under the name. */
  line: string
  /** The list's picture. */
  thumb: string
  /** The panel's heading and what it says. */
  heading: string
  says: string
  /** What the options are called ("Genre", "Format"). */
  label?: string
  options?: Option[]
  /** The panel's picture when it has no options. */
  pic?: string
  clip?: string
  start: string
  go?: Place
}

/** The Story genres, as `StoryNew` offers them; an example only where one was made with Lumina. */
//: Comedy is the funny story and the joke together (9 Nov 2026), as Story itself offers them.
const GENRES: Option[] = [
  ['comedy', 'Comedy'],
  ['drama', 'Drama'],
  ['love', 'Love'],
  ['horror', 'Horror'],
  ['mystery', 'Mystery'],
  ['lesson', 'Life lesson'],
  ['folk', 'Folk & faith'],
  ['bedtime', 'Bedtime'],
].map(([id, name]) => ({ id: id!, name: name!, go: { story: 'new', kind: id! } }))
Object.assign(GENRES[0]!, {
  pic: '/examples/dog.webp',
  clip: '/examples/dog.mp4',
  title: 'The Dog Shogun',
})

const KINDS: Kind[] = [
  {
    id: 'story',
    name: 'Story',
    line: 'Characters who talk, in your look',
    thumb: '/examples/dog.webp',
    heading: 'Characters who talk',
    says: 'One line of what happens, or your own script. Your characters are drawn once and kept in every picture.',
    label: 'Genre',
    options: GENRES,
    start: 'Start a story',
  },
  {
    id: 'explain',
    name: 'Explainer',
    line: 'Any question, told any way, in any look',
    thumb: '/series/oneday.webp',
    heading: 'A real question, answered',
    says: 'Ask a question, or bring your script or notes. Lumina checks the facts and shows its sources before it writes.',
    label: 'How it’s told',
    options: [
      ...[
        { id: 'survive', name: 'Could you survive?', title: '24 Hours at the South Pole' },
        { id: 'origins', name: 'Origins', title: 'Why Do Jeans Have a Tiny Pocket?' },
        { id: 'one_day', name: 'One day as…', title: 'A Roman Legionary' },
      ].map((f) => ({
        ...f,
        pic: `/series/${PILOT[f.id] ?? 'survive'}.webp`,
        clip: `/series/${PILOT[f.id] ?? 'survive'}.mp4`,
        go: { explainer: 'new', angle: f.id },
      })),
      //: Myth vs fact, Top 5, How-to, A vs B, Simple explainer, Lumina picks: no example yet.
      { id: 'more', name: '+ 6 more', go: { explainer: 'new' }, jump: true },
    ],
    start: 'Start an explainer',
  },
  {
    id: 'trends',
    name: 'Trends',
    line: 'Wings glow-up, or copy any trend',
    thumb: '/trends/wings.webp',
    heading: 'Your photo in this week’s trend',
    says: 'One photo in, five seconds back, ready to post with the trending sound.',
    label: 'Trend',
    options: [
      {
        id: 'wings',
        name: 'Wings glow-up',
        pic: '/trends/wings.webp',
        clip: '/trends/wings.mp4',
        title: 'Wings glow-up',
        go: { trends: '1' },
      },
      { id: 'moves', name: 'Copy a trend', go: { trends: '1' } },
    ],
    start: 'Open Trends',
  },
  {
    id: 'like',
    name: 'Make one like this',
    line: 'Drop a video you love — get yours',
    thumb: '/examples/stone.webp',
    heading: 'Drop a video you love — get yours',
    says: 'Lumina reads how it is made — its look, pace and recipe — and makes yours about your topic.',
    pic: '/examples/stone.webp',
    clip: '/examples/stone.mp4',
    start: 'Drop a video',
    go: { sample: 'new' },
  },
  {
    id: 'ads',
    name: 'Ads',
    line: 'Your product photo into a shop video',
    thumb: '/generate/ad_mohinga.jpg',
    heading: '',
    says: '',
    start: '',
  },
]

/** What a video was made as, in the card's words. */
const MADE_AS: Record<string, string> = {
  survive: 'Could You Survive?',
  origins: 'Origins',
  one_day: 'One Day As…',
  long_con: 'The Long Con',
  recipe: 'Made like a video',
}
const GENRE_NAME: Record<string, string> = {
  ...Object.fromEntries(GENRES.map((g) => [g.id, g.name])),
  funny: 'Comedy',
  joke: 'Comedy',
}

/** Where a video came from, under its title: "Story · Comedy", "Explainer · Origins", a series. */
export function madeAs(e: EpisodeOut, series: string | undefined): string {
  if (series) return series
  if (e.format === 'long_con') return 'Explainer · The Long Con'
  if (e.format === 'story') {
    const kind = (e.character as { story?: { kind?: string } } | null)?.story?.kind
    return kind && GENRE_NAME[kind] ? `Story · ${GENRE_NAME[kind]}` : 'Story'
  }
  if (e.format === 'recipe') return MADE_AS.recipe!
  //: A new Explainer names the way it was told (9 Nov 2026); an older one, its format.
  const told = (e.character as { explainer?: { name?: string } } | null)?.explainer?.name
  const name = told ?? MADE_AS[e.format]
  return name ? `Explainer · ${name}` : 'Explainer'
}

export function Create({ go }: { go: (p: Place) => void }) {
  const episodes = useEpisodes()
  const shows = useShows()
  const mine = episodes.data ?? []
  const named = new Map((shows.data ?? []).map((x) => [x.id, x.name]))
  const [kindId, setKindId] = useState('story')
  //: The option picked in each kind, kept while the creator looks at the others.
  const [picked, setPicked] = useState<Record<string, string>>({})
  const [watching, setWatching] = useState(false)
  const kind = KINDS.find((k) => k.id === kindId) ?? KINDS[0]!
  const option = kind.options?.find((o) => o.id === picked[kind.id]) ?? kind.options?.[0]
  const pic = option ? option.pic : kind.pic
  const clip = option ? option.clip : kind.clip
  const start = option?.go ?? kind.go
  const choose = (id: string) => {
    setKindId(id)
    setWatching(false)
  }
  return (
    <div className="sr cr">
      <div className="sr-head">
        <h1>What do you want to create?</h1>
      </div>

      <div className="cr-split">
        <nav className="cr-kinds" aria-label="Kinds of video">
          {KINDS.map((k) =>
            k.start ? (
              <button
                key={k.id}
                type="button"
                className="cr-kind"
                aria-pressed={k.id === kind.id}
                onClick={() => choose(k.id)}
              >
                <img src={k.thumb} alt="" />
                <span>
                  <b>{k.name}</b>
                  <small>{k.line}</small>
                </span>
                <i aria-hidden="true">›</i>
              </button>
            ) : (
              <span key={k.id} className="cr-kind" aria-disabled="true" title="Being built">
                <img src={k.thumb} alt="" />
                <span>
                  <b>{k.name}</b>
                  <small>{k.line}</small>
                </span>
                <em>Soon</em>
              </span>
            ),
          )}
        </nav>

        <article className="cr-feat" aria-live="polite">
          <div className="cr-feat-pic">
            {watching && clip ? (
              <video src={clip} poster={pic} controls autoPlay playsInline />
            ) : pic ? (
              <>
                <img src={pic} alt="" />
                {clip ? (
                  <button
                    type="button"
                    className="cr-play"
                    aria-label="Watch the example"
                    onClick={() => setWatching(true)}
                  >
                    <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
                      <path d="M4 2.5v9l7.5-4.5z" fill="currentColor" />
                    </svg>
                  </button>
                ) : null}
                {option?.title ? (
                  <span className="cr-cap">
                    Example · <b>{option.title}</b>
                    {kind.id === 'story' ? ` · ${option.name}` : ''}
                  </span>
                ) : null}
              </>
            ) : (
              <div className="cr-none">
                <b>{option?.name ?? kind.name}</b>
                <span>
                  {kind.id === 'trends'
                    ? 'Bring the trend video you want and one photo: your photo does what it does.'
                    : 'No example of this genre yet. Lumina writes it and draws it in the look you pick.'}
                </span>
              </div>
            )}
          </div>
          <div className="cr-feat-text">
            <span className="cr-eye">{kind.name}</span>
            <h2>{kind.heading}</h2>
            <p>{kind.says}</p>
            {kind.options ? (
              <>
                <span className="cr-lab">{kind.label}</span>
                <div className="cr-opts" role="radiogroup" aria-label={kind.label}>
                  {kind.options.map((o) => (
                    <button
                      key={o.id}
                      type="button"
                      className="ui-chip"
                      role="radio"
                      aria-checked={o.id === option?.id}
                      aria-pressed={o.id === option?.id}
                      onClick={() => {
                        if (o.jump) return go(o.go)
                        setPicked({ ...picked, [kind.id]: o.id })
                        setWatching(false)
                      }}
                    >
                      {o.name}
                      {o.pic ? <i aria-label="has an example" /> : null}
                    </button>
                  ))}
                </div>
              </>
            ) : null}
            {kind.id === 'explain' ? (
              <>
                <span className="cr-lab">Ready-made series</span>
                <button
                  type="button"
                  className="cr-con"
                  onClick={() => go({ explainer: 'new', ready: 'long_con' })}
                >
                  <img src="/examples/ep13t.webp" alt="" />
                  <span>
                    <b>The Long Con</b>
                    <small>Crime drama about everyday cons</small>
                  </span>
                  <i aria-hidden="true">›</i>
                </button>
              </>
            ) : null}
            <div className="sr-acts cr-acts">
              <button type="button" className="ui-go" onClick={() => start && go(start)}>
                {kind.start}
              </button>
              {clip && !watching ? (
                <button
                  type="button"
                  className="ui-chip cr-watch"
                  onClick={() => setWatching(true)}
                >
                  Watch example
                </button>
              ) : null}
            </div>
          </div>
        </article>
      </div>

      {mine.length ? (
        <section className="sr-sec" aria-label="Your videos">
          <div className="sr-sub">
            <h2>Your videos</h2>
            <span>{mine.length}</span>
            <button type="button" className="sr-linkish" onClick={() => go({ mine: '1' })}>
              See all
            </button>
          </div>
          <div className="cr-mine">
            {mine.slice(0, 6).map((e) => (
              <Video
                key={e.id}
                e={e}
                where={madeAs(e, e.show_id ? (named.get(e.show_id) ?? 'A series') : undefined)}
                onOpen={() => go({ e: e.id })}
              />
            ))}
          </div>
        </section>
      ) : null}

      {shows.data?.length ? (
        <section className="sr-sec" aria-label="Your series">
          <div className="sr-sub">
            <h2>Your series</h2>
            <span>Same cast, voice and look every episode</span>
          </div>
          <div className="cr-series">
            {shows.data.map((x) => (
              <button key={x.id} type="button" onClick={() => go({ new: x.id })}>
                {x.latest_video_asset_id ? (
                  <Still src={assetUrl(x.latest_video_asset_id)} at={2} className="cr-dot" />
                ) : (
                  <img
                    className="cr-dot"
                    src={`/series/${PILOT[x.format] ?? 'survive'}.webp`}
                    alt=""
                  />
                )}
                {x.name}
                <small>
                  {x.episodes} episode{x.episodes === 1 ? '' : 's'}
                </small>
              </button>
            ))}
          </div>
        </section>
      ) : null}
    </div>
  )
}

function Video({ e, where, onOpen }: { e: EpisodeOut; where: string; onOpen: () => void }) {
  return (
    <button type="button" className="cr-video" onClick={onOpen}>
      {e.video_asset_id ? (
        <Still src={assetUrl(e.video_asset_id)} at={2} className="cr-pic" />
      ) : (
        <img className="cr-pic" src={`/series/${PILOT[e.format] ?? 'survive'}.webp`} alt="" />
      )}
      <b>{e.title || e.topic}</b>
      <small>{where}</small>
    </button>
  )
}
