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
import { useEffect, useMemo, useRef, useState, type PointerEvent } from 'react'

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
import { IconClose, IconDownload, IconScissors, IconTrash, IconUpload } from '../../ui/icons'
import { OFFERS, startTask } from '../home/tasks'
import {
  checkWindow,
  clock,
  cutsFor,
  lengthLabel,
  lengthWords,
  lengthsFor,
  matchingLength,
  mostParts,
  openingCuts,
  readClock,
  splitHash,
  splitIdFrom,
  titleFrom,
  written,
  type Ask,
} from './view'
import { Thumb } from './Thumb'
import './split.css'

//: How far before a clicked cut it plays from: enough to see the frames into the cut, then out.
const LEAD_IN_MS = 3_000
//: How far a press on a cut moves before it is a drag: under it, a hand's wobble on a click.
const DRAG_START_PX = 3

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

  const begin = async (file: File, name: string) => {
    setProblem(null)
    setSending(file)
    try {
      const sent = await upload.mutateAsync(file)
      const made = await start.mutateAsync({
        asset_id: sent.asset_id,
        title: name.trim() || titleFrom(file.name),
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
      <header className="sx-head">
        <span className="sx-eyebrow">Split</span>
        <h1>Split into episodes</h1>
        <p>
          A long video in parts, each one a video of its own — cut where nobody is talking, so no
          episode starts mid-sentence.
        </p>
      </header>

      {sending ? (
        <section className="sx-panel sx-drop" data-busy aria-live="polite">
          <span className="sx-drop-icon" aria-hidden="true">
            <IconUpload />
          </span>
          <span className="sx-drop-text">
            <b>{sending.name}</b>
            <small>
              {pct !== null && pct < 100 ? `Uploading · ${pct}%` : 'Uploaded. Starting to listen…'}
            </small>
            <span className="sx-meter">
              <i style={{ width: `${pct ?? 100}%` }} />
            </span>
          </span>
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
          <span className="sx-drop-icon" aria-hidden="true">
            <IconScissors />
          </span>
          <span className="sx-drop-text">
            <b>Drop a long video here</b>
            <small>A film, a stream, a compilation — any length, up to 4 GB</small>
          </span>
          <span className="ui-go sx-drop-go">Choose a video</span>
          <input
            type="file"
            accept="video/*"
            hidden
            onChange={(e) => {
              const f = e.target.files?.[0]
              e.target.value = ''
              if (f) void begin(f, '')
            }}
          />
          <ol className="sx-steps" aria-label="How it works">
            <li>
              <i>1</i>Upload — Lumina finds the pauses
            </li>
            <li>
              <i>2</i>Pick a length, or move the cuts
            </li>
            <li>
              <i>3</i>Cut — free, no re-encoding
            </li>
          </ol>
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

/** The videos split before, newest first, as cards. */
function Before({ onOpen }: { onOpen: (id: string) => void }) {
  const list = useSplits()
  const rows = list.data ?? []
  if (!rows.length) return null
  return (
    <section className="sx-before" aria-label="Videos you have split">
      <h2>
        Split before <small>{rows.length}</small>
      </h2>
      <ul className="sx-grid">
        {rows.map((x) => (
          <Card key={x.id} split={x} onOpen={() => onOpen(x.id)} />
        ))}
      </ul>
    </section>
  )
}

function Card({ split, onOpen }: { split: SplitSummaryOut; onOpen: () => void }) {
  const drop = useDeleteSplit()
  const [asking, setAsking] = useState(false)
  const n = split.episodes
  return (
    <li className="sx-card">
      <button type="button" className="sx-card-open" onClick={onOpen}>
        <span className="sx-card-pic">
          <Thumb
            assetId={split.source_asset_id}
            ms={split.duration_ms * 0.3}
            durationMs={split.duration_ms}
          />
          <State state={split.state} />
          <span className="sx-card-len">{clock(split.duration_ms)}</span>
        </span>
        <span className="sx-card-text">
          <b>{shownTitle(split.title)}</b>
          <small>
            {n} {n === 1 ? 'episode' : 'episodes'} · {ago(split.updated_at)}
          </small>
        </span>
      </button>
      {asking ? (
        <div className="sx-card-sure" role="group" aria-label={`Delete ${split.title}?`}>
          <b>Delete this split?</b>
          <small>Its episodes go too. Videos already made from them stay.</small>
          <span>
            <button type="button" className="ui-chip" onClick={() => setAsking(false)}>
              Keep
            </button>
            <button
              type="button"
              className="ui-chip sx-bad"
              disabled={drop.isPending}
              onClick={() => drop.mutate(split.id, { onSettled: () => setAsking(false) })}
            >
              Delete
            </button>
          </span>
        </div>
      ) : (
        <button
          type="button"
          className="sx-card-del"
          aria-label={`Delete ${split.title}`}
          title={split.state === 'cutting' ? 'Wait until the episodes are cut' : 'Delete'}
          disabled={split.state === 'cutting'}
          onClick={() => setAsking(true)}
        >
          <IconTrash />
        </button>
      )}
    </li>
  )
}

const STATE: Record<SplitSummaryOut['state'], string> = {
  scanning: 'Listening',
  ready: 'Not cut yet',
  cutting: 'Cutting',
  done: 'Cut',
  failed: 'Stopped',
}

function State({ state }: { state: SplitSummaryOut['state'] }) {
  return (
    <span className="sx-state" data-state={state}>
      {splitBusy(state) ? (
        <span className="sx-spin" aria-hidden="true" />
      ) : (
        <i aria-hidden="true" />
      )}
      {STATE[state]}
    </span>
  )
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
  const measuring =
    split.state === 'scanning' || (split.state === 'failed' && !split.keyframes.length)
  return (
    <div className="sx">
      <Back onBack={onBack} />
      <header className="sx-head sx-head-one">
        <h1>{shownTitle(split.title)}</h1>
        <div className="sx-meta">
          <span>{clock(split.duration_ms)}</span>
          <State state={split.state} />
        </div>
      </header>
      {measuring ? <Measuring split={split} /> : <Cutting s={s} split={split} />}
    </div>
  )
}

function Measuring({ split }: { split: SplitOut }) {
  const rescan = useRescanSplit()
  if (split.state === 'failed') {
    return (
      <section className="sx-panel sx-measuring" role="alert">
        <b>Listening to this video did not finish.</b>
        <small>{split.error ?? 'Try again — it usually works the second time.'}</small>
        <button
          type="button"
          className="ui-go"
          disabled={rescan.isPending}
          onClick={() => rescan.mutate(split.id)}
        >
          Try again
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

/**
 * What the page opens with. The server's own suggestion, unless that is one whole episode —
 * a video shorter than its ten-minute default — when the page suggests the fewest episodes of
 * a length that fits instead. Nothing is saved until the creator cuts.
 */
function opening(split: SplitOut): number[] {
  const whole = split.episodes.length === 1 && !split.episodes[0]?.asset_id
  if (split.state === 'ready' && whole) {
    return openingCuts(split.duration_ms, split.pauses, split.keyframes)
  }
  return savedCuts(split)
}

function Cutting({ s, split }: { s: Studio; split: SplitOut }) {
  const setEpisodes = useSetEpisodes()
  const cut = useCutSplit()
  const [cuts, setCuts] = useState<number[]>(() => opening(split))
  const [names, setNames] = useState<string[]>(() =>
    Array.from({ length: opening(split).length + 1 }, (_, i) =>
      split.episodes.length > 1 ? (split.episodes[i]?.name ?? '') : '',
    ),
  )
  const [problem, setProblem] = useState<string | null>(null)
  const [now, setNow] = useState(0)
  const video = useRef<HTMLVideoElement>(null)
  const stopAt = useRef<number | null>(null)

  const sorted = useMemo(() => [...cuts].sort((a, b) => a - b), [cuts])
  const dirtyCuts = !sameList(sorted, savedCuts(split))
  const dirtyNames = !sameList(
    names.map((n, i) => n.trim() || defaultName(i)),
    savedNames(split),
  )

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
  const allCut = !dirtyCuts && split.state === 'done' && shown.length > 1
  const done = written(split.episodes)
  const lengths = lengthsFor(split.duration_ms)
  const lit = matchingLength(sorted, lengths, split.duration_ms, split.pauses, split.keyframes)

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

  /**
   * Move the cut where episode `at + 1` starts to a typed time, on the nearest place it can be
   * cut, as a drag on the bar lands. Kept between the cuts either side, so the episodes stay
   * in order and keep their names; what it says when it cannot, or `null` once moved.
   */
  const moveCut = (at: number, ms: number): string | null => {
    const c = snap(ms, split.keyframes)
    const after = sorted[at - 1] ?? 0
    const before = sorted[at + 1] ?? split.duration_ms
    if (c <= after || c >= before) return `Between ${clock(after)} and ${clock(before)}`
    setCuts(Object.assign([...sorted], { [at]: c }))
    return null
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

  /** Stands the video still at `ms` — the frame a moving cut is on, with the playhead on it. */
  const show = (ms: number) => {
    const v = video.current
    if (!v) return
    v.pause()
    stopAt.current = null
    v.currentTime = ms / 1000
    //: Now rather than at the seek's `timeupdate`, so the line does not trail the knob.
    setNow(ms)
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
  const quiet = split.pauses.some(([a, b]) => b! - a! >= 1_000)

  return (
    <>
      <div className="sx-work">
        <section className="sx-panel sx-stage">
          <div className="sx-screen">
            <video
              ref={video}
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
          </div>
        </section>

        <section className="sx-panel sx-side" aria-label="Episodes">
          <header className="sx-side-head">
            <b>Episodes</b>
            <small>{shown.length}</small>
          </header>
          <ol className="sx-eps">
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
                <Episode
                  key={span.startMs}
                  index={i}
                  span={span}
                  split={split}
                  name={names[i] ?? ''}
                  called={called}
                  readyId={shown.length > 1 ? (ready?.asset_id ?? null) : null}
                  locked={working}
                  onName={(v) => setNames(Object.assign([...names], { [i]: v }))}
                  onNameDone={keepNames}
                  //: Its start is the cut before it; its end, the cut after. The first starts
                  //: at 0:00 and the last ends with the video: neither is a cut to move.
                  onStart={i > 0 ? (ms) => moveCut(i - 1, ms) : undefined}
                  onEnd={i < shown.length - 1 ? (ms) => moveCut(i, ms) : undefined}
                  onPlay={() => play(span.startMs, span.endMs)}
                  onCheck={() => play(...checkWindow(span.startMs, split.duration_ms))}
                  onJoin={() => join(span.startMs)}
                  onMake={(task, assetId) =>
                    startTask(s, task, {
                      file: null,
                      text: `${split.title} · ${called}`,
                      reused: {
                        assetId,
                        title: `${split.title} · ${called}`,
                        length: formatLength(span.endMs - span.startMs),
                      },
                    })
                  }
                />
              )
            })}
          </ol>
        </section>
      </div>

      <section className="sx-panel sx-track">
        <div className="sx-tools">
          <div className="sx-lengths" role="group" aria-label="How long each episode is">
            <span>Episodes of about</span>
            {lengths.map((ms) => (
              <button
                key={ms}
                type="button"
                className="ui-chip"
                aria-pressed={lit === ms}
                disabled={working}
                onClick={() => ask({ everyMs: ms })}
              >
                {lengthLabel(ms)}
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
          onShow={show}
        />
        <p className="sx-hint">
          {quiet
            ? 'The wave is the sound; green stretches are pauses, where a cut never lands mid-sentence. Drag a cut, or use the arrow keys on it.'
            : 'No long pauses in this one — the cuts go where you put them. Drag a cut, or use the arrow keys on it.'}
        </p>
      </section>

      {invalid ? (
        <p className="sx-problem" role="alert">
          {invalid}
        </p>
      ) : null}

      <div className="sx-foot" aria-live="polite">
        <div className="sx-foot-say">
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
              All {shown.length} episodes are ready — download them, or make any one into a video.
            </p>
          ) : problem ? (
            <p className="sx-problem" role="alert">
              {problem}
            </p>
          ) : split.state === 'failed' ? (
            <p className="sx-problem">{split.error ?? 'Cutting stopped. Try again.'}</p>
          ) : shown.length < 2 ? (
            <p className="sx-note">Pick a length, or add a cut, to split it.</p>
          ) : (
            <p className="sx-note">
              {shown.length} episodes of {lengthWords(split.duration_ms / shown.length)} or so.
              Nothing is cut until you press the button — and cutting is free.
            </p>
          )}
        </div>
        {!allCut ? (
          <button
            type="button"
            className="ui-go"
            disabled={
              working ||
              Boolean(invalid) ||
              shown.length < 2 ||
              setEpisodes.isPending ||
              cut.isPending
            }
            onClick={() => void send()}
          >
            <IconScissors /> Cut into {Math.max(2, shown.length)} episodes
          </button>
        ) : null}
      </div>
    </>
  )
}

function Episode({
  index,
  span,
  split,
  name,
  called,
  readyId,
  locked,
  onName,
  onNameDone,
  onStart,
  onEnd,
  onPlay,
  onCheck,
  onJoin,
  onMake,
}: {
  index: number
  span: Span
  split: SplitOut
  name: string
  called: string
  readyId: string | null
  locked: boolean
  onName: (v: string) => void
  onNameDone: () => void
  /** Move where it starts — absent for the first, which starts at 0:00. */
  onStart?: (ms: number) => string | null
  /** Move where it ends — absent for the last, which ends with the video. */
  onEnd?: (ms: number) => string | null
  onPlay: () => void
  onCheck: () => void
  onJoin: () => void
  onMake: (task: string, assetId: string) => void
}) {
  const [making, setMaking] = useState(false)
  const tasks = OFFERS.filter((t) =>
    ['subtitle_only', 'dub', 'recap', 'clip_long_video'].includes(t.id),
  )
  return (
    <li className="sx-ep" data-ready={readyId ? true : undefined}>
      <button
        type="button"
        className="sx-ep-pic"
        aria-label={`Play ${called}`}
        title="Play this episode"
        onClick={onPlay}
      >
        <Thumb
          assetId={split.source_asset_id}
          ms={span.startMs + 1_000}
          durationMs={split.duration_ms}
        />
        <i>{index + 1}</i>
      </button>
      <div className="sx-ep-main">
        <input
          value={name}
          placeholder={defaultName(index)}
          aria-label={`Name of episode ${index + 1}`}
          maxLength={120}
          disabled={locked}
          onChange={(e) => onName(e.target.value)}
          onBlur={onNameDone}
        />
        <small className="sx-ep-time">
          <TimeField
            ms={span.startMs}
            label={`Where ${called} starts`}
            disabled={locked}
            onSet={onStart}
          />
          –
          <TimeField ms={span.endMs} label={`Where ${called} ends`} disabled={locked} onSet={onEnd} />
          <span>· {lengthWords(span.endMs - span.startMs)}</span>
        </small>
        <div className="sx-ep-acts">
          {index > 0 ? (
            <button
              type="button"
              className="sx-act"
              title="Play three seconds either side of where this episode starts"
              onClick={onCheck}
            >
              Check the cut
            </button>
          ) : null}
          {readyId ? (
            <>
              <a className="sx-act" href={downloadUrl(readyId, called)}>
                <IconDownload /> Download
              </a>
              <button
                type="button"
                className="sx-act sx-act-make"
                aria-expanded={making}
                onClick={() => setMaking(!making)}
              >
                Make into…
              </button>
            </>
          ) : null}
        </div>
        {readyId && making ? (
          <div className="sx-make" role="menu" aria-label={`Make ${called} into`}>
            {tasks.map((t) => (
              <button
                key={t.id}
                type="button"
                role="menuitem"
                onClick={() => onMake(t.id, readyId)}
              >
                <t.icon />
                <b>{t.name}</b>
              </button>
            ))}
          </div>
        ) : null}
      </div>
      {index > 0 ? (
        <button
          type="button"
          className="sx-join"
          disabled={locked}
          aria-label={`Join ${called} to the episode before`}
          title="Remove this cut — join with the episode before"
          onClick={onJoin}
        >
          <IconClose />
        </button>
      ) : null}
    </li>
  )
}

/**
 * An episode's start or end, typed: `10:16` or `1:02:03`, set on Enter or on leaving the
 * field, and back to what it was with Escape. A time it cannot take — not a time, or past the
 * cut on either side — is put back, with why. With no `onSet` it is the video's own start or
 * end, and is only shown.
 */
function TimeField({
  ms,
  label,
  disabled,
  onSet,
}: {
  ms: number
  label: string
  disabled: boolean
  onSet?: (ms: number) => string | null
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const [why, setWhy] = useState<string | null>(null)
  if (!onSet) return <span className="sx-time-fixed">{clock(ms)}</span>
  const commit = () => {
    if (draft === null) return
    const typed = readClock(draft)
    setDraft(null)
    if (typed === null) setWhy('Type a time, like 10:16')
    else if (typed !== ms) setWhy(onSet(typed))
  }
  return (
    <span className="sx-time-wrap">
      <input
        className="sx-time"
        value={draft ?? clock(ms)}
        size={Math.max(4, (draft ?? clock(ms)).length)}
        inputMode="numeric"
        aria-label={label}
        aria-invalid={why ? true : undefined}
        title="Type a time and press Enter — it lands on the nearest place the video can be cut"
        disabled={disabled}
        onChange={(e) => {
          setDraft(e.target.value)
          setWhy(null)
        }}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === 'Enter') e.currentTarget.blur()
          if (e.key === 'Escape') {
            setDraft(null)
            setWhy(null)
            e.currentTarget.blur()
          }
        }}
      />
      {why ? (
        <em className="sx-time-why" role="alert">
          {why}
        </em>
      ) : null}
    </span>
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
  onShow,
}: {
  split: SplitOut
  cuts: number[]
  spans: Span[]
  now: number
  locked: boolean
  onCuts: (cuts: number[]) => void
  onJoin: (startMs: number) => void
  onSeek: (ms: number) => void
  /** Holds the video still on a moment: where a cut being moved now is. */
  onShow: (ms: number) => void
}) {
  const box = useRef<HTMLDivElement>(null)
  const [dragging, setDragging] = useState<number | null>(null)
  //: Where a press on a cut began, and whether it has moved since: a press that never moved
  //: is a click, which plays the moments around the cut rather than moving it.
  const pressed = useRef<{ x: number; moved: boolean }>({ x: 0, moved: false })
  const [peek, setPeek] = useState<number | null>(null)
  const total = Math.max(1, split.duration_ms)
  const pct = (ms: number) => `${(100 * ms) / total}%`

  const msAt = (clientX: number) => {
    const r = box.current?.getBoundingClientRect()
    if (!r || r.width <= 0) return 0
    return Math.round(Math.min(1, Math.max(0, (clientX - r.left) / r.width)) * total)
  }

  const moveTo = (i: number, ms: number) => {
    const at = snap(ms, split.keyframes)
    const next = [...cuts]
    next[i] = at
    onCuts(next)
    //: The picture goes with it — dragged or stepped — so the frame it would cut on is the
    //: one in view, and the playhead sits on the knob.
    onShow(at)
  }

  const step = (i: number, dir: 1 | -1) => {
    const ks = split.keyframes
    const c = cuts[i]!
    const k = dir > 0 ? ks.find((x) => x > c) : [...ks].reverse().find((x) => x < c)
    if (k !== undefined && k > 0 && k < total) moveTo(i, k)
  }

  /** A dragged cut follows the pointer — once it has moved past a click's wobble. */
  const drag = (i: number, clientX: number) => {
    if (!pressed.current.moved && Math.abs(clientX - pressed.current.x) < DRAG_START_PX) return
    pressed.current.moved = true
    moveTo(i, msAt(clientX))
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
            drag(dragging, e.clientX)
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
            aria-label={`Cut at ${clock(c)}. Enter plays around it, arrow keys move it, Delete removes it.`}
            title={`Cut at ${clock(c)} — click to play around it, drag to move`}
            onPointerDown={(e) => {
              if (locked) return
              e.preventDefault()
              //: Selected by the press, which `preventDefault` would otherwise keep from
              //: focusing it: the arrow keys then step it, and Delete removes it.
              e.currentTarget.focus()
              e.currentTarget.setPointerCapture(e.pointerId)
              pressed.current = { x: e.clientX, moved: false }
              setDragging(i)
            }}
            onPointerMove={(e) => {
              if (dragging === i) drag(i, e.clientX)
            }}
            onClick={() => {
              //: Clicked, not dragged (or Enter): from just before the cut, so both sides of it
              //: play — the frames into it and the ones after.
              if (!pressed.current.moved) onSeek(Math.max(0, c - LEAD_IN_MS))
              pressed.current.moved = false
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
            <span className="sx-peek-pic">
              <Thumb assetId={split.source_asset_id} ms={peek} durationMs={total} />
            </span>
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

/** A title as it reads: one made from a file name before titles were tidied keeps no underscores. */
const shownTitle = (title: string) => title.replace(/_+/g, ' ')

function Back({ onBack }: { onBack: () => void }) {
  return (
    <button type="button" className="sx-back" onClick={onBack}>
      ← All splits
    </button>
  )
}
