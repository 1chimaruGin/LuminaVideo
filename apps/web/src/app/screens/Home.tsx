/**
 * The Studio home.
 *
 * Where a returning creator lands. Two questions are answered on it, in the order they are
 * asked: what shall I make, and where was I. So it leads with the six tasks as a row of small
 * cards — one press each, straight into that task's form — and then the recent videos, newest
 * work in progress first. When there is a series to continue, the next episode sits above both,
 * because that is the most likely answer to the first question.
 *
 * It is not a settings page: identity is one summary line, because the identity kit is where
 * it is changed. The one setting that does get room is the creator's own voice, until it is
 * recorded — the brief calls it the strongest retention hook — and once it is done the prompt
 * goes away rather than staying as a "Ready" badge nobody needs.
 *
 * A creator with no videos yet sees Start instead. Start is the first impression the brief
 * asks for, and a dashboard with nothing on it is a worse one.
 */
import type { ProjectOut } from '@lumina/client'

import { useLanguages, useProjects, useSession, useTextStyles } from '../../api/queries'
import { Cover } from '../Cover'
import { GENERATE_PAUSED, RECIPES } from '../data'
import type { Studio } from '../live'
import { Head, View } from '../Shell'
import { LoadError } from '../Trouble'
import { IconChevron, IconMic, IconPlus, IconSpark } from '../icons'
import { ago } from '../time'
import { LANES, LaneGlyph, Start, startLane } from './Start'
import { plate } from './Projects'
import { VideoTitle } from '../VideoTitle'

const MARKS: Record<string, string> = { lumina: 'Lumina mark', own: 'Your logo', none: 'No mark' }

/** Five, and a sixth tile to start a new one: one row on a desktop. Everything else is in See all. */
const SHOWN = 5

/** When a video was last worked on (`ProjectOut.edited_at`), or made, from a server without it. */
const edited = (p: ProjectOut) => p.edited_at ?? p.created_at

/** The only lane with episodes: a subtitle or clip job has no previous one — see `Brief`. */
const SERIES_LANE = 'explainer'

type Open = (id: string, recipe: string, exported: boolean) => void

export function Home({ s, onOpen, onNew }: { s: Studio; onOpen: Open; onNew: () => void }) {
  const projects = useProjects()
  const languages = useLanguages()
  const styles = useTextStyles()
  const session = useSession()

  if (projects.isSuccess && !projects.data.length) {
    return <Start s={s} onNext={() => s.go('recipe')} />
  }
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
  //: While the list loads, its shape rather than its absence. Drawing the dashboard empty
  //: and then swapping it for Start — or filling it — was a jump on every first visit.
  if (projects.isLoading) {
    return (
      <View wide>
        <div className="st-home" aria-busy="true" aria-label="Loading your videos">
          <div className="st-greet">
            <div className="skel skel-title" />
            <div className="skel skel-line" />
          </div>
          <div className="st-home-lanes">
            {LANES.map((l) => (
              <div key={l.id} className="skel st-skel-lane" />
            ))}
          </div>
          <div className="st-shelf-row">
            {[0, 1, 2, 3, 4].map((i) => (
              <div key={i} className="skel st-skel-vid" />
            ))}
          </div>
        </div>
      </View>
    )
  }

  const made = [...(projects.data ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at))
  //: The last worked on first, not the last started: a creator comes back to the video they
  //: were editing yesterday, which is rarely the one they made most recently.
  const all = [...made].sort((a, b) => edited(b).localeCompare(edited(a)))
  const isDone = (p: ProjectOut) => Boolean(p.exported?.length)
  // The way back in goes first: the video last worked on that is still in progress, then the rest.
  const current = all.find((p) => p.current_plan_id && !isDone(p))
  const shown = (current ? [current, ...all.filter((p) => p !== current)] : all).slice(0, SHOWN)

  //: The newest episode, by when it was made: what the next one follows on from.
  const last = made.find((p) => p.recipe === SERIES_LANE)
  const nextEpisode = () => {
    if (!last) return
    s.setProjectId(null)
    s.setRecipe(SERIES_LANE)
    s.setFollowOn(last.title)
    s.go('recipe')
  }

  const style = styles.data?.find((c) => c.id === s.captionStyle)?.name ?? s.captionStyle
  const language = languages.data?.find((l) => l.code === s.language)?.name ?? s.language
  //: A card names its language as a person would — "Burmese", not "MY" — as Your videos does.
  const languageName = (code: string) =>
    languages.data?.find((l) => l.code === code)?.english ?? code.toUpperCase()
  const identity = [
    s.voiceReady ? 'Your voice' : null,
    `${style} captions`,
    MARKS[s.watermark] ?? s.watermark,
    language,
  ]
    .filter(Boolean)
    .join(' · ')
  //: Their first name when they gave one, then the channel's; never the email address.
  const who = session.data?.display_name?.trim().split(/\s+/)[0] || s.channel?.name?.trim() || ''

  return (
    <View wide>
      <div className="st-home">
        <div className="st-greet">
          <h1 className="big">{who ? `${greeting()}, ${who}` : greeting()}</h1>
          <p className="lede">Start something new, or pick up where you left off.</p>
        </div>

        {/* No episode number: counting every generated video as one guesses at a series the
            creator may not have. What it follows is the part that is certain. */}
        {last ? (
          <section className="card lit st-next" aria-label="Next episode">
            <span className="st-next-icon">
              <IconSpark size={18} />
            </span>
            <span className="st-next-what">
              <b>Next episode</b>
              <span>Follows “{last.title}”, with the same voice, captions and look.</span>
            </span>
            <button className="btn primary sm" onClick={nextEpisode}>
              Next episode
            </button>
          </section>
        ) : null}

        <section aria-label="Start a video">
          {/* Each card is a task, and pressing it opens that task's form — the same thing
              choosing it on Start does, one screen sooner. */}
          <div className="st-home-lanes">
            {LANES.filter((l) => !(GENERATE_PAUSED && l.id === 'explainer')).map((l) => (
              <button
                key={l.id}
                className="card st-home-lane"
                onClick={() => {
                  //: Generate is its own place now — goals and tools, not one lane's form.
                  if (l.id === 'explainer') {
                    s.go('generate')
                    return
                  }
                  startLane(s, l.id)
                  s.go('recipe')
                }}
              >
                <LaneGlyph id={l.id} />
                <span className="st-home-lane-what">
                  <b>
                    {l.name}
                    {l.beta ? <span className="st-beta">Beta</span> : null}
                  </b>
                  <small>{l.short}</small>
                </span>
              </button>
            ))}
            {/* Not a task — it makes the videos the tasks start from — but it is where a long
                video starts, so it sits with them; past splits are listed on its own page. */}
            <button className="card st-home-lane" onClick={() => s.go('split')}>
              <LaneGlyph id="split" />
              <span className="st-home-lane-what">
                <b>Split</b>
                <small>A long video, in episodes</small>
              </span>
            </button>
          </div>
        </section>

        <section className="st-section" aria-label="Recent videos">
          {/* A quiet word, as the design draws it: the count and the shelves are on Your videos. */}
          <div className="st-section-head">
            <h2>Recent</h2>
            <button className="st-see-all" onClick={() => s.go('projects')}>
              See all
            </button>
          </div>
          <div className="st-shelf-row">
            {shown.map((p) => (
              <Card
                key={p.id}
                project={p}
                language={languageName}
                onOpen={() => onOpen(p.id, p.recipe, isDone(p))}
              />
            ))}
            <button className="st-vid-new" onClick={onNew}>
              <IconPlus size={20} />
              <span>New video</span>
            </button>
          </div>
        </section>

        {s.voiceReady ? null : (
          <section className="card st-voice" aria-label="Your voice">
            <span className="st-voice-icon">
              <IconMic size={17} />
            </span>
            <span className="st-voice-what">
              <b>Narrate in your own voice</b>
              <span>Read one short passage, once. Only you can use the voice it makes.</span>
            </span>
            <button className="btn sm" onClick={() => s.go('voice')}>
              Record my voice
            </button>
          </section>
        )}

        <section className="home-identity st-identity">
          <button className="card rowline" onClick={() => s.go('identity')}>
            <span>Identity kit</span>
            <span className="muted">
              <span className="home-identity-what">{identity}</span>
              <IconChevron size={16} />
            </span>
          </button>
        </section>
      </div>
    </View>
  )
}

/** The part of the day, as a person would say hello in it. */
function greeting(): string {
  const hour = new Date().getHours()
  return hour < 5
    ? 'Good evening'
    : hour < 12
      ? 'Good morning'
      : hour < 18
        ? 'Good afternoon'
        : 'Good evening'
}

/**
 * One video, as its own picture — see `Cover`.
 *
 * On the project's plate, the same colour it has in Your videos, which shows through only
 * while the picture loads or when there is none to show. The name sits under the picture
 * rather than over it, so a busy frame never has to be read through.
 */
function Card({
  project: p,
  language,
  onOpen,
}: {
  project: ProjectOut
  language: (code: string) => string
  onOpen: () => void
}) {
  const lane =
    LANES.find((l) => l.id === p.recipe)?.name ??
    RECIPES.find((r) => r.id === p.recipe)?.name ??
    p.recipe

  return (
    // A div holding buttons, as on Your videos: the name renames in place, and a button
    // cannot hold another.
    <div className="st-vid card-project">
      <span className="st-still" style={{ backgroundImage: plate(p.id) }}>
        <Cover project={p} />
        {/* The video still being worked on already leads the row; its place says "pick up
            here", so its badge says what it is, as every other card's does. */}
        {p.exported?.length ? (
          <span className="st-state" data-tone="good">
            Exported
          </span>
        ) : (
          <span className="st-state" data-tone={p.current_plan_id ? 'gold' : undefined}>
            {p.current_plan_id ? 'In progress' : 'Draft'}
          </span>
        )}
      </span>
      {/* The lane and language as Your videos shows them, so a card reads the same on both
          screens, and when it was last worked on — what the shelf is ordered by. */}
      <span className="st-vid-what">
        <VideoTitle project={p} />
        <small>
          {lane} · {language(p.language)} · {ago(edited(p))}
        </small>
      </span>
      <button className="card-open" onClick={onOpen} aria-label={`Open ${p.title}`} />
    </div>
  )
}
