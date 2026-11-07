/**
 * Create (`research/ui/create_mock.html`, approved 7 Nov 2026): what kind of video, as six cards with
 * real Lumina pictures, then the creator's latest videos and their series.
 *
 * Story, Explain, Trends, Talking avatar and Make one like this (a video read as a recipe) are made today; the
 * others say "Soon" until they are. Any of them can become a series — the same cast, voice and look
 * every episode — so Series is a choice inside them, not a place of its own.
 */
import type { EpisodeOut } from '@lumina/client'

import { assetUrl } from '../../api/client'
import { useEpisodes, useShows } from '../../api/queries'
import { Still } from '../../ui/Still'
import { PILOT } from './pilots'
import type { Place } from './Series'

type Card = { id: string; name: string; line: string; pic: string; go?: Place }

const CARDS: Card[] = [
  {
    id: 'story',
    name: 'Story',
    line: 'Characters who talk — drama, funny, horror, bedtime, faith',
    pic: '/examples/dog.webp',
    go: { story: 'new' },
  },
  {
    id: 'explain',
    name: 'Explain',
    line: 'Could You Survive? · Origins · One Day As… · The Long Con',
    pic: '/series/longcon.webp',
    go: { explain: '1' },
  },
  {
    id: 'ads',
    name: 'Ads',
    line: 'Your product photo into a shop video',
    pic: '/generate/ad_mohinga.jpg',
  },
  {
    id: 'trends',
    name: 'Trends',
    line: 'One photo into this week’s trend — wings glow-up, pet head-shake, outfit reveal',
    pic: '/trends/wings.webp',
    go: { trends: '1' },
  },
  {
    id: 'avatar',
    name: 'Talking avatar',
    line: 'Your photo speaks your script, in your voice',
    pic: '/generate/presenter.jpg',
    go: { avatar: '1' },
  },
  {
    id: 'like',
    name: 'Make one like this',
    line: 'Drop a video you love — get yours, same recipe',
    pic: '/examples/stone.webp',
    go: { sample: 'new' },
  },
]

/** What a video was made as, in the card's words. */
const MADE_AS: Record<string, string> = {
  survive: 'Could You Survive?',
  origins: 'Origins',
  one_day: 'One Day As…',
  long_con: 'The Long Con',
  story: 'Your story',
  recipe: 'Made like a video',
}

export function Create({ go }: { go: (p: Place) => void }) {
  const episodes = useEpisodes()
  const shows = useShows()
  const mine = episodes.data ?? []
  const named = new Map((shows.data ?? []).map((x) => [x.id, x.name]))
  return (
    <div className="sr cr">
      <div className="sr-head">
        <h1>What do you want to create?</h1>
        <p>
          Pick a kind of video. Any of them can become a series — same cast, voice and look every
          episode.
        </p>
      </div>

      <div className="cr-cards">
        {CARDS.map((c) => (
          <button
            key={c.id}
            type="button"
            className="cr-card"
            aria-disabled={c.go ? undefined : true}
            title={c.go ? undefined : `${c.name} is being built`}
            onClick={() => c.go && go(c.go)}
          >
            <img src={c.pic} alt="" />
            <span>
              {c.go ? null : <em>Soon</em>}
              <b>{c.name}</b>
              <small>{c.line}</small>
            </span>
          </button>
        ))}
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
                where={
                  e.show_id
                    ? (named.get(e.show_id) ?? 'A series')
                    : e.format === 'story'
                      ? 'Your story'
                      : e.format === 'recipe'
                        ? 'Made like a video'
                        : 'Explain'
                }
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
      <small>
        {where}
        {MADE_AS[e.format] && where === 'Explain' ? ` · ${MADE_AS[e.format]}` : ''}
      </small>
    </button>
  )
}
