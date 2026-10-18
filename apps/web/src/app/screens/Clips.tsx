/**
 * Moments — the Clip lane's editor.
 *
 * A long video goes in; Lumina reads the whole transcript and finds the parts that stand on
 * their own. This screen is where one becomes the clip: pick a moment, watch it with its
 * captions, nudge its edges, make it. One screen, because the three questions — which part,
 * does it work, where exactly does it start — are answered by watching, and watching is here.
 *
 * Deliberately not a timeline. The trim bar shows the moment inside the minute around it and
 * nothing else: enough to reach for a sentence the cut missed, not enough to start editing
 * frames, which is the skill the product exists to not require.
 *
 * The score stays visible because the ranking is a judgement. A creator who disagrees should
 * see that it was a guess, and pick another.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { PointerEvent as ReactPointerEvent, KeyboardEvent as ReactKeyboardEvent } from 'react'

import type { Studio } from '../live'
import { Head, View } from '../Shell'
import { IconPause, IconPlay, IconScissors } from '../icons'

/** `m:ss`, because a timestamp in milliseconds is not a place in a video to anyone. */
function at(ms: number): string {
  const total = Math.max(0, Math.round(ms / 1000))
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}

/** `24.5s` — a clip's length, to the tenth, because trimming is about tenths. */
function span(ms: number): string {
  return `${(Math.max(0, ms) / 1000).toFixed(1)}s`
}

/** How much of the video around a moment the trim bar shows, either side. */
const CONTEXT_MS = 20_000
/** Arrow-key step on a trim handle; Shift moves a whole second. */
const NUDGE_MS = 250
/** Shorter than this and the server refuses the cut, so the handles refuse it first. */
const SHORTEST_MS = 1_000

type Range = { start: number; end: number }

export function Clips({ s, onNext }: { s: Studio; onNext: () => void }) {
  const moments = s.moments
  const cut = s.clip

  const [picked, setPicked] = useState(cut?.moment ?? 0)
  const [range, setRange] = useState<Range | null>(null)
  const [error, setError] = useState<string | null>(null)
  //: The footage's own shape, read off the video once it loads.
  const [natural, setNatural] = useState(16 / 9)

  const shape = s.editShape
  const frame = frameOf(shape, natural)
  //: Fill unless the creator chose to see it all. A clip of someone talking is a Short, and a
  //: Short with a band of picture in a black frame reads as a repost.
  const stored = s.framing[shape]
  const fill = shape !== 'original' && (stored ? (stored.zoom ?? 1) > 1.01 : true)
  const setFill = (on: boolean) =>
    s.setFraming(shape, { x: 0.5, y: 0.5, zoom: on ? fillZoom(natural, frame) : 1 })

  //: Follow the plan when it changes underneath — a re-cut, or the plan arriving late.
  useEffect(() => {
    if (cut) setPicked(cut.moment)
  }, [cut?.moment]) // eslint-disable-line react-hooks/exhaustive-deps

  const moment = moments[picked] ?? null
  //: The cut on screen: the one being edited, else the plan's own if this is its moment,
  //: else the moment as found.
  const shown: Range | null = useMemo(() => {
    if (range) return range
    if (cut && cut.moment === picked) return { start: cut.start_ms, end: cut.end_ms }
    return moment ? { start: moment.start_ms, end: moment.end_ms } : null
  }, [range, cut, picked, moment])

  const isPlanCut =
    !!cut &&
    !!shown &&
    cut.moment === picked &&
    cut.start_ms === shown.start &&
    cut.end_ms === shown.end

  const choose = (i: number) => {
    setPicked(i)
    setRange(null)
    setError(null)
  }

  const make = async () => {
    if (!shown) return
    setError(null)
    //: The crop the preview shows is the crop the render makes — written down before leaving,
    //: because a framing never stored renders as "fit".
    if (shape !== 'original' && !stored) setFill(true)
    if (!isPlanCut) {
      try {
        await s.cutMoment(picked, shown.start, shown.end)
      } catch (e) {
        setError(e instanceof Error ? e.message : 'That cut could not be made. Try again.')
        return
      }
    }
    onNext()
  }

  const found = moments.length
  const length = shown ? shown.end - shown.start : 0

  return (
    <View
      wide
      action={
        <>
          <div className="why">
            <span>{moment ? moment.title || moment.line : 'Nothing found yet.'}</span>
            <b>{shown ? span(length) : ''}</b>
          </div>
          {error ? <p className="mo-error">{error}</p> : null}
          <button className="btn primary block" onClick={make} disabled={!shown || s.cutting}>
            <IconScissors size={19} />
            {s.cutting ? 'Cutting…' : isPlanCut ? 'Make this clip' : 'Use this cut'}
          </button>
        </>
      }
    >
      <Head
        kicker="Moments"
        title={
          found ? `${found} moment${found > 1 ? 's' : ''} worth posting` : 'Looking for moments'
        }
        lede={
          found
            ? 'Read from the whole video, picked to make sense on their own. Choose one, watch it, trim the edges.'
            : 'This lane starts from a long video. Upload one and the moments show up here.'
        }
      />

      {found && shown ? (
        <div className="mo-layout">
          <div className="mo-stage">
            <Player
              s={s}
              range={shown}
              captions={isPlanCut}
              frame={frame}
              fill={fill}
              onRatio={setNatural}
              key={s.sourceVideo ?? 'none'}
            />
            <div className="mo-shape-row">
              <Shapes value={s.editShape} onPick={s.setEditShape} />
              {shape !== 'original' ? (
                <div className="mo-fit" role="radiogroup" aria-label="Framing">
                  <button
                    role="radio"
                    aria-checked={fill}
                    className={fill ? 'on' : ''}
                    onClick={() => setFill(true)}
                  >
                    Fill the frame
                  </button>
                  <button
                    role="radio"
                    aria-checked={!fill}
                    className={!fill ? 'on' : ''}
                    onClick={() => setFill(false)}
                  >
                    Show it all
                  </button>
                </div>
              ) : null}
            </div>
            <Trim
              range={shown}
              moment={moment ? { start: moment.start_ms, end: moment.end_ms } : shown}
              onChange={setRange}
            />
          </div>

          <ol className="mo-list" aria-label="Moments">
            {moments.map((m, i) => (
              <li key={`${m.start_ms}-${i}`}>
                <button
                  className={`mo${i === picked ? ' on' : ''}`}
                  aria-pressed={i === picked}
                  onClick={() => choose(i)}
                >
                  <span className="mo-rank">{i + 1}</span>
                  <span className="mo-body">
                    <b className="mo-title">{m.title || m.line}</b>
                    {m.why ? <span className="mo-why">{m.why}</span> : null}
                    <span className="mo-meta">
                      {at(m.start_ms)} – {at(m.end_ms)} ·{' '}
                      {Math.round((m.end_ms - m.start_ms) / 1000)}s
                      {cut?.moment === i ? <span className="mo-tag">In your clip</span> : null}
                    </span>
                  </span>
                  <span
                    className={`mo-score${m.score >= 85 ? ' hot' : ''}`}
                    title="How likely it holds a stranger to the end — a guess"
                  >
                    {m.score}
                  </span>
                </button>
              </li>
            ))}
          </ol>
        </div>
      ) : null}
    </View>
  )
}

/**
 * The source video, playing only the cut. Ends where the cut ends and goes back to its start,
 * so pressing play again replays the clip rather than running on into the rest of the video.
 */
function Player({
  s,
  range,
  captions,
  frame,
  fill,
  onRatio,
}: {
  s: Studio
  range: Range
  captions: boolean
  /** The export's shape, width over height — the player is that shape. */
  frame: number
  /** Cropped to fill the frame, or fitted inside it with bars — as the render will be. */
  fill: boolean
  onRatio: (ratio: number) => void
}) {
  const video = useRef<HTMLVideoElement>(null)
  const [playing, setPlaying] = useState(false)
  const [now, setNow] = useState(range.start)

  //: Back to the start whenever the cut moves.
  useEffect(() => {
    const el = video.current
    if (!el) return
    el.pause()
    setPlaying(false)
    const seek = () => {
      el.currentTime = range.start / 1000
      setNow(range.start)
    }
    if (el.readyState >= 1) seek()
    else el.addEventListener('loadedmetadata', seek, { once: true })
  }, [range.start, range.end])

  //: Frame-accurate while playing, so the captions and the playhead do not step four times a
  //: second the way `timeupdate` does.
  useEffect(() => {
    if (!playing) return
    let frame = 0
    const tick = () => {
      const el = video.current
      if (el) {
        const ms = el.currentTime * 1000
        if (ms >= range.end) {
          el.pause()
          el.currentTime = range.start / 1000
          setNow(range.start)
          setPlaying(false)
          return
        }
        setNow(ms)
      }
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [playing, range.start, range.end])

  const toggle = () => {
    const el = video.current
    if (!el) return
    if (playing) {
      el.pause()
      setPlaying(false)
      return
    }
    if (el.currentTime * 1000 < range.start || el.currentTime * 1000 >= range.end - 50) {
      el.currentTime = range.start / 1000
    }
    void el.play().then(
      () => setPlaying(true),
      () => setPlaying(false),
    )
  }

  const line = captions
    ? s.scenes.find(
        (b) =>
          b.sourceStartMs !== null &&
          now >= b.sourceStartMs &&
          now < b.sourceStartMs + b.durationMs,
      )?.line
    : undefined

  const progress = Math.min(
    1,
    Math.max(0, (now - range.start) / Math.max(1, range.end - range.start)),
  )

  if (!s.sourceVideo) return <div className="mo-player empty">The video is still arriving…</div>

  return (
    <div
      className="mo-player"
      style={{ aspectRatio: String(frame), width: `min(100%, calc(60vh * ${frame.toFixed(4)}))` }}
    >
      <video
        ref={video}
        src={s.sourceVideo}
        playsInline
        preload="metadata"
        onLoadedMetadata={(e) => {
          const { videoWidth: w, videoHeight: h } = e.currentTarget
          if (w && h) onRatio(w / h)
        }}
        onPause={() => setPlaying(false)}
        onClick={toggle}
        style={{ objectFit: fill ? 'cover' : 'contain' }}
      />
      {line ? (
        <div className="mo-caption" key={line}>
          <span>{line}</span>
        </div>
      ) : null}
      <button
        className={`mo-play${playing ? ' playing' : ''}`}
        onClick={toggle}
        aria-label={playing ? 'Pause' : 'Play this clip'}
      >
        {playing ? <IconPause size={22} /> : <IconPlay size={22} />}
      </button>
      <div className="mo-time">
        {at(now - range.start)} / {at(range.end - range.start)}
      </div>
      <div className="mo-progress" aria-hidden>
        <i style={{ transform: `scaleX(${progress})` }} />
      </div>
    </div>
  )
}

/**
 * The cut inside the minute around it, with a handle at each end.
 *
 * Pointer events with capture, so a drag that leaves the bar keeps tracking — a thumb on a
 * phone never stays on a 6px line. The handles are sliders to a keyboard as well: arrows
 * nudge a quarter second, Shift a whole one.
 */
function Trim({
  range,
  moment,
  onChange,
}: {
  range: Range
  moment: Range
  onChange: (r: Range) => void
}) {
  const bar = useRef<HTMLDivElement>(null)
  const from = Math.max(0, Math.min(moment.start, range.start) - CONTEXT_MS)
  const to = Math.max(moment.end, range.end) + CONTEXT_MS
  const width = to - from
  const pct = (ms: number) => `${((ms - from) / width) * 100}%`

  const move = useCallback(
    (edge: 'start' | 'end', ms: number) => {
      const t = Math.round(Math.min(to, Math.max(from, ms)) / 50) * 50
      if (edge === 'start')
        onChange({ start: Math.min(t, range.end - SHORTEST_MS), end: range.end })
      else onChange({ start: range.start, end: Math.max(t, range.start + SHORTEST_MS) })
    },
    [from, to, range.start, range.end, onChange],
  )

  const drag = (edge: 'start' | 'end') => (e: ReactPointerEvent<HTMLButtonElement>) => {
    const el = bar.current
    if (!el) return
    e.currentTarget.setPointerCapture(e.pointerId)
    const box = el.getBoundingClientRect()
    const onMove = (ev: PointerEvent) =>
      move(edge, from + ((ev.clientX - box.left) / box.width) * width)
    const target = e.currentTarget
    const stop = () => {
      target.removeEventListener('pointermove', onMove)
      target.removeEventListener('pointerup', stop)
      target.removeEventListener('pointercancel', stop)
    }
    target.addEventListener('pointermove', onMove)
    target.addEventListener('pointerup', stop)
    target.addEventListener('pointercancel', stop)
  }

  const keys = (edge: 'start' | 'end') => (e: ReactKeyboardEvent<HTMLButtonElement>) => {
    const step = e.shiftKey ? 1_000 : NUDGE_MS
    const current = edge === 'start' ? range.start : range.end
    if (e.key === 'ArrowLeft' || e.key === 'ArrowDown') move(edge, current - step)
    else if (e.key === 'ArrowRight' || e.key === 'ArrowUp') move(edge, current + step)
    else return
    e.preventDefault()
  }

  const trimmed = range.start !== moment.start || range.end !== moment.end

  return (
    <div className="mo-trim">
      <div className="mo-bar" ref={bar}>
        <div
          className="mo-found"
          style={{
            left: pct(moment.start),
            width: `calc(${pct(moment.end)} - ${pct(moment.start)})`,
          }}
        />
        <div
          className="mo-sel"
          style={{ left: pct(range.start), width: `calc(${pct(range.end)} - ${pct(range.start)})` }}
        />
        {(['start', 'end'] as const).map((edge) => (
          <button
            key={edge}
            className={`mo-handle ${edge}`}
            style={{ left: pct(edge === 'start' ? range.start : range.end) }}
            role="slider"
            aria-label={edge === 'start' ? 'Clip start' : 'Clip end'}
            aria-valuemin={from}
            aria-valuemax={to}
            aria-valuenow={edge === 'start' ? range.start : range.end}
            aria-valuetext={at(edge === 'start' ? range.start : range.end)}
            onPointerDown={drag(edge)}
            onKeyDown={keys(edge)}
          />
        ))}
      </div>
      <div className="mo-trim-read">
        <span>{at(range.start)}</span>
        <span className="mo-len">{span(range.end - range.start)}</span>
        <span>{at(range.end)}</span>
      </div>
      {trimmed ? (
        <button className="linky mo-reset" onClick={() => onChange(moment)}>
          Back to the moment as found
        </button>
      ) : (
        <p className="mo-hint">Drag either end to trim. Captions follow the cut.</p>
      )}
    </div>
  )
}

/** What the clip is for. Vertical first: a moment cut from a long video is usually a Short. */
const CLIP_SHAPES = [
  { id: '9:16', name: 'Vertical', where: 'TikTok · Reels · Shorts', w: 10, h: 17 },
  { id: '1:1', name: 'Square', where: 'Instagram posts', w: 14, h: 14 },
  { id: 'original', name: 'As filmed', where: 'Same shape as the video', w: 18, h: 11 },
] as const

function Shapes({ value, onPick }: { value: string; onPick: (id: string) => void }) {
  return (
    <div className="mo-shapes" role="radiogroup" aria-label="Shape">
      {CLIP_SHAPES.map((x) => (
        <button
          key={x.id}
          role="radio"
          aria-checked={value === x.id}
          className={`mo-shape${value === x.id ? ' on' : ''}`}
          onClick={() => onPick(x.id)}
        >
          <i style={{ width: x.w, height: x.h }} aria-hidden />
          <span>
            <b>{x.name}</b>
            <small>{x.where}</small>
          </span>
        </button>
      ))}
    </div>
  )
}

/** The export frame's width over height. "original" is the footage's own. */
function frameOf(shape: string, natural: number): number {
  const m = /^(\d+):(\d+)$/.exec(shape)
  return m ? Number(m[1]) / Number(m[2]) : natural
}

/**
 * How far past "fit" the picture must grow to cover the frame — the render's zoom is measured
 * from fit (`compose.ffmpeg.Framing`), so this is the number that makes the export match the
 * cropped preview. 16:9 into 9:16 is about 3.2.
 */
function fillZoom(natural: number, frame: number): number {
  return Math.max(natural / frame, frame / natural)
}
