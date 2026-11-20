/**
 * Combine videos: several made one — split episodes, earlier uploads, and files from the
 * creator's device, in the order they choose — then made into a subtitle, a dub, a recap or
 * clips like any upload. The mirror of Split, and laid out like it.
 *
 * The joining is the server's (`stages.combine`): episodes of one split are joined as they
 * are, in seconds; videos of different shapes are made alike first, which takes minutes. The
 * page asks again every two seconds until it is done (`useCombine`).
 *
 * One address for the page and one per combined video: `#/combine`, `#/combine?id=<id>`.
 */
import { useEffect, useRef, useState } from 'react'

import type { CombineOut, CombineSourceOut } from '@lumina/client'

import { assetUrl, downloadUrl } from '../../api/client'
import { messageOf } from '../../api/errors'
import {
  combineBusy,
  useCombine,
  useCombineSources,
  useCombines,
  useDeleteCombine,
  useRecombine,
  useStartCombine,
  useUpload,
} from '../../api/queries'
import type { Studio } from '../../app/live'
import { ago, formatLength } from '../../app/time'
import { IconCombine, IconDownload, IconTrash, IconUpload } from '../../ui/icons'
import { OFFERS, startTask } from '../home/tasks'
import { Thumb, useStripAspect } from '../split/Thumb'
import { STRIP_FRAMES, clock, frameAt, lengthWords } from '../split/view'
import {
  KIND_NAME,
  MAX_PARTS,
  combineHash,
  combineIdFrom,
  defaultTitle,
  dropAt,
  keptMs,
  kindWords,
  locate,
  moveTo,
  moved,
  problem,
  spanOf,
  startsOf,
  totalMs,
  trimmed,
  type Pick,
} from './view'
import '../split/split.css'
import './combine.css'

export function Combine({ s }: { s: Studio }) {
  const [id, setId] = useState<string | null>(() => combineIdFrom(window.location.hash))

  //: The address names the combined video open, so a reload or a shared link comes back to it.
  useEffect(() => {
    const want = combineHash(id)
    if (window.location.hash === want) return
    try {
      window.history.replaceState({ screen: 'combine', projectId: s.projectId }, '', want)
    } catch {
      //: A sandboxed frame can refuse; the page still works, the address just does not follow.
    }
  }, [id, s.projectId])

  if (id) return <One key={id} s={s} id={id} onBack={() => setId(null)} />
  return <Start onStarted={setId} />
}

// ----------------------------------------------------------------------------- choosing

let keys = 0
/** A video to put in the order: kept whole unless a trim is given, played from its light copy
 *  where it has one. */
type New = {
  assetId: string
  title: string
  durationMs: number
  kind: Pick['kind']
  playId?: string | null
  inMs?: number
  outMs?: number
}
const keyed = (p: New): Pick => ({
  key: `p${++keys}`,
  assetId: p.assetId,
  playId: p.playId ?? p.assetId,
  title: p.title,
  durationMs: p.durationMs,
  inMs: p.inMs ?? 0,
  outMs: p.outMs ?? p.durationMs,
  kind: p.kind,
})

type Asked = {
  asset_ids: string[]
  titles: string[]
  spans: ([number, number] | null)[]
  title: string
}

/** The page with nothing open: the videos to combine, in order, and the ones combined before. */
function Start({ onStarted }: { onStarted: (id: string) => void }) {
  const start = useStartCombine()
  return (
    <div className="sx cx">
      <header className="sx-head">
        <span className="sx-eyebrow">Combine</span>
        <h1>Combine videos</h1>
        <p>
          Episodes you split, videos you uploaded and clips from your device, joined into one video
          in the order you choose — then made into a subtitle, a dub, a recap or clips.
        </p>
      </header>
      <Editor
        go="Combine"
        busy={start.isPending}
        onGo={async (asked) => onStarted((await start.mutateAsync(asked)).id)}
      />
      <Before onOpen={onStarted} />
    </div>
  )
}

/**
 * The order and the videos to add to it: for a new combined video, and for one combined
 * before, opened again with what it was made of (`from`).
 *
 * Each row is dragged to where it goes — dropped on the first half of a row it lands before
 * it, on the second half after it — or moved a place at a time with its arrows, which are
 * also what a keyboard and a phone use: a browser's drag and drop is a mouse's alone.
 */
function Editor({
  from,
  title: named = '',
  go,
  busy,
  onGo,
  onCancel,
}: {
  from?: Pick[]
  title?: string
  go: string
  busy: boolean
  onGo: (asked: Asked) => Promise<void>
  onCancel?: () => void
}) {
  const sources = useCombineSources()
  const upload = useUpload()
  const [picks, setPicks] = useState<Pick[]>(from ?? [])
  const [title, setTitle] = useState(named)
  const [failed, setFailed] = useState<string | null>(null)
  const [sending, setSending] = useState<string | null>(null)
  //: The row being dragged, and where it would land: `[over, after]`.
  const [dragging, setDragging] = useState<number | null>(null)
  const [landing, setLanding] = useState<[number, boolean] | null>(null)

  //: The part chosen on the lane — the one its trim handles show on.
  const [chosen, setChosen] = useState<string | null>(null)

  const add = (p: New) => {
    setFailed(null)
    setPicks((was) => (was.length >= MAX_PARTS ? was : [...was, keyed(p)]))
  }

  //: A file from the device goes up as soon as it is chosen, and joins the order once it has.
  const fromDevice = async (files: FileList | null) => {
    for (const file of Array.from(files ?? [])) {
      setSending(file.name)
      try {
        const sent = await upload.mutateAsync(file)
        add({
          assetId: sent.asset_id,
          title: file.name.replace(/\.[^.]+$/, ''),
          durationMs: sent.duration_ms ?? 0,
          kind: 'device',
        })
      } catch (err) {
        setFailed(messageOf(err, `${file.name} could not be uploaded. Try again.`))
      }
    }
    setSending(null)
  }

  const blocked = problem(picks)
  const submit = async () => {
    setFailed(null)
    try {
      await onGo({
        asset_ids: picks.map((p) => p.assetId),
        titles: picks.map((p) => p.title),
        spans: picks.map(spanOf),
        title: title.trim(),
      })
    } catch (err) {
      setFailed(messageOf(err, 'Those videos could not be combined. Try again.'))
    }
  }

  const pct = upload.progress
    ? Math.round((100 * upload.progress.sent) / Math.max(1, upload.progress.total))
    : null

  const drop = () => {
    if (dragging !== null && landing) {
      setPicks(moveTo(picks, dragging, dropAt(dragging, landing[0], landing[1])))
    }
    setDragging(null)
    setLanding(null)
  }

  return (
    <>
      {picks.length ? (
        <Preview
          picks={picks}
          chosen={chosen}
          onChoose={setChosen}
          onTrim={(key, side, ms) =>
            setPicks((was) => was.map((x) => (x.key === key ? trimmed(x, side, ms) : x)))
          }
        />
      ) : null}
      <div className="cx-work">
        <section className="sx-panel cx-order" aria-label="The order they play in">
          <h2>
            In this order <small>{picks.length ? `${picks.length} · ${clock(totalMs(picks))}` : ''}</small>
          </h2>
          {picks.length ? (
            <ol className="cx-list" data-dragging={dragging !== null || undefined}>
              {picks.map((p, i) => (
                <li
                  key={p.key}
                  className="cx-item"
                  draggable
                  data-dragged={dragging === i || undefined}
                  data-land={
                    dragging !== null && landing?.[0] === i
                      ? landing[1]
                        ? 'after'
                        : 'before'
                      : undefined
                  }
                  onDragStart={(e) => {
                    //: Not from the name field: dragging there selects its words.
                    if ((e.target as HTMLElement).closest('input')) {
                      e.preventDefault()
                      return
                    }
                    e.dataTransfer.effectAllowed = 'move'
                    e.dataTransfer.setData('text/plain', p.title)
                    setDragging(i)
                  }}
                  onDragOver={(e) => {
                    if (dragging === null) return
                    e.preventDefault()
                    e.dataTransfer.dropEffect = 'move'
                    const box = e.currentTarget.getBoundingClientRect()
                    const after = e.clientY > box.top + box.height / 2
                    if (landing?.[0] !== i || landing[1] !== after) setLanding([i, after])
                  }}
                  onDrop={(e) => {
                    e.preventDefault()
                    drop()
                  }}
                  onDragEnd={() => {
                    setDragging(null)
                    setLanding(null)
                  }}
                >
                  <span className="cx-grip" aria-hidden="true" title="Drag to move">
                    ⋮⋮
                  </span>
                  <i className="cx-n">{i + 1}</i>
                  <span className="cx-pic">
                    <Thumb assetId={p.assetId} ms={p.inMs + keptMs(p) * 0.3} durationMs={p.durationMs} />
                  </span>
                  <span className="cx-text">
                    <input
                      value={p.title}
                      aria-label={`Name of video ${i + 1}`}
                      maxLength={120}
                      onChange={(e) =>
                        setPicks(picks.map((x) => (x.key === p.key ? { ...x, title: e.target.value } : x)))
                      }
                    />
                    <small>
                      {kindWords(p.kind)} · {lengthWords(keptMs(p))}
                      {spanOf(p) ? ` · trimmed to ${clock(p.inMs)}–${clock(p.outMs)}` : ''}
                    </small>
                  </span>
                  <span className="cx-moves">
                    <button
                      type="button"
                      className="cx-move"
                      aria-label={`Move ${p.title} earlier`}
                      disabled={i === 0}
                      onClick={() => setPicks(moved(picks, i, -1))}
                    >
                      ↑
                    </button>
                    <button
                      type="button"
                      className="cx-move"
                      aria-label={`Move ${p.title} later`}
                      disabled={i === picks.length - 1}
                      onClick={() => setPicks(moved(picks, i, 1))}
                    >
                      ↓
                    </button>
                    <button
                      type="button"
                      className="cx-move"
                      aria-label={`Take ${p.title} out`}
                      onClick={() => setPicks(picks.filter((x) => x.key !== p.key))}
                    >
                      ×
                    </button>
                  </span>
                </li>
              ))}
            </ol>
          ) : (
            <p className="cx-empty">Add videos from the right — or from your device — and put them in order.</p>
          )}

          <label className="cx-device">
            <span className="sx-act">
              <IconUpload /> {sending ? `Uploading ${sending}${pct !== null && pct < 100 ? ` · ${pct}%` : '…'}` : 'Add from your device'}
            </span>
            <input
              type="file"
              accept="video/*"
              multiple
              hidden
              disabled={Boolean(sending)}
              onChange={(e) => {
                const files = e.target.files
                void fromDevice(files).finally(() => {
                  e.target.value = ''
                })
              }}
            />
          </label>

          <div className="cx-go">
            <input
              value={title}
              placeholder={picks.length ? defaultTitle(picks.length) : 'Name the new video'}
              aria-label="Name of the combined video"
              maxLength={200}
              onChange={(e) => setTitle(e.target.value)}
            />
            {onCancel ? (
              <button type="button" className="ui-chip" disabled={busy} onClick={onCancel}>
                Cancel
              </button>
            ) : null}
            <button
              type="button"
              className="ui-go"
              disabled={Boolean(blocked) || busy || Boolean(sending)}
              title={blocked ?? undefined}
              onClick={() => void submit()}
            >
              {busy ? 'Starting…' : go}
            </button>
          </div>
          {failed ? (
            <p className="sx-problem" role="alert">
              {failed}
            </p>
          ) : picks.length === 1 ? (
            <p className="cx-hint">{blocked}</p>
          ) : null}
        </section>

        <Shelf
          sources={sources.data ?? []}
          loading={sources.isPending}
          full={picks.length >= MAX_PARTS}
          onAdd={(x) =>
            add({
              assetId: x.asset_id,
              playId: x.proxy_asset_id,
              title: x.title,
              durationMs: x.duration_ms,
              kind: x.kind,
            })
          }
        />
      </div>
    </>
  )
}

// ----------------------------------------------------------------------------- preview

/** Lane height in px: the filmstrip's tiles are this tall. */
const LANE_H = 56
/** How far an arrow key moves a trim edge, and with Shift. */
const NUDGE_MS = 100
const NUDGE_FAR_MS = 1_000

/**
 * The combined video as it will be, before it is made: the parts played one after another,
 * each from where it is trimmed to where it ends, and below them a lane — each part a block of
 * its own frames as long as what it keeps, its edges dragged to trim it as a clip is in the
 * editor's video lane. Clicking the lane plays from there.
 *
 * One video element per part, swapped as the playhead crosses into the next: the parts are
 * different files, and a part is often the same file as the one before (two stretches of one
 * episode), which a changed `src` would not reload.
 */
function Preview({
  picks,
  chosen,
  onChoose,
  onTrim,
}: {
  picks: Pick[]
  chosen: string | null
  onChoose: (key: string) => void
  onTrim: (key: string, side: 'in' | 'out', ms: number) => void
}) {
  const video = useRef<HTMLVideoElement>(null)
  const lane = useRef<HTMLDivElement>(null)
  const [cur, setCur] = useState(0)
  const [at, setAt] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [laneW, setLaneW] = useState(0)
  //: Where the next part loaded starts playing (ms of its own video), and whether it plays.
  const pending = useRef<{ ms: number; play: boolean } | null>(null)

  const total = Math.max(1, totalMs(picks))
  const starts = startsOf(picks)
  const index = Math.min(cur, picks.length - 1)
  const part = picks[index]!

  useEffect(() => {
    const el = lane.current
    if (!el) return
    const watch = new ResizeObserver(() => setLaneW(el.clientWidth))
    watch.observe(el)
    setLaneW(el.clientWidth)
    return () => watch.disconnect()
  }, [])

  /** Play, or show, the combined video from `ms`. */
  const seek = (ms: number, play = playing) => {
    const hit = locate(picks, ms)
    const v = video.current
    if (!hit) return
    const p = picks[hit.index]!
    setAt(starts[hit.index]! + hit.offset)
    if (hit.index !== index || !v) {
      pending.current = { ms: p.inMs + hit.offset, play }
      setCur(hit.index)
      return
    }
    v.currentTime = (p.inMs + hit.offset) / 1000
    if (play) void v.play()
  }

  //: Read while playing once a frame, not on `timeupdate` (four times a second): a part has to
  //: stop where it was trimmed, not a quarter-second of cut footage later.
  useEffect(() => {
    if (!playing) return
    let raf = 0
    const tick = () => {
      const v = video.current
      if (v && part) {
        const ms = v.currentTime * 1000
        if (ms >= part.outMs - 20) {
          if (index < picks.length - 1) {
            const next = picks[index + 1]!
            pending.current = { ms: next.inMs, play: true }
            setCur(index + 1)
            setAt(starts[index + 1]!)
            return
          }
          v.pause()
          setPlaying(false)
          setAt(total)
          return
        }
        setAt(starts[index]! + Math.max(0, ms - part.inMs))
      }
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [playing, index, part, picks, starts, total])

  const toggle = () => {
    const v = video.current
    if (!v) return
    if (playing) {
      v.pause()
      setPlaying(false)
      return
    }
    setPlaying(true)
    seek(at >= total - 50 ? 0 : at, true)
  }

  /** Drag an edge of a part to trim it; the frame it lands on is shown when let go. */
  const trim = (p: Pick, side: 'in' | 'out') => (e: React.PointerEvent<HTMLElement>) => {
    const bar = lane.current
    if (!bar || e.button !== 0) return
    e.stopPropagation()
    e.preventDefault()
    onChoose(p.key)
    const el = e.currentTarget
    el.setPointerCapture(e.pointerId)
    //: Scaled as the lane is when the drag starts: a trim resizes every block after it.
    const msPerPx = total / Math.max(1, bar.getBoundingClientRect().width)
    const from = e.clientX
    const base = side === 'in' ? p.inMs : p.outMs
    let last = base
    el.onpointermove = (m) => {
      last = base + (m.clientX - from) * msPerPx
      onTrim(p.key, side, last)
    }
    el.onpointerup = el.onpointercancel = () => {
      el.onpointermove = null
      el.onpointerup = el.onpointercancel = null
      showEdge(p, side, last)
    }
  }

  /** After a trim, the frame the part now starts or ends on. */
  const showEdge = (p: Pick, side: 'in' | 'out', ms: number) => {
    const now = trimmed(p, side, ms)
    const i = picks.findIndex((x) => x.key === p.key)
    if (i < 0) return
    const before = startsOf(picks.map((x) => (x.key === p.key ? now : x)))[i]!
    window.setTimeout(
      () => seek(side === 'in' ? before : before + keptMs(now) - 120, false),
      30,
    )
  }

  return (
    <section className="sx-panel cx-preview" aria-label="Preview">
      <div className="cx-screen">
        <video
          key={part.key}
          ref={video}
          className="cx-video"
          src={assetUrl(part.playId)}
          preload="auto"
          playsInline
          onLoadedMetadata={(e) => {
            const v = e.currentTarget
            const go = pending.current ?? { ms: part.inMs, play: false }
            pending.current = null
            v.currentTime = go.ms / 1000
            if (go.play) void v.play()
          }}
          onClick={toggle}
        />
      </div>
      <div className="cx-transport">
        <button type="button" className="cx-play" aria-label={playing ? 'Pause' : 'Play'} onClick={toggle}>
          {playing ? '❚❚' : '▶'}
        </button>
        <span className="cx-clock">
          {clock(at)} / {clock(total)}
        </span>
        <small className="cx-tip">Drag a block’s edges to trim it · click the lane to play from there</small>
      </div>
      <div
        className="cx-lane"
        ref={lane}
        style={{ height: LANE_H }}
        onPointerDown={(e) => {
          const box = e.currentTarget.getBoundingClientRect()
          seek(((e.clientX - box.left) / box.width) * total)
        }}
      >
        {picks.map((p, i) => (
          <Block
            key={p.key}
            pick={p}
            index={i}
            left={(starts[i]! / total) * 100}
            width={(keptMs(p) / total) * 100}
            px={(keptMs(p) / total) * laneW}
            chosen={p.key === chosen}
            onChoose={() => onChoose(p.key)}
            onTrim={trim}
            onNudge={(side, by) => {
              const ms = (side === 'in' ? p.inMs : p.outMs) + by
              onTrim(p.key, side, ms)
              showEdge(p, side, ms)
            }}
          />
        ))}
        <i className="cx-head" style={{ insetInlineStart: `${(at / total) * 100}%` }} aria-hidden="true" />
      </div>
    </section>
  )
}

/** One part on the lane: its own frames from where it is trimmed, and its two edges. */
function Block({
  pick: p,
  index,
  left,
  width,
  px,
  chosen,
  onChoose,
  onTrim,
  onNudge,
}: {
  pick: Pick
  index: number
  left: number
  width: number
  px: number
  chosen: boolean
  onChoose: () => void
  onTrim: (p: Pick, side: 'in' | 'out') => (e: React.PointerEvent<HTMLElement>) => void
  onNudge: (side: 'in' | 'out', by: number) => void
}) {
  //: The same filmstrip the order's thumbnails use, so it is already loaded.
  const url = `${assetUrl(p.assetId)}/strip?frames=${STRIP_FRAMES}`
  const aspect = useStripAspect(url) ?? 16 / 9
  const tileW = Math.max(8, LANE_H * aspect)
  const count = Math.min(80, Math.max(1, Math.ceil(px / tileW)))
  const kept = Math.max(1, keptMs(p))
  const edge = (side: 'in' | 'out') => (
    <i
      className="cx-edge"
      data-side={side}
      role="slider"
      tabIndex={0}
      aria-label={`${side === 'in' ? 'Start' : 'End'} of ${p.title}`}
      aria-valuemin={0}
      aria-valuemax={p.durationMs}
      aria-valuenow={side === 'in' ? p.inMs : p.outMs}
      aria-valuetext={clock(side === 'in' ? p.inMs : p.outMs)}
      onPointerDown={onTrim(p, side)}
      onKeyDown={(e) => {
        if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return
        e.preventDefault()
        const by = (e.shiftKey ? NUDGE_FAR_MS : NUDGE_MS) * (e.key === 'ArrowLeft' ? -1 : 1)
        onNudge(side, by)
      }}
    />
  )
  return (
    <div
      className="cx-block"
      data-chosen={chosen || undefined}
      data-tone={index % 4}
      style={{ insetInlineStart: `${left}%`, inlineSize: `${width}%` }}
      title={`${p.title}: ${clock(p.inMs)} – ${clock(p.outMs)} of ${clock(p.durationMs)}`}
      onPointerDown={onChoose}
    >
      <span className="cx-film" aria-hidden="true">
        {Array.from({ length: count }, (_, k) => {
          //: The moment under the middle of this tile, and the strip's frame nearest it.
          const t = p.inMs + ((k + 0.5) / count) * kept
          const frame = frameAt(t, p.durationMs)
          return (
            <span
              key={k}
              style={{
                inlineSize: tileW,
                backgroundImage: `url(${url})`,
                backgroundSize: `${STRIP_FRAMES * tileW}px ${LANE_H}px`,
                backgroundPosition: `${-frame * tileW}px 0`,
              }}
            />
          )
        })}
      </span>
      <b className="cx-block-name">
        {index + 1}. {p.title}
      </b>
      {edge('in')}
      {edge('out')}
    </div>
  )
}

/** The creator's videos to choose from, by where they came from. */
function Shelf({
  sources,
  loading,
  full,
  onAdd,
}: {
  sources: CombineSourceOut[]
  loading: boolean
  full: boolean
  onAdd: (x: CombineSourceOut) => void
}) {
  const kinds = (['episode', 'upload', 'combined'] as const).filter((k) =>
    sources.some((x) => x.kind === k),
  )
  const [kind, setKind] = useState<(typeof kinds)[number] | null>(null)
  const shown = kind ?? kinds[0] ?? null
  const rows = sources.filter((x) => x.kind === shown)
  return (
    <section className="sx-panel cx-shelf" aria-label="Your videos">
      <h2>Your videos</h2>
      {kinds.length > 1 ? (
        <div className="cx-tabs" role="tablist" aria-label="Which videos">
          {kinds.map((k) => (
            <button
              key={k}
              type="button"
              role="tab"
              aria-selected={k === shown}
              onClick={() => setKind(k)}
            >
              {KIND_NAME[k]}
            </button>
          ))}
        </div>
      ) : null}
      {loading ? (
        <p className="cx-empty">Loading your videos…</p>
      ) : !rows.length ? (
        <p className="cx-empty">
          No videos yet. Split a long video into episodes, or add files from your device.
        </p>
      ) : (
        <ul className="cx-shelf-list">
          {rows.map((x) => (
            <li key={x.asset_id}>
              <button
                type="button"
                className="cx-source"
                disabled={full}
                aria-label={`Add ${x.title}`}
                title={full ? `At most ${MAX_PARTS} videos` : 'Add to the end'}
                onClick={() => onAdd(x)}
              >
                <span className="cx-pic">
                  <Thumb assetId={x.asset_id} ms={x.duration_ms * 0.3} durationMs={x.duration_ms} />
                </span>
                <span className="cx-text">
                  <b>{x.title}</b>
                  <small>
                    {lengthWords(x.duration_ms)} · {ago(x.at)}
                  </small>
                </span>
                <span className="cx-plus" aria-hidden="true">
                  +
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

// ----------------------------------------------------------------------------- one

/** A combined video: joining, or done — to watch, download and make into a task. */
function One({
  s,
  id,
  onBack,
}: {
  s: Studio
  id: string
  onBack: () => void
}) {
  const got = useCombine(id)
  const again = useRecombine()
  const [making, setMaking] = useState(false)
  const [editing, setEditing] = useState(false)
  const c = got.data
  const tasks = OFFERS.filter((t) => ['subtitle_only', 'dub', 'recap', 'clip_long_video'].includes(t.id))

  if (got.isError) {
    return (
      <div className="sx cx">
        <button type="button" className="sx-back" onClick={onBack}>
          ← Combine videos
        </button>
        <p className="sx-problem" role="alert">
          {messageOf(got.error, 'That combined video could not be found.')}
        </p>
      </div>
    )
  }
  if (!c) return <div className="sx cx" aria-busy="true" />
  const playable = c.proxy_asset_id ?? c.asset_id
  //: What it was made of, as an order to change: combined again into this same video.
  if (editing && c.state !== 'working') {
    return (
      <div className="sx cx">
        <button type="button" className="sx-back" onClick={() => setEditing(false)}>
          ← {c.title}
        </button>
        <header className="sx-head">
          <span className="sx-eyebrow">Combine</span>
          <h1>Edit and combine again</h1>
          <p>
            Change the order, add or take out videos, rename it — then it is combined again, as
            the same video. Videos already made from it keep the version they were made from.
          </p>
        </header>
        <Editor
          from={c.parts.map((p) =>
            keyed({
              assetId: p.asset_id,
              playId: p.proxy_asset_id,
              title: p.title,
              durationMs: p.duration_ms,
              inMs: p.start_ms,
              outMs: p.end_ms,
              kind: 'part',
            }),
          )}
          title={c.title}
          go="Combine again"
          busy={again.isPending}
          onCancel={() => setEditing(false)}
          onGo={async (asked) => {
            await again.mutateAsync({ id: c.id, body: asked })
            setMaking(false)
            setEditing(false)
          }}
        />
      </div>
    )
  }
  const edit = (
    <button type="button" className="sx-act" onClick={() => setEditing(true)}>
      Edit and combine again
    </button>
  )
  return (
    <div className="sx cx">
      <button type="button" className="sx-back" onClick={onBack}>
        ← Combine videos
      </button>
      <header className="sx-head">
        <span className="sx-eyebrow">Combine</span>
        <h1>{c.title}</h1>
        <p>
          {c.parts.length} videos · {clock(c.duration_ms)}
        </p>
      </header>

      <section className="sx-panel cx-result" aria-live="polite">
        {c.state === 'working' ? (
          <div className="cx-working">
            <span className="sx-drop-icon" aria-hidden="true">
              <IconCombine />
            </span>
            <span>
              <b>Combining {c.parts.length} videos…</b>
              <small>
                Episodes of one video join in seconds. Videos of different shapes are made alike
                first, which can take a few minutes — you can leave this page.
              </small>
            </span>
          </div>
        ) : c.state === 'failed' ? (
          <div className="cx-working">
            <span>
              <b>These videos could not be combined.</b>
              <small>{c.error ?? 'Something went wrong.'}</small>
            </span>
            {edit}
            <button
              type="button"
              className="ui-go"
              disabled={again.isPending}
              onClick={() =>
                again.mutate({
                  id: c.id,
                  body: {
                    asset_ids: c.parts.map((p) => p.asset_id),
                    titles: c.parts.map((p) => p.title),
                    spans: c.parts.map((p) =>
                      p.start_ms > 0 || p.end_ms < p.duration_ms ? [p.start_ms, p.end_ms] : null,
                    ),
                    title: c.title,
                  },
                })
              }
            >
              Try again
            </button>
          </div>
        ) : playable ? (
          <>
            <video className="cx-video" src={assetUrl(playable)} controls preload="metadata" />
            <div className="sx-ep-acts cx-acts">
              <a className="sx-act" href={downloadUrl(c.asset_id ?? playable, c.title)}>
                <IconDownload /> Download
              </a>
              {edit}
              <button
                type="button"
                className="sx-act sx-act-make"
                aria-expanded={making}
                onClick={() => setMaking(!making)}
              >
                Make into…
              </button>
            </div>
            {making && c.asset_id ? (
              <div className="sx-make" role="menu" aria-label={`Make ${c.title} into`}>
                {tasks.map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    role="menuitem"
                    onClick={() =>
                      startTask(s, t.id, {
                        file: null,
                        text: c.title,
                        reused: {
                          assetId: c.asset_id!,
                          title: c.title,
                          length: formatLength(c.duration_ms),
                        },
                      })
                    }
                  >
                    <t.icon />
                    <b>{t.name}</b>
                  </button>
                ))}
              </div>
            ) : null}
          </>
        ) : null}
      </section>

      <section className="cx-parts" aria-label="Made from">
        <h2>Made from</h2>
        <ol className="cx-list">
          {c.parts.map((p, i) => (
            <li key={`${p.asset_id}-${i}`} className="cx-item">
              <i className="cx-n">{i + 1}</i>
              <span className="cx-pic">
                <Thumb
                  assetId={p.asset_id}
                  ms={p.start_ms + (p.end_ms - p.start_ms) * 0.3}
                  durationMs={p.duration_ms}
                />
              </span>
              <span className="cx-text">
                <b>{p.title}</b>
                <small>
                  {lengthWords(p.end_ms - p.start_ms)}
                  {p.start_ms > 0 || p.end_ms < p.duration_ms
                    ? ` · ${clock(p.start_ms)}–${clock(p.end_ms)} of ${clock(p.duration_ms)}`
                    : ''}
                </small>
              </span>
            </li>
          ))}
        </ol>
      </section>
    </div>
  )
}

// ----------------------------------------------------------------------------- before

/** The videos combined before, newest first, as cards. */
function Before({ onOpen }: { onOpen: (id: string) => void }) {
  const list = useCombines()
  const rows = list.data ?? []
  if (!rows.length) return null
  return (
    <section className="sx-before" aria-label="Videos you have combined">
      <h2>
        Combined before <small>{rows.length}</small>
      </h2>
      <ul className="sx-grid">
        {rows.map((x) => (
          <Card key={x.id} combine={x} onOpen={() => onOpen(x.id)} />
        ))}
      </ul>
    </section>
  )
}

const STATE: Record<CombineOut['state'], string> = {
  working: 'Combining',
  done: 'Ready',
  failed: 'Stopped',
}

function Card({ combine, onOpen }: { combine: CombineOut; onOpen: () => void }) {
  const drop = useDeleteCombine()
  const [asking, setAsking] = useState(false)
  //: The picture from the video itself once it exists; until then, its first part's.
  const pic = combine.asset_id ?? combine.parts[0]?.asset_id
  const len = combine.duration_ms
  const n = combine.parts.length
  return (
    <li className="sx-card">
      <button type="button" className="sx-card-open" onClick={onOpen}>
        <span className="sx-card-pic">
          {pic ? <Thumb assetId={pic} ms={len * 0.3} durationMs={Math.max(1, len)} /> : null}
          <span className="sx-state" data-state={combine.state}>
            {combineBusy(combine.state) ? (
              <span className="sx-spin" aria-hidden="true" />
            ) : (
              <i aria-hidden="true" />
            )}
            {STATE[combine.state]}
          </span>
          <span className="sx-card-len">{clock(len)}</span>
        </span>
        <span className="sx-card-text">
          <b>{combine.title}</b>
          <small>
            {n} videos · {ago(combine.updated_at)}
          </small>
        </span>
      </button>
      {asking ? (
        <div className="sx-card-sure" role="group" aria-label={`Delete ${combine.title}?`}>
          <b>Delete this combined video?</b>
          <small>
            Clips uploaded only for it go too. Episodes, and videos already made from it, stay.
          </small>
          <span>
            <button type="button" className="ui-chip" onClick={() => setAsking(false)}>
              Keep
            </button>
            <button
              type="button"
              className="ui-chip sx-bad"
              disabled={drop.isPending}
              onClick={() => drop.mutate(combine.id, { onSettled: () => setAsking(false) })}
            >
              Delete
            </button>
          </span>
        </div>
      ) : (
        <button
          type="button"
          className="sx-card-del"
          aria-label={`Delete ${combine.title}`}
          title={combine.state === 'working' ? 'Wait until it is combined' : 'Delete'}
          disabled={combine.state === 'working'}
          onClick={() => setAsking(true)}
        >
          <IconTrash />
        </button>
      )}
    </li>
  )
}
