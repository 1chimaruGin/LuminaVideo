/**
 * Split into episodes: a long video cut into parts, each a video of its own to download or to
 * make into a subtitle, a dub, a recap or clips.
 *
 * Reached from Home's start bar — drop a video and choose Split — so a file usually arrives
 * here already chosen, and is uploaded at once. The server measures it (where people talk,
 * where it can be cut) and suggests episodes; the creator moves the cuts on a bar that shows
 * the sound, checks each cut by ear, and cuts. The cut rules are the server's, mirrored in
 * `app/split.ts`, so a dragged cut lands on the bar where it will really be cut.
 *
 * One address for the page and one per split: `#/split`, `#/split?id=<id>`.
 */
import { useEffect, useMemo, useRef, useState, type PointerEvent, type ReactNode } from 'react'

import type { SplitOut, SplitSummaryOut } from '@lumina/client'

import { assetUrl, downloadUrl } from '../../api/client'
import { messageOf } from '../../api/errors'
import {
  splitBusy,
  useCutSplit,
  useDeleteSplit,
  useRescanSplit,
  useSetEpisodes,
  useSplit,
  useSplits,
  useStartSplit,
  useUpload,
} from '../../api/queries'
import type { Studio } from '../../app/live'
import { defaultName, episodes as spansOf, snap, type Span } from '../../app/split'
import { ago, formatLength } from '../../app/time'
import { IconClose, IconDownload, IconScissors, IconUpload } from '../../ui/icons'
import { OFFERS, startTask } from '../home/tasks'
import {
  MINUTES,
  STRIP_FRAMES,
  checkWindow,
  clock,
  cutsFor,
  frameAt,
  lengthWords,
  matchingMinutes,
  mostParts,
  splitHash,
  splitIdFrom,
  written,
  type Ask,
} from './view'
import './split.css'

export function Split({ s }: { s: Studio }) {
  const [id, setId] = useState<string | null>(() => splitIdFrom(window.location.hash))
  //: A file dropped on Home's start bar, with the name typed beside it: taken once.
  const [given, setGiven] = useState(() => (s.seed?.file ? s.seed : null))
  const { seed, setSeed } = s
  useEffect(() => {
    //: Only the start bar's file: a seed this page hands to a task form ("Make into…") is that
    //: form's to read, and this page is still mounted when it is set.
    if (seed?.file) setSeed(null)
  }, [seed, setSeed])

  //: The address names the split open, so a reload or a shared link comes back to it.
  useEffect(() => {
    const want = splitHash(id)
    if (window.location.hash === want) return
    try {
      window.history.replaceState({ screen: 'split', projectId: s.projectId }, '', want)
    } catch {
      //: A sandboxed frame can refuse; the page still works, the address just does not follow.
    }
  }, [id, s.projectId])

  if (id) return <One key={id} s={s} id={id} onBack={() => setId(null)} />
  return (
    <Start
      given={given}
      onStarted={(made) => {
        //: Used once: coming back to this page must not send the same file again.
        setGiven(null)
        setId(made)
      }}
    />
  )
}

// ----------------------------------------------------------------------------- starting

/** The page with no split open: a video to split, and the ones split before. */
function Start({
  given,
  onStarted,
}: {
  given: { file: File | null; text: string } | null
  onStarted: (id: string) => void
}) {
  const upload = useUpload()
  const start = useStartSplit()
  const [problem, setProblem] = useState<string | null>(null)
  const [sending, setSending] = useState<File | null>(null)
  const [over, setOver] = useState(false)
  const picker = useRef<HTMLInputElement>(null)

  const begin = async (file: File, name: string) => {
    setProblem(null)
    setSending(file)
    try {
      const sent = await upload.mutateAsync(file)
      const made = await start.mutateAsync({
        asset_id: sent.asset_id,
        title: name.trim() || file.name.replace(/\.[^.]+$/, ''),
      })
      onStarted(made.id)
    } catch (err) {
      setSending(null)
      setProblem(messageOf(err, 'That video could not be split. Try another.'))
    }
  }

  //: The start bar's file goes up as soon as the page opens: the creator already chose it.
  const once = useRef(false)
  useEffect(() => {
    if (once.current || !given?.file) return
    once.current = true
    void begin(given.file, given.text)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [given])

  const pct = upload.progress
    ? Math.round((100 * upload.progress.sent) / Math.max(1, upload.progress.total))
    : null

  return (
    <div className="sx">
      <Head
        title="Split into episodes"
        line="A long video in parts, each one a video of its own — cut where nobody is talking, so no episode starts mid-sentence."
      />
      {sending ? (
        <section className="sx-panel sx-sending" aria-live="polite">
          <span className="sx-sending-icon" aria-hidden="true">
            <IconUpload />
          </span>
          <div>
            <b>{sending.name}</b>
            <small>
              {pct !== null && pct < 100 ? `Uploading · ${pct}%` : 'Starting to measure it…'}
            </small>
            <span className="sx-meter">
              <i style={{ width: `${pct ?? 100}%` }} />
            </span>
          </div>
        </section>
      ) : (
        <label
          className="sx-panel sx-drop"
          data-over={over || undefined}
          onDragOver={(e) => {
            if (!e.dataTransfer.types.includes('Files')) return
            e.preventDefault()
            setOver(true)
          }}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => {
            e.preventDefault()
            setOver(false)
            const f = e.dataTransfer.files?.[0]
            if (f) void begin(f, '')
          }}
        >
          <span className="sx-sending-icon" aria-hidden="true">
            <IconScissors />
          </span>
          <b>Drop a long video, or choose one</b>
          <small>A film, a stream, a compilation — any length</small>
          <input
            ref={picker}
            type="file"
            accept="video/*"
            hidden
            onChange={(e) => {
              const f = e.target.files?.[0]
              e.target.value = ''
              if (f) void begin(f, '')
            }}
          />
        </label>
      )}
      {problem ? (
        <p className="sx-problem" role="alert">
          {problem}
        </p>
      ) : null}
      <Before onOpen={onStarted} />
    </div>
  )
}

/** The videos split before, newest first. */
function Before({ onOpen }: { onOpen: (id: string) => void }) {
  const list = useSplits()
  const drop = useDeleteSplit()
  const [asking, setAsking] = useState<string | null>(null)
  const rows = list.data ?? []
  if (!rows.length) return null
  return (
    <section className="sx-before" aria-label="Videos you have split">
      <h2>Split before</h2>
      <ul>
        {rows.map((x) => (
          <li key={x.id} className="sx-panel sx-past">
            <button type="button" className="sx-past-open" onClick={() => onOpen(x.id)}>
              <Frame
                assetId={x.source_asset_id}
                ms={x.duration_ms / 4}
                durationMs={x.duration_ms}
              />
              <span>
                <b>{x.title}</b>
                <small>
                  {clock(x.duration_ms)} · {x.episodes} {x.episodes === 1 ? 'episode' : 'episodes'}{' '}
                  · {STATE[x.state]} · {ago(x.updated_at)}
                </small>
              </span>
            </button>
            {asking === x.id ? (
              <span className="sx-sure" role="group" aria-label={`Delete ${x.title}?`}>
                <small>Its episodes go too.</small>
                <button type="button" className="ui-chip" onClick={() => setAsking(null)}>
                  Keep
                </button>
                <button
                  type="button"
                  className="ui-chip sx-bad"
                  disabled={drop.isPending}
                  onClick={() => drop.mutate(x.id, { onSettled: () => setAsking(null) })}
                >
                  Delete
                </button>
              </span>
            ) : (
              <button
                type="button"
                className="ui-round"
                aria-label={`Delete ${x.title}`}
                title={x.state === 'cutting' ? 'Wait until the episodes are cut' : 'Delete'}
                disabled={x.state === 'cutting'}
                onClick={() => setAsking(x.id)}
              >
                <IconClose />
              </button>
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}

const STATE: Record<SplitSummaryOut['state'], string> = {
  scanning: 'Measuring',
  ready: 'Not cut yet',
  cutting: 'Cutting',
  done: 'Cut',
  failed: 'Stopped',
}

// ----------------------------------------------------------------------------- one split

function One({ s, id, onBack }: { s: Studio; id: string; onBack: () => void }) {
  const q = useSplit(id)
  const split = q.data
  if (q.isError) {
    return (
      <div className="sx">
        <Back onBack={onBack} />
        <p className="sx-problem" role="alert">
          {messageOf(q.error, 'This split could not be opened.')}
        </p>
      </div>
    )
  }
  if (!split) {
    return (
      <div className="sx">
        <Back onBack={onBack} />
        <div className="sx-panel sx-wait ui-skel" aria-busy="true" />
      </div>
    )
  }
  const sub = `${clock(split.duration_ms)} long · ${split.episodes.length} ${split.episodes.length === 1 ? 'episode' : 'episodes'}`
  if (split.state === 'scanning' || (split.state === 'failed' && !split.keyframes.length)) {
    return (
      <div className="sx">
        <Back onBack={onBack} />
        <Head title={split.title} line={`${clock(split.duration_ms)} long`} />
        <Measuring split={split} />
      </div>
    )
  }
  return (
    <div className="sx">
      <Back onBack={onBack} />
      <Head title={split.title} line={sub} />
      <Cutting s={s} split={split} />
    </div>
  )
}

function Measuring({ split }: { split: SplitOut }) {
  const rescan = useRescanSplit()
  if (split.state === 'failed') {
    return (
      <section className="sx-panel sx-measuring" role="alert">
        <b>Measuring this video did not finish.</b>
        <small>{split.error ?? 'Try again — it usually works the second time.'}</small>
        <button
          type="button"
          className="ui-go"
          disabled={rescan.isPending}
          onClick={() => rescan.mutate(split.id)}
        >
          Measure again
        </button>
      </section>
    )
  }
  return (
    <section className="sx-panel sx-measuring" aria-live="polite">
      <span className="sx-spin" aria-hidden="true" />
      <b>Listening for the pauses…</b>
      <small>
        Finding where people talk and where the video can be cut. About a minute for an hour of
        video.
      </small>
      <span className="sx-ghostbar" aria-hidden="true" />
    </section>
  )
}

/** The cuts as the server last saved them: where each episode after the first starts. */
const savedCuts = (split: SplitOut) => split.episodes.slice(1).map((e) => e.start_ms)
const savedNames = (split: SplitOut) => split.episodes.map((e) => e.name)
const sameList = <T,>(a: readonly T[], b: readonly T[]) =>
  a.length === b.length && a.every((x, i) => x === b[i])

function Cutting({ s, split }: { s: Studio; split: SplitOut }) {
  const setEpisodes = useSetEpisodes()
  const cut = useCutSplit()
  const [cuts, setCuts] = useState<number[]>(() => savedCuts(split))
  const [names, setNames] = useState<string[]>(() => savedNames(split))
  const [problem, setProblem] = useState<string | null>(null)
  const [now, setNow] = useState(0)
  const video = useRef<HTMLVideoElement>(null)
  const stopAt = useRef<number | null>(null)

  const sorted = useMemo(() => [...cuts].sort((a, b) => a - b), [cuts])
  const dirtyCuts = !sameList(sorted, savedCuts(split))
  const dirtyNames = !sameList(names, savedNames(split))

  //: The server's answer replaces the page's whenever nothing unsaved would be lost: after a
  //: save, after cutting finishes, after another tab changed it.
  const stamp = split.updated_at
  useEffect(() => {
    if (dirtyCuts || dirtyNames) return
    setCuts(savedCuts(split))
    setNames(savedNames(split))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stamp])

  const spans = spansOf(sorted, split.duration_ms)
  const invalid = typeof spans === 'string' ? spans : null
  const shown: Span[] = typeof spans === 'string' ? [] : spans
  const working = splitBusy(split.state)
  const allCut = !dirtyCuts && split.state === 'done'
  const done = written(split.episodes)
  const lit = matchingMinutes(sorted, split.duration_ms, split.pauses, split.keyframes)

  const ask = (a: Ask) => {
    const next = cutsFor(a, split.duration_ms, split.pauses, split.keyframes)
    setCuts(next)
    setNames(Array.from({ length: next.length + 1 }, (_, i) => names[i] ?? ''))
  }

  /** Remove the cut where an episode starts: it joins the one before, and its name goes. */
  const join = (startMs: number) => {
    const at = sorted.indexOf(startMs)
    if (at < 0) return
    setCuts(sorted.filter((c) => c !== startMs))
    setNames(names.filter((_, i) => i !== at + 1))
  }

  const addCut = (ms: number) => {
    const c = snap(ms, split.keyframes)
    if (c <= 0 || c >= split.duration_ms || sorted.includes(c)) return
    const at = sorted.filter((x) => x < c).length
    setCuts([...sorted, c].sort((a, b) => a - b))
    setNames([...names.slice(0, at + 1), '', ...names.slice(at + 1)])
  }

  const play = (fromMs: number, toMs: number | null = null) => {
    const v = video.current
    if (!v) return
    v.currentTime = fromMs / 1000
    stopAt.current = toMs
    void v.play().catch(() => {})
  }

  const send = async () => {
    setProblem(null)
    try {
      await setEpisodes.mutateAsync({ id: split.id, body: { cuts: sorted, names } })
      await cut.mutateAsync(split.id)
    } catch (err) {
      setProblem(messageOf(err, 'The episodes could not be cut. Try again.'))
    }
  }

  //: A name typed once the episodes are cut is saved without cutting again: same file.
  const keepNames = () => {
    if (!allCut || !dirtyNames) return
    setEpisodes.mutate(
      { id: split.id, body: { cuts: sorted, names } },
      { onError: (err) => setProblem(messageOf(err, 'That name was not saved. Try again.')) },
    )
  }

  const playing = split.source_proxy_asset_id ?? split.source_asset_id

  return (
    <>
      <section className="sx-panel sx-stage">
        <video
          ref={video}
          className="sx-video"
          src={assetUrl(playing)}
          controls
          playsInline
          preload="metadata"
          onTimeUpdate={(e) => {
            const ms = e.currentTarget.currentTime * 1000
            setNow(ms)
            if (stopAt.current !== null && ms >= stopAt.current) {
              stopAt.current = null
              e.currentTarget.pause()
            }
          }}
        />

        <div className="sx-tools">
          <div className="sx-lengths" role="group" aria-label="How long each episode is">
            <span>Each episode about</span>
            {MINUTES.map((m) => (
              <button
                key={m}
                type="button"
                className="ui-chip"
                aria-pressed={lit === m}
                disabled={working || m * 60_000 >= split.duration_ms}
                onClick={() => ask({ everyMs: m * 60_000 })}
              >
                {m} min
              </button>
            ))}
            <Parts
              count={shown.length || split.episodes.length}
              most={mostParts(split.duration_ms)}
              disabled={working}
              onParts={(n) => ask({ parts: n })}
            />
          </div>
          <button
            type="button"
            className="ui-chip sx-cut-here"
            disabled={working}
            title="Add a cut where the video is now, on the nearest place it can be cut"
            onClick={() => addCut(now)}
          >
            <IconScissors /> Cut at {clock(now)}
          </button>
        </div>

        <Bar
          split={split}
          cuts={sorted}
          spans={shown}
          now={now}
          locked={working}
          onCuts={(next) => setCuts(next)}
          onJoin={join}
          onSeek={(ms) => play(ms)}
        />
        <p className="sx-hint">
          The wave is the sound; the green stretches are pauses, where a cut never lands
          mid-sentence. Drag a cut to move it, or use the arrow keys on it.
        </p>
      </section>

      {invalid ? (
        <p className="sx-problem" role="alert">
          {invalid}
        </p>
      ) : null}

      <ol className="sx-eps" aria-label="Episodes">
        {shown.map((span, i) => {
          const file = split.episodes[i]
          const ready =
            !dirtyCuts &&
            file?.asset_id &&
            file.start_ms === span.startMs &&
            file.end_ms === span.endMs
              ? file
              : null
          const called = names[i]?.trim() || defaultName(i)
          return (
            <li
              key={`${span.startMs}`}
              className="sx-panel sx-ep"
              data-ready={ready ? true : undefined}
            >
              <button
                type="button"
                className="sx-ep-pic"
                aria-label={`Play ${called}`}
                title="Play from its start"
                onClick={() => play(span.startMs, span.endMs)}
              >
                <Frame
                  assetId={split.source_asset_id}
                  ms={span.startMs + 1_000}
                  durationMs={split.duration_ms}
                />
                <i>{i + 1}</i>
              </button>
              <div className="sx-ep-main">
                <input
                  value={names[i] ?? ''}
                  placeholder={defaultName(i)}
                  aria-label={`Name of episode ${i + 1}`}
                  maxLength={120}
                  disabled={working}
                  onChange={(e) => setNames(Object.assign([...names], { [i]: e.target.value }))}
                  onBlur={keepNames}
                />
                <small>
                  {clock(span.startMs)} – {clock(span.endMs)} ·{' '}
                  {lengthWords(span.endMs - span.startMs)}
                </small>
              </div>
              <div className="sx-ep-acts">
                {i > 0 ? (
                  <button
                    type="button"
                    className="ui-chip"
                    title="Play three seconds either side of where this episode starts"
                    onClick={() => play(...checkWindow(span.startMs, split.duration_ms))}
                  >
                    Check the cut
                  </button>
                ) : null}
                {ready?.asset_id ? (
                  <>
                    <a className="ui-chip" href={downloadUrl(ready.asset_id, called)}>
                      <IconDownload /> Download
                    </a>
                    <MakeInto
                      onPick={(task) =>
                        startTask(s, task, {
                          file: null,
                          text: `${split.title} · ${called}`,
                          reused: {
                            assetId: ready.asset_id!,
                            title: `${split.title} · ${called}`,
                            length: formatLength(span.endMs - span.startMs),
                          },
                        })
                      }
                    />
                  </>
                ) : null}
                {i > 0 ? (
                  <button
                    type="button"
                    className="ui-round sx-join"
                    disabled={working}
                    aria-label={`Join ${called} to the episode before`}
                    title="Remove this cut — join with the episode before"
                    onClick={() => join(span.startMs)}
                  >
                    <IconClose />
                  </button>
                ) : null}
              </div>
            </li>
          )
        })}
      </ol>

      <div className="sx-foot" aria-live="polite">
        {split.state === 'cutting' ? (
          <div className="sx-progress">
            <span className="sx-spin" aria-hidden="true" />
            <span>
              Cutting episode {Math.min(done + 1, shown.length)} of {shown.length}…
            </span>
            <span className="sx-meter">
              <i style={{ width: `${(100 * done) / Math.max(1, shown.length)}%` }} />
            </span>
          </div>
        ) : allCut ? (
          <p className="sx-done">
            All {shown.length} episodes are ready. Download them, or make any one into a video.
          </p>
        ) : split.state === 'failed' ? (
          <p className="sx-problem">{split.error ?? 'Cutting stopped. Try again.'}</p>
        ) : (
          <p className="sx-note">Nothing is cut until you press the button. Cutting is free.</p>
        )}
        {problem ? (
          <p className="sx-problem" role="alert">
            {problem}
          </p>
        ) : null}
        {!allCut ? (
          <button
            type="button"
            className="ui-go"
            disabled={
              working || Boolean(invalid) || !shown.length || setEpisodes.isPending || cut.isPending
            }
            onClick={() => void send()}
          >
            {shown.length === 1 ? 'Keep it as one video' : `Cut into ${shown.length} episodes`}
          </button>
        ) : null}
      </div>
    </>
  )
}

/** "or [ − 5 parts + ]": a number of episodes instead of a length. */
function Parts({
  count,
  most,
  disabled,
  onParts,
}: {
  count: number
  most: number
  disabled: boolean
  onParts: (n: number) => void
}) {
  return (
    <span className="sx-parts">
      <span>or</span>
      <button
        type="button"
        aria-label="One episode fewer"
        disabled={disabled || count <= 1}
        onClick={() => onParts(count - 1)}
      >
        −
      </button>
      <b aria-live="polite">
        {count} {count === 1 ? 'part' : 'parts'}
      </b>
      <button
        type="button"
        aria-label="One episode more"
        disabled={disabled || count >= most}
        onClick={() => onParts(count + 1)}
      >
        +
      </button>
    </span>
  )
}

/** The video tasks an episode can become, in a small menu. */
function MakeInto({ onPick }: { onPick: (task: string) => void }) {
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLSpanElement>(null)
  useEffect(() => {
    if (!open) return
    const close = (e: MouseEvent) => {
      if (!box.current?.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])
  const tasks = OFFERS.filter((t) =>
    ['subtitle_only', 'dub', 'recap', 'clip_long_video'].includes(t.id),
  )
  return (
    <span className="sx-make" ref={box}>
      <button
        type="button"
        className="ui-chip sx-make-btn"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        Make into…
      </button>
      {open ? (
        <span className="sx-make-menu" role="menu">
          {tasks.map((t) => (
            <button key={t.id} type="button" role="menuitem" onClick={() => onPick(t.id)}>
              <t.icon />
              <b>{t.name}</b>
              <small>{t.line}</small>
            </button>
          ))}
        </span>
      ) : null}
    </span>
  )
}

// ----------------------------------------------------------------------------- the bar

/**
 * The whole video as one bar: its sound as a wave, its pauses tinted, the episodes shaded
 * and numbered, the cuts as gold handles, and where the video is playing.
 *
 * A dragged cut snaps to a keyframe as it moves — where it will really be cut. Focused, a cut
 * steps keyframe by keyframe with the arrow keys, and Delete removes it. Moving over the bar
 * shows the picture at that moment.
 */
function Bar({
  split,
  cuts,
  spans,
  now,
  locked,
  onCuts,
  onJoin,
  onSeek,
}: {
  split: SplitOut
  cuts: number[]
  spans: Span[]
  now: number
  locked: boolean
  onCuts: (cuts: number[]) => void
  onJoin: (startMs: number) => void
  onSeek: (ms: number) => void
}) {
  const box = useRef<HTMLDivElement>(null)
  const [dragging, setDragging] = useState<number | null>(null)
  const [peek, setPeek] = useState<number | null>(null)
  const total = Math.max(1, split.duration_ms)
  const pct = (ms: number) => `${(100 * ms) / total}%`

  const msAt = (clientX: number) => {
    const r = box.current?.getBoundingClientRect()
    if (!r || r.width <= 0) return 0
    return Math.round(Math.min(1, Math.max(0, (clientX - r.left) / r.width)) * total)
  }

  const moveTo = (i: number, ms: number) => {
    const next = [...cuts]
    next[i] = snap(ms, split.keyframes)
    onCuts(next)
  }

  const step = (i: number, dir: 1 | -1) => {
    const ks = split.keyframes
    const c = cuts[i]!
    const k = dir > 0 ? ks.find((x) => x > c) : [...ks].reverse().find((x) => x < c)
    if (k !== undefined && k > 0 && k < total) moveTo(i, k)
  }

  const quiet = split.pauses.filter(([a, b]) => b! - a! >= 1_000)

  return (
    <div className="sx-bar-wrap">
      <div
        ref={box}
        className="sx-bar"
        data-locked={locked || undefined}
        onPointerMove={(e: PointerEvent) => {
          if (dragging !== null) {
            moveTo(dragging, msAt(e.clientX))
            return
          }
          if (e.pointerType === 'mouse') setPeek(msAt(e.clientX))
        }}
        onPointerLeave={() => setPeek(null)}
        onPointerUp={() => setDragging(null)}
        onClick={(e) => {
          if ((e.target as HTMLElement).closest('.sx-cut')) return
          onSeek(msAt(e.clientX))
        }}
        role="group"
        aria-label="The whole video, with its cuts"
      >
        {spans.map((sp, i) => (
          <span
            key={sp.startMs}
            className="sx-span"
            data-odd={i % 2 === 1 || undefined}
            style={{ left: pct(sp.startMs), width: pct(sp.endMs - sp.startMs) }}
          >
            <b>{i + 1}</b>
          </span>
        ))}
        {quiet.map(([a, b]) => (
          <span
            key={a}
            className="sx-quiet"
            style={{ left: pct(a!), width: `max(2px, ${pct(b! - a!)})` }}
          />
        ))}
        <Wave loudness={split.loudness ?? []} pauses={split.pauses} durationMs={total} />
        <span className="sx-now" style={{ left: pct(now) }} aria-hidden="true" />
        {cuts.map((c, i) => (
          <button
            key={i}
            type="button"
            className="sx-cut"
            data-moving={dragging === i || undefined}
            style={{ left: pct(c) }}
            disabled={locked}
            aria-label={`Cut at ${clock(c)}. Arrow keys move it, Delete removes it.`}
            title={`Cut at ${clock(c)} — drag to move`}
            onPointerDown={(e) => {
              if (locked) return
              e.preventDefault()
              e.currentTarget.setPointerCapture(e.pointerId)
              setDragging(i)
            }}
            onPointerMove={(e) => {
              if (dragging === i) moveTo(i, msAt(e.clientX))
            }}
            onPointerUp={(e) => {
              e.currentTarget.releasePointerCapture(e.pointerId)
              setDragging(null)
            }}
            onKeyDown={(e) => {
              if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
                e.preventDefault()
                step(i, e.key === 'ArrowRight' ? 1 : -1)
              } else if (e.key === 'Delete' || e.key === 'Backspace') {
                e.preventDefault()
                onJoin(c)
              }
            }}
          >
            <i>{clock(c)}</i>
          </button>
        ))}
        {peek !== null && dragging === null ? (
          <span className="sx-peek" style={{ left: pct(peek) }} aria-hidden="true">
            <Frame assetId={split.source_asset_id} ms={peek} durationMs={total} />
            <small>{clock(peek)}</small>
          </span>
        ) : null}
      </div>
      <div className="sx-scale" aria-hidden="true">
        <span>0:00</span>
        <span>{clock(total / 2)}</span>
        <span>{clock(total)}</span>
      </div>
    </div>
  )
}

/**
 * The sound along the video, mirrored about the middle. From the server's outline when it
 * has one; for a split measured before it kept one, a flat band where people talk.
 */
function Wave({
  loudness,
  pauses,
  durationMs,
}: {
  loudness: number[]
  pauses: number[][]
  durationMs: number
}) {
  const d = useMemo(() => {
    if (loudness.length) {
      return loudness
        .map((v, i) => {
          const h = Math.max(0.6, (v / 100) * 46)
          return `M${i},${50 - h}h0.72v${2 * h}h-0.72z`
        })
        .join('')
    }
    //: No outline: the stretches between pauses, as a band.
    const n = 1000
    const edges = [0, ...pauses.flat(), durationMs]
    let out = ''
    for (let k = 0; k + 1 < edges.length; k += 2) {
      const a = (edges[k]! / durationMs) * n
      const b = (edges[k + 1]! / durationMs) * n
      if (b > a) out += `M${a},34h${b - a}v32h${a - b}z`
    }
    return out
  }, [loudness, pauses, durationMs])
  const n = loudness.length || 1000
  return (
    <svg className="sx-wave" viewBox={`0 0 ${n} 100`} preserveAspectRatio="none" aria-hidden="true">
      <path d={d} />
    </svg>
  )
}

// ----------------------------------------------------------------------------- pieces

/**
 * The picture at a moment of a video, from its filmstrip (`GET /assets/{id}/strip`): one small
 * image per video, already made for the editor's timeline. Its frames' shape is read off the
 * image itself, so a vertical video is not drawn squashed.
 */
function Frame({ assetId, ms, durationMs }: { assetId: string; ms: number; durationMs: number }) {
  const url = `${assetUrl(assetId)}/strip?frames=${STRIP_FRAMES}`
  const aspect = useStripAspect(url)
  const k = frameAt(ms, durationMs)
  return (
    <span
      className="sx-frame"
      data-loading={aspect === null || undefined}
      style={
        aspect === null
          ? undefined
          : {
              aspectRatio: String(aspect),
              backgroundImage: `url(${url})`,
              backgroundSize: `${STRIP_FRAMES * 100}% 100%`,
              backgroundPosition: `${(k / (STRIP_FRAMES - 1)) * 100}% 0`,
            }
      }
    />
  )
}

const ASPECTS = new Map<string, Promise<number>>()

function useStripAspect(url: string): number | null {
  const [aspect, setAspect] = useState<number | null>(null)
  useEffect(() => {
    let live = true
    let job = ASPECTS.get(url)
    if (!job) {
      job = new Promise<number>((done, fail) => {
        const img = new Image()
        img.onload = () => done(img.naturalWidth / STRIP_FRAMES / Math.max(1, img.naturalHeight))
        img.onerror = fail
        img.src = url
      })
      ASPECTS.set(url, job)
      job.catch(() => ASPECTS.delete(url))
    }
    job.then((a) => live && setAspect(a)).catch(() => live && setAspect(16 / 9))
    return () => {
      live = false
    }
  }, [url])
  return aspect
}

function Head({ title, line }: { title: string; line: ReactNode }) {
  return (
    <header className="sx-head">
      <span className="sx-eyebrow">Split</span>
      <h1>{title}</h1>
      <p>{line}</p>
    </header>
  )
}

function Back({ onBack }: { onBack: () => void }) {
  return (
    <button type="button" className="sx-back" onClick={onBack}>
      ← All splits
    </button>
  )
}
