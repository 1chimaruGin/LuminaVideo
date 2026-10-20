/**
 * The Studio home.
 *
 * Where a returning creator lands, and it is about the series: the videos are the largest
 * thing on it, and the main action is the next episode. It is deliberately not a grid of
 * tools — `design-brief.md` rules that out — and not a settings page either: identity is one
 * summary line, because the identity kit is where it is changed.
 *
 * The one setting that does get room is the creator's own voice, until it is recorded. The
 * brief calls it the strongest retention hook and asks for real prominence; once it is done
 * the prompt goes away rather than staying as a "Ready" badge nobody needs.
 *
 * A creator with no videos yet sees Start instead. Start is the first impression the brief
 * asks for, and a dashboard with nothing on it is a worse one.
 */
import type { ProjectOut } from '@lumina/client'

import { useLanguages, useProjects, useTextStyles } from '../../api/queries'
import { Cover } from '../Cover'
import { RECIPES } from '../data'
import type { Studio } from '../live'
import { Head, View } from '../Shell'
import { LoadError } from '../Trouble'
import { IconChevron, IconMic, IconPlus, IconSpark } from '../icons'
import { ago } from '../time'
import { plate } from './Projects'
import { Start } from './Start'

const MARKS: Record<string, string> = { lumina: 'Lumina mark', own: 'Your logo', none: 'No mark' }

/** Six: three rows of two on a phone, one row on a desktop. Everything else is in See all. */
const SHOWN = 6

/** The only lane with episodes: a subtitle or clip job has no previous one — see `Brief`. */
const SERIES_LANE = 'explainer'

type Open = (id: string, recipe: string, exported: boolean) => void

export function Home({ s, onOpen, onNew }: { s: Studio; onOpen: Open; onNew: () => void }) {
  const projects = useProjects()
  const languages = useLanguages()
  const styles = useTextStyles()

  if (projects.isSuccess && !projects.data.length) {
    return <Start s={s} onNext={() => s.go('recipe')} />
  }
  //: While the list loads, its shape rather than its absence. Drawing the dashboard empty
  //: and then swapping it for Start — or filling it — was a jump on every first visit.
  //: The list could not be fetched: said as that, not drawn as a dashboard with no videos —
  //: or, worse, as the first-visit Start screen, which tells a creator their work is gone.
  if (projects.isError && !projects.data) {
    return (
      <View wide>
        <Head kicker="Studio" title="Your videos" />
        <LoadError
          error={projects.error}
          onRetry={() => projects.refetch()}
          what="Your videos could not be loaded."
        />
      </View>
    )
  }
  if (projects.isLoading) {
    return (
      <View>
        <div className="skel skel-title" />
        <div className="skel skel-line" />
        <div className="gallery home-gallery" aria-busy="true" aria-label="Loading your videos">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="skel skel-card" />
          ))}
        </div>
      </View>
    )
  }

  const all = [...(projects.data ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at))
  const isDone = (p: ProjectOut) => Boolean(p.exported?.length)
  const published = all.filter(isDone).length
  // The way back in goes first: the newest video still being worked on, then the rest.
  const current = all.find((p) => p.current_plan_id && !isDone(p))
  const shown = (current ? [current, ...all.filter((p) => p !== current)] : all).slice(0, SHOWN)

  const last = all.find((p) => p.recipe === SERIES_LANE)
  const nextEpisode = () => {
    if (!last) return
    s.setProjectId(null)
    s.setRecipe(SERIES_LANE)
    s.setFollowOn(last.title)
    s.go('recipe')
  }

  const channel = s.channel?.name?.trim() || 'Your channel'
  const style = styles.data?.find((c) => c.id === s.captionStyle)?.name ?? s.captionStyle
  const language = languages.data?.find((l) => l.code === s.language)?.name ?? s.language
  const identity = [
    s.voiceReady ? 'Your voice' : null,
    `${style} captions`,
    MARKS[s.watermark] ?? s.watermark,
    language,
  ]
    .filter(Boolean)
    .join(' · ')

  return (
    <View
      wide
      action={
        last ? (
          <>
            {/* No episode number: counting every generated video as one guesses at a series
                the creator may not have. What it follows is the part that is certain. */}
            <div className="why">
              <span>Follows “{last.title}”, with the same voice, captions and look.</span>
            </div>
            <div className="home-actions">
              <button className="btn" onClick={onNew}>
                <IconPlus size={19} />
                New video
              </button>
              <button className="btn primary block" onClick={nextEpisode}>
                <IconSpark size={19} />
                Next episode
              </button>
            </div>
          </>
        ) : (
          <button className="btn primary block" onClick={onNew}>
            <IconPlus size={19} />
            New video
          </button>
        )
      }
    >
      <Head
        kicker="Your channel"
        title={channel}
        lede={
          projects.isSuccess
            ? `${all.length === 1 ? '1 video' : `${all.length} videos`} · ${published} published`
            : 'Looking…'
        }
      />

      {s.voiceReady ? null : (
        <section className="card lit pad home-voice">
          <span className="tile-icon">
            <IconMic size={20} />
          </span>
          <span className="home-voice-what">
            <b>Narrate every video in your own voice</b>
            <span className="muted">
              Read one short passage, once. Only you can use the voice it makes.
            </span>
          </span>
          <button className="btn sm primary" onClick={() => s.go('voice')}>
            Record my voice
          </button>
        </section>
      )}

      <section className="home-section">
        <div className="spread">
          <h2 className="label">Your videos</h2>
          <button className="btn quiet sm" onClick={() => s.go('projects')}>
            See all
            <IconChevron size={16} />
          </button>
        </div>
        <div className="gallery home-gallery">
          {shown.map((p) => (
            <Card
              key={p.id}
              project={p}
              current={p === current}
              onOpen={() => onOpen(p.id, p.recipe, isDone(p))}
            />
          ))}
        </div>
      </section>

      <section className="home-section home-identity">
        <button className="card rowline" onClick={() => s.go('identity')}>
          <span>Identity kit</span>
          <span className="muted">
            <span className="home-identity-what">{identity}</span>
            <IconChevron size={16} />
          </span>
        </button>
      </section>
    </View>
  )
}

/**
 * One video, as its own picture — see `Cover`.
 *
 * On the project's plate, the same colour it has in Your videos, which shows through only
 * while the picture loads or when there is none to show.
 */
function Card({
  project: p,
  current,
  onOpen,
}: {
  project: ProjectOut
  current: boolean
  onOpen: () => void
}) {
  const lane = RECIPES.find((r) => r.id === p.recipe)?.name ?? p.recipe

  return (
    <button
      className="frame card-project home-card"
      style={{ backgroundImage: plate(p.id), aspectRatio: '4 / 5' }}
      onClick={onOpen}
      aria-label={`Open ${p.title}`}
    >
      <Cover project={p} />
      <span style={{ position: 'absolute', top: 10, left: 10 }}>
        {p.exported?.length ? (
          <span className="tag good">Exported</span>
        ) : current ? (
          <span className="tag hot">Pick up here</span>
        ) : (
          <span className="tag">{p.current_plan_id ? 'In progress' : 'Draft'}</span>
        )}
      </span>
      {/* The lane and language as Your videos shows them, so a card reads the same on both
          screens, and when it was made under that. */}
      <span className="veil">
        <span className="line">{p.title}</span>
        <span className="tc">
          {lane} · {p.language.toUpperCase()}
        </span>
        <span className="tc">{ago(p.created_at)}</span>
      </span>
    </button>
  )
}
