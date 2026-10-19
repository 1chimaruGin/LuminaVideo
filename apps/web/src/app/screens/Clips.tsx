/**
 * Moments — the Clip lane.
 *
 * For a long upload the plan is not written, it is *found*: transcribe, find the moments, cut.
 * So this replaces the Script step for that recipe rather than adding a step to it.
 *
 * The score and its reason are shown because the ranking is a guess, and a creator who
 * disagrees with it needs to see that it is a guess rather than a verdict. The best that fit
 * the clip's length are ticked to start with; every other moment is listed and can be ticked
 * in. The ticked ones are the clip — the same edit the editor's timeline trims next.
 *
 * Each moment can be watched here before it is ticked: a moment is picked by how it plays, not
 * by its words and a score. Pressing a card plays that moment in the player, from its start to
 * its end; "Play the clip" plays the ticked ones back to back — a draft of the clip before it
 * is edited. It plays the upload itself: no captions, nothing rendered.
 */
import { useRef, useState } from 'react'

import type { Studio } from '../live'
import { HeaderPipeline } from '../Pipeline'
import { Head, View } from '../Shell'
import { IconCheck, IconPause, IconPlay, IconSpark } from '../icons'

type Moment = Studio['moments'][number]

/** `m:ss`, because a timestamp in milliseconds is not a place in a video to anyone. */
function at(ms: number): string {
  const total = Math.max(0, Math.round(ms / 1000))
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}

/** Seconds, for a length. */
function secs(ms: number): string {
  return `${Math.round(ms / 1000)}s`
}

type Playing = { start: number; end: number; all: boolean; of: number; n: number }

export function Clips({ s, onNext }: { s: Studio; onNext: () => void }) {
  const moments = s.moments
  const found = moments.length
  const chosen = moments.filter((m) => m.chosen)
  const length = chosen.reduce((n, m) => n + (m.end_ms - m.start_ms), 0)

  /*
   * What the player is playing: one moment, or the ticked ones back to back. Kept in a ref as
   * well as in state: the player's time updates read it many times a second, and a closure
   * over state would read the list it began with.
   */
  const video = useRef<HTMLVideoElement>(null)
  const run = useRef<{ stretches: Moment[]; at: number } | null>(null)
  const [playing, setPlaying] = useState<Playing | null>(null)
  const [now, setNow] = useState(0)
  const [ratio, setRatio] = useState(16 / 9)

  const show = (stretches: Moment[], i: number, all: boolean) => {
    const v = video.current
    const m = stretches[i]
    if (!v || !m) return
    run.current = { stretches, at: i }
    setPlaying({ start: m.start_ms, end: m.end_ms, all, of: i + 1, n: stretches.length })
    v.currentTime = m.start_ms / 1000
    void v.play()
  }
  const stop = () => {
    video.current?.pause()
    run.current = null
    setPlaying(null)
  }
  const playOne = (m: Moment) =>
    playing && !playing.all && playing.start === m.start_ms ? stop() : show([m], 0, false)
  const playClip = () =>
    playing?.all
      ? stop()
      : show(
          [...chosen].sort((a, b) => a.start_ms - b.start_ms),
          0,
          true,
        )

  /** At a stretch's end: on to the next one of the clip, or stop. */
  const onTime = () => {
    const v = video.current
    if (!v) return
    setNow(v.currentTime * 1000)
    const live = run.current
    const m = live?.stretches[live.at]
    if (!live || !m || v.currentTime * 1000 < m.end_ms) return
    if (live.at + 1 < live.stretches.length) show(live.stretches, live.at + 1, true)
    else stop()
  }

  /** Tick a moment in or out; the clip is always at least one. */
  const toggle = (start: number) => {
    const ticked = new Set(chosen.map((m) => m.start_ms))
    if (ticked.has(start)) ticked.delete(start)
    else ticked.add(start)
    if (ticked.size) s.chooseMoments([...ticked])
  }

  const progress = playing
    ? Math.min(1, Math.max(0, (now - playing.start) / Math.max(1, playing.end - playing.start)))
    : 0

  return (
    <View
      wide
      action={
        <>
          <div className="why">
            <span>
              {found
                ? `${chosen.length} of ${found} moment${found > 1 ? 's' : ''} in the clip`
                : 'Nothing found yet.'}
            </span>
            {found ? <b>{secs(length)}</b> : null}
          </div>
          <button className="btn primary block" onClick={onNext} disabled={!chosen.length}>
            <IconSpark size={19} />
            {chosen.length ? 'Edit the clip' : 'Nothing to cut'}
          </button>
        </>
      }
    >
      {/* The strip the editor and the other steps have, so the Moments, the Words and the
          editor are each one click from here. */}
      <HeaderPipeline s={s} />

      <Head
        kicker="Moments"
        title={
          found ? `${found} moment${found > 1 ? 's' : ''} worth posting` : 'Looking for moments'
        }
        lede={
          found
            ? 'Found by listening to the whole thing. Watch them, tick the ones you want, and trim them in the editor.'
            : 'This lane starts from a long video. Upload one and the moments show up here.'
        }
      />

      {found ? (
        <div className="mo-layout">
          <div className="mo-stage">
            {s.sourceVideo ? (
              <div
                className="mo-player"
                style={{
                  aspectRatio: String(ratio),
                  width: `min(100%, calc(56vh * ${ratio.toFixed(4)}))`,
                }}
              >
                <video
                  ref={video}
                  src={s.sourceVideo}
                  preload="metadata"
                  playsInline
                  onLoadedMetadata={(e) => {
                    const { videoWidth: w, videoHeight: h } = e.currentTarget
                    if (w && h) setRatio(w / h)
                  }}
                  onTimeUpdate={onTime}
                  //: Paused, by hand or at the end: it is no longer playing a moment.
                  onPause={() => {
                    run.current = null
                    setPlaying(null)
                  }}
                  onClick={() => (playing ? stop() : chosen[0] && playOne(chosen[0]))}
                />
                {playing ? (
                  <div className="mo-time">
                    {playing.all ? `${playing.of} / ${playing.n} · ` : ''}
                    {at(now - playing.start)} / {at(playing.end - playing.start)}
                  </div>
                ) : null}
                <button
                  className={`mo-play${playing ? ' playing' : ''}`}
                  onClick={playing ? stop : playClip}
                  aria-label={playing ? 'Pause' : 'Play the clip'}
                >
                  {playing ? <IconPause size={22} /> : <IconPlay size={22} />}
                </button>
                <div className="mo-progress" aria-hidden>
                  <i style={{ transform: `scaleX(${progress})` }} />
                </div>
              </div>
            ) : (
              <div className="mo-player empty">The video is still arriving…</div>
            )}
            <div className="mo-clipbar">
              <span>
                {playing
                  ? playing.all
                    ? `Playing the clip · moment ${playing.of} of ${playing.n}`
                    : `Playing the moment at ${at(playing.start)}`
                  : 'Press a moment to watch it.'}
              </span>
              <button
                type="button"
                className="btn sm"
                onClick={playClip}
                disabled={!chosen.length || !s.sourceVideo}
              >
                {playing?.all ? <IconPause size={14} /> : <IconPlay size={14} />}
                {playing?.all ? 'Stop' : `Play the clip · ${secs(length)}`}
              </button>
            </div>
            <p className="mo-hint">
              Changing which moments are ticked rebuilds the clip, and undoes any trimming you did
              to it in the editor.
            </p>
          </div>

          <ol className="mo-list" aria-label="Moments">
            {moments.map((m, i) => {
              const on = Boolean(m.chosen)
              const live = playing?.start === m.start_ms
              return (
                <li key={m.start_ms}>
                  <div className={`mo${on ? ' on' : ''}${live ? ' live' : ''}`}>
                    <button
                      type="button"
                      className="mo-hit"
                      onClick={() => playOne(m)}
                      aria-label={`Watch the moment at ${at(m.start_ms)}`}
                    />
                    <span className="mo-rank">{live ? <IconPause size={13} /> : i + 1}</span>
                    <span className="mo-body">
                      <b className="mo-title">{m.title || m.line}</b>
                      {m.reason ? <span className="mo-why">{m.reason}</span> : null}
                      {m.title ? <span className="mo-quote">“{m.line}”</span> : null}
                      <span className="mo-meta">
                        {at(m.start_ms)} – {at(m.end_ms)} · {secs(m.end_ms - m.start_ms)}
                        <span
                          className={`mo-score${m.score >= 85 ? ' hot' : ''}`}
                          title="How likely it holds a stranger to the end — a guess"
                        >
                          {m.score}
                        </span>
                      </span>
                    </span>
                    <button
                      type="button"
                      className={`mo-check${on ? ' on' : ''}`}
                      role="checkbox"
                      aria-checked={on}
                      aria-label={`${on ? 'Remove' : 'Use'} the moment at ${at(m.start_ms)}`}
                      //: The last one stays: a clip of no moments is nothing to edit or export.
                      disabled={s.choosingMoments || (on && chosen.length === 1)}
                      onClick={() => toggle(m.start_ms)}
                    >
                      {on ? <IconCheck size={15} /> : null}
                    </button>
                  </div>
                </li>
              )
            })}
          </ol>
        </div>
      ) : null}
    </View>
  )
}
