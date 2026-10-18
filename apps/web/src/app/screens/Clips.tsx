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
 * Each moment can be watched here, in the player above the list, before it is ticked: a moment
 * is picked by how it plays, not by its words and a score. It plays the upload itself — no
 * captions, nothing rendered — from the moment's start to its end, and the page stays put.
 */
import { useRef, useState } from 'react'

import type { Studio } from '../live'
import { HeaderPipeline } from '../Pipeline'
import { Head, View } from '../Shell'
import { IconPlay, IconSpark } from '../icons'

type Moment = Studio['moments'][number]

/** `mm:ss`, because a timestamp in milliseconds is not a place in a video to anyone. */
function at(ms: number): string {
  const total = Math.round(ms / 1000)
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}

/** Seconds, for a length. */
function secs(ms: number): string {
  return `${Math.round(ms / 1000)}s`
}

export function Clips({ s, onNext }: { s: Studio; onNext: () => void }) {
  const moments = s.moments
  const found = moments.length
  const chosen = moments.filter((m) => m.chosen)
  const length = chosen.reduce((n, m) => n + (m.end_ms - m.start_ms), 0)

  /*
   * What the player is playing: one moment, or the ticked ones back to back — a draft of the
   * clip before it is edited. Kept in a ref as well as in state: the player's time updates
   * read it many times a second, and a closure over state would read the list it began with.
   */
  const video = useRef<HTMLVideoElement>(null)
  const run = useRef<{ stretches: Moment[]; at: number } | null>(null)
  const [playing, setPlaying] = useState<{ start: number; all: boolean; of: number; n: number } | null>(
    null,
  )

  const show = (stretches: Moment[], i: number, all: boolean) => {
    const v = video.current
    const m = stretches[i]
    if (!v || !m) return
    run.current = { stretches, at: i }
    setPlaying({ start: m.start_ms, all, of: i + 1, n: stretches.length })
    v.currentTime = m.start_ms / 1000
    void v.play()
  }
  const playOne = (m: Moment) => show([m], 0, false)
  const playClip = () =>
    show(
      [...chosen].sort((a, b) => a.start_ms - b.start_ms),
      0,
      true,
    )
  const stop = () => {
    video.current?.pause()
    run.current = null
    setPlaying(null)
  }

  /** At a stretch's end: on to the next one of the clip, or stop. */
  const onTime = () => {
    const v = video.current
    const now = run.current
    const m = now?.stretches[now.at]
    if (!v || !now || !m || v.currentTime * 1000 < m.end_ms) return
    if (now.at + 1 < now.stretches.length) show(now.stretches, now.at + 1, true)
    else stop()
  }

  /** Tick a moment in or out; the clip is always at least one. */
  const toggle = (start: number) => {
    const now = new Set(chosen.map((m) => m.start_ms))
    if (now.has(start)) now.delete(start)
    else now.add(start)
    if (now.size) s.chooseMoments([...now])
  }

  return (
    <View
      mid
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
        title="The parts worth posting"
        lede="Found by listening to the whole thing. The score is a guess — watch them, tick the ones you want, and trim them in the editor."
      />

      {found && s.sourceVideo ? (
        <div className="card clips-player">
          <video
            ref={video}
            src={s.sourceVideo}
            preload="metadata"
            playsInline
            controls
            onTimeUpdate={onTime}
            //: Played past a moment by hand, or paused: it is no longer playing that moment.
            onPause={() => {
              run.current = null
              setPlaying(null)
            }}
          />
          <div className="clips-player-bar">
            <span className="muted">
              {playing
                ? playing.all
                  ? `Playing the clip · moment ${playing.of} of ${playing.n}`
                  : `Playing the moment at ${at(playing.start)}`
                : 'Press play on a moment to watch it here.'}
            </span>
            <button
              type="button"
              className="btn sm"
              onClick={playing?.all ? stop : playClip}
              disabled={!chosen.length}
            >
              <IconPlay size={14} />
              {playing?.all ? 'Stop' : `Play the clip · ${secs(length)}`}
            </button>
          </div>
        </div>
      ) : null}

      <div className="card">
        {moments.map((m) => (
          <label
            className="clip clip-pick"
            key={m.start_ms}
            data-chosen={m.chosen || undefined}
            data-playing={playing?.start === m.start_ms || undefined}
          >
            <span className={`score${m.score >= 85 ? ' hot' : ''}`}>{m.score}</span>
            <span style={{ minWidth: 0 }}>
              <b style={{ display: 'block', font: '450 15px/1.45 var(--ui)' }}>{m.line}</b>
              <span className="at">
                {at(m.start_ms)} · {secs(m.end_ms - m.start_ms)}
                {m.reason ? ` · ${m.reason}` : ''}
              </span>
            </span>
            <span className="clip-acts">
              {s.sourceVideo ? (
                <button
                  type="button"
                  className="btn sm icon"
                  title={`Watch the moment at ${at(m.start_ms)}`}
                  aria-label={`Watch the moment at ${at(m.start_ms)}`}
                  onClick={(e) => {
                    //: Inside the row's label: watching a moment must not tick it.
                    e.preventDefault()
                    playOne(m)
                  }}
                >
                  <IconPlay size={15} />
                </button>
              ) : null}
              <input
                type="checkbox"
                checked={Boolean(m.chosen)}
                //: The last one stays: a clip of no moments is nothing to edit or export.
                disabled={s.choosingMoments || (m.chosen && chosen.length === 1)}
                onChange={() => toggle(m.start_ms)}
                aria-label={`Use the moment at ${at(m.start_ms)}`}
              />
            </span>
          </label>
        ))}
        {found ? (
          <div className="rowline">
            <span className="muted">
              Changing which moments are ticked rebuilds the clip, and undoes any trimming you
              did to it in the editor.
            </span>
          </div>
        ) : (
          <div className="rowline">
            <span className="muted">
              This lane starts from a long video. Upload one and the moments show up here.
            </span>
          </div>
        )}
      </div>
    </View>
  )
}
