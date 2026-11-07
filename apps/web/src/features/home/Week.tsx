/**
 * This week, as a calendar's seven columns: each day lists the videos worked on that day —
 * the tasks' videos, Series episodes and Splits — as small cards with their picture, their
 * name and a dot in their task's colour. Three to a day, then "+ more", so a busy day never
 * makes the board taller than the rest of it. Beside it, the one picked (or the one to pick
 * up), with its steps and a way back in.
 *
 * A creator who has made nothing yet gets a starter week: today's column holds a dashed
 * "start here" for the three ways in, and beside it one of our own videos, marked as made
 * with Lumina, over the four steps of a first video.
 *
 * On a phone the columns scroll sideways, opening on today. While the lists load the board is
 * drawn as its own shape, so nothing moves when they arrive.
 */
import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react'

import type { EpisodeOut, ProjectOut, SplitSummaryOut } from '@lumina/client'

import { assetUrl } from '../../api/client'
import { useEpisodes, useLanguages, useProjects, useSplits, WORKING } from '../../api/queries'
import type { Studio } from '../../app/live'
import { openProject, reachedOf } from '../../app/steps'
import { ago } from '../../app/time'
import { Clip, Skeleton } from '../../ui/Img'
import { Still } from '../../ui/Still'
import { IconSeries } from '../../ui/icons'
import { Poster } from '../projects/Poster'
import { progressOf } from '../projects/progress'
import { Thumb } from '../split/Thumb'
import { EXAMPLES } from './Examples'
import { startTask, taskName } from './tasks'
import { byDay, itemsOf, laneOf, mondayOf, needOf, weekLabel, type Item } from './week'

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

/** Cards a day shows before the rest are stacked behind them. */
const SHOWN = 2

/** Finished: nothing left to pick up. */
const finished = (x: Item) =>
  x.kind === 'project'
    ? Boolean(x.project.exported?.length)
    : x.kind === 'episode'
      ? x.episode.state === 'ready'
      : x.split.state === 'done'

export function Week({ s }: { s: Studio }) {
  const projects = useProjects()
  const episodes = useEpisodes()
  const splits = useSplits()
  const [now] = useState(() => new Date())
  //: Loaded once the videos are: a list that fails to load (Series, Split) is left out
  //: rather than holding the board.
  const loaded = projects.data !== undefined && !episodes.isPending && !splits.isPending
  const items = useMemo(
    () => (loaded ? itemsOf(projects.data ?? [], episodes.data ?? [], splits.data ?? []) : null),
    [loaded, projects.data, episodes.data, splits.data],
  )
  const days = useMemo(() => (items ? byDay(items, now) : null), [items, now])
  //: The one to pick up: the last worked on, unfinished first.
  const latest = useMemo(() => {
    const all = [...(items ?? [])].sort((a, b) => b.to.localeCompare(a.to))
    return all.find((x) => !finished(x)) ?? all[0] ?? null
  }, [items])
  const [chosen, setChosen] = useState<string | null>(null)
  const [opened, setOpened] = useState<number | null>(null)
  const picked = items?.find((x) => x.id === chosen) ?? latest

  //: On a phone the columns scroll sideways and would open on Monday: they open on today,
  //: where this week's work — or a new creator's way in — is.
  const scroller = useRef<HTMLDivElement>(null)
  const today = (now.getDay() + 6) % 7
  const shown = items !== null
  useEffect(() => {
    const el = scroller.current
    if (!el || !shown || el.scrollWidth <= el.clientWidth) return
    const at = el.scrollWidth * ((today + 1) / 7) - el.clientWidth
    el.scrollLeft = Math.max(0, at + el.clientWidth * 0.1)
  }, [shown, today])

  if (projects.isError && !projects.data) {
    return (
      <section className="hm-week hm-week-alone">
        <div className="hm-board hm-trouble" role="alert">
          <b>Your videos could not be loaded.</b>
          <span>Check your connection, then try again.</span>
          <button type="button" className="ui-chip" onClick={() => projects.refetch()}>
            Try again
          </button>
        </div>
      </section>
    )
  }

  const fresh = items !== null && items.length === 0
  const count = days?.reduce((n, d) => n + d.length, 0) ?? 0
  const monday = mondayOf(now)
  return (
    <section
      className={`hm-week${picked || !items || fresh ? '' : ' hm-week-alone'}`}
      aria-label="This week"
    >
      <div className="hm-board">
        <h2 className="hm-h">
          This week
          <span>
            {count ? `${count} ${count === 1 ? 'video' : 'videos'} · ` : ''}
            {weekLabel(now)}
          </span>
        </h2>
        <div className="hm-scroll" ref={scroller}>
          <div className="hm-cal">
            {DAYS.map((name, i) => {
              const date = new Date(monday.getTime() + i * 86_400_000).getDate()
              const list = days?.[i] ?? []
              const all = opened === i
              return (
                <div
                  key={name}
                  className="hm-day"
                  data-today={i === today || undefined}
                  data-ahead={i > today || undefined}
                >
                  <header>
                    <b>{name}</b>
                    <span>{date}</span>
                  </header>
                  {i === today ? (
                    <span
                      className="hm-now"
                      aria-hidden="true"
                      style={{ '--t': dayShare(now) } as CSSProperties}
                    />
                  ) : null}
                  {!days ? (
                    i % 3 === 1 ? (
                      <Skeleton className="hm-skel-card" />
                    ) : null
                  ) : fresh ? (
                    i === today ? (
                      <Starter s={s} />
                    ) : null
                  ) : (
                    <>
                      {(all ? list : list.slice(0, SHOWN)).map((x) => (
                        <Card
                          key={x.id}
                          item={x}
                          picked={x.id === picked?.id}
                          onPick={() => setChosen(x.id)}
                        />
                      ))}
                      {list.length > SHOWN ? (
                        <Deck
                          rest={list.slice(SHOWN)}
                          open={all}
                          onToggle={() => setOpened(all ? null : i)}
                        />
                      ) : null}
                    </>
                  )}
                </div>
              )
            })}
          </div>
        </div>
      </div>
      {!items ? (
        <aside className="hm-insp" aria-busy="true">
          <Skeleton className="hm-skel-pic" />
          <Skeleton className="hm-skel-line" />
          <Skeleton className="hm-skel-line short" />
        </aside>
      ) : fresh ? (
        <FirstVideo />
      ) : picked ? (
        <Inspector s={s} item={picked} />
      ) : null}
    </section>
  )
}

/** How far through today it is, 0 to 1: where the now-line stands in today's column. */
function dayShare(now: Date): number {
  return (now.getHours() * 60 + now.getMinutes()) / (24 * 60)
}

/**
 * One video in its day, picture first: the name on a fade at the foot of its picture, its
 * task in the task's colour above it, and — only when it asks for something — a word on top.
 */
function Card({ item, picked, onPick }: { item: Item; picked: boolean; onPick: () => void }) {
  const lane = laneOf(item.lane)
  const need = needOf(item)
  return (
    <button
      type="button"
      className="hm-card"
      aria-pressed={picked}
      title={item.title}
      style={{ '--c': lane.colour } as CSSProperties}
      onClick={onPick}
    >
      <Pic item={item} className="hm-card-pic" />
      {need ? (
        <em className="hm-card-need" data-working={need === 'Working…' || undefined}>
          {need}
        </em>
      ) : null}
      <span className="hm-card-text">
        <small>{lane.name}</small>
        <b>{item.title}</b>
      </span>
    </button>
  )
}

/** The rest of a busy day, stacked: their pictures fanned, and how many. Opens the day. */
function Deck({ rest, open, onToggle }: { rest: Item[]; open: boolean; onToggle: () => void }) {
  return (
    <button type="button" className="hm-deck" aria-expanded={open} onClick={onToggle}>
      {open ? (
        'Show less'
      ) : (
        <>
          <span className="hm-deck-pics" aria-hidden="true">
            {rest.slice(0, 3).map((x) => (
              <Pic key={x.id} item={x} className="hm-deck-pic" />
            ))}
          </span>
          +{rest.length}
        </>
      )}
    </button>
  )
}

// ------------------------------------------------------------------ starting out

/** The three ways in, each a dashed "start here" in today's column. */
const STARTS: { task: string; lane: string; colour: string; say: string }[] = [
  { task: 'series', lane: 'Series', colour: '#ffb347', say: 'Type a topic' },
  { task: 'subtitle_only', lane: 'Subtitle', colour: '#4fb5f0', say: 'Drop a video' },
  { task: 'voice', lane: 'Voice', colour: '#c9a7ff', say: 'Record once' },
]

function Starter({ s }: { s: Studio }) {
  return (
    <>
      {STARTS.map((x) => (
        <button
          key={x.task}
          type="button"
          className="hm-card hm-start"
          style={{ '--c': x.colour } as CSSProperties}
          onClick={() => startTask(s, x.task)}
        >
          <span className="hm-start-dot" aria-hidden="true" />
          <span className="hm-card-text">
            <b>{x.say} →</b>
            <small>
              <i aria-hidden="true" />
              {x.lane}
            </small>
          </span>
        </button>
      ))}
    </>
  )
}

/** Beside the starter board: one of our videos, and the four steps of a first one. */
function FirstVideo() {
  const [playing, setPlaying] = useState(false)
  const best = EXAMPLES.find((x) => x.id === 'dog') ?? EXAMPLES[0]!
  return (
    <aside className="hm-insp hm-first" aria-label="Your first video">
      <small className="hm-insp-kick">Made with Lumina</small>
      <button
        type="button"
        className="hm-first-clip"
        aria-pressed={playing}
        aria-label={`Play ${best.title}`}
        onPointerEnter={(e) => e.pointerType === 'mouse' && setPlaying(true)}
        onPointerLeave={(e) => e.pointerType === 'mouse' && setPlaying(false)}
        onClick={(e) =>
          (e.nativeEvent as PointerEvent).pointerType !== 'mouse' && setPlaying((p) => !p)
        }
      >
        <Clip
          className="hm-insp-pic"
          poster={`/examples/${best.id}.webp`}
          src={`/examples/${best.id}.mp4`}
          blur={best.blur}
          tint="#111"
          playing={playing}
        />
      </button>
      <div>
        <h3>{best.title}</h3>
        <p className="hm-insp-sub">{best.style} · a Series episode</p>
      </div>
      {best.like ? (
        <a className="ui-chip hm-first-like" href={best.like}>
          Make one like this
        </a>
      ) : null}
      <div className="hm-first-steps">
        <b>Your first video</b>
        <ol className="hm-checks">
          <li data-state="now">Pick what to make</li>
          <li>Lumina does the work</li>
          <li>You check it</li>
          <li>Export and post</li>
        </ol>
      </div>
    </aside>
  )
}

// ------------------------------------------------------------------ one item

/** A pill's or the inspector's picture, whatever the item is. */
function Pic({ item, className }: { item: Item; className: string }) {
  if (item.kind === 'project') return <Poster project={item.project} className={className} />
  if (item.kind === 'split') {
    return (
      <span className={`${className} hm-pic-split`}>
        <Thumb
          assetId={item.split.source_asset_id}
          ms={item.split.duration_ms * 0.3}
          durationMs={item.split.duration_ms}
        />
      </span>
    )
  }
  const video = item.episode.video_asset_id
  return video ? (
    <Still src={assetUrl(video)} at={2} className={`${className} hm-pic-still`} />
  ) : (
    <span className={`${className} hm-pic-none`} aria-hidden="true">
      <IconSeries />
    </span>
  )
}

/** One item: its picture, what it is, how far it has got, and the way back in. */
function Inspector({ s, item }: { s: Studio; item: Item }) {
  const languages = useLanguages()
  const lang = (code: string) => languages.data?.find((l) => l.code === code)?.english ?? code
  const onWeek = Date.parse(item.to) >= mondayOf(new Date()).getTime()
  const shown =
    item.kind === 'project'
      ? projectView(s, item.project, lang)
      : item.kind === 'episode'
        ? episodeView(s, item.episode, lang)
        : splitView(s, item.split)
  return (
    <aside className="hm-insp" aria-label="Pick up where you left off">
      {onWeek ? null : <small className="hm-insp-kick">Pick up where you left off</small>}
      <Pic item={item} className="hm-insp-pic" />
      <div>
        <h3>{item.title}</h3>
        <p className="hm-insp-sub">
          {shown.what} · {ago(item.to)}
        </p>
      </div>
      <ol className="hm-checks">
        {shown.steps.map((label, i) => (
          <li
            key={`${label}${i}`}
            data-state={i < shown.at ? 'done' : i === shown.at ? 'now' : undefined}
          >
            {label}
          </li>
        ))}
      </ol>
      <button type="button" className="ui-go hm-insp-go" onClick={shown.open}>
        {shown.done ? 'Open' : 'Continue'}
      </button>
    </aside>
  )
}

type View = { what: string; steps: string[]; at: number; done: boolean; open: () => void }

function projectView(s: Studio, p: ProjectOut, lang: (code: string) => string): View {
  const exported = Boolean(p.exported?.length)
  const { steps, at } = progressOf(p, reachedOf(p.id))
  return {
    what: `${taskName(p.recipe === 'explainer' ? 'series' : p.recipe)} · ${lang(p.language)}`,
    steps,
    at,
    done: exported,
    open: () => openProject(s, p.id, p.recipe, exported),
  }
}

const EPISODE_STEP: Record<string, number> = {
  researching: 0,
  facts: 0,
  writing: 1,
  script: 1,
  making: 2,
  rendering: 3,
  ready: 4,
}

function episodeView(s: Studio, e: EpisodeOut, lang: (code: string) => string): View {
  return {
    what: `Series · ${lang(e.language)}${e.problem && !WORKING.has(e.state) ? ' · stopped' : ''}`,
    steps: ['Facts', 'Script', 'Pictures and voice', 'Video'],
    at: EPISODE_STEP[e.state] ?? 0,
    done: e.state === 'ready',
    //: The episode's own page in Series: its address, read when Series opens.
    open: () => openAt(s, 'series', `#/series?e=${e.id}`),
  }
}

const SPLIT_STEP: Record<SplitSummaryOut['state'], number> = {
  scanning: 1,
  ready: 2,
  cutting: 3,
  done: 4,
  failed: 2,
}

function splitView(s: Studio, x: SplitSummaryOut): View {
  return {
    what: `Split · ${x.episodes} ${x.episodes === 1 ? 'episode' : 'episodes'}`,
    steps: ['Uploaded', 'Listened for the pauses', 'Cuts placed', 'Cut'],
    at: SPLIT_STEP[x.state] ?? 0,
    done: x.state === 'done',
    open: () => openAt(s, 'split', `#/split?id=${x.id}`),
  }
}

/** Open a screen at an address of its own: the screen reads the address when it opens. */
function openAt(s: Studio, screen: 'series' | 'split', hash: string) {
  s.go(screen)
  try {
    window.history.replaceState(window.history.state, '', hash)
  } catch {
    //: A sandboxed frame can refuse: the screen opens at its start instead.
  }
}
