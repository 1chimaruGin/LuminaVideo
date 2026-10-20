/**
 * Scene detail.
 *
 * The storyboard answers "which of these is worth finishing". This screen answers "why is
 * this one wrong, and what do I change" — and they are different jobs, which is why it is a
 * separate view rather than an expanding card.
 *
 * Four things make a scene, and each regenerates independently: the picture, the line that is
 * narrated, how it is read, and the caption drawn over it. Changing one must never invalidate
 * the other three — that is invariant 5 in DEVELOPMENT.md, expressed as a screen.
 *
 * The picture is on the left, as large as the window allows, and everything that changes it is
 * on the right — so the thing being judged never scrolls away from the controls judging it.
 */
import { useEffect, useState } from 'react'

import { assetUrl } from '../../api/client'
import { usePlan, useRevert, useUpgrade } from '../../api/queries'
import { UPGRADE_COST, wordTimings } from '../data'
import type { Studio } from '../live'
import { View } from '../Shell'
import { toastError } from '../toasts'
import { IconCheck, IconPlay, IconRefresh } from '../icons'

/**
 * The tier "Finish" buys. The storyboard's "Finish properly" sends the same one
 * (`UPGRADE_TIER` in live.ts), and the two must agree: they are one price, `UPGRADE_COST`.
 */
const FINISH_TIER = 'mid_video'

/** Which picture is on the stage: the one in use, or the draft kept behind a finished one. */
type Take = 'draft' | 'finished'

export function SceneDetail({ s }: { s: Studio }) {
  const scene = s.scenes.find((x) => x.id === s.openScene)
  // The plan's own row, for the two assets a scene keeps. The view model folds them into one
  // picture; the takes need both. Same query key as the studio's, so this is the cached copy.
  const plan = usePlan(s.projectId)
  const upgrade = useUpgrade(s.projectId)
  const revert = useRevert(s.projectId)
  const [looking, setLooking] = useState<Take | null>(null)
  const [confirming, setConfirming] = useState(false)

  // A different scene starts on its own picture, with no question half-asked.
  useEffect(() => {
    setLooking(null)
    setConfirming(false)
  }, [s.openScene])

  if (!scene) return <View mid>Scene not found.</View>

  const at = s.scenes.indexOf(scene)
  const n = at + 1
  const prev = s.scenes[at - 1]
  const next = s.scenes[at + 1]
  const row = plan.data?.scenes.find((x) => x.id === scene.id)
  // The same split the renderer uses, so these are the times the caption will actually
  // appear at — not an invention. An earlier version showed `index * 0.42s`.
  const timings = wordTimings(scene.caption, scene.durationMs)
  const final = scene.status === 'final'

  /*
   * Takes, only when there really are two.
   *
   * A finished scene keeps the draft it was finished from — the final never overwrote it — so
   * both pictures exist and either can be looked at. Nothing else is a take: trying a picture
   * again replaces the draft rather than adding a third, so a strip of "Take 1, 2, 3" would
   * promise a history the server does not keep.
   */
  const takes =
    final && row?.preview_asset_id && row.final_asset_id
      ? { draft: assetUrl(row.preview_asset_id), finished: assetUrl(row.final_asset_id) }
      : null
  const showing: Take = takes && looking === 'draft' ? 'draft' : 'finished'
  const stage = takes
    ? `url("${showing === 'draft' ? takes.draft : takes.finished}")`
    : scene.loaded
      ? scene.media
      : undefined

  const finish = () =>
    upgrade.mutate(
      { sceneId: scene.id, tier: FINISH_TIER },
      {
        // Ticked on the storyboard as well? It is being finished now, so it is no longer
        // waiting to be — or "Finish properly" there would buy it a second time.
        onSuccess: () => {
          if (scene.selected) s.toggleScene(scene.id)
        },
        onError: (err) => toastError(err, 'That scene could not be finished. Try again.'),
      },
    )

  const backToDraft = () =>
    revert.mutate(
      { sceneId: scene.id },
      {
        onSuccess: () => {
          setLooking(null)
          setConfirming(false)
        },
        onError: (err) => toastError(err, 'Could not go back to the draft. Try again.'),
      },
    )

  return (
    <View
      action={
        <>
          <div className="why">
            <span>Changing one part re-runs only that part.</span>
            <b>{final ? 'Finished' : `${UPGRADE_COST} credits to finish`}</b>
          </div>
          <div className="gx-bar">
            {/* On a phone the header's back arrow is this, and three buttons do not fit. */}
            <button className="btn gx-hide-phone" onClick={() => s.go('board')}>
              Back to storyboard
            </button>
            <button
              className="btn ai"
              onClick={() => s.regen(scene.id)}
              disabled={scene.busy}
              title="Draw this picture again. Costs nothing."
            >
              <IconRefresh size={16} />
              {scene.busy ? 'Working…' : 'New take · free'}
            </button>
            <button
              className="btn primary gx-grow"
              onClick={finish}
              disabled={final || scene.busy || upgrade.isPending}
            >
              {final
                ? 'Already finished'
                : upgrade.isPending
                  ? 'Starting…'
                  : (
                    <>
                      Finish<span className="gx-hide-phone">&nbsp;this scene</span> ·{' '}
                      {UPGRADE_COST} credits
                    </>
                  )}
            </button>
          </div>
        </>
      }
    >
      <div className="gx-scene">
        <div className="gx-scene-head">
          <div>
            <div className="kicker">{s.project}</div>
            <h1 className="gx-h1">
              Scene {n} <span className="gx-dim">of {s.scenes.length}</span>
            </h1>
            <p className="gx-quiet gx-num">
              {scene.time} · {final ? 'Finished' : scene.busy ? 'Working' : 'Draft'}
            </p>
          </div>
          <div className="gx-scene-nav">
            {prev ? (
              <button
                type="button"
                className="btn sm quiet"
                onClick={() => s.setOpenScene(prev.id)}
              >
                ← Scene {n - 1}
              </button>
            ) : null}
            {next ? (
              <button
                type="button"
                className="btn sm quiet"
                onClick={() => s.setOpenScene(next.id)}
              >
                Scene {n + 1} →
              </button>
            ) : null}
            <button type="button" className="btn sm" onClick={() => s.go('preview')}>
              <IconPlay size={15} />
              Play
            </button>
          </div>
        </div>

        <div className="gx-scene-grid">
          <section className="gx-scene-stage" aria-label="The scene">
            <div
              className="gx-portrait"
              style={stage ? { backgroundImage: stage } : undefined}
              data-empty={!stage}
            >
              <span className="gx-badge">
                {takes
                  ? showing === 'draft'
                    ? 'Take 1 · draft'
                    : 'Take 2 · finished · in use'
                  : final
                    ? 'Finished · in use'
                    : 'Draft'}
              </span>
              {/* Where the render burns it in, so what is read here is where it will be. */}
              {scene.caption ? <span className="gx-portrait-cap">{scene.caption}</span> : null}
              {scene.busy ? <span className="gx-portrait-busy">Working</span> : null}
            </div>

            {/* Why the picture is missing, with "New take" below as the way to make it again. */}
            {scene.failed ? (
              <p className="scene-failed" role="status">
                Did not finish{scene.error ? ` — ${scene.error}` : ''}. New take draws it again.
              </p>
            ) : null}

            {takes ? (
              <div className="gx-takes">
                <span className="label">Takes</span>
                <div className="gx-takes-row" role="group" aria-label="Takes">
                  {(['draft', 'finished'] as const).map((t, i) => (
                    <button
                      key={t}
                      type="button"
                      className="gx-take"
                      aria-pressed={showing === t}
                      aria-label={t === 'draft' ? 'Take 1, the draft' : 'Take 2, finished, in use'}
                      style={{ backgroundImage: `url("${takes[t]}")` }}
                      onClick={() => {
                        setLooking(t)
                        setConfirming(false)
                      }}
                    >
                      <span className="gx-num">{i + 1}</span>
                    </button>
                  ))}
                </div>
                {/*
                 * Going back is real — the revert endpoint — and it is not free of
                 * consequence: the finished picture is dropped, not set aside, and what it
                 * cost is not returned. So it is asked twice, and says so before it happens.
                 */}
                {showing === 'draft' ? (
                  confirming ? (
                    <div className="gx-revert" role="alert">
                      <p>
                        This drops the finished take for good. Its {UPGRADE_COST} credits are not
                        returned.
                      </p>
                      <div className="gx-bar">
                        <button
                          type="button"
                          className="btn sm"
                          onClick={() => setConfirming(false)}
                        >
                          Keep the finished one
                        </button>
                        <button
                          type="button"
                          className="btn sm"
                          onClick={backToDraft}
                          disabled={revert.isPending}
                        >
                          {revert.isPending ? 'Going back…' : 'Use the draft'}
                        </button>
                      </div>
                    </div>
                  ) : (
                    <button
                      type="button"
                      className="btn sm quiet"
                      onClick={() => setConfirming(true)}
                    >
                      Use the draft instead
                    </button>
                  )
                ) : null}
              </div>
            ) : null}
          </section>

          <aside className="gx-scene-side" aria-label="Change this scene">
            <label className="field">
              <span>
                What is said <em className="gx-num">· {scene.time}</em>
              </span>
              <textarea
                rows={2}
                value={scene.line}
                onChange={(e) => s.setLine(scene.id, e.target.value)}
              />
            </label>
            <label className="field">
              <span>What it shows</span>
              <textarea
                rows={3}
                value={scene.prompt}
                onChange={(e) => s.setPrompt(scene.id, e.target.value)}
              />
            </label>
            <p className="gx-hint">
              What the picture is drawn from. Change this, then New take — trying again without
              changing anything is a coin flip.
            </p>

            <section className="gx-pane" aria-labelledby="gx-voice">
              <h3 id="gx-voice">Voice</h3>
              <p className="gx-hint">
                Direction for this line only. Re-reading one line never touches the others.
              </p>
              <label className="gx-pace">
                <span>
                  <span>Pace</span>
                  <span className="gx-num">{scene.pace.toFixed(2)}×</span>
                </span>
                {/* Not persisted: there is no column for voice direction, and a control that
                    moves and forgets is worse than one that is plainly not ready. */}
                <input
                  className="slider"
                  type="range"
                  min={0.75}
                  max={1.35}
                  step={0.05}
                  value={scene.pace}
                  disabled
                  title={NO_VOICE}
                  readOnly
                />
              </label>
              {/* Every one of these needs a voice to act on, and there is none until a
                  text-to-speech provider is connected. Disabled and saying why, rather than
                  three buttons that do nothing when pressed. */}
              <div className="gx-row">
                <button type="button" className="chip" disabled title={NO_VOICE}>
                  <IconPlay size={13} /> Hear it
                </button>
                <button type="button" className="chip" disabled title={NO_VOICE}>
                  <IconRefresh size={13} /> Re-read this line
                </button>
                <button type="button" className="chip" disabled title={NO_VOICE}>
                  Add a pause
                </button>
              </div>
              <p className="gx-hint">Narration is not connected yet, so there is nothing to play back.</p>
            </section>

            <section className="gx-pane" aria-labelledby="gx-caption">
              <h3 id="gx-caption">Caption</h3>
              <p className="gx-hint">
                When each word appears on screen, at this scene's length. These are the times the
                render uses.
              </p>
              {/* Spans, not buttons. Marking a word emphasised needs somewhere to store it and
                  a voice to act on it, and there is neither — so this shows when each word
                  appears and does not pretend to be a control. */}
              <div className="gx-words">
                {timings.map(([word, at], i) => (
                  <span key={`${word}-${i}`} className="gx-word">
                    {word}
                    <small className="gx-num">{(at / 1000).toFixed(1)}s</small>
                  </span>
                ))}
              </div>
              {final ? (
                <p className="gx-confirmed">
                  <IconCheck size={15} /> Timing confirmed against the finished audio
                </p>
              ) : null}
            </section>

            {/* Camera moves are in the design, not in the renderer: every still gets the same
                gentle motion. Named so the absence is a known one, not an oversight. */}
            <p className="gx-hint gx-later">Camera moves for a scene are not available yet.</p>
          </aside>
        </div>
      </div>
    </View>
  )
}

/** Shown on everything that needs narration, which nothing produces yet. */
const NO_VOICE = 'Narration is not connected yet'
