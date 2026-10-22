/**
 * The video screen.
 *
 * Watch the whole thing, jump between scenes, and fix the one that is wrong — without
 * leaving. Every tool in this category converged on the same three parts, and for a good
 * reason: a scene strip to navigate, a stage to watch, and one panel that edits whatever the
 * strip has selected. Pictory calls it a scene strip; the shape is the same in Descript and
 * InVideo.
 *
 * It is deliberately NOT a timeline. `design-brief.md` rules one out, and the reason holds:
 * a frame-level timeline asks the creator to think in frames, which is the skill the product
 * exists to not require. A scene is the unit here, so the strip is one thumbnail per scene.
 *
 * Two things can be on the stage, and which one matters:
 *
 *   - Once a render exists, the real MP4 plays — captions burned in, narration muxed, exactly
 *     what will be posted.
 *   - Before that, the storyboard plays *itself*: each scene's picture held for its own
 *     duration with its caption over it. That is not a mock-up of a video, it is the actual
 *     pacing the render will have, available before spending anything on one. Getting the
 *     rhythm wrong is the most expensive mistake to find late.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { assetUrl } from '../../api/client'
import { useTextStyles } from '../../api/queries'
import type { Scene } from '../data'
import type { Studio } from '../live'
import { HeaderAction, View } from '../Shell'
import { IconCheck, IconPlay, IconRefresh, IconSpark } from '../icons'

/**
 * How much width a scene's cell gets.
 *
 * Proportional to its length, but never more than four times the shortest — otherwise one
 * long scene squeezes the rest to slivers that cannot be read or tapped, which is worse than
 * losing the proportion. The exact length is written on the cell either way.
 */
function weightOf(durationMs: number, scenes: Scene[]): number {
  const shortest = Math.min(...scenes.map((x) => x.durationMs), durationMs) || 1
  return Math.min(4, Math.max(1, durationMs / shortest))
}

/** `0:07`. Seconds only — nothing here runs to an hour. */
function clock(ms: number): string {
  const total = Math.max(0, Math.round(ms / 1000))
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}

export function Preview({ s }: { s: Studio }) {
  const scenes = s.scenes
  const [at, setAt] = useState(0)
  const [playing, setPlaying] = useState(false)
  const video = useRef<HTMLVideoElement>(null)
  // The caption preset's name, for "Before you render" — the renderer's own list.
  const styles = useTextStyles()

  /** The finished vertical cut, once there is one. */
  const rendered = useMemo(() => {
    const row = s.renders.find((r) => r.aspect === '9:16' && r.status === 'ready' && r.asset_id)
    return row?.asset_id ? assetUrl(row.asset_id) : null
  }, [s.renders])

  /**
   * What actually goes on the stage, in order of what is most true.
   *
   *   1. The finished render — what will be posted.
   *   2. The creator's own footage, for the lanes that keep it. Someone who uploads a video
   *      to be subtitled or clipped expects to watch *that video*; before this they got a
   *      grey plate, because the player only knew about generated stills.
   *   3. The storyboard playing itself, for the lanes that draw their frames.
   */
  const film = rendered ?? s.sourceVideo
  const fromSource = !rendered && Boolean(s.sourceVideo)

  /**
   * The narration, while there is no film to carry it.
   *
   * A narrated video's lines share one track, timed to the scenes. Playing the storyboard
   * without it was a silent slideshow — the pacing right, the voice that sets it missing. With
   * it, the track is the clock: where it has got to is which scene is on the stage.
   */
  const narration = useMemo(() => {
    const ids = new Set(scenes.map((x) => x.voAssetId))
    const only = ids.size === 1 ? [...ids][0] : null
    return !film && only ? assetUrl(only) : null
  }, [scenes, film])
  const voice = useRef<HTMLAudioElement>(null)

  /** Where each scene starts, so a position in the video maps to a scene and back. */
  const starts = useMemo(() => {
    let running = 0
    return scenes.map((scene) => {
      const start = running
      running += scene.durationMs
      return start
    })
  }, [scenes])

  const total = scenes.reduce((n, x) => n + x.durationMs, 0)
  const current = scenes[at]

  const jump = useCallback(
    (index: number) => {
      const next = Math.max(0, Math.min(index, scenes.length - 1))
      setAt(next)
      if (voice.current && !film) voice.current.currentTime = (starts[next] ?? 0) / 1000
      if (!video.current) return

      // Where in the film this scene is. In a render the scenes are laid end to end, so it is
      // the running total. In the creator's own footage it is where the moment actually sits —
      // a clip's two moments can be forty minutes apart, and seeking to the running total
      // would land in the middle of neither.
      const scene = scenes[next]
      const seconds = fromSource
        ? (scene?.sourceStartMs ?? starts[next] ?? 0) / 1000
        : (starts[next] ?? 0) / 1000
      video.current.currentTime = seconds
    },
    [scenes, starts, fromSource, film],
  )

  /**
   * Advance through the stills.
   *
   * Only when there is no rendered file — with one, the `<video>` element is the clock and a
   * second timer running beside it would drift against it within a few seconds.
   */
  useEffect(() => {
    if (!playing || film || narration || !current) return
    const timer = setTimeout(() => {
      if (at + 1 < scenes.length) setAt(at + 1)
      else {
        setAt(0)
        setPlaying(false)
      }
    }, current.durationMs)
    return () => clearTimeout(timer)
  }, [playing, film, narration, at, current, scenes.length])

  /** With a real video, the video's own position decides which scene is selected. */
  const onTime = useCallback(() => {
    const now = (video.current?.currentTime ?? 0) * 1000
    const marks = fromSource
      ? scenes.map((scene, i) => scene.sourceStartMs ?? starts[i] ?? 0)
      : starts
    let index = 0
    for (let i = 0; i < marks.length; i += 1) if (now >= (marks[i] ?? 0)) index = i
    setAt(index)
  }, [starts, scenes, fromSource])

  /** The narration's position decides the scene, as a film's does. */
  const onVoice = useCallback(() => {
    const now = (voice.current?.currentTime ?? 0) * 1000
    let index = 0
    for (let i = 0; i < starts.length; i += 1) if (now >= (starts[i] ?? 0)) index = i
    setAt(index)
  }, [starts])

  const toggle = () => {
    if (!film && voice.current) {
      if (voice.current.paused) {
        voice.current.currentTime = (starts[at] ?? 0) / 1000
        void voice.current.play()
      } else voice.current.pause()
      return
    }
    if (film && video.current) {
      if (video.current.paused) void video.current.play()
      else video.current.pause()
      return
    }
    setPlaying((on) => !on)
  }

  if (!scenes.length) {
    return (
      <View mid>
        <p className="muted">Nothing to watch yet — the storyboard is empty.</p>
      </View>
    )
  }

  const finished = scenes.filter((x) => x.status === 'final').length
  const voiced = scenes.some((x) => x.hasVoice)
  const captions = styles.data?.find((c) => c.id === s.captionStyle)?.name

  return (
    <View full>
      <HeaderAction>
        <button className="btn primary sm" onClick={() => s.go('deliver')}>
          {rendered ? 'Export' : `Render it · ${s.exportCredits}`}
        </button>
      </HeaderAction>

      {/* Every screen needs a heading. This one's subject is the video itself, so a visible
          title would repeat the topbar and push the player down the page. */}
      <h1 className="sr-only">{s.project} — preview</h1>

      <div className="gx-preview">
        <section className="gx-preview-main" aria-label="Preview">
          <div className="gx-preview-watch">
            {/* The stage. A real video once one exists, the storyboard playing itself before. */}
            <div className="gx-stage" data-empty={!film && !current?.loaded}>
              {film ? (
                <video
                  ref={video}
                  src={film}
                  className="gx-stage-video"
                  playsInline
                  controls={false}
                  onTimeUpdate={onTime}
                  onPlay={() => setPlaying(true)}
                  onPause={() => setPlaying(false)}
                  onEnded={() => setPlaying(false)}
                />
              ) : (
                <>
                  {narration ? (
                    <audio
                      ref={voice}
                      src={narration}
                      preload="auto"
                      onTimeUpdate={onVoice}
                      onPlay={() => setPlaying(true)}
                      onPause={() => setPlaying(false)}
                      onEnded={() => {
                        setPlaying(false)
                        setAt(0)
                      }}
                    />
                  ) : null}
                  {current?.pictureIsClip && current.pictureUrl ? (
                    <video
                      key={current.id}
                      className="gx-stage-video"
                      src={current.pictureUrl}
                      autoPlay
                      muted
                      loop
                      playsInline
                    />
                  ) : (
                    /* The same slow push the render gives a still, so the pacing reads as
                       a video and not a slideshow. Restarted for every scene. */
                    <div
                      key={`${current?.id}-${playing}`}
                      className={`gx-stage-still${playing ? ' drift' : ''}`}
                      style={{
                        ...(current?.loaded ? { backgroundImage: current.media } : {}),
                        animationDuration: `${current?.durationMs ?? 4000}ms`,
                      }}
                    />
                  )}
                  {/* The caption, drawn where the render will burn it in — so what you read
                      here is where you will read it on the phone. */}
                  {current?.caption ? (
                    <span className="gx-stage-caption">{current.caption}</span>
                  ) : null}
                  {current?.busy ? <span className="gx-portrait-busy">Working</span> : null}
                </>
              )}
            </div>
            {current ? <SceneTools s={s} scene={current} n={at + 1} /> : null}
          </div>

          {/* What the render will be made of, read back before anything is spent on it. */}
          <section className="card gx-before" aria-labelledby="gx-before">
            <h2 id="gx-before">Before you render</h2>
            <p className="gx-small">
              {rendered
                ? 'This is the finished cut. Change a scene and render again to update it.'
                : fromSource
                  ? 'Your video. The strip marks where each line falls. Nothing is spent until you render.'
                  : `This is the real pacing${voiced ? ', with the voice' : ''}. Nothing is spent until you render.`}
            </p>
            <dl>
              <div>
                <dt>Scenes</dt>
                <dd className="gx-num">
                  {scenes.length} · {finished} finished
                </dd>
              </div>
              <div>
                <dt>Voice</dt>
                <dd>{voiced ? 'Narrated' : 'Not connected yet'}</dd>
              </div>
              <div>
                <dt>Captions</dt>
                <dd>{captions ?? '—'}</dd>
              </div>
              <div>
                <dt>Shape</dt>
                <dd>Vertical 9:16</dd>
              </div>
            </dl>
            {/* Advice, not a switch: the label is set where the video is posted, and nothing
                here could set it for them. */}
            <p className="gx-ailabel">
              <span>Label it as made with AI when you post</span>
              <small>TikTok and YouTube ask for it on generated video.</small>
            </p>
            {/* No way yet to change the pacing from a sentence; drawn where it will go. */}
            <div className="gx-ask sm" aria-disabled="true" title="Not available yet">
              <IconSpark size={14} />
              <input
                aria-label="Ask for a change"
                placeholder="Ask for a change — not ready yet"
                disabled
              />
            </div>
            <button type="button" className="btn sm" onClick={() => s.go('board')}>
              Back to the storyboard
            </button>
          </section>
        </section>

        <section className="gx-preview-strip" aria-label="Scenes">
          <div className="gx-transport">
            <button
              type="button"
              className="btn primary sm gx-round"
              onClick={toggle}
              aria-label={playing ? 'Pause' : 'Play'}
              title={playing ? 'Pause' : 'Play'}
            >
              {playing ? <PauseMark /> : <IconPlay size={13} />}
            </button>
            <span className="gx-num">
              <b>{clock(starts[at] ?? 0)}</b> / {clock(total)} · scene {at + 1} of {scenes.length}
            </span>
          </div>

          {/*
           * The scene strip.
           *
           * One cell per scene, not per second, each wider the longer it runs — the one thing a
           * timeline told you that is worth keeping.
           *
           * The proportion is CLAMPED, and that matters more than it sounds. Raw proportion is
           * fine while scenes are seconds apart and falls apart completely when they are not: a
           * 300-second scene beside a 1.6-second one made the short ones slivers a few pixels
           * wide, unreadable and unclickable. A cell is at most four times another, and the
           * duration is written on it for the real number.
           */}
          <div className="gx-strip" role="tablist" aria-label="Scenes">
            {scenes.map((scene, i) => (
              <button
                key={scene.id}
                role="tab"
                aria-selected={i === at}
                className="gx-strip-cell"
                style={{ flexGrow: weightOf(scene.durationMs, scenes) }}
                onClick={() => jump(i)}
                title={scene.line}
              >
                <span
                  className="gx-strip-thumb"
                  style={scene.loaded ? { backgroundImage: scene.media } : undefined}
                >
                  {scene.status === 'final' ? (
                    <span className="gx-strip-flag" aria-label="Finished">
                      <IconCheck size={10} />
                    </span>
                  ) : null}
                </span>
                <span className="gx-strip-meta gx-num">
                  {String(i + 1).padStart(2, '0')} · {scene.time}
                </span>
              </button>
            ))}
          </div>
        </section>
      </div>
    </View>
  )
}

/**
 * What can be done to the scene on the stage, without leaving.
 *
 * A new picture is free and one press; anything more — its words, what it shows, finishing
 * it — is the scene page, one press further. Editing the line here as well put a second copy
 * of that page's first field beside the player.
 */
function SceneTools({ s, scene, n }: { s: Studio; scene: Scene; n: number }) {
  return (
    <div className="gx-scene-tools">
      {scene.failed ? (
        <p className="scene-failed" role="status">
          Did not finish{scene.error ? ` — ${scene.error}` : ''}. New picture makes it again.
        </p>
      ) : null}
      <span className="gx-row">
        <button
          type="button"
          className="btn sm quiet"
          onClick={() => s.regen(scene.id)}
          disabled={scene.busy}
          title="Draw this picture again. Costs nothing."
        >
          <IconRefresh size={14} />
          {scene.busy ? 'Working' : `New picture for scene ${n}`}
        </button>
        <button
          type="button"
          className="btn sm quiet"
          onClick={() => {
            s.setOpenScene(scene.id)
            s.go('scene')
          }}
        >
          Open scene {n}
        </button>
      </span>
    </div>
  )
}

/** No pause glyph in the icon set, and one shape does not earn a file. */
function PauseMark() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
      <rect x="4" y="3" width="3" height="10" rx="1" fill="currentColor" />
      <rect x="9" y="3" width="3" height="10" rx="1" fill="currentColor" />
    </svg>
  )
}
