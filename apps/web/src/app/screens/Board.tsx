/**
 * Storyboard — step 3, and the product.
 *
 * The whole screen exists for one repeated judgement: which of these shots is worth paying
 * to finish? That is a judgement about pictures, so the frames are portrait (the shape these
 * actually publish in), side by side so they can be compared, and the picture itself is the
 * control — tap it to tick it.
 *
 * Earlier versions put a button inside every row, which turned a visual decision into
 * form-filling. Here the running cost sits in one pill beside the button that commits it, so
 * the price is never a surprise.
 *
 * While the drafts are still being drawn the same screen says so: how many have landed, the
 * ones that have in place, and a skeleton for each still to come — rather than a grid of
 * blank cards that reads as a storyboard with nothing in it.
 *
 * Regenerating one frame visibly touches only that frame; nothing else moves.
 */
import type { Scene } from '../data'
import type { Studio } from '../live'
import { UPGRADE_COST } from '../data'
import { HeaderAction, View } from '../Shell'
import { IconCheck, IconPlus, IconRefresh, IconSpark } from '../icons'
import { MagicEditor } from './Magic'
import { Story } from './Story'

/**
 * How long the whole video runs.
 *
 * Summed from the scenes' own durations. An earlier version read the last scene's `time`
 * string, which was right only while that field held a running range — once it became a
 * per-scene length the storyboard quietly reported the last shot's duration as the total.
 */
function totalSeconds(scenes: Scene[]): number {
  return Math.round(scenes.reduce((ms, x) => ms + x.durationMs, 0) / 1000)
}

/** `4.0 s`, as the boards write a scene's length. */
const length = (ms: number) => `${(ms / 1000).toFixed(1)} s`

/** A scene whose first picture has not arrived and has not failed: still being drawn. */
const drawing = (x: Scene) => !x.loaded && !x.failed

export function Board({ s }: { s: Studio }) {
  const picked = s.scenes.filter((x) => x.selected)
  const cost = picked.length * UPGRADE_COST
  const landed = s.scenes.filter((x) => x.loaded).length
  // Not while the draft was refused for credits: then nothing is being drawn, and a
  // progress line counting up from zero would be waiting for work that is not coming.
  const working = !s.shortfall && s.scenes.some(drawing)

  const open = (scene: Scene) => {
    s.setOpenScene(scene.id)
    s.go('scene')
  }

  const finish = (
    <button
      type="button"
      className="btn sm"
      onClick={s.upgrade}
      disabled={!picked.length}
      title={picked.length ? undefined : 'Tick a scene first'}
    >
      Finish properly
    </button>
  )

  //: A story not drawn yet: read it, see who is in it and what it costs, press "Draw it".
  if (s.awaitDraw) return <Story s={s} />

  // Once the drafts are drawn, the storyboard is an editor: one scene on the stage, the
  // changes to it under the picture, and the whole video on a timeline — see `Magic.tsx`.
  if (!working && s.scenes.length) {
    return (
      <View full>
        <HeaderAction>
          <button className="btn primary sm" onClick={() => s.go('deliver')}>
            Post · {s.exportCredits}
          </button>
        </HeaderAction>
        <MagicEditor s={s} />
      </View>
    )
  }

  return (
    <View>
      {/* While the drafts are drawn there is nothing to watch yet, so no Preview. */}
      {working ? null : (
        <HeaderAction>
          <button className="btn primary sm" onClick={() => s.go('preview')}>
            Preview
          </button>
        </HeaderAction>
      )}

      <div className={`gx-board${working ? ' working' : ''}`}>
        {working ? (
          <div className="gx-board-body">
            <Progress
              landed={landed}
              total={s.scenes.length}
              beats={s.beats.length}
              seconds={totalSeconds(s.scenes)}
            />
            <div className="gx-frames">
              {s.scenes.map((scene, i) => (
                <Drawn
                  key={scene.id}
                  n={i + 1}
                  scene={scene}
                  waiting={drawing(scene)}
                  onOpen={() => open(scene)}
                />
              ))}
            </div>
          </div>
        ) : (
          <>
            <div className="gx-board-head">
              <div className="gx-board-title">
                <h1 className="gx-h1">
                  <span className="gx-hide-phone">Storyboard</span>
                  <span className="gx-show-phone">Pick the ones that carry it</span>
                </h1>
                <p className="gx-small">
                  Every scene has a quick draft. Tick the ones
                  <span className="gx-hide-phone"> that carry the video</span> to finish
                  <span className="gx-hide-phone"> them</span> properly.
                </p>
              </div>

              {/* The running cost, beside the button that spends it. */}
              <div className="card gx-pick" role="group" aria-label="Scenes to finish">
                <span>
                  <b className="gx-num">{picked.length}</b> selected ·{' '}
                  <b className="gx-num">{cost}</b> credits
                </span>
                {finish}
              </div>
            </div>

            {/* Refused for want of credits: how far short, and the way to more. */}
            {s.shortfall ? (
              <p className="gx-short" role="status">
                <span>
                  {s.shortfall.short_by} credits short — you have {s.shortfall.available}.
                </span>
                <button
                  type="button"
                  className="btn sm"
                  onClick={() => {
                    s.clearShortfall()
                    s.go('credits')
                  }}
                >
                  Get credits
                </button>
              </p>
            ) : null}

            <div className="gx-frames">
              {s.scenes.map((scene, i) => (
                <Frame
                  key={scene.id}
                  n={i + 1}
                  scene={scene}
                  onPick={() => s.toggleScene(scene.id)}
                  onRegen={() => s.regen(scene.id)}
                  onOpen={() => open(scene)}
                />
              ))}
            </div>

            <div className="gx-board-dock">
              {/*
               * Asking for a change to every picture at once needs a way to re-plan the
               * scenes from a sentence, and there is none yet. Shown where the design puts
               * it, plainly not ready, and pointing at what does work today: one scene.
               */}
              <div className="gx-ask" aria-disabled="true" title="Not available yet">
                <IconSpark size={16} />
                <input
                  aria-label="Ask for a change"
                  placeholder="Ask for a change — not ready yet; open a scene instead"
                  disabled
                />
                <button type="button" className="btn primary sm gx-hide-phone" disabled>
                  Change
                </button>
              </div>
              {/* On a phone the pill above is gone; its button is here, under the thumb. */}
              <button
                type="button"
                className="btn primary gx-show-phone gx-finish"
                onClick={s.upgrade}
                disabled={!picked.length}
              >
                Finish <span className="gx-num">{picked.length}</span> ·{' '}
                <span className="gx-num">{cost}</span> credits
              </button>
              {s.scenes.length ? (
                <p className="gx-board-foot gx-hide-phone">
                  <button type="button" className="gx-link" onClick={() => open(s.scenes[0]!)}>
                    Open a scene
                  </button>{' '}
                  to change its picture or its words, or try another take.{' '}
                  <button type="button" className="gx-link quiet" onClick={s.addScene}>
                    <IconPlus size={12} /> Add a scene
                  </button>
                </p>
              ) : null}
            </div>
          </>
        )}
      </div>
    </View>
  )
}

/**
 * How far the drafts have got.
 *
 * Only what is known: the script and the plan exist (they are what these scenes are), and so
 * many of so many pictures have landed. Narration is not listed: whether this server voices
 * the draft depends on a provider being connected, and a step that may never tick is a
 * progress bar that lies.
 */
function Progress({
  landed,
  total,
  beats,
  seconds,
}: {
  landed: number
  total: number
  beats: number
  seconds: number
}) {
  return (
    <aside className="gx-progress" aria-live="polite" aria-label="Progress">
      <div>
        <h1 className="gx-h1">Making your storyboard</h1>
        <p className="gx-small">About a minute. Each scene shows up here the moment it is drawn.</p>
      </div>
      <ol>
        <li className="done">
          <i aria-hidden="true">
            <IconCheck size={11} />
          </i>
          <span>
            Script approved
            <small>
              {beats} beats · {seconds} s
            </small>
          </span>
        </li>
        <li className="done">
          <i aria-hidden="true">
            <IconCheck size={11} />
          </i>
          <span>
            Scenes planned
            <small>{total} scenes</small>
          </span>
        </li>
        <li className="now">
          <i aria-hidden="true" />
          <span>
            <span>
              Drawing the drafts ·{' '}
              <b className="gx-num">
                {landed} of {total}
              </b>
            </span>
            <span className="gx-meter">
              <i style={{ width: `${total ? (landed / total) * 100 : 0}%` }} />
            </span>
          </span>
        </li>
        <li>
          <i aria-hidden="true" />
          <span>Ready for you to review</span>
        </li>
      </ol>
      {/* True: the draft runs on the server's queue, not in this tab. */}
      <div className="card gx-closable">
        <span>You can close this tab.</span>
        <small>It carries on without you, and the scenes are here when you come back.</small>
      </div>
    </aside>
  )
}

/**
 * A scene while the drafts are drawn: the picture and its length, nothing to press on it yet
 * but the picture itself, which opens it once it has landed.
 */
function Drawn({
  n,
  scene,
  waiting,
  onOpen,
}: {
  n: number
  scene: Scene
  waiting: boolean
  onOpen: () => void
}) {
  const idx = String(n).padStart(2, '0')
  return (
    <div className={`gx-frame${waiting ? ' pending' : ''}${scene.failed ? ' failed' : ''}`}>
      <div className="gx-shot">
        <button
          type="button"
          className="gx-still"
          style={scene.loaded ? { backgroundImage: scene.media } : undefined}
          onClick={waiting ? undefined : onOpen}
          disabled={waiting}
          aria-label={`Scene ${n}${waiting ? ' (drawing)' : scene.failed ? ' (did not finish)' : ''}`}
        />
        {scene.failed ? <span className="gx-failed">Did not finish.</span> : null}
      </div>
      <span className="gx-frame-len gx-num">
        {idx}
        {waiting ? (scene.busy ? ' · drawing…' : '') : ` · ${length(scene.durationMs)}`}
      </span>
    </div>
  )
}

function Frame({
  n,
  scene,
  onPick,
  onRegen,
  onOpen,
}: {
  n: number
  scene: Scene
  onPick: () => void
  onRegen: () => void
  onOpen: () => void
}) {
  const final = scene.status === 'final'
  const idx = String(n).padStart(2, '0')
  const cls = ['gx-frame', scene.selected && 'sel', final && 'final', scene.failed && 'failed']
    .filter(Boolean)
    .join(' ')

  return (
    <div className={cls}>
      <div className="gx-shot">
        {/* The picture is the control: tap to tick. A finished one is not for sale again. */}
        <button
          type="button"
          className="gx-still"
          style={scene.loaded ? { backgroundImage: scene.media } : undefined}
          onClick={final ? undefined : onPick}
          aria-pressed={final ? undefined : scene.selected}
          aria-label={`Scene ${n}: ${scene.line}${
            final ? ' (finished)' : scene.failed ? ' (did not finish)' : ''
          }`}
        >
          <span className="gx-idx gx-num">{idx}</span>
          <span className="gx-tick" aria-hidden="true">
            {scene.selected || final ? <IconCheck size={11} /> : null}
          </span>
        </button>

        <button
          type="button"
          className="gx-badge gx-regen"
          title="Try this scene again"
          aria-label={`Try scene ${n} again`}
          onClick={onRegen}
          disabled={scene.busy}
        >
          <IconRefresh size={12} />
        </button>
        {scene.busy && scene.loaded ? <span className="gx-badge working">Working</span> : null}
        {/* A picture that did not finish says so on its card; ↻ beside it makes it again. */}
        {scene.failed && !scene.busy ? (
          <span className="gx-failed">Did not finish{scene.error ? ` — ${scene.error}` : ''}.</span>
        ) : null}

        <span className="gx-shot-foot">
          {!scene.busy ? (
            <span className={`gx-badge${final ? ' good' : ''}`}>
              {final ? 'Finished' : scene.failed ? 'No picture' : 'Draft'}
            </span>
          ) : null}
          <span className="gx-grow" />
          <button
            type="button"
            className="gx-badge gx-act"
            onClick={onOpen}
            data-open-scene
            aria-label={`Open scene ${n}`}
          >
            Open
          </button>
        </span>
      </div>
      <p className="gx-frame-line">{scene.line}</p>
      <span className="gx-frame-len gx-num gx-hide-phone">
        {scene.busy && !scene.loaded ? `${idx} · drawing…` : length(scene.durationMs)}
      </span>
    </div>
  )
}
