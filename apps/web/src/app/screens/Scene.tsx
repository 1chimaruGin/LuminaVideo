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
import { usePlan, useRevert, useTariff, useUpgrade } from '../../api/queries'
import { UPGRADE_COST, takePrice, wordTimings } from '../data'
import type { Studio } from '../live'
import { HeaderAction, View } from '../Shell'
import { toastError } from '../toasts'
import { IconCheck } from '../icons'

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
  const tariff = useTariff()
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

  const busyLabel = scene.busy ? 'Working…' : `New take · ${takePrice(scene, tariff.data)}`

  return (
    <View full>
      {/* Where the board puts the way between scenes: the header's right. */}
      {prev || next ? (
        <HeaderAction>
          <span className="gx-scene-nav">
            {prev ? (
              <button
                type="button"
                className="btn sm quiet"
                onClick={() => s.setOpenScene(prev.id)}
                aria-label={`Scene ${n - 1}`}
              >
                {/* A phone header has room for the arrows and the scene's name, not both. */}←
                <span className="gx-hide-phone">&nbsp;Scene {n - 1}</span>
              </button>
            ) : null}
            {next ? (
              <button
                type="button"
                className="btn sm quiet"
                onClick={() => s.setOpenScene(next.id)}
                aria-label={`Scene ${n + 1}`}
              >
                <span className="gx-hide-phone">Scene {n + 1}&nbsp;</span>→
              </button>
            ) : null}
          </span>
        </HeaderAction>
      ) : null}

      {/* The header names the scene; this is the same for a screen reader. */}
      <h1 className="sr-only">
        Scene {n} of {s.scenes.length}
      </h1>

      <div className="gx-scene">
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
                  : 'Take 2 · in use'
                : final
                  ? 'Finished · in use'
                  : scene.loaded
                    ? 'Draft · in use'
                    : 'No picture yet'}
            </span>
            {/* Where the render burns it in, so what is read here is where it will be. */}
            {scene.caption ? <span className="gx-portrait-cap">{scene.caption}</span> : null}
            {scene.busy ? <span className="gx-portrait-busy">Working</span> : null}
          </div>

          {/* Why the picture is missing, with "New take" as the way to make it again. */}
          {scene.failed ? (
            <p className="scene-failed" role="status">
              Did not finish{scene.error ? ` — ${scene.error}` : ''}. New take draws it again.
            </p>
          ) : null}

          {takes ? (
            <div className="gx-takes">
              <span className="gx-group-label">Takes · the draft is kept</span>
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
                      <button type="button" className="btn sm" onClick={() => setConfirming(false)}>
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
              What is said <em className="gx-num">· {secs(scene.durationMs)}</em>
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
              title="What the picture is drawn from. Change this, then New take."
            />
          </label>

          {/* Camera moves are in the design, not in the renderer: every still gets the same
              gentle motion. Drawn where they will go, plainly not ready, rather than five
              buttons that would change nothing. */}
          <div className="gx-group">
            <span className="gx-group-label">Camera</span>
            <div className="gx-cams" role="radiogroup" aria-label="Camera" aria-disabled="true">
              {CAMERAS.map(([name, mark]) => (
                <button
                  key={name}
                  type="button"
                  role="radio"
                  aria-checked={false}
                  className="gx-cam"
                  disabled
                  title={NO_CAMERA}
                >
                  <span aria-hidden="true">{mark}</span>
                  {name}
                </button>
              ))}
            </div>
            <p className="gx-hint">{NO_CAMERA}.</p>
          </div>

          {/* What this scene is made as: the draft it has, and the finish that is for sale. */}
          <div className="gx-group" role="radiogroup" aria-label="Quality">
            <span className="gx-group-label">Quality</span>
            <div className="gx-tier" role="radio" aria-checked={false}>
              <i aria-hidden="true" />
              <span>
                <b>Draft</b>
                <small>Quick, to judge the pacing</small>
              </span>
              <span className="gx-num">
                {scene.failed ? 'failed' : scene.loaded ? (final ? 'kept' : 'done') : 'drawing'}
              </span>
            </div>
            <div className={`gx-tier${final ? ' done' : ''}`} role="radio" aria-checked>
              <i aria-hidden="true" />
              <span>
                <b>Finished</b>
                <small>Made properly, at full quality</small>
              </span>
              <span className="gx-num">{final ? 'in use' : UPGRADE_COST}</span>
            </div>
          </div>

          {/* Changing a word changes when the caption's words appear; shown on request. */}
          <details className="gx-timing">
            <summary>Caption timing</summary>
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
          </details>

          <span className="gx-grow" />
          <div className="gx-bar gx-scene-go">
            <button
              className="btn ai"
              onClick={() => s.regen(scene.id)}
              disabled={scene.busy}
              title="Draw this picture again. Costs nothing."
            >
              {busyLabel}
            </button>
            <button
              className="btn primary"
              onClick={finish}
              disabled={final || scene.busy || upgrade.isPending}
            >
              {final
                ? 'Already finished'
                : upgrade.isPending
                  ? 'Starting…'
                  : `Finish · ${UPGRADE_COST} credits`}
            </button>
          </div>
        </aside>
      </div>
    </View>
  )
}

/** `4.5 s`, as the boards write a length. */
const secs = (ms: number) => `${(ms / 1000).toFixed(1)} s`

/** The camera presets the design draws. None is wired to the renderer yet. */
const CAMERAS: [string, string][] = [
  ['Still', '▣'],
  ['Slow push', '⤢'],
  ['Pan', '⇆'],
  ['Orbit', '↻'],
  ['Handheld', '≈'],
]
const NO_CAMERA = 'Camera moves are not available yet — every scene moves gently'
