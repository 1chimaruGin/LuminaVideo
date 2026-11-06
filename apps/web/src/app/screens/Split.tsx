/**
 * Split into episodes: a long video cut into parts, each a video of its own to download or
 * start a project from.
 *
 * Two views on one address. `#/split` is the way in — upload a video, or open one split before
 * — and `#/split?id=<id>` is one split: measured on the server (the pauses in its speech and
 * its keyframes), then the cuts placed here and the episodes written there. The cut rules are
 * `../split.ts`, the server's own (`domain/split.py`), so a dragged cut lands where it will
 * really be cut.
 */
import { useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react'

import type { SplitOut } from '@lumina/client'
import { downloadUrl } from '../../api/client'
import { messageOf } from '../../api/errors'
import { useMediaLinkState } from '../../api/media'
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
import type { Studio } from '../live'
import { IconClose, IconPlay, IconScissors, IconTrash, IconUpload } from '../icons'
import { View } from '../Shell'
import { defaultName, episodes, snap, suggest, type Span } from '../split'
import { ago } from '../time'
import { SaveButton } from './Deliver'

/** `h:mm:ss` past an hour, `m:ss` under — the lengths here run to hours. */
export function clock(ms: number): string {
  const total = Math.max(0, Math.round(ms / 1000))
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const sec = String(total % 60).padStart(2, '0')
  return h ? `${h}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`
}

/** The split this address names, if any: `#/split?id=<uuid>`. */
function idInAddress(): string | null {
  return /[?&]id=([0-9a-f-]{36})/.exec(window.location.hash)?.[1] ?? null
}

const STATE_WORDS: Record<SplitOut['state'], string> = {
  scanning: 'Measuring',
  ready: 'Ready to cut',
  cutting: 'Cutting',
  done: 'Done',
  failed: 'Stopped',
}

export function Split({ s }: { s: Studio }) {
  const [openId, setOpenId] = useState<string | null>(idInAddress)
  //: The browser's back and forward move between the list and a split, like any screen.
  useEffect(() => {
    const read = () => setOpenId(idInAddress())
    window.addEventListener('popstate', read)
    return () => window.removeEventListener('popstate', read)
  }, [])
  const open = (id: string | null) => {
    setOpenId(id)
    try {
      window.history.pushState({ screen: 'split', projectId: null }, '', id ? `#/split?id=${id}` : '#/split')
    } catch {
      /* a sandboxed frame can refuse; the view still changes */
    }
  }
  return <View>{openId ? <OneSplit id={openId} s={s} onBack={() => open(null)} /> : <Splits onOpen={open} />}</View>
}

// ------------------------------------------------------------------ the way in

function Splits({ onOpen }: { onOpen: (id: string) => void }) {
  const list = useSplits()
  const upload = useUpload()
  const start = useStartSplit()
  const remove = useDeleteSplit()
  const [title, setTitle] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  //: The split whose delete is being confirmed — its files go with it, so it is asked first.
  const [confirming, setConfirming] = useState<string | null>(null)
  const busy = upload.isPending || start.isPending

  const take = async (file: File) => {
    setProblem(null)
    try {
      const sent = await upload.mutateAsync(file)
      const made = await start.mutateAsync({
        asset_id: sent.asset_id,
        title: title.trim() || file.name.replace(/\.[^.]+$/, ''),
      })
      onOpen(made.id)
    } catch (err) {
      setProblem(messageOf(err, 'That video could not be split. Try another.'))
    }
  }
  const pct = upload.progress ? Math.floor((upload.progress.sent / upload.progress.total) * 100) : null

  return (
    <div className="sp">
      <header className="sp-head">
        <h1>Split into episodes</h1>
        <p>
          Upload a long video and choose where each episode ends. Each one becomes a video of its
          own, to download or to start a subtitle, dub or recap from.
        </p>
      </header>

      <section className="sp-new card" aria-label="A new video to split">
        <label className="sp-field">
          <span>What is it called?</span>
          <input
            value={title}
            maxLength={200}
            placeholder="The name of the series"
            onChange={(e) => setTitle(e.target.value)}
            disabled={busy}
          />
        </label>
        <label className="sp-drop" data-busy={busy || undefined}>
          <IconUpload size={22} />
          <b>{busy ? (pct !== null ? `Uploading ${pct}%` : 'Starting…') : 'Choose a video'}</b>
          <small>A whole film, a stream or a compilation — any length</small>
          <input
            type="file"
            accept="video/*"
            hidden
            disabled={busy}
            onChange={(e) => {
              const file = e.target.files?.[0]
              e.target.value = ''
              if (file) void take(file)
            }}
          />
          {pct !== null ? <i className="sp-bar" style={{ inlineSize: `${pct}%` }} aria-hidden="true" /> : null}
        </label>
        {problem ? (
          <p className="sp-problem" role="alert">
            {problem}
          </p>
        ) : null}
      </section>

      {list.data?.length ? (
        <section className="sp-past" aria-label="Videos you have split">
          <h2>Split before</h2>
          <ul>
            {list.data.map((x) => (
              <li key={x.id}>
                <button type="button" className="sp-past-open" onClick={() => onOpen(x.id)}>
                  <b>{x.title}</b>
                  <small>
                    {clock(x.duration_ms)} · {x.episodes} {x.episodes === 1 ? 'episode' : 'episodes'} ·{' '}
                    {STATE_WORDS[x.state]} · {ago(x.updated_at)}
                  </small>
                </button>
                <button
                  type="button"
                  className="iconbtn"
                  aria-label={confirming === x.id ? `Cancel deleting ${x.title}` : `Delete ${x.title}`}
                  title={x.state === 'cutting' ? 'Wait until the episodes are cut' : 'Delete'}
                  disabled={remove.isPending || x.state === 'cutting'}
                  onClick={() => setConfirming(confirming === x.id ? null : x.id)}
                >
                  <IconTrash size={16} />
                </button>
                {confirming === x.id ? (
                  <div className="sp-sure" role="alertdialog" aria-label={`Delete ${x.title}?`}>
                    <b>Delete this?</b>
                    <small>
                      The long video and its episodes are deleted to free the space. Episodes you
                      started a project from are kept.
                    </small>
                    <span>
                      <button type="button" className="btn" onClick={() => setConfirming(null)}>
                        Keep
                      </button>
                      <button
                        type="button"
                        className="btn sp-bad"
                        disabled={remove.isPending}
                        onClick={() =>
                          remove.mutate(x.id, {
                            onSuccess: () => setConfirming(null),
                            onError: (err) => setProblem(messageOf(err, 'That split was not deleted. Try again.')),
                          })
                        }
                      >
                        Delete
                      </button>
                    </span>
                  </div>
                ) : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  )
}

// ------------------------------------------------------------------ one split

function OneSplit({ id, s, onBack }: { id: string; s: Studio; onBack: () => void }) {
  const q = useSplit(id)
  const rescan = useRescanSplit()
  const split = q.data

  if (q.isError) {
    return (
      <div className="sp">
        <BackRow onBack={onBack} />
        <p className="sp-problem" role="alert">
          {messageOf(q.error, 'This split could not be opened.')}
        </p>
      </div>
    )
  }
  if (!split) {
    return (
      <div className="sp">
        <BackRow onBack={onBack} />
        <p className="sp-wait">Opening…</p>
      </div>
    )
  }
  const measured = split.keyframes.length > 0 || split.pauses.length > 0
  return (
    <div className="sp">
      <BackRow onBack={onBack} />
      <header className="sp-head">
        <h1>{split.title}</h1>
        <p>
          {clock(split.duration_ms)} long ·{' '}
          {split.state === 'scanning'
            ? 'finding the pauses in speech and the places it can be cut'
            : `${split.episodes.length} ${split.episodes.length === 1 ? 'episode' : 'episodes'}`}
        </p>
      </header>
      {split.state === 'scanning' ? (
        <p className="sp-wait" role="status">
          <span className="spinner" aria-hidden="true" /> Measuring the video. A long one takes a minute or two.
        </p>
      ) : split.state === 'failed' && !measured ? (
        <div className="sp-problem" role="alert">
          <p>{split.error ?? 'Measuring this video did not finish.'}</p>
          <button type="button" className="btn" disabled={rescan.isPending} onClick={() => rescan.mutate(split.id)}>
            Try again
          </button>
        </div>
      ) : (
        <Cutting key={split.id} split={split} s={s} />
      )}
    </div>
  )
}

function BackRow({ onBack }: { onBack: () => void }) {
  return (
    <button type="button" className="linky sp-back" onClick={onBack}>
      ← All splits
    </button>
  )
}

/** The cuts as the server last saved them. */
const savedCuts = (split: SplitOut) => split.episodes.slice(1).map((e) => e.start_ms)
const savedNames = (split: SplitOut) => split.episodes.map((e) => e.name)
const same = (a: readonly (number | string)[], b: readonly (number | string)[]) =>
  a.length === b.length && a.every((x, i) => x === b[i])

function Cutting({ split, s }: { split: SplitOut; s: Studio }) {
  const setEpisodes = useSetEpisodes()
  const cut = useCutSplit()
  const [cuts, setCuts] = useState<number[]>(() => savedCuts(split))
  const [names, setNames] = useState<string[]>(() => savedNames(split))
  const [problem, setProblem] = useState<string | null>(null)
  const [at, setAt] = useState(0)
  const [every, setEvery] = useState(10)
  const [by, setBy] = useState<'minutes' | 'parts'>('minutes')
  const video = useRef<HTMLVideoElement>(null)
  const duration = split.duration_ms
  const working = splitBusy(split.state)

  //: The server's answer replaces the local one whenever there is nothing unsaved to lose:
  //: after a save, after a cut finishes, after another tab changed it.
  //: As a set, in order: a cut added at the end of the list or dropped on another is the
  //: same cut, and not a change to save.
  const dirtyCuts = !same(
    [...new Set(cuts)].sort((a, b) => a - b),
    savedCuts(split),
  )
  const dirtyNames = !same(names.map((n, i) => n.trim() || defaultName(i)), savedNames(split))
  const saved = useRef(split.updated_at)
  useEffect(() => {
    if (saved.current === split.updated_at) return
    saved.current = split.updated_at
    setCuts(savedCuts(split))
    setNames(savedNames(split))
  }, [split])

  const spans = useMemo(() => episodes(cuts, duration), [cuts, duration])
  const invalid = typeof spans === 'string' ? spans : null
  const shown: Span[] = typeof spans === 'string' ? [] : spans
  const fileOf = (span: Span) =>
    split.episodes.find((e) => e.start_ms === span.startMs && e.end_ms === span.endMs && e.asset_id) ?? null
  //: Removing a cut joins the episode it starts onto the one before. That episode's name goes
  //: with its cut, so every later episode keeps the name typed for it rather than taking the
  //: one before's. With the list in error there are no episodes to match, only the cut to drop.
  const removeCut = (ms: number) => {
    const at = Math.round(ms)
    const joined = shown.findIndex((span) => span.startMs === at)
    setCuts((was) => was.filter((c) => Math.round(c) !== at))
    if (joined > 0) setNames((was) => was.filter((_, j) => j !== joined))
  }

  const link = useMediaLinkState(split.source_proxy_asset_id ?? split.source_asset_id).link
  const seek = (ms: number, play = false) => {
    const el = video.current
    if (!el) return
    el.currentTime = ms / 1000
    setAt(ms)
    if (play) void el.play().catch(() => {})
  }

  const save = async () => {
    const got = await setEpisodes.mutateAsync({
      id: split.id,
      body: { cuts, names: shown.map((_, i) => names[i]?.trim() ?? '') },
    })
    saved.current = got.updated_at
    setCuts(savedCuts(got))
    setNames(savedNames(got))
    return got
  }
  const run = async () => {
    setProblem(null)
    try {
      if (dirtyCuts || dirtyNames) await save()
      await cut.mutateAsync(split.id)
    } catch (err) {
      setProblem(messageOf(err, 'The episodes could not be cut. Try again.'))
    }
  }
  //: A name typed after the cut is kept without cutting again: the file is the same.
  const keepNames = () => {
    if (dirtyNames && !dirtyCuts && !working) {
      save().catch((err) => setProblem(messageOf(err, 'That name was not saved. Try again.')))
    }
  }

  const written = split.episodes.filter((e) => e.asset_id).length
  const allCut = !dirtyCuts && split.state === 'done'

  return (
    <>
      <div className="sp-stage">
        <video
          ref={video}
          src={link?.url}
          crossOrigin={link?.cors ?? 'use-credentials'}
          controls
          playsInline
          onTimeUpdate={(e) => setAt(Math.round(e.currentTarget.currentTime * 1000))}
          onSeeked={(e) => setAt(Math.round(e.currentTarget.currentTime * 1000))}
        />
      </div>

      <div className="sp-suggest" role="group" aria-label="Suggest cuts">
        <span>Cut into</span>
        <select
          value={by}
          aria-label="How to cut"
          onChange={(e) => setBy(e.target.value === 'parts' ? 'parts' : 'minutes')}
          disabled={working}
        >
          <option value="minutes">episodes of about</option>
          <option value="parts">this many episodes</option>
        </select>
        <input
          type="number"
          min={1}
          max={by === 'parts' ? 200 : 600}
          value={every}
          aria-label={by === 'parts' ? 'Number of episodes' : 'Minutes per episode'}
          onChange={(e) => setEvery(Math.max(1, Math.round(Number(e.target.value) || 1)))}
          disabled={working}
        />
        {by === 'minutes' ? <span>minutes</span> : null}
        <button
          type="button"
          className="btn"
          disabled={working}
          onClick={() =>
            setCuts(
              suggest(
                duration,
                split.pauses,
                split.keyframes,
                by === 'parts' ? { parts: every } : { everyMs: every * 60_000 },
              ),
            )
          }
        >
          Suggest
        </button>
        <span className="sp-grow" />
        <button
          type="button"
          className="btn"
          disabled={working}
          title="Add a cut where the video is now, on the nearest place it can be cut"
          onClick={() => setCuts((was) => [...was, snap(at, split.keyframes)])}
        >
          <IconScissors size={16} /> Cut here
        </button>
      </div>

      <Timeline
        duration={duration}
        pauses={split.pauses}
        keyframes={split.keyframes}
        cuts={cuts}
        at={at}
        disabled={working}
        onCuts={setCuts}
        onRemove={removeCut}
        onSeek={(ms) => seek(ms)}
      />

      {invalid ? (
        <p className="sp-problem" role="alert">
          {invalid}
        </p>
      ) : null}

      <ol className="sp-episodes" aria-label="Episodes">
        {shown.map((span, i) => {
          const file = fileOf(span)
          const name = names[i] ?? ''
          const called = name.trim() || defaultName(i)
          return (
            <li key={`${span.startMs}-${span.endMs}`} data-cut={file ? true : undefined}>
              <button
                type="button"
                className="iconbtn"
                aria-label={`Play ${called}`}
                title="Play from its start"
                onClick={() => seek(span.startMs, true)}
              >
                <IconPlay size={14} />
              </button>
              <input
                className="sp-name"
                value={name}
                placeholder={defaultName(i)}
                aria-label={`Name of episode ${i + 1}`}
                maxLength={120}
                disabled={working}
                onChange={(e) => setNames((was) => Object.assign([...was], { [i]: e.target.value }))}
                onBlur={keepNames}
              />
              <span className="sp-when">
                {clock(span.startMs)}–{clock(span.endMs)}
              </span>
              <span className="sp-long">{clock(span.endMs - span.startMs)}</span>
              {file?.asset_id && !dirtyCuts ? (
                <span className="sp-acts">
                  <SaveButton
                    icon={false}
                    file={{
                      id: file.asset_id,
                      watch: '',
                      save: downloadUrl(file.asset_id, `${split.title} - ${called}`),
                      name: `${split.title} - ${called}.mp4`,
                    }}
                  >
                    Download
                  </SaveButton>
                  <button
                    type="button"
                    className="btn primary"
                    onClick={() => {
                      s.setStartFrom({
                        assetId: file.asset_id!,
                        title: `${split.title} · ${called}`,
                        ms: span.endMs - span.startMs,
                      })
                      s.go('start')
                    }}
                  >
                    Start a project
                  </button>
                </span>
              ) : null}
              {i > 0 ? (
                <button
                  type="button"
                  className="iconbtn sp-join"
                  aria-label={`Remove the cut before ${called}, joining it to ${names[i - 1]?.trim() || defaultName(i - 1)}`}
                  title="Remove this cut — join with the episode before"
                  disabled={working}
                  onClick={() => removeCut(span.startMs)}
                >
                  <IconClose size={14} />
                </button>
              ) : null}
            </li>
          )
        })}
      </ol>

      <div className="sp-go">
        {problem || split.error ? (
          <p className="sp-problem" role="alert">
            {problem ?? split.error}
          </p>
        ) : null}
        {split.state === 'cutting' ? (
          <p className="sp-wait" role="status">
            <span className="spinner" aria-hidden="true" /> Cutting episode {Math.min(written + 1, shown.length)} of{' '}
            {shown.length}…
          </p>
        ) : allCut ? (
          <p className="sp-done">
            Every episode is cut. Download them, or start a project from any one.
          </p>
        ) : null}
        <button
          type="button"
          className="btn primary"
          disabled={working || Boolean(invalid) || !shown.length || allCut || setEpisodes.isPending || cut.isPending}
          onClick={() => void run()}
        >
          <IconScissors size={16} /> Split into {shown.length} {shown.length === 1 ? 'episode' : 'episodes'}
        </button>
      </div>
    </>
  )
}

// ------------------------------------------------------------------ the timeline

/**
 * The whole video as one bar: its pauses tinted, the cuts as handles to drag, the playhead.
 *
 * A dragged cut snaps to a keyframe as it moves — where it will really be cut — and a cut
 * focused by keyboard steps keyframe by keyframe with the arrows, and goes with Delete — through
 * `onRemove` rather than `onCuts`, so the episodes' names follow it. The pointer's way to remove
 * one is the button on the episode it starts, not a gesture on a handle that is also dragged.
 */
function Timeline({
  duration,
  pauses,
  keyframes,
  cuts,
  at,
  disabled,
  onCuts,
  onRemove,
  onSeek,
}: {
  duration: number
  pauses: number[][]
  keyframes: number[]
  cuts: number[]
  at: number
  disabled: boolean
  onCuts: (cuts: number[]) => void
  onRemove: (ms: number) => void
  onSeek: (ms: number) => void
}) {
  const bar = useRef<HTMLDivElement>(null)
  const dragging = useRef<number | null>(null)
  const pct = (ms: number) => `${(Math.min(Math.max(ms, 0), duration) / Math.max(duration, 1)) * 100}%`

  //: Where on the bar a pointer is, in ms — counted from the inline start, so a right-to-left
  //: page reads the bar from the right, as it draws it.
  const msAt = (clientX: number) => {
    const el = bar.current
    if (!el) return 0
    const r = el.getBoundingClientRect()
    const rtl = getComputedStyle(el).direction === 'rtl'
    const share = (rtl ? r.right - clientX : clientX - r.left) / Math.max(r.width, 1)
    return Math.round(Math.min(Math.max(share, 0), 1) * duration)
  }
  const move = (i: number, ms: number) => onCuts(Object.assign([...cuts], { [i]: snap(ms, keyframes) }))
  const step = (i: number, dir: -1 | 1) => {
    const now = cuts[i]!
    const next = dir > 0 ? keyframes.find((k) => k > now) : [...keyframes].reverse().find((k) => k < now)
    if (next !== undefined) onCuts(Object.assign([...cuts], { [i]: next }))
  }

  return (
    <div className="sp-timeline">
      <div
        ref={bar}
        className="sp-bar-track"
        role="group"
        aria-label="The whole video, with its cuts"
        onPointerDown={(e) => {
          if ((e.target as HTMLElement).closest('.sp-cut')) return
          onSeek(msAt(e.clientX))
        }}
      >
        {pauses.map(([a, b]) => (
          <i
            key={`${a}-${b}`}
            className="sp-pause"
            style={{ insetInlineStart: pct(a!), inlineSize: `calc(${pct(b!)} - ${pct(a!)})` }}
            aria-hidden="true"
          />
        ))}
        <i className="sp-head-line" style={{ insetInlineStart: pct(at) }} aria-hidden="true" />
        {cuts.map((c, i) => (
          <button
            key={i}
            type="button"
            className="sp-cut"
            style={{ insetInlineStart: pct(c) }}
            disabled={disabled}
            aria-label={`Cut at ${clock(c)}. Arrow keys move it, Delete removes it.`}
            title={`Cut at ${clock(c)} — drag to move`}
            onPointerDown={(e: ReactPointerEvent<HTMLButtonElement>) => {
              e.currentTarget.setPointerCapture(e.pointerId)
              dragging.current = i
            }}
            onPointerMove={(e) => {
              if (dragging.current === i) move(i, msAt(e.clientX))
            }}
            onPointerUp={(e) => {
              if (dragging.current === i) onSeek(cuts[i]!)
              dragging.current = null
              e.currentTarget.releasePointerCapture(e.pointerId)
            }}
            onKeyDown={(e) => {
              if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
                e.preventDefault()
                const rtl = getComputedStyle(e.currentTarget).direction === 'rtl'
                step(i, (e.key === 'ArrowRight') !== rtl ? 1 : -1)
              } else if (e.key === 'Delete' || e.key === 'Backspace') {
                e.preventDefault()
                onRemove(c)
              }
            }}
          />
        ))}
      </div>
      <div className="sp-ticks" aria-hidden="true">
        <span>0:00</span>
        <span>{clock(duration / 2)}</span>
        <span>{clock(duration)}</span>
      </div>
      <p className="sp-hint">
        Tinted stretches are pauses in speech — a cut there never lands mid-sentence. Drag a cut to
        move it, or remove it with × on the episode it starts; click the bar to look at a moment.
      </p>
    </div>
  )
}
