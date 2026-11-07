/**
 * This week: what was worked on, day by day, in each task's lane — the tasks' videos, Series
 * episodes and Splits — and, beside it, the one to pick up, with its steps and a way back in.
 *
 * A creator who has made nothing yet gets a starter board instead: the same week, with a
 * dashed "start here" in today's column for the three ways in, and beside it one of our own
 * videos, marked as made with Lumina, with the four steps of a first video.
 *
 * The board scrolls sideways on a phone with the lane names held at the left. While the lists
 * load it is drawn as its own shape, so nothing moves when they arrive.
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
import { itemsOf, layWeek, mondayOf, nowAt, TRACKS, weekLabel, type Item } from './week'

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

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
  const tracks = useMemo(() => (items ? layWeek(items, now) : []), [items, now])
  //: The one to pick up: the last worked on, unfinished first.
  const latest = useMemo(() => {
    const all = [...(items ?? [])].sort((a, b) => b.to.localeCompare(a.to))
    return all.find((x) => !finished(x)) ?? all[0] ?? null
  }, [items])
  const [chosen, setChosen] = useState<string | null>(null)
  const picked = items?.find((x) => x.id === chosen) ?? latest

  //: On a phone the board scrolls sideways and would open on Monday: it opens on today, where
  //: this week's work — or a new creator's way in — is.
  const scroller = useRef<HTMLDivElement>(null)
  const today = (now.getDay() + 6) % 7
  const shown = items !== null
  useEffect(() => {
    const el = scroller.current
    if (!el || !shown || el.scrollWidth <= el.clientWidth) return
    const at = el.scrollWidth * ((today + 1) / 7) - el.clientWidth
    el.scrollLeft = Math.max(0, at + el.clientWidth * 0.15)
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
  return (
    <section
      className={`hm-week${picked || !items || fresh ? '' : ' hm-week-alone'}`}
      aria-label="This week"
    >
      <div className="hm-board">
        <h2 className="hm-h">
          This week<span>{weekLabel(now)}</span>
        </h2>
        <div className="hm-scroll" ref={scroller}>
          <div className="hm-grid">
            <div className="hm-days">
              <span />
              {DAYS.map((d, i) => (
                <span key={d} className={i === today ? 'hm-today' : undefined}>
                  {i === today ? `${d} ${now.getDate()}` : d}
                </span>
              ))}
            </div>
            {!items ? (
              TRACKS.slice(0, 3).map((t, i) => (
                <div key={t.recipe} className="hm-track">
                  <Skeleton className="hm-skel-name" />
                  <div className="hm-lane">
                    <Skeleton
                      className="hm-skel-bar"
                      style={{ left: `${[4, 30, 52][i]}%`, width: `${[30, 22, 26][i]}%` }}
                    />
                  </div>
                </div>
              ))
            ) : fresh ? (
              <Starter s={s} today={today} />
            ) : tracks.length ? (
              tracks.map((t) => (
                <div
                  key={t.recipe}
                  className="hm-track"
                  style={{ '--c': t.colour } as CSSProperties}
                >
                  <b>{t.name}</b>
                  <div className="hm-lane" style={{ '--rows': t.rows } as CSSProperties}>
                    {t.bars.map((bar) => (
                      <button
                        key={bar.item.id}
                        type="button"
                        className="hm-bar"
                        aria-pressed={bar.item.id === picked?.id}
                        style={{
                          left: `${bar.left * 100}%`,
                          width: `${bar.width * 100}%`,
                          top: `calc(${bar.row} * var(--row) + 12px)`,
                        }}
                        onClick={() => setChosen(bar.item.id)}
                      >
                        <Pic item={bar.item} className="hm-bar-pic" />
                        <span>{bar.item.title}</span>
                      </button>
                    ))}
                  </div>
                </div>
              ))
            ) : (
              <p className="hm-empty">
                Nothing made this week yet. Drop a video above, or pick a task, and it shows up
                here.
              </p>
            )}
            <div className="hm-today-band" style={{ '--day': today } as CSSProperties} />
            <div className="hm-now" style={{ '--at': nowAt(now) } as CSSProperties} />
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

// ------------------------------------------------------------------ starting out

/** The three ways in, each a dashed "start here" in today's column. */
const STARTS: { task: string; lane: string; colour: string; say: string }[] = [
  { task: 'series', lane: 'Series', colour: '#ffb347', say: 'Type a topic' },
  { task: 'subtitle_only', lane: 'Subtitle', colour: '#4fb5f0', say: 'Drop a video' },
  { task: 'voice', lane: 'Voice', colour: '#c9a7ff', say: 'Record once' },
]

function Starter({ s, today }: { s: Studio; today: number }) {
  //: About a day and a half wide, from today — or ending on Sunday, late in the week.
  const width = 0.24
  const left = Math.min(today / 7, 1 - width)
  return (
    <>
      {STARTS.map((x) => (
        <div key={x.task} className="hm-track" style={{ '--c': x.colour } as CSSProperties}>
          <b>{x.lane}</b>
          <div className="hm-lane" style={{ '--rows': 1 } as CSSProperties}>
            <button
              type="button"
              className="hm-bar hm-start-bar"
              style={{ left: `${left * 100}%`, width: `${width * 100}%`, top: '12px' }}
              onClick={() => startTask(s, x.task)}
            >
              <span className="hm-start-dot" aria-hidden="true" />
              <span>{x.say} →</span>
            </button>
          </div>
        </div>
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
